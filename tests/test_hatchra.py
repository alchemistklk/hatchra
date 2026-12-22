"""No live service is started or stopped by this suite."""
import importlib.machinery
import importlib.util
from contextlib import redirect_stdout, redirect_stderr
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/hatchra"
loader = importlib.machinery.SourceFileLoader("hatchra", str(SCRIPT))
local = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(local)


class LocalTests(unittest.TestCase):
    def test_service_port_validation_and_collision(self):
        for bad in ["", "0", "-1", "0:8080", "80:80", "8:9:10", "65536",
                    "0.0.0.0:1234:80", "12345:65536", "5432", "12345:6379"]:
            with self.subTest(bad=bad), self.assertRaises(local.Hold):
                local.service_ports(bad, True)
        with local.socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            taken.listen()
            port = taken.getsockname()[1]
            with self.assertRaisesRegex(local.Hold, "port unavailable"):
                local.service_ports(f"{port}:8080", False)
            chosen, guest = local.service_ports("8080", False)
            self.assertNotEqual(port, chosen)
            self.assertEqual(guest, 8080)

    def test_worker_args_and_lease(self):
        with TemporaryDirectory() as tmp, patch.object(local.runtime, "STATE", Path(tmp)), patch.object(
            local, "output", return_value="1"
        ), patch.object(local, "supervise") as worker:
            def check(argv, env, cwd, fd, timeout, **kwargs):
                spec = json.loads(argv[0])
                self.assertEqual(spec["command"], ["node", "a b", "--privileged"])
                self.assertTrue(spec["data"])
                self.assertEqual(spec["ports"][1], 8080)
                status = local.vm_queue.status(local.runtime.paths())
                self.assertIn("port=", status["active"][0]["lease"])
                self.assertNotIn("DOCKER_CONTEXT", env)
                self.assertEqual(kwargs["worker"], local.runtime.__file__)
                return 17
            worker.side_effect = check
            with redirect_stderr(io.StringIO()):
                self.assertEqual(local.vm_run(["--", "node", "a b", "--privileged"], None, 15, True, "8080"), 17)
            self.assertFalse(local.vm_queue.status(local.runtime.paths())["active"])
            for cmd, limit in [([], 10), (["--"], 10), (["--mount"], 1), (["true"], 601)]:
                with self.assertRaises(local.Hold):
                    local.vm_run(cmd, None, limit)
            with patch.object(local, "output", return_value="2"), self.assertRaisesRegex(
                local.Hold, "memory pressure"
            ):
                local.vm_run(["true"], None, 10)

    def test_dedicated_vm_cannot_fall_back(self):
        for argv in [["vm"], ["exec", "--require-vm"], ["serve", "--port", "8080", "--require-vm"]]:
            with patch.object(local.sys, "argv", ["hatchra", *argv, "--", "true"]), \
                    patch.object(local, "vm_run", side_effect=AssertionError), \
                    redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as result:
                local.main()
            self.assertEqual(result.exception.code, 2)

    def test_stop_refuses_a_lease(self):
        with TemporaryDirectory() as tmp, patch.object(local.runtime, "STATE", Path(tmp)), \
                patch.object(local.profile, "stop", side_effect=AssertionError), \
                local.vm_queue.reserve(local.runtime.paths(), "manual"), \
                self.assertRaisesRegex(RuntimeError, "active"):
            local.runtime.engine("stop")

    def test_agent_default_route_never_probes_desktop(self):
        with patch.object(local, "compatibility", side_effect=AssertionError), patch.object(
            local, "vm_run", return_value=7
        ) as run, patch.object(local, "vm_status") as status:
            for prefix in (["exec"], []):
                with patch.object(local.sys, "argv", ["hatchra", *prefix, "--", "true"]):
                    self.assertEqual(local.main(), 7)
                    run.assert_called_with(["--", "true"], None, 90, False)
            with patch.object(local.sys, "argv", ["hatchra", "exec", "--data", "--", "true"]):
                self.assertEqual(local.main(), 7)
                run.assert_called_with(["--", "true"], None, 90, True)
            with patch.object(local.sys, "argv", ["hatchra"]):
                local.main()
                status.assert_called_once()

    def test_doctor_does_not_start_an_engine(self):
        with patch.object(local.profile, "ensure", side_effect=RuntimeError("offline")) as ensure, \
                redirect_stdout(io.StringIO()) as buf:
            self.assertEqual(local.doctor(data=True), 1)
            ensure.assert_called_once_with(False)
            report = json.loads(buf.getvalue())
            self.assertFalse(report["ok"])
            self.assertFalse(report["checks"]["data"])
            self.assertFalse(report["checks"]["colima"])

    def test_compatibility_requires_an_explicit_adapter(self):
        with TemporaryDirectory() as tmp, patch.object(local.os, "execv") as execute:
            legacy = Path(tmp) / "compat"
            target = Path(tmp) / "adapter"
            target.touch(mode=0o700)
            argv = ["list", "--json"]
            with patch.object(local, "LEGACY", legacy), patch.object(
                local.sys, "argv", ["hatchra", *argv]
            ):
                with self.assertRaises(local.Hold):
                    local.main()
                execute.assert_not_called()
                legacy.symlink_to(target)
                local.main()
                execute.assert_called_once_with(legacy, [str(legacy), *argv])

    def test_recover_matching_engine_only(self):
        runtime = local.runtime
        with TemporaryDirectory() as tmp, patch.object(runtime, "STATE", Path(tmp)), \
                patch.object(runtime.reap, "remove") as remove:
            path = Path(tmp) / "run-1"
            runtime.record(path, "original", "a" * 32, "b" * 64)
            with self.assertRaisesRegex(RuntimeError, "another engine"):
                runtime.recover(["docker"], "1", "foreign")
            remove.assert_not_called()
            self.assertTrue(path.exists())
            runtime.recover(["docker"], "1", "original")
            remove.assert_called_once_with(["docker"], "a" * 32, "1", "b" * 64)
            self.assertFalse(path.exists())

    def test_failed_cleanup_preserves_ownership(self):
        runtime = local.runtime
        with TemporaryDirectory() as tmp, patch.object(runtime, "STATE", Path(tmp)), \
                patch.object(runtime.reap, "remove", side_effect=RuntimeError("offline")):
            path = Path(tmp) / "run-0"
            runtime.record(path, "engine", "a" * 32, None)
            with self.assertRaisesRegex(RuntimeError, "offline"):
                runtime.recover(["docker"], "0", "engine")
            self.assertTrue(path.exists())
