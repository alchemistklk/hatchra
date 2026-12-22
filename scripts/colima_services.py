"""Lifecycle of the independently provisioned, persistent services VM."""
import fcntl
from pathlib import Path
import re
import subprocess

_COLIMA = "/opt/homebrew/bin/colima"
_DOCKER = "/opt/homebrew/bin/docker"
_CONTEXT = "colima-services"
_START = [_COLIMA, "start", "services", "--activate=false", "--ssh-config=false",
          "--ssh-agent=false"]


def _run(command):
    env = {"HOME": str(Path.home()), "PATH": "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"}
    # Colima removes its context on stop. Keep that operation out of the
    # user's Docker configuration so the persistent CLI endpoint survives.
    if command[0] == _COLIMA:
        private = Path.home() / ".local/share/hatchra/services-docker"
        if private.resolve() != private:
            raise RuntimeError("unsafe services Docker configuration")
        private.mkdir(mode=0o700, exist_ok=True)
        env["DOCKER_CONFIG"] = str(private)
    result = subprocess.run(command, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                            text=True, timeout=600 if command == _START else 60)
    if result.returncode:
        raise RuntimeError(f"{command[0]} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def _project(location):
    home = Path.home()
    path = home / location[2:] if location.startswith("~/") else Path(location)
    for root in (home / "Documents", home / ".local/share/worktrees"):
        if root in path.parents and path.resolve() == path and path.is_dir():
            parts = path.relative_to(root).parts
            if all(not part.startswith(".") for part in parts):
                return
    raise RuntimeError(f"unsafe services mount: {location}")


def _validate(profile):
    config = profile / "colima.yaml"
    if config.is_symlink() or not config.is_file():
        raise RuntimeError("missing or unsafe services configuration")
    # Accept Colima's generated mapping and explicit project mount list only.
    settings = {}
    section = None
    mounts = 0
    loopback = False
    for line in config.read_text().splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if section == "mounts":
            match = re.fullmatch(r"  - location: ([~/\w.-]+)", line)
            if match:
                _project(match[1])
                mounts += 1
                continue
            if mounts and line in ("    writable: true", "    writable: false"):
                continue
        if section == "docker" and line in (
            "  default-network-opts:", "    bridge:",
            "      com.docker.network.bridge.host_binding_ipv4: 127.0.0.1",
        ):
            if "host_binding_ipv4" in line:
                loopback = True
            continue
        if section == "kubernetes" and line == "    - --disable=traefik":
            continue
        match = re.fullmatch(r'(  )?([A-Za-z0-9]+):(?: ([\w./+=-]+|\{\}|""))?', line)
        if not match:
            raise RuntimeError("unsupported services colima.yaml syntax")
        nested, key, value = match.groups()
        if nested:
            if not section or section == "mounts":
                raise RuntimeError("unexpected nested services setting")
            key = section + "." + key
        else:
            section = key if value is None else None
        if key in settings:
            raise RuntimeError(f"duplicate services setting: {key}")
        settings[key] = value
    required = {
        "runtime": "docker", "docker.ip": "127.0.0.1", "autoActivate": "false",
        "forwardAgent": "false", "network.address": "false", "network.hostAddresses": "false",
        "sshConfig": "false", "provision": "null", "env": "{}", "portForwarder": "ssh",
    }
    if not mounts or not loopback or any(settings.get(k) != v for k, v in required.items()):
        raise RuntimeError("unsafe services profile, mounts or forwarding policy")


def _existing_vm(root):
    lima = root / "_lima"
    vm = lima / _CONTEXT
    disk = lima / "_disks" / _CONTEXT
    for path in (vm / "lima.yaml", vm / "disk", disk / "datadisk"):
        if path.resolve() != path or not path.is_file():
            raise RuntimeError(f"missing or unsafe services VM file: {path}")


def services(action):
    if action not in ("start", "status", "stop"):
        raise ValueError("unknown services action")
    home = Path.home()
    profile = home / ".colima/services"
    sock = profile / "docker.sock"
    pin = home / ".local/share/hatchra/services-engine-id"
    result = {"profile": "services", "context": _CONTEXT, "running": False}
    if pin.is_symlink() or not pin.is_file():
        raise RuntimeError("missing or unsafe services-engine-id")
    # Lock the pre-existing pin so status never needs to create state.
    with pin.open() as stream:
        fcntl.flock(stream, fcntl.LOCK_SH if action == "status" else fcntl.LOCK_EX)
        expected = stream.read().strip()
        if len(expected.split()) != 1:
            raise RuntimeError("invalid services-engine-id")
        if sock.resolve() != sock:
            raise RuntimeError("unsafe services profile or socket")
        _validate(profile)
        if not sock.exists():
            if action != "start":
                return result
            _existing_vm(profile.parent)
            _run(_START)
            _validate(profile)
        if sock.is_symlink() or not sock.is_socket():
            raise RuntimeError("missing or unsafe services socket")
        host = "unix://" + str(sock)
        endpoint = _run([_DOCKER, "context", "inspect", _CONTEXT, "--format",
                         "{{.Endpoints.docker.Host}}"])
        if endpoint != host:
            raise RuntimeError("services Docker context mismatch")
        docker = [_DOCKER, "--host", host]
        info = _run(docker + ["info", "--format", "{{.Name}} {{.ID}}"])
        if info.split() not in ([_CONTEXT, expected], ["lima-" + _CONTEXT, expected]):
            raise RuntimeError("services Docker engine name or ID mismatch")
        if action == "stop":
            if _run(docker + ["ps", "--quiet"]):
                raise RuntimeError("refusing to stop services with active containers")
            _run([_COLIMA, "stop", "services"])
            return result
        return dict(result, running=True, id=expected)
