"""Preflight a caller-controlled, stable fixture tree before snapshotting a fixture."""
import os
from pathlib import Path
import stat

MAX_ENTRIES = 4096
MAX_BYTES = 64 * 1024 * 1024
_PRIVATE = {
    ".git", ".ssh", ".aws", ".azure", ".docker", ".kube", ".gnupg", ".config",
    ".npmrc", ".pypirc", ".netrc", ".git-credentials", ".gitconfig", ".codex",
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "credentials", "credentials.json",
    "secrets", ".secrets", "secrets.json", "auth.json", "keychains",
}
_INVALID = "select a dedicated input directory inside this checkout under Home"
_UNSAFE = "VM input contains private metadata or unsupported entries"


def _private(name: str) -> bool:
    name = name.casefold()
    return (name in _PRIVATE
            or (name.startswith(".env") and name != ".env.example")
            or name.endswith((".pem", ".key", ".p12", ".pfx", ".jks", ".keystore", ".ppk")))


def _check_tree(folder: Path) -> None:
    pending = [str(folder)]
    count = size = 0
    while pending:
        with os.scandir(pending.pop()) as entries:
            for entry in entries:
                count += 1
                if count > MAX_ENTRIES:
                    raise ValueError("VM input exceeds entry limit")
                if _private(entry.name):
                    raise ValueError(_UNSAFE)
                info = entry.stat(follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode):
                    pending.append(entry.path)
                elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                    size += info.st_size
                    if size > MAX_BYTES:
                        raise ValueError("VM input exceeds byte limit")
                else:
                    raise ValueError(_UNSAFE)


def validate_input(source: Path, home: Path, cwd: Path) -> Path:
    """Return a canonical fixture path. Never include host names in errors."""
    try:
        home = home.resolve(strict=True)
        cwd = cwd.resolve(strict=True)
        folder = cwd / source
        if (home not in cwd.parents or cwd not in folder.parents
                or ":" in str(folder) or folder.resolve(strict=True) != folder
                or not folder.is_dir()):
            raise ValueError(_INVALID)
        parts = folder.relative_to(home).parts
        folded = tuple(part.casefold() for part in parts)
        runtimes = [(".local", "share", name) for name in ("hatchra", "sandbox-local")]
        if (any(folded[:len(root)] == root[:len(folded)] for root in runtimes)
                or any(_private(part) for part in parts)):
            raise ValueError(_UNSAFE)
        _check_tree(folder)
        return folder
    except (OSError, RuntimeError):
        raise ValueError(_INVALID) from None
