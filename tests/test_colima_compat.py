"""Offline checks for the local-image adapter."""
import json
import subprocess
import unittest
from unittest.mock import patch

from scripts.colima_compat import once


DOCKER = ["docker", "--config", "/private/config", "--host", "unix:///private/docker.sock"]
TOKEN = "ab" * 16
IMAGE = "sha256:" + "1" * 64
CID = "2" * 64


def output(value):
    return subprocess.CompletedProcess([], 0, stdout=value)


@patch("scripts.colima_compat.subprocess.run")
class OnceTests(unittest.TestCase):
    def test_create_only_with_pinned_image_and_literal_arguments(self, run):
        run.side_effect = [output(json.dumps([{"Id": IMAGE, "Config": {"Volumes": None}}])),
                           output(CID + "\n")]
        command = ["--mount", "type=bind,src=/,dst=/host", "--privileged", "-p", "80:80"]
        self.assertEqual(once(DOCKER, ["local:v1", "echo", *command], TOKEN, "0"), CID)
        inspect, create = run.call_args_list
        self.assertEqual(inspect.args[0], DOCKER + ["image", "inspect", "local:v1"])
        self.assertEqual(create.args[0], DOCKER + [
            "create", "--rm", "--pull", "never", "--name", "hatchra-" + TOKEN,
            "--label", "io.hatchra.run=" + TOKEN, "--label", "io.hatchra.slot=0",
            "--network", "none", "--cpus", "1", "--memory", "512m", "--pids-limit", "256",
            "--log-driver", "none", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--entrypoint=echo", IMAGE, *command,
        ])

    def test_bad_inputs_never_reach_docker(self, run):
        for argv in ([], ["local"], ["", "cmd"], ["--help", "cmd"], ["local", ""]):
            with self.assertRaises(ValueError):
                once(DOCKER, argv, TOKEN, "1")
        for token, slot in [(TOKEN[:-1], "1"), (TOKEN, "-1"), (TOKEN, "1,2")]:
            with self.assertRaises(ValueError):
                once(DOCKER, ["local", "cmd"], token, slot)
        run.assert_not_called()

    def test_reject_volumes_and_invalid_metadata_before_create(self, run):
        for records in ([], [{"Id": IMAGE}], [{"Id": "tag", "Config": {}}],
                        [{"Id": IMAGE, "Config": {"Volumes": {"/data": {}}}}]):
            run.reset_mock()
            run.return_value = output(json.dumps(records))
            with self.assertRaises(ValueError):
                once(DOCKER, ["local", "cmd"], TOKEN, "1")
            run.assert_called_once()

    def test_missing_image_does_not_pull(self, run):
        run.side_effect = subprocess.CalledProcessError(1, DOCKER)
        with self.assertRaises(subprocess.CalledProcessError):
            once(DOCKER, ["missing", "cmd"], TOKEN, "1")
        run.assert_called_once()

    def test_short_container_id_rejected(self, run):
        run.side_effect = [output(json.dumps([{"Id": IMAGE, "Config": {}}])), output(CID[:12])]
        with self.assertRaisesRegex(ValueError, "container ID"):
            once(DOCKER, ["local", "cmd"], TOKEN, "1")
