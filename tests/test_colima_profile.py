"""Offline profile ownership and lifecycle tests."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import colima_profile as profile


CONFIG = """runtime: docker
network:
  address: false
  hostAddresses: false
autoActivate: false
forwardAgent: false
sshConfig: false
portForwarder: none
mounts: null
provision: null
docker: {}
env: {}
"""
INFO = "lima-colima-hatchra owned"


def result(stdout="", code=0):
    return subprocess.CompletedProcess([], code, stdout, "offline")


class ProfileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        home = patch.object(Path, "home", return_value=self.home)
        home.start()
        self.addCleanup(home.stop)
        runner = patch.object(subprocess, "run")
        self.run_command = runner.start()
        self.addCleanup(runner.stop)
        self.config = self.home / ".colima/hatchra/colima.yaml"
        self.pin = self.home / ".local/share/hatchra/engine-id"

    def install(self):
        self.config.parent.mkdir(parents=True)
        self.config.write_text(CONFIG)
        self.pin.parent.mkdir(parents=True)
        self.pin.write_text("owned\n")

    def commands(self):
        return [call.args[0] for call in self.run_command.call_args_list]

    def test_restart(self):
        self.install()
        self.run_command.side_effect = [result(code=1), result(), result(INFO)]
        with patch.dict("os.environ", {"DOCKER_CONTEXT": "other", "SSH_AUTH_SOCK": "agent",
                                      "COLIMA_HOME": "/tmp/other"}):
            self.assertEqual(profile.ensure(), "owned")
        first, start, last = self.commands()
        self.assertEqual(first, last)
        self.assertEqual(first[:5], ["/opt/homebrew/bin/docker", "--config",
                                     str(self.pin.parent / "docker"), "--host",
                                     "unix://" + str(self.config.parent / "docker.sock")])
        self.assertEqual(start[:3], ["/opt/homebrew/bin/colima", "start", "hatchra"])
        self.assertIn("--activate=false", start)
        self.assertEqual(start[start.index("--mount") + 1], "none")
        for call in self.run_command.call_args_list:
            self.assertFalse({"DOCKER_CONTEXT", "SSH_AUTH_SOCK", "COLIMA_HOME"}
                             & call.kwargs["env"].keys())

    def test_fail_closed(self):
        self.install()
        for key in profile._REQUIRED:
            with self.subTest(key=key):
                self.config.write_text(CONFIG.replace(key.split(".")[-1] + ":", "changed:"))
                with self.assertRaises(RuntimeError):
                    profile.ensure()
        for extra in ["mounts: null", '"mounts": null', "  - location: /Users"]:
            self.config.write_text(CONFIG + extra + "\n")
            with self.assertRaises(RuntimeError):
                profile.ensure()
        self.config.write_text(CONFIG)
        self.pin.unlink()
        with self.assertRaises(RuntimeError):
            profile.ensure()
        self.run_command.assert_not_called()

    def test_no_start_or_stop_on_unverified_identity(self):
        self.install()
        for response in [result(code=1), result("foreign owned"), result(INFO + "-other")]:
            self.run_command.return_value = response
            with self.assertRaises(RuntimeError):
                profile.stop()
        self.assertEqual(len(self.commands()), 3)
        self.assertTrue(all("info" in command for command in self.commands()))

    def test_stop_requires_empty_engine(self):
        self.install()
        self.run_command.side_effect = [result(INFO), result("stopped"), result(INFO),
                                        result(), result()]
        with self.assertRaises(RuntimeError):
            profile.stop()
        self.assertIn("--all", self.commands()[1])
        self.assertEqual(len(self.commands()), 2)
        profile.stop()
        self.assertEqual(self.commands()[-1], ["/opt/homebrew/bin/colima", "stop", "hatchra"])

    def test_new_install_only(self):
        def create(command, **kwargs):
            if "start" in command:
                self.config.parent.mkdir(parents=True)
                self.config.write_text(CONFIG)
                return result()
            return result(INFO)

        self.run_command.side_effect = create
        self.assertEqual(profile.init(), "owned")
        self.assertEqual(self.pin.read_text(), "owned\n")
        self.pin.unlink()
        with self.assertRaises(RuntimeError):
            profile.init()
        self.assertEqual(len(self.commands()), 2)

    def test_orphan_disk(self):
        (self.home / ".colima/_lima/_disks/colima-hatchra").mkdir(parents=True)
        with self.assertRaises(RuntimeError):
            profile.init()
        self.run_command.assert_not_called()
