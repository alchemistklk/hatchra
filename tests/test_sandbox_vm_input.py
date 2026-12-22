"""Exercise fixture preflight without starting a sandbox."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import sandbox_vm_input as vm


class InputTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / "home"
        self.cwd = self.home / "checkout"
        self.source = self.cwd / "fixture"
        self.source.mkdir(parents=True)

    def reject(self, path, cwd=None):
        with self.assertRaises(ValueError) as caught:
            vm.validate_input(path, self.home, cwd or self.cwd)
        self.assertNotIn(str(self.home), str(caught.exception))
        self.assertNotIn("sensitive-name", str(caught.exception))

    def test_relative_fixture_and_check(self):
        for cwd in (self.cwd, self.home / ".local/state/hatchra/check-123"):
            folder = cwd / "input"
            folder.mkdir(parents=True)
            (folder / ".env.example").touch()
            self.assertEqual(vm.validate_input(Path("input"), self.home, cwd), folder)

    def test_scope(self):
        for path in (self.home, self.cwd, self.home / "other", self.cwd / "a:b",
                     self.cwd / ".ssh/data", self.cwd / ".git/data"):
            path.mkdir(parents=True, exist_ok=True)
            self.reject(path)
        self.reject(self.cwd / "sensitive-name")
        self.reject(self.source, self.home)
        self.reject(self.source, self.home.parent)
        runtime = self.home / ".local/share/hatchra/runtime"
        runtime.mkdir(parents=True)
        self.reject(runtime, runtime.parent)
        old = self.home / ".local/share/sandbox-local/runtime"
        old.mkdir(parents=True)
        self.reject(old, old.parent)
        file = self.source / "sensitive-name"
        file.touch()
        self.reject(file)

    def test_sensitive_names_at_any_depth(self):
        nested = self.source / "sensitive-name"
        nested.mkdir()
        for name in (".env", ".env.local", ".env.example.bak", ".GIT", ".ssh",
                     ".docker", ".aws", ".npmrc", "id_ed25519", "private.KEY", "user.pem"):
            with self.subTest(name=name):
                marker = nested / name
                marker.touch()
                self.reject(self.source)
                marker.unlink()

    def test_links_and_special_files(self):
        alias = self.cwd / "alias"
        alias.symlink_to(self.source)
        self.reject(alias)
        entry = self.source / "sensitive-name"
        entry.symlink_to(self.home)
        self.reject(self.source)
        entry.unlink()
        secret = self.home / "secret"
        secret.touch()
        os.link(secret, entry)
        self.reject(self.source)
        entry.unlink()
        os.mkfifo(entry)
        self.reject(self.source)

    def test_aggregate_limits_include_directories(self):
        nested = self.source / "nested"
        nested.mkdir()
        (nested / "one").write_bytes(b"12")
        (self.source / "two").write_bytes(b"34")
        with patch.object(vm, "MAX_ENTRIES", 3), patch.object(vm, "MAX_BYTES", 4):
            self.assertEqual(vm.validate_input(self.source, self.home, self.cwd), self.source)
            (nested / "one").write_bytes(b"123")
            self.reject(self.source)
            (nested / "one").write_bytes(b"")
            (nested / "empty").mkdir()
            self.reject(self.source)
