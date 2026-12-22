"""Verify task creation and tar contents without contacting Docker."""
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from scripts import colima_task as task

DOCKER = ["docker", "--context", "test"]
IMAGE = "sha256:" + "a" * 64
CID = "b" * 64
TOKEN = "c" * 32
COMMAND = ["printf", "$HOME; *", "--privileged"]


class TaskTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve() / "fixture"
        self.folder.mkdir()
        mock_run = patch.object(task.subprocess, "run")
        self.run_cli = mock_run.start()
        self.addCleanup(mock_run.stop)
        self.run_cli.return_value.stdout = CID + "\n"

    def create(self, folder=None, data=False):
        return task.create(DOCKER, IMAGE, COMMAND, 10, data, folder, TOKEN, "3")

    def test_isolation_and_argv(self):
        self.assertEqual(self.create(), CID)
        self.run_cli.assert_called_once()
        args = self.run_cli.call_args.args[0]
        self.assertEqual(args[:len(DOCKER) + 1], DOCKER + ["create"])
        for flag, value in [
            ("--pull", "never"), ("--name", "hatchra-" + TOKEN),
            ("--network", "none"), ("--cpus", "1"), ("--memory", "512m"),
            ("--pids-limit", "256"), ("--cap-drop", "ALL"),
            ("--security-opt", "no-new-privileges"), ("--user", "10001:10001"),
            ("--env", "HOME=/tmp"), ("--workdir", "/work"),
            ("--label", "io.hatchra.run=" + TOKEN), ("--label", "io.hatchra.slot=3"),
        ]:
            self.assertIn((flag, value), list(zip(args, args[1:])))
        self.assertTrue({"--rm", "--read-only", "--tmpfs"}.issubset(args))
        self.assertFalse({"--mount", "--volume", "-v", "--privileged"}.intersection(args[:args.index(IMAGE)]))
        self.assertEqual(args[args.index(IMAGE):],
                         [IMAGE, "/usr/bin/timeout", "-k", "2", "--", "10"] + COMMAND)

    def test_copy_read_only_tree_and_data_wrapper(self):
        nested = self.folder / "nested"
        nested.mkdir()
        (nested / "empty").mkdir()
        (nested / "file").write_bytes(b"test")
        (nested / "run").touch()
        (nested / "run").chmod(0o755)

        def inspect(args, **kwargs):
            if args[len(DOCKER)] == "create":
                self.assertNotIn("--read-only", args)
                self.assertNotIn(str(self.folder), args)
                self.assertEqual(args[-5:], ["10", "/usr/local/bin/with-data"] + COMMAND)
                return subprocess.CompletedProcess(args, 0, CID)
            self.assertEqual(args, DOCKER + ["cp", "-", CID + ":/work"])
            with tarfile.open(fileobj=kwargs["stdin"]) as archive:
                self.assertEqual(set(archive.getnames()),
                                 {"nested", "nested/empty", "nested/file", "nested/run"})
                for item in archive:
                    self.assertEqual((item.uid, item.gid), (0, 0))
                    self.assertEqual(item.mode, 0o444 if item.name == "nested/file" else 0o555)
                self.assertEqual(archive.extractfile("nested/file").read(), b"test")

        self.run_cli.side_effect = inspect
        self.assertEqual(self.create(self.folder, True), CID)
        self.assertEqual(self.run_cli.call_count, 2)

    def test_invalid_cid_stops_before_copy(self):
        self.run_cli.return_value.stdout = CID[:12]
        with self.assertRaises(ValueError):
            self.create(self.folder)
        self.run_cli.assert_called_once()

    def test_refuse_links_fifo_private_and_oversize(self):
        outside = self.folder.parent / "outside"
        outside.write_bytes(b"private")
        for name, make in [
            ("link", lambda path: path.symlink_to(outside)),
            ("hard", lambda path: os.link(outside, path)),
            ("fifo", os.mkfifo), (".env", Path.touch),
            ("big", lambda path: path.write_bytes(b"ab")),
        ]:
            with self.subTest(name=name), patch.object(task.fixture, "MAX_BYTES", 1):
                path = self.folder / name
                make(path)
                with self.assertRaises(ValueError):
                    self.create(self.folder)
                path.unlink()
        self.assertTrue(all(call.args[0][len(DOCKER)] == "create"
                            for call in self.run_cli.call_args_list))

    def test_swap_after_stat(self):
        target = self.folder / "file"
        target.touch()
        outside = self.folder.parent / "outside"
        outside.write_bytes(b"private")
        original = os.open

        def swap(path, flags, *args, **kwargs):
            if path == "file":
                outside.replace(target)
            return original(path, flags, *args, **kwargs)

        with patch.object(os, "open", swap), self.assertRaises(ValueError):
            self.create(self.folder)
        self.run_cli.assert_called_once()

    def test_symlink_parent_rejected(self):
        alias = self.folder.parent / "alias"
        alias.symlink_to(self.folder.parent)
        with self.assertRaises(ValueError):
            self.create(alias / "fixture")
        self.run_cli.assert_called_once()
