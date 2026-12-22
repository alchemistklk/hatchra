"""Bound the lifetime of a hatchra VM and its host helpers."""
import os
import select
import signal
import subprocess
import sys
import time


def _status(code):
    return code if code >= 0 else 128 - code


def supervise(argv, env, cwd, slot_fd, timeout, worker=None) -> int:
    """Keep the watchdog alive via a pipe that closes even on caller SIGKILL."""
    deadline = time.monotonic() + timeout
    cancelled = 0

    def cancel(signum, frame):
        nonlocal cancelled
        cancelled = 128 + signum

    previous = {}
    read_fd, write_fd = os.pipe()
    try:
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            previous[sig] = signal.signal(sig, cancel)
        with subprocess.Popen(
            [sys.executable, "-I", "-S", worker or os.path.abspath(__file__),
             str(read_fd), str(slot_fd), str(deadline), *argv],
            env=env, cwd=cwd, pass_fds=(read_fd, slot_fd), start_new_session=True,
        ) as watcher:
            while not cancelled:
                try:
                    return _status(watcher.wait(timeout=0.05))
                except subprocess.TimeoutExpired:
                    pass
            os.close(write_fd)
            write_fd = None
            watcher.wait()
            return cancelled
    finally:
        if write_fd is not None:
            os.close(write_fd)
        os.close(read_fd)
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def _watch(read_fd, slot_fd, deadline, argv):
    exited = False

    def child_exit(signum, frame):
        nonlocal exited
        exited = True

    # Do not poll/reap until group cleanup. The unreaped leader reserves its PID.
    signal.signal(signal.SIGCHLD, child_exit)
    with subprocess.Popen(argv, pass_fds=(slot_fd,), start_new_session=True) as guest:
        try:
            while not exited:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return 124
                if select.select([read_fd], [], [], min(remaining, 0.05))[0]:
                    return 128 + signal.SIGTERM
        finally:
            try:
                os.killpg(guest.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except PermissionError:
                # Darwin returns EPERM for a group containing only a zombie.
                if not exited:
                    raise
            guest.wait()
        return _status(guest.returncode)


if __name__ == "__main__":
    sys.exit(_watch(int(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3]), sys.argv[4:]))
