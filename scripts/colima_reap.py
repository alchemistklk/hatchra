"""Remove only verified Hatchra containers on an already verified engine."""
import fcntl
import json
import os
import re
import stat
import subprocess

_CID = re.compile(r"[0-9a-f]{64}")
_TOKEN = re.compile(r"[0-9a-f]{32}")
_SLOT = re.compile(r"[0-9]+")
# Avoid returning unrelated container configuration, including environment secrets.
_FIELDS = ('[{{json .Id}},{{json .Name}},{{json (index .Config.Labels "io.hatchra.run")}},'
           '{{json (index .Config.Labels "io.hatchra.slot")}}]')


def _call(docker, *args):
    try:
        return subprocess.run([*docker, "container", *args], capture_output=True,
                              text=True, timeout=10, check=True).stdout
    except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
        raise RuntimeError(f"Docker container {args[0]} failed") from exc


def _list(docker, selector):
    ids = _call(docker, "ls", "--all", "--quiet", "--no-trunc", "--filter", selector).splitlines()
    if any(not _CID.fullmatch(cid) for cid in ids):
        raise RuntimeError("invalid Docker container ID")
    return ids


def _inspect(docker, cid):
    try:
        raw = _call(docker, "inspect", "--format", _FIELDS, cid)
    except RuntimeError:
        # Auto-removal can race the scan. Only a successful listing proves absence.
        if not _list(docker, f"id={cid}"):
            return None
        raise
    try:
        fields = json.loads(raw)
    except ValueError as exc:
        raise RuntimeError("invalid Docker inspection") from exc
    if not isinstance(fields, list) or len(fields) != 4 or fields[0] != cid:
        raise RuntimeError("unexpected Docker inspection")
    return fields


def _matches(fields, token, slot):
    return (isinstance(token, str) and _TOKEN.fullmatch(token)
            and isinstance(slot, str) and _SLOT.fullmatch(slot)
            and fields[1:] == [f"/hatchra-{token}", token, slot])


def _delete(docker, cid):
    try:
        _call(docker, "rm", "--force", cid)
    except RuntimeError:
        if _list(docker, f"id={cid}"):
            raise
        return
    if _list(docker, f"id={cid}"):
        raise RuntimeError("Hatchra container still exists after removal")


def remove(docker, token, slot, cid=None):
    """Clean up the caller's run while the caller still owns its slot."""
    if not (isinstance(token, str) and _TOKEN.fullmatch(token)
            and isinstance(slot, str) and _SLOT.fullmatch(slot)):
        raise RuntimeError("invalid Hatchra run or slot")
    if cid is None:
        ids = _list(docker, f"name=^/hatchra-{token}$")
        if not ids:
            return
        if len(ids) != 1:
            raise RuntimeError("ambiguous Hatchra container name")
        cid = ids[0]
    if not isinstance(cid, str) or not _CID.fullmatch(cid):
        raise RuntimeError("invalid Hatchra container ID")
    fields = _inspect(docker, cid)
    if fields is None:
        return
    if not _matches(fields, token, slot):
        raise RuntimeError("Hatchra container ownership mismatch")
    _delete(docker, cid)


def present(docker, cid):
    return bool(_list(docker, "id=" + cid))


def collect(docker, paths, apply=False, verified=None):
    """Report orphan IDs and optionally remove them under their slot locks."""
    slots = {path.name: path for path in paths}
    report = {"apply": apply, "orphans": [], "removed": [], "busy": [], "skipped": []}
    for cid in _list(docker, "label=io.hatchra.run"):
        fields = _inspect(docker, cid)
        if not fields or not _matches(fields, *fields[2:]) or fields[3] not in slots:
            report["skipped"].append(cid)
            continue
        path = slots[fields[3]]
        try:
            with open(path, "rb", opener=lambda p, flags: os.open(
                    p, flags | os.O_NOFOLLOW | os.O_NONBLOCK)) as handle:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    report["busy"].append(cid)
                    continue
                info = os.fstat(handle.fileno())
                if (not stat.S_ISREG(info.st_mode) or not os.path.samestat(info, path.lstat())
                        or _inspect(docker, cid) != fields
                        or (verified is not None and not verified(fields[3], fields[2], cid))):
                    report["skipped"].append(cid)
                    continue
                report["orphans"].append(cid)
                if apply:
                    _delete(docker, cid)
                    report["removed"].append(cid)
        except FileNotFoundError:
            report["skipped"].append(cid)
        except OSError as exc:
            raise RuntimeError(f"cannot lock Hatchra slot {path.name}") from exc
    return report
