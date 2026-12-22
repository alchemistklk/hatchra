"""Prepare a stopped, labelled Docker task. The caller owns cleanup by token."""
from contextlib import contextmanager
import os
import re
import stat
import subprocess
import tarfile
import tempfile

if __package__:
    from . import sandbox_vm_input as fixture
else:
    import sandbox_vm_input as fixture


_UNSAFE = "unsafe or changed task input"
_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


@contextmanager
def _root(folder):
    # Anchor each component separately, including parents of the validated tree.
    fd = os.open("/", _DIRECTORY)
    try:
        for part in folder.parts[1:]:
            child = os.open(part, _DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _snapshot(folder, output):
    if not folder.is_absolute() or ".." in folder.parts:
        raise ValueError(_UNSAFE)
    count = size = 0

    def visit(parent, prefix):
        nonlocal count, size
        with os.scandir(parent) as entries:
            for entry in entries:
                count += 1
                if count > fixture.MAX_ENTRIES or fixture._private(entry.name):
                    raise ValueError(_UNSAFE)
                before = entry.stat(follow_symlinks=False)
                directory = stat.S_ISDIR(before.st_mode)
                if not directory and not (stat.S_ISREG(before.st_mode) and before.st_nlink == 1):
                    raise ValueError(_UNSAFE)
                flags = _DIRECTORY if directory else os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
                fd = os.open(entry.name, flags, dir_fd=parent)
                try:
                    info = os.fstat(fd)
                    if not os.path.samestat(before, info) or before.st_ctime_ns != info.st_ctime_ns:
                        raise ValueError(_UNSAFE)
                    item = tarfile.TarInfo(prefix + entry.name)
                    if directory:
                        item.type = tarfile.DIRTYPE
                        item.mode = 0o555
                        archive.addfile(item)
                        visit(fd, item.name + "/")
                    else:
                        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                            raise ValueError(_UNSAFE)
                        size += info.st_size
                        if size > fixture.MAX_BYTES:
                            raise ValueError(_UNSAFE)
                        item.size = info.st_size
                        item.mode = 0o555 if info.st_mode & 0o111 else 0o444
                        with os.fdopen(fd, "rb", closefd=False) as source:
                            archive.addfile(item, source)
                    if os.fstat(fd).st_ctime_ns != info.st_ctime_ns:
                        raise ValueError(_UNSAFE)
                finally:
                    os.close(fd)

    try:
        with _root(folder) as root, tarfile.open(fileobj=output, mode="w") as archive:
            visit(root, "")
        output.seek(0)
    except (OSError, RecursionError):
        raise ValueError(_UNSAFE) from None


def create(docker, image, command, timeout, data, folder, token, slot):
    args = docker + [
        "create", "--rm", "--pull", "never", "--name", "hatchra-" + token,
        "--label", "io.hatchra.run=" + token, "--label", "io.hatchra.slot=" + slot,
        "--network", "none", "--cpus", "1", "--memory", "512m", "--pids-limit", "256",
        "--log-driver", "none", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--user", "10001:10001", "--tmpfs", "/tmp:rw,exec,nosuid,nodev,size=384m,mode=1777",
        "--env", "HOME=/tmp", "--workdir", "/work",
    ]
    if folder is None:
        args.append("--read-only")
    args += [image, "/usr/bin/timeout", "-k", "2", "--", str(timeout)]
    if data:
        args.append("/usr/local/bin/with-data")
    result = subprocess.run(args + command, check=True, capture_output=True, text=True, timeout=25)
    cid = result.stdout.strip()
    if not re.fullmatch(r"[0-9a-f]{64}", cid):
        raise ValueError("invalid Docker container ID")
    if folder is not None:
        with tempfile.TemporaryFile() as snapshot:
            _snapshot(folder, snapshot)
            subprocess.run(docker + ["cp", "-", cid + ":/work"], stdin=snapshot,
                           check=True, capture_output=True, timeout=60)
    return cid
