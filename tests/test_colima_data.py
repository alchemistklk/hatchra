import os
from pathlib import Path
import subprocess
import tempfile
import unittest

WRAPPER = Path(__file__).resolve().parents[1] / "scripts/colima-image/with-data"


class ColimaDataTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        # A stub named "redis-server" must not double as the server PID file.
        self.bin_dir = self.root / "bin"
        self.bin_dir.mkdir()
        self.env = dict(os.environ, PATH=f"{self.bin_dir}:{os.environ['PATH']}", RECORD=temp.name)
        self.stub("id", 'echo "${TEST_UID:-10001}"')
        self.stub("mktemp", 'exec /usr/bin/mktemp -d "$RECORD/data.XXXXXXXX"')
        self.stub("cat", """
            if [ "$1" = /proc/sys/kernel/random/uuid ]; then
                echo "test-$$"
            else
                exec /bin/cat "$@"
            fi
        """)
        self.stub("initdb", """
            echo "$HATCHRA_DATA_ROOT" >"$RECORD/root"
            test "$(cat "$HATCHRA_DATA_ROOT/pw")" = "$PGPASSWORD"
            test "$1" = -D
            mkdir "$2"
            if [ -n "${FAIL_INIT:-}" ]; then echo "init failed"; exit 1; fi
        """)
        for server in ("postgres", "redis-server"):
            self.stub(server, """
                name=${0##*/}
                if [ "$name" = redis-server ]; then
                    test "$(cat "$1")" = "requirepass $REDISCLI_AUTH"
                    if [ -n "${FAIL_REDIS:-}" ]; then
                        while [ ! -f "$RECORD/postgres" ]; do sleep 0.05; done
                        echo "redis failed"
                        exit 1
                    fi
                fi
                exec python3 -c '
import os, signal, sys, time
signal.signal(signal.SIGINT, signal.SIG_DFL)
with open(sys.argv[1], "w") as record:
    print(os.getpid(), file=record)
time.sleep(8)
' "$RECORD/$name"
            """)
        self.stub("psql", 'test -f "$RECORD/postgres" && echo 1')
        self.stub("redis-cli", """
            test -f "$RECORD/redis-server"
            if [ ! -f "$RECORD/retry" ]; then touch "$RECORD/retry"; echo LOADING; exit; fi
            echo PONG
        """)

    def stub(self, name, body):
        path = self.bin_dir / name
        path.write_text("#!/bin/sh\nset -eu\n" + body + "\n")
        path.chmod(0o755)

    def invoke(self, *args, **env):
        result = subprocess.run([WRAPPER, *args], env={**self.env, **env},
                                capture_output=True, text=True, timeout=12)
        record = self.root / "root"
        if record.exists():
            self.assertFalse(Path(record.read_text().strip()).exists())
        return result

    def test_clients_wait_for_server_records(self):
        for client in ("redis-cli", "psql"):
            with self.subTest(client=client):
                probe = subprocess.run([client], env=self.env, capture_output=True, timeout=3)
                self.assertNotEqual(probe.returncode, 0)
                self.assertEqual(probe.stdout, b"")

    def test_command_and_cleanup(self):
        result = self.invoke("sh", "-ec", """
            test "$1" = "two words"
            test -f "$RECORD/retry"
            test ! -e "$HATCHRA_DATA_ROOT/pw"
            test -n "$PGPASSWORD" && test "$PGPASSWORD" != "$REDISCLI_AUTH" || exit 1
            test "$DATABASE_URL" = "postgresql://postgres:$PGPASSWORD@127.0.0.1:5432/postgres"
            test "$REDIS_URL" = "redis://default:$REDISCLI_AUTH@127.0.0.1:6379/0"
            exit 37
        """, "command", "two words")
        self.assertEqual(result.returncode, 37, result.stderr)
        for server in ("postgres", "redis-server"):
            with self.assertRaises(ProcessLookupError):
                os.kill(int((self.root / server).read_text()), 0)

    def test_startup_failure(self):
        for option, message in (("FAIL_INIT", "init failed"), ("FAIL_REDIS", "redis failed")):
            with self.subTest(option=option):
                result = self.invoke("echo", "ran", **{option: "1"})
                self.assertEqual(result.returncode, 1)
                self.assertIn(message, result.stderr)
                self.assertEqual(result.stdout, "")

    def test_usage_and_uid(self):
        self.assertEqual(self.invoke().returncode, 2)
        self.assertEqual(self.invoke("true", TEST_UID="0").returncode, 1)
        self.assertFalse((self.root / "root").exists())
