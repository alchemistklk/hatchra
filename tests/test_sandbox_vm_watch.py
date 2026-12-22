"""Exercise the host watchdog with local subprocesses, without starting a VM."""
import fcntl
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import unittest

from scripts.sandbox_vm_watch import supervise


ROOT = Path(__file__).resolve().parents[1]
# Both processes keep stdout open. EOF proves cleanup even if the leader exits.
GUEST = """
import os, signal, sys, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
if not os.fork():
    time.sleep(10)
    os._exit(0)
print("ready", flush=True)
if sys.argv[1] == "exit":
    sys.exit(19)
time.sleep(10)
"""
CALLER = """
import fcntl, os, sys
from scripts.sandbox_vm_watch import supervise
with open(sys.argv[1], "a+") as slot:
    fcntl.flock(slot, fcntl.LOCK_EX)
    sys.exit(supervise([sys.executable, "-c", sys.argv[2], sys.argv[3]],
                       {}, "/", slot.fileno(), float(sys.argv[4])))
"""


class WatchTests(unittest.TestCase):
    def test_slot_cwd_env_and_status(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryFile() as slot:
            old = signal.getsignal(signal.SIGTERM)
            code = supervise(
                [sys.executable, "-c", "import os,sys; "
                 "os.write(int(sys.argv[1]), os.environ['TEST'].encode()); "
                 "sys.exit(27 if os.getcwd() == sys.argv[2] else 1)",
                 str(slot.fileno()), str(Path(tmp).resolve())],
                {"TEST": "ok"}, tmp, slot.fileno(), 5,
            )
            self.assertEqual(code, 27)
            slot.seek(0)
            self.assertEqual(slot.read(), b"ok")
            self.assertEqual(signal.getsignal(signal.SIGTERM), old)

    def test_group_and_lease_cleanup(self):
        for action in ("exit", "timeout", signal.SIGTERM, signal.SIGINT,
                       signal.SIGHUP, signal.SIGKILL):
            with self.subTest(action=action), tempfile.NamedTemporaryFile() as slot:
                with subprocess.Popen(
                    [sys.executable, "-B", "-c", CALLER, slot.name, GUEST,
                     str(action), "1" if action == "timeout" else "8"],
                    cwd=ROOT, stdout=subprocess.PIPE, text=True,
                ) as caller:
                    self.assertEqual(caller.stdout.readline(), "ready\n")
                    if isinstance(action, int):
                        # An immediate exit can release the lease before we read ready.
                        with self.assertRaises(BlockingIOError):
                            fcntl.flock(slot, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        caller.send_signal(action)
                        expected = -action if action == signal.SIGKILL else 128 + action
                    else:
                        expected = 124 if action == "timeout" else 19
                    caller.communicate(timeout=4)
                    self.assertEqual(caller.returncode, expected)
                    fcntl.flock(slot, fcntl.LOCK_EX | fcntl.LOCK_NB)
