"""Dedicated Colima profile. The caller holds Hatchra's global lock."""
from pathlib import Path
import re
import subprocess

_COLIMA = "/opt/homebrew/bin/colima"
_START = [
    _COLIMA, "start", "hatchra", "--template=false", "--runtime", "docker",
    "--activate=false", "--ssh-config=false", "--ssh-agent=false", "--mount",
    "none", "--network-address=false", "--network-host-addresses=false",
    "--port-forwarder", "none", "--cpu", "4", "--memory", "4", "--disk",
    "24", "--vm-type", "vz",
]
_REQUIRED = {
    "runtime": "docker", "mounts": "null", "autoActivate": "false",
    "forwardAgent": "false", "sshConfig": "false", "portForwarder": "none",
    "network.address": "false", "network.hostAddresses": "false",
    "provision": "null", "docker": "{}", "env": "{}",
}


def _state():
    return Path.home() / ".local/share/hatchra"


def _profile():
    return Path.home() / ".colima/hatchra"


def docker():
    return ["/opt/homebrew/bin/docker", "--config", str(_state() / "docker"),
            "--host", "unix://" + str(_profile() / "docker.sock")]


def clean_env():
    return {
        "HOME": str(Path.home()),
        "PATH": "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        "DOCKER_CONFIG": str(_state() / "docker"),
    }


def _run(command, *, probe=False):
    try:
        result = subprocess.run(
            command, env=clean_env(), stdin=subprocess.DEVNULL, capture_output=True,
            text=True, timeout=600 if command == _START else 60,
        )
    except (OSError, subprocess.TimeoutExpired, UnicodeError) as exc:
        raise RuntimeError(f"cannot run {command[0]}: {exc}") from exc
    if result.returncode:
        if probe:
            return None
        raise RuntimeError(f"{command[0]} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def _read(path):
    try:
        if path.is_symlink() or not path.is_file():
            raise RuntimeError(f"missing or unsafe Hatchra file: {path}")
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise RuntimeError(f"cannot read {path}: {exc}") from exc


def _validate():
    # Accept only the simple mapping syntax emitted by Colima. Reject YAML
    # overrides, quoted keys and duplicates instead of guessing precedence.
    profile = _profile()
    if profile.is_symlink() or (profile / "docker.sock").is_symlink():
        raise RuntimeError("unsafe Hatchra profile or socket")
    values = {}
    section = None
    for line in _read(profile / "colima.yaml").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if section == "kubernetes" and line == "    - --disable=traefik":
            continue
        match = re.fullmatch(r'(  )?([A-Za-z0-9]+):(?: ([\w./+=-]+|\{\}|""))?', line)
        if not match:
            raise RuntimeError("unsupported Hatchra colima.yaml syntax")
        nested, key, value = match.groups()
        if nested:
            if not section:
                raise RuntimeError("unexpected nested Colima setting")
            key = section + "." + key
        else:
            section = key if value is None else None
        if key in values:
            raise RuntimeError(f"duplicate Colima setting: {key}")
        values[key] = value
    for key, expected in _REQUIRED.items():
        if values.get(key) != expected:
            raise RuntimeError(f"unsafe or missing Colima setting: {key}")


def _engine(expected, start):
    _validate()
    command = docker() + ["info", "--format", "{{.Name}} {{.ID}}"]
    info = _run(command, probe=start)
    if info is None:
        _run(_START)
        _validate()
        info = _run(command)
    fields = info.split()
    if len(fields) != 2 or fields[0] not in ("colima-hatchra", "lima-colima-hatchra"):
        raise RuntimeError("unexpected Hatchra Docker engine name")
    if expected is not None and fields[1] != expected:
        raise RuntimeError("Hatchra Docker engine ID mismatch")
    return fields[1]


def ensure(start=True):
    """Return the pinned engine ID. Never enroll an existing profile."""
    expected = _read(_state() / "engine-id").strip()
    if not expected or len(expected.split()) != 1:
        raise RuntimeError("invalid Hatchra engine-id")
    return _engine(expected, start)


def init():
    """Enroll only a freshly created VM and data disk."""
    pin = _state() / "engine-id"
    lima = _profile().parent / "_lima"
    for path in (pin, _profile(), lima / "colima-hatchra", lima / "_disks/colima-hatchra"):
        if path.is_symlink() or path.exists():
            raise RuntimeError(f"refusing to adopt existing Hatchra state: {path}")
    try:
        config = _state() / "docker"
        config.mkdir(mode=0o700, parents=True, exist_ok=True)
        settings = config / "config.json"
        if not settings.exists():
            with settings.open("x") as stream:
                stream.write('{"cliPluginsExtraDirs":["/opt/homebrew/lib/docker/cli-plugins"]}\n')
        _run(_START)
        identity = _engine(None, False)
        with pin.open("x") as stream:
            stream.write(identity + "\n")
        return identity
    except OSError as exc:
        raise RuntimeError(f"cannot initialize Hatchra: {exc}") from exc


def stop():
    ensure(False)
    if _run(docker() + ["ps", "--all", "--quiet"]):
        raise RuntimeError("refusing to stop Hatchra with existing containers")
    _run([_COLIMA, "stop", "hatchra"])
