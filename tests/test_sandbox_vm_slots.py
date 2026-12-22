import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from scripts import sandbox_vm_slots as slots


class VmSlots(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "slots").mkdir()
        self.paths = [self.root / "slots/0"]

    def worker(self, name):
        code = """
from pathlib import Path
import sys
from scripts.sandbox_vm_slots import reserve
root = Path(sys.argv[1])
with reserve([root / 'slots/0'], 'manual', wait=8):
    with (root / 'order').open('a') as out:
        print(sys.argv[2], file=out)
"""
        child = subprocess.Popen([sys.executable, "-B", "-c", code, str(self.root), name],
                                 cwd=Path(__file__).resolve().parents[1])
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        return child

    def await_count(self, expected):
        deadline = time.monotonic() + 4
        while slots.status(self.paths)["queued"] != expected:
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.01)

    def test_fifo_after_killed_head(self):
        with slots.reserve(self.paths, "manual"):
            head = self.worker("dead")
            self.await_count(1)
            first = self.worker("first")
            self.await_count(2)
            second = self.worker("second")
            self.await_count(3)
            head.kill()
            head.wait(timeout=3)
        for child in (first, second):
            self.assertEqual(child.wait(timeout=5), 0)
        self.assertEqual((self.root / "order").read_text(), "first\nsecond\n")
        self.assertEqual(slots.status(self.paths), {"active": [], "queued": 0, "limit": 1})

    def test_bound_deadline_and_private_queue(self):
        self.assertEqual(slots.MAX_WAITING, 40)
        with slots.reserve(self.paths, "manual"), patch.object(slots, "MAX_WAITING", 1):
            with self.assertRaisesRegex(RuntimeError, "no Hatchra slot"):
                with slots.reserve(self.paths, "manual", wait=0.02):
                    self.fail()
            self.await_count(0)
            waiter = self.worker("waiter")
            self.await_count(1)
            with self.assertRaisesRegex(RuntimeError, "queue full"):
                with slots.reserve(self.paths, "manual"):
                    self.fail()
            waiter.kill()
            waiter.wait(timeout=3)
            self.await_count(0)
            self.assertEqual((self.root / "queue").stat().st_mode & 0o077, 0)

    def test_inherited_lock_and_redaction(self):
        with slots.reserve(self.paths, "secret") as slot:
            self.assertTrue(os.get_inheritable(slot.fileno()))
            report = slots.status(self.paths)
            self.assertNotIn("secret", str(report))
            self.assertEqual(report["active"][0]["slot"], "0")
            slot.write("private")
            slot.flush()
            self.assertEqual(slots.status(self.paths)["active"][0]["lease"], "")
            child = subprocess.Popen([sys.executable, "-c", "import sys;sys.stdin.read()"],
                                     stdin=subprocess.PIPE, pass_fds=(slot.fileno(),))
            self.addCleanup(child.wait)
            self.addCleanup(child.stdin.close)
        self.assertEqual(len(slots.status(self.paths)["active"]), 1)
        child.stdin.close()
        child.wait(timeout=3)
        self.assertFalse(slots.status(self.paths)["active"])

    def test_use_all_slots(self):
        self.paths.append(self.root / "slots/1")
        with slots.reserve(self.paths, "manual"), slots.reserve(self.paths, "manual"):
            report = slots.status(self.paths)
            self.assertEqual(report["limit"], 2)
            self.assertEqual([a["slot"] for a in report["active"]], ["0", "1"])
            self.assertIn(f"manual pid={os.getpid()} started=", report["active"][0]["lease"])
