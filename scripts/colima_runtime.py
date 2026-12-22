"""One private Colima profile with bounded, individually leased containers."""
import fcntl
import json
import os
from contextlib import contextmanager, nullcontext
from pathlib import Path
import re
import secrets
import select
import subprocess
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import colima_profile as profile
import colima_reap as reap
import sandbox_vm_slots as slots

ROOT = Path.home() / ".local/share/hatchra"
STATE = ROOT / "colima"
AUTO = STATE / "auto"
LIMIT = 5
IDLE = 120


def paths():
    folder = STATE / "slots"
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    return [folder / str(i) for i in range(LIMIT)]


def image_id():
    value = (ROOT / "image-id").read_text().strip()
    if not re.fullmatch("sha256:[0-9a-f]{64}", value):
        raise RuntimeError("invalid Hatchra image pin")
    return value


@contextmanager
def guard():
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (STATE / "engine.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def engine(action):
    with guard():
        if action == "init":
            identity = profile.init()
        elif action == "stop":
            usage = slots.status(paths())
            if usage["active"] or usage["queued"]:
                raise RuntimeError("Hatchra has active or queued tasks")
            profile.stop()
            AUTO.unlink(missing_ok=True)
            return {"profile": "hatchra", "running": False}
        else:
            if action == "status" and not socket_path().exists():
                return {"profile": "hatchra", "running": False}
            identity = profile.ensure(action == "start")
        if action in ("start", "init"):
            AUTO.unlink(missing_ok=True)
        return {"profile": "hatchra", "running": True, "id": identity,
                "auto_stop": AUTO.exists(), "idle_seconds": IDLE}


def socket_path():
    return Path.home() / ".colima/hatchra/docker.sock"


def idle():
    # One bounded-lifetime waiter per auto-started engine, never a scheduled job.
    with (STATE / "idle.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        while AUTO.exists():
            remaining = IDLE - (time.time() - AUTO.stat().st_mtime)
            if remaining > 0:
                time.sleep(min(remaining, IDLE))
            with guard():
                if not AUTO.exists():
                    return
                if time.time() - AUTO.stat().st_mtime < IDLE:
                    continue
                usage = slots.status(paths())
                if usage["active"] or usage["queued"]:
                    AUTO.touch()
                    continue
                if socket_path().exists():
                    profile.stop()
                AUTO.unlink(missing_ok=True)
                return


def prepare():
    with guard():
        cold = not socket_path().exists()
        identity = profile.ensure()
        if cold:
            AUTO.touch()
        if AUTO.exists():
            AUTO.touch()
            with (STATE / "idle.lock").open("a") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    return identity
            subprocess.Popen([sys.executable, "-I", "-S", __file__, "idle"],
                             start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return identity


def record(path, identity, token, cid):
    tmp = path.with_suffix(".new")
    tmp.write_text(json.dumps([identity, token, cid]))
    tmp.replace(path)


def recover(docker, slot, identity):
    # Only the holder of this slot may retry a previous interrupted cleanup.
    path = STATE / ("run-" + slot)
    if path.exists():
        previous, token, cid = json.loads(path.read_text())
        if previous != identity:
            raise RuntimeError("unresolved lease on another engine")
        reap.remove(docker, token, slot, cid)
        path.unlink()
    return path


def collect(apply):
    with guard():
        identity = profile.ensure(False)
        def verified(slot, token, cid):
            path = STATE / ("run-" + slot)
            if not path.is_file() or path.is_symlink():
                return False
            return json.loads(path.read_text()) in ([identity, token, cid], [identity, token, None])
        return reap.collect(profile.docker(), paths(), apply, verified)


def execute(fd, args):
    from colima_task import create
    from colima_compat import once

    docker = profile.docker()
    token = secrets.token_hex(16)
    slot = args["slot"]
    cid = None
    identity = prepare()
    if select.select([fd], [], [], 0)[0]:
        return 143
    path = recover(docker, slot, identity)
    record(path, identity, token, None)
    try:
        if args["once"]:
            cid = once(docker, args["command"], token, slot)
        else:
            folder = Path(args["folder"]) if args["folder"] else None
            cid = create(docker, image_id(), args["command"], args["timeout"],
                         args["data"], folder, token, slot)
        record(path, identity, token, cid)
        if select.select([fd], [], [], 0)[0]:
            return 143
        channel = nullcontext()
        if args["ports"]:
            from colima_relay import relay
            channel = relay(docker, cid, *args["ports"])
        with channel:
            deadline = time.monotonic() + args["timeout"] + (0 if args["once"] else 5)
            with subprocess.Popen(docker + ["start", "-a", cid], stdin=subprocess.DEVNULL) as child:
                try:
                    while child.poll() is None:
                        if select.select([fd], [], [], 0.008)[0]:
                            return 143
                        if time.monotonic() > deadline:
                            return 124
                    return child.returncode
                finally:
                    if child.poll() is None:
                        child.kill()
    finally:
        # --rm usually completed before the attached client returned.
        if cid is None or reap.present(docker, cid):
            reap.remove(docker, token, slot, cid)
        path.unlink()
        with guard():
            if AUTO.exists():
                AUTO.touch()


if __name__ == "__main__":
    try:
        if sys.argv[1] == "idle":
            idle()
        else:
            # The inherited slot remains locked through the final removal check.
            sys.exit(execute(int(sys.argv[1]), json.loads(sys.argv[4])))
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        reason = str(exc) if isinstance(exc, (RuntimeError, ValueError)) else type(exc).__name__
        sys.exit(f"hatchra: {reason}. Check hatchra doctor and gc.")
