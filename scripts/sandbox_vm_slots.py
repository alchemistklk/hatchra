"""Process-local handles for a host-wide FIFO of offline Hatchra runs."""
from contextlib import contextmanager
import fcntl
import os
import random
import re
import secrets
import time

MAX_WAITING = 40
_ACTOR = r"(?:manual|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})"
_LEASE = re.compile(rf"{_ACTOR} pid=[0-9]+ started=[0-9]+(?: port=[0-9]{{1,5}}:[0-9]{{1,5}})?\n")


def _lock(handle):
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False


def _pause(deadline, interval):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise RuntimeError("no Hatchra slot available before deadline")
    time.sleep(min(remaining, random.uniform(interval / 2, interval)))


@contextmanager
def _guard(paths, deadline):
    queue = paths[0].parent.parent / "queue"
    queue.mkdir(mode=0o700, exist_ok=True)
    info = queue.lstat()
    if queue.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise RuntimeError("unsafe Hatchra queue directory")
    with (queue / "guard").open("a") as guard:
        while not _lock(guard):
            _pause(deadline, 0.02)
            if time.monotonic() >= deadline:
                raise RuntimeError("no Hatchra slot available before deadline")
        yield queue


def _waiting(queue):
    # Every live ticket stays locked from creation through admission.
    waiting = []
    for path in sorted(queue.glob("*.ticket")):
        with path.open("r") as ticket:
            if _lock(ticket):
                path.unlink()
            else:
                waiting.append(path)
    return waiting


def status(paths):
    active = []
    with _guard(paths, time.monotonic() + 2) as queue:
        queued = len(_waiting(queue))
        for path in paths:
            with path.open("a+b") as handle:
                if not _lock(handle):
                    handle.seek(0)
                    lease = handle.read(160).decode("ascii", errors="replace")
                    active.append({"slot": path.name,
                                   "lease": lease.strip() if _LEASE.fullmatch(lease) else ""})
    return {"limit": len(paths), "active": active, "queued": queued}


def record_port(paths, slot, host, guest):
    """Show a reserved endpoint only while its owning process holds the slot."""
    with _guard(paths, time.monotonic() + 2):
        slot.seek(0)
        lease = slot.read().rstrip()
        slot.truncate(0)
        slot.write(f"{lease} port={host}:{guest}\n")
        slot.flush()


def _claim(paths, actor):
    for path in paths:
        handle = path.open("a+")
        try:
            if _lock(handle):
                handle.truncate(0)
                handle.write(f"{actor} pid={os.getpid()} started={int(time.time())}\n")
                handle.flush()
                os.set_inheritable(handle.fileno(), True)
                return handle
        except BaseException:
            handle.close()
            raise
        handle.close()


def _wait_for_turn(paths, actor, deadline):
    ticket = lease = None
    try:
        while True:
            with _guard(paths, deadline) as queue:
                waiting = _waiting(queue)
                if not waiting or waiting[0] == ticket:
                    slot = _claim(paths, actor)
                    if slot:
                        if ticket:
                            ticket.unlink()
                        return slot
                if ticket is None:
                    if len(waiting) >= MAX_WAITING:
                        raise RuntimeError(f"Hatchra queue full ({MAX_WAITING} waiting)")
                    number = int(waiting[-1].name.split("-")[0]) + 1 if waiting else 1
                    # A follower may still be opening the old path after a cancellation.
                    ticket = queue / f"{number:020d}-{secrets.token_hex(8)}.ticket"
                    lease = ticket.open("x")
                    if not _lock(lease):
                        raise RuntimeError("unexpected Hatchra ticket lock")
                    waiting.append(ticket)
                position = waiting.index(ticket)
                predecessor = waiting[position - 1] if position else None
            # Only the head probes slots. Followers watch one predecessor,
            # including its lock in case it died without unlinking its ticket.
            if predecessor:
                try:
                    with predecessor.open("r") as prev:
                        while not _lock(prev):
                            _pause(deadline, 0.12)
                except FileNotFoundError:
                    pass
            else:
                _pause(deadline, 0.06)
            if time.monotonic() >= deadline:
                raise RuntimeError("no Hatchra slot available before deadline")
    finally:
        if lease:
            # Closing is sufficient for cancellation. The next guarded scan
            # reaps the ticket just as it would after a SIGKILL.
            lease.close()


@contextmanager
def reserve(paths, actor, wait=30):
    """Keep the slot locked through exec until the last inherited handle closes."""
    actor = actor if re.fullmatch(_ACTOR, actor) else "manual"
    with _wait_for_turn(paths, actor, time.monotonic() + wait) as slot:
        yield slot
