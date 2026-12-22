"""Offline services tests. No Colima or Docker commands are executed."""
from pathlib import Path
import socket
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts.colima_services import services


CONFIG = """runtime: docker
autoActivate: false
forwardAgent: false
network:
  address: false
  hostAddresses: false
sshConfig: false
provision: null
env: {}
portForwarder: ssh
docker:
  default-network-opts:
    bridge:
      com.docker.network.bridge.host_binding_ipv4: 127.0.0.1
  ip: 127.0.0.1
mounts:
  - location: ~/Documents/example
    writable: true
  - location: ~/.local/share/worktrees/example
    writable: true
"""


class ServicesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        for directory in ("Documents/example", ".local/share/worktrees/example", ".colima/services"):
            (self.home / directory).mkdir(parents=True)
        self.pin = self.home / ".local/share/hatchra/services-engine-id"
        self.pin.parent.mkdir()
        self.pin.write_text("owned\n")
        self.config = self.home / ".colima/services/colima.yaml"
        self.config.write_text(CONFIG)
        self.sock = self.config.with_name("docker.sock")
        self.host = "unix://" + str(self.sock)
        self.commands = []
        self.info = "lima-colima-services owned"
        self.endpoint = self.host
        self.active = ""
        for item in (patch.object(Path, "home", return_value=self.home),
                     patch.object(subprocess, "run", side_effect=self.run_command)):
            item.start()
            self.addCleanup(item.stop)

    def online(self):
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(str(self.sock))

    def run_command(self, command, **kwargs):
        if command[0] == "/opt/homebrew/bin/colima":
            self.assertEqual(kwargs["env"]["DOCKER_CONFIG"],
                             str(self.home / ".local/share/hatchra/services-docker"))
        else:
            self.assertEqual(set(kwargs["env"]), {"HOME", "PATH"})
        self.commands.append(command)
        if command[1] == "start":
            self.online()
        output = {"context": self.endpoint, "info": self.info, "ps": self.active}
        operation = command[3] if command[1] == "--host" else command[1]
        return subprocess.CompletedProcess(command, 0, output.get(operation, ""), "")

    def test_offline_status_and_stop(self):
        for action in ("status", "stop"):
            self.assertFalse(services(action)["running"])
        self.assertEqual(self.commands, [])

    def test_start_requires_existing_vm_and_disk(self):
        lima = self.home / ".colima/_lima"
        for name in ("colima-services/lima.yaml", "colima-services/disk",
                     "_disks/colima-services/datadisk"):
            with self.assertRaises(RuntimeError):
                services("start")
            path = lima / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        self.assertEqual(self.commands, [])
        self.assertEqual(services("start")["id"], "owned")
        self.assertEqual(self.commands[0], ["/opt/homebrew/bin/colima", "start", "services",
                                            "--activate=false", "--ssh-config=false",
                                            "--ssh-agent=false"])
        self.assertEqual(self.commands[1][1:4], ["context", "inspect", "colima-services"])
        self.assertEqual(self.commands[2][1:4], ["--host", self.host, "info"])
        self.info = "colima-services owned"
        self.assertTrue(services("status")["running"])
        self.assertTrue(services("start")["running"])
        self.assertEqual(len(self.commands), 7)

    def test_refuse_wrong_identity_or_context(self):
        self.online()
        for self.info in ("colima-hatchra owned", "colima-services other", ""):
            with self.assertRaises(RuntimeError):
                services("stop")
        self.info = "colima-services owned"
        self.endpoint = "unix:///var/run/docker.sock"
        with self.assertRaises(RuntimeError):
            services("stop")
        self.assertFalse(any("stop" in command for command in self.commands))

    def test_stop_only_idle_engine(self):
        self.online()
        self.active = "abc"
        with self.assertRaises(RuntimeError):
            services("stop")
        self.assertEqual(self.commands[-1][1:], ["--host", self.host, "ps", "--quiet"])
        self.active = ""
        self.assertFalse(services("stop")["running"])
        self.assertEqual(self.commands[-1], ["/opt/homebrew/bin/colima", "stop", "services"])
        self.assertEqual(self.pin.read_text(), "owned\n")

    def test_reject_exposure(self):
        for original, changed in (("forwardAgent: false", "forwardAgent: true"),
                                  ("ip: 127.0.0.1", "ip: 0.0.0.0"),
                                  ("host_binding_ipv4: 127.0.0.1", "host_binding_ipv4: 0.0.0.0"),
                                  ("autoActivate: false", "autoActivate: true")):
            self.config.write_text(CONFIG.replace(original, changed))
            with self.assertRaises(RuntimeError):
                services("start")
        self.assertEqual(self.commands, [])

    def test_reject_mount_escape_and_implicit_home(self):
        (self.home / "Documents/link").symlink_to(self.home)
        (self.home / "Documents/.ssh").mkdir()
        for path in ("~", "~/Documents", "~/Documents/link", "~/Documents/.ssh",
                     "~/Documents/..", "~/.ssh", "/"):
            self.config.write_text(CONFIG.replace("~/Documents/example", path))
            with self.subTest(path=path), self.assertRaises(RuntimeError):
                services("start")
        for content in ("runtime: docker\nmounts: null\n", CONFIG + "mounts: null\n"):
            self.config.write_text(content)
            with self.assertRaises(RuntimeError):
                services("start")
        self.assertEqual(self.commands, [])

    def test_reject_missing_pin_and_redirected_socket(self):
        self.sock.symlink_to(self.home / ".colima/hatchra/docker.sock")
        with self.assertRaises(RuntimeError):
            services("start")
        self.sock.unlink()
        self.pin.unlink()
        with self.assertRaises(RuntimeError):
            services("start")
        self.assertEqual(self.commands, [])
