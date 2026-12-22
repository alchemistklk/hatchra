import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


class LinkCliTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.script = root / "link-cli"
        shutil.copy2(Path(__file__).resolve().parents[1] / "scripts/link-cli", self.script)
        self.target = root / "hatchra"
        self.target.touch(mode=0o755)
        self.link = root / "test bin/hatchra"
        self.old = root / "old"
        self.old.touch()

    def invoke(self, *args, success=True):
        result = subprocess.run([self.script, "--bin-dir", self.link.parent, *args],
                                text=True, capture_output=True)
        self.assertEqual(result.returncode == 0, success, result.stderr)

    def test_install_and_unlink_twice(self):
        self.invoke()
        inode = self.link.lstat().st_ino
        self.invoke()
        self.assertEqual(self.link.readlink(), self.target)
        self.assertEqual(self.link.lstat().st_ino, inode)
        self.invoke("--unlink")
        self.invoke("--unlink")
        self.assertFalse(self.link.is_symlink())
        self.assertTrue(self.target.exists())

    def test_replace_only_explicit_matching_link(self):
        self.invoke("--replace-link", self.old, success=False)
        self.link.parent.mkdir()
        self.link.symlink_to("../old")
        self.invoke(success=False)
        self.invoke("--unlink", success=False)
        self.invoke("--replace-link", "old", success=False)
        self.invoke("--replace-link", self.target, success=False)
        self.assertEqual(self.link.resolve(), self.old)
        self.invoke("--replace-link", self.old)
        self.assertEqual(self.link.readlink(), self.target)
        self.assertTrue(self.old.exists())

    def test_protect_regular_files_and_dangling_links(self):
        self.link.parent.mkdir()
        self.link.write_text("keep")
        self.invoke("--replace-link", self.old, success=False)
        self.invoke("--unlink", success=False)
        self.assertEqual(self.link.read_text(), "keep")
        self.link.unlink()
        self.old.unlink()
        self.link.symlink_to(self.old)
        self.invoke("--replace-link", self.old, success=False)
        self.invoke("--unlink", success=False)
        self.assertEqual(self.link.readlink(), self.old)

    def test_legacy_uses_same_target_with_independent_unlink(self):
        self.invoke()
        self.invoke("--legacy")
        alias = self.link.with_name("sandbox-local")
        self.assertEqual(alias.resolve(), self.link.resolve())
        self.invoke("--legacy", "--unlink")
        self.assertFalse(alias.is_symlink())
        self.assertEqual(self.link.resolve(), self.target)
