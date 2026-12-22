import fcntl
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import colima_reap as reap


DOCKER = ["docker", "--context", "test"]
CID = "b" * 64
TOKEN = "a" * 32
FIELDS = [CID, "/hatchra-" + TOKEN, TOKEN, "0"]


class ColimaReap(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.slot = Path(tmp.name) / "0"
        self.slot.write_text("lease")
        runner = patch.object(reap.subprocess, "run")
        self.run = runner.start()
        self.addCleanup(runner.stop)

    def replies(self, *items):
        self.run.side_effect = [item if isinstance(item, Exception) else
                                subprocess.CompletedProcess([], 0, stdout=item)
                                for item in items]

    def commands(self):
        return [call.args[0] for call in self.run.call_args_list]

    def assert_no_remove(self):
        self.assertFalse(any("rm" in cmd for cmd in self.commands()))

    def test_discover_and_remove_by_full_id(self):
        self.replies(CID, json.dumps(FIELDS), CID, "")
        reap.remove(DOCKER, TOKEN, "0")
        scan, inspect, delete, confirm = self.commands()
        self.assertIn("name=^/hatchra-" + TOKEN + "$", scan)
        self.assertIn("--no-trunc", scan)
        self.assertEqual(inspect[-1], CID)
        self.assertEqual(delete, DOCKER + ["container", "rm", "--force", CID])
        self.assertIn("id=" + CID, confirm)

    def test_reject_invalid_arguments(self):
        for args in [(TOKEN, "0", CID[:12]), (TOKEN, "0", ""), ("x", "0"), (TOKEN, "../0")]:
            with self.assertRaises(RuntimeError):
                reap.remove(DOCKER, *args)
        self.run.assert_not_called()

    def test_identity_mismatch(self):
        for index, bad in enumerate(["c" * 64, FIELDS[1] + "-other", "c" * 32, "1"]):
            fields = FIELDS.copy()
            fields[index] = bad
            self.replies(json.dumps(fields))
            with self.assertRaises(RuntimeError):
                reap.remove(DOCKER, TOKEN, "0", CID)
        self.assert_no_remove()

    def test_absence_requires_successful_query(self):
        failure = subprocess.CalledProcessError(1, ["docker"])
        self.replies(failure, "")
        reap.remove(DOCKER, TOKEN, "0", CID)
        for response in [CID, failure]:
            self.replies(failure, response)
            with self.assertRaises(RuntimeError):
                reap.remove(DOCKER, TOKEN, "0", CID)
        self.assert_no_remove()

    def test_verify_removal(self):
        self.replies(json.dumps(FIELDS), CID, CID)
        with self.assertRaises(RuntimeError):
            reap.remove(DOCKER, TOKEN, "0", CID)

    def test_busy_and_missing_slots(self):
        with self.slot.open() as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            self.replies(CID, json.dumps(FIELDS))
            self.assertEqual(reap.collect(DOCKER, [self.slot], True)["busy"], [CID])
        self.slot.unlink()
        self.replies(CID, json.dumps(FIELDS))
        self.assertEqual(reap.collect(DOCKER, [self.slot], True)["skipped"], [CID])
        self.assertFalse(self.slot.exists())
        self.assert_no_remove()

    def test_unknown_slot_and_changed_identity(self):
        self.replies(CID, json.dumps(FIELDS))
        self.assertEqual(reap.collect(DOCKER, [], True)["skipped"], [CID])
        self.replies(CID, json.dumps(FIELDS), json.dumps(FIELDS[:3] + ["1"]))
        self.assertEqual(reap.collect(DOCKER, [self.slot], True)["skipped"], [CID])
        self.assert_no_remove()

    def test_dry_run(self):
        self.replies(CID, json.dumps(FIELDS), json.dumps(FIELDS))
        report = reap.collect(DOCKER, [self.slot])
        self.assertEqual(report["orphans"], [CID])
        self.assertEqual(report["removed"], [])
        self.assert_no_remove()

    def test_hold_lock_through_confirmation(self):
        replies = iter([CID, json.dumps(FIELDS), json.dumps(FIELDS), CID, ""])

        def run(cmd, **kwargs):
            if self.run.call_count >= 3:
                with self.slot.open() as handle, self.assertRaises(BlockingIOError):
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return subprocess.CompletedProcess(cmd, 0, stdout=next(replies))

        self.run.side_effect = run
        report = reap.collect(DOCKER, [self.slot], True)
        self.assertEqual(report["removed"], [CID])
        self.assertEqual(self.slot.read_text(), "lease")
        with self.slot.open() as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_labels_alone_do_not_establish_ownership(self):
        self.replies(CID, json.dumps(FIELDS), json.dumps(FIELDS))
        report = reap.collect(DOCKER, [self.slot], True, lambda slot, token, cid: False)
        self.assertEqual(report["skipped"], [CID])
        self.assert_no_remove()
