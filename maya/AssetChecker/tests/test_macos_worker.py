"""Real macOS opt-in lightweight subprocess worker tests."""
from __future__ import annotations

import os as _os
_os.environ.setdefault("ASSETCHECKER_STRICT_VERIFY", "1")  # these tests pin the strict verified-only contract
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from PySide6 import QtWidgets

from test_agent_tab_persistence import EmptySceneQuery
from test_python_validator import example
from python_validation.contracts import ContractError
from python_validation.engine import PythonStore, execute, identity, test_package
from python_validation.macos_runtime import (
    POLICY_VERSION,
    discover_python,
    inspect_python,
    runtime_identity,
    staged_runtime,
)
from python_validation.runtime import (
    UNSUPPORTED_OS_REASON,
    disabled_reason,
    macos_local_opt_in_enabled,
    platform_supported,
    require_backend,
    reset_macos_local_opt_in,
    set_macos_local_opt_in,
)
from ui.python_validator_tab import PythonValidatorTab

if sys.platform == "darwin":
    from python_validation.macos_worker import SandboxError, run as run_macos_worker
else:
    SandboxError = None
    run_macos_worker = None


class MacOSWorkerCrossPlatformTests(unittest.TestCase):
    """Cross-platform contract checks collected on Windows, Linux, and macOS."""

    def test_macos_worker_module_is_importable_on_all_platforms(self):
        from python_validation import macos_worker

        self.assertTrue(hasattr(macos_worker, "run"))
        self.assertTrue(hasattr(macos_worker, "SandboxError"))
        self.assertTrue(hasattr(macos_worker, "_build_command"))
        if sys.platform != "darwin":
            with self.assertRaises(macos_worker.SandboxError) as ctx:
                macos_worker.run(Path(sys.executable), ["-c", "pass"], b"", cwd=Path.cwd())
            self.assertEqual(ctx.exception.code, "backend_unavailable")

    def test_seatbelt_command_wrapping_on_darwin(self):
        from python_validation import macos_worker

        fake_sandbox = patch.object(Path, "is_file", return_value=True)
        with patch.object(macos_worker.sys, "platform", "darwin"), fake_sandbox:
            exe = Path("/usr/bin/python3")
            cmd = macos_worker._build_command(exe, ["-I", "-S", "-B", "worker.py"])
        self.assertEqual(cmd[0], str(macos_worker.SANDBOX_EXEC_PATH))
        self.assertEqual(cmd[1], "-p")
        self.assertIn("(deny network*)", cmd[2])
        self.assertIn("(deny file-write*", cmd[2])
        self.assertEqual(cmd[3:], [str(exe), "-I", "-S", "-B", "worker.py"])

    def test_linux_unsupported_message_is_os_accurate(self):
        with patch("python_validation.runtime.os.name", "posix"), patch(
            "python_validation.runtime.sys.platform", "linux"
        ):
            self.assertFalse(platform_supported())
            msg = disabled_reason()
            self.assertEqual(msg, UNSUPPORTED_OS_REASON)
            self.assertNotIn("macOSではデフォルト無効", msg)
            with self.assertRaisesRegex(ContractError, "Linux"):
                require_backend()

    def test_macos_default_prefers_external_worker_when_not_strict(self):
        reset_macos_local_opt_in()
        self.addCleanup(reset_macos_local_opt_in)
        with patch("python_validation.runtime.sys.platform", "darwin"), patch(
            "python_validation.runtime._read_maya_opt_in", return_value=None
        ), patch.dict(os.environ, {"ASSETCHECKER_STRICT_VERIFY": "0"}, clear=False):
            os.environ.pop("ASSETCHECKER_MACOS_LOCAL_WORKER", None)
            self.assertTrue(macos_local_opt_in_enabled())
            self.assertTrue(platform_supported())


@unittest.skipUnless(sys.platform == "darwin", "macOS only")
class MacOSWorkerTests(unittest.TestCase):
    """Verify opt-in gating, isolation limits, and end-to-end execution on macOS."""

    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        reset_macos_local_opt_in()
        self.addCleanup(reset_macos_local_opt_in)

    def test_default_opt_in_is_disabled_and_fails_closed(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ASSETCHECKER_MACOS_LOCAL_WORKER", None)
            self.assertFalse(macos_local_opt_in_enabled())
            self.assertFalse(platform_supported())
            with self.assertRaisesRegex(ContractError, "Windows専用"):
                require_backend()

    def test_discover_and_inspect_external_python_rejects_maya(self):
        detected = discover_python()
        self.assertTrue(detected, "Expected an external CPython 3.10-3.14 on macOS.")
        resolved, version, stdlib = inspect_python(detected)
        self.assertTrue(resolved.is_file())
        self.assertEqual(version[0], 3)
        self.assertTrue(10 <= version[1] <= 14)
        self.assertTrue((stdlib / "encodings" / "__init__.py").is_file())
        with self.assertRaisesRegex(ContractError, "Maya"):
            inspect_python("/Applications/Autodesk/maya2026/Maya.app/Contents/MacOS/Maya")

    def test_clean_environment_and_file_write_blocked(self):
        detected = discover_python()
        self.assertTrue(detected)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            target_file = root / "should_not_be_written.txt"
            script = root / "probe.py"
            script.write_text(
                "import json, os, sys\n"
                "leaked = [k for k in ('DEEPSEEK_API_KEY', 'ASSETCHECKER_PROBE_SECRET', 'PYTHONPATH') if k in os.environ]\n"
                "write_blocked = False\n"
                "try:\n"
                f"    with open({str(target_file)!r}, 'wb') as f:\n"
                "        f.write(b'hello')\n"
                "        f.flush()\n"
                "except OSError:\n"
                "    write_blocked = True\n"
                "print(json.dumps({'leaked': leaked, 'write_blocked': write_blocked}))\n",
                encoding="utf-8",
            )
            with patch.dict(
                os.environ,
                {
                    "DEEPSEEK_API_KEY": "secret-token",
                    "ASSETCHECKER_PROBE_SECRET": "probe-secret",
                    "PYTHONPATH": "/tmp/custom",
                },
            ):
                resolved, _, _ = inspect_python(detected)
                result = run_macos_worker(
                    resolved,
                    ["-I", "-S", "-B", script.name],
                    b"",
                    cwd=root,
                    timeout=5.0,
                    cpu_ms=2000,
                )
            payload = json.loads(result.stdout.decode("utf-8"))
            self.assertEqual(payload["leaked"], [])
            self.assertTrue(payload["write_blocked"])
            self.assertTrue(not target_file.exists() or target_file.stat().st_size == 0)

    def test_timeout_cancellation_output_limit_and_recovery(self):
        detected = discover_python()
        resolved, _, _ = inspect_python(detected)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)

            # Timeout enforcement
            with self.assertRaises(SandboxError) as timeout_ctx:
                run_macos_worker(
                    resolved,
                    ["-I", "-S", "-B", "-c", "import time; time.sleep(5)"],
                    b"",
                    cwd=root,
                    timeout=0.2,
                    cpu_ms=2000,
                )
            self.assertEqual(timeout_ctx.exception.code, "deadline")

            # Cancellation enforcement
            cancel = threading.Event()
            timer = threading.Timer(0.15, cancel.set)
            timer.start()
            try:
                with self.assertRaises(SandboxError) as cancel_ctx:
                    run_macos_worker(
                        resolved,
                        ["-I", "-S", "-B", "-c", "import time; time.sleep(5)"],
                        b"",
                        cwd=root,
                        cancel=cancel,
                        timeout=5.0,
                        cpu_ms=2000,
                    )
            finally:
                timer.cancel()
            self.assertEqual(cancel_ctx.exception.code, "cancelled")

            # Output byte limit enforcement
            with self.assertRaises(SandboxError) as output_ctx:
                run_macos_worker(
                    resolved,
                    ["-I", "-S", "-B", "-c", "print('x' * 4096)"],
                    b"",
                    cwd=root,
                    timeout=5.0,
                    cpu_ms=2000,
                    output_limit=128,
                )
            self.assertEqual(output_ctx.exception.code, "output_limit")

            # Crash followed by clean recovery
            with self.assertRaises(SandboxError) as crash_ctx:
                run_macos_worker(
                    resolved,
                    ["-I", "-S", "-B", "-c", "import sys; sys.exit(7)"],
                    b"",
                    cwd=root,
                    timeout=5.0,
                    cpu_ms=2000,
                )
            self.assertEqual(crash_ctx.exception.code, "crashed")

            ok = run_macos_worker(
                resolved,
                ["-I", "-S", "-B", "-c", "print('RECOVERED')"],
                b"",
                cwd=root,
                timeout=5.0,
                cpu_ms=2000,
            )
            self.assertEqual(ok.stdout.strip(), b"RECOVERED")

    def test_full_validator_test_save_reload_and_run_flow(self):
        detected = discover_python()
        self.assertTrue(detected)
        spec, package, snapshot = example()
        set_macos_local_opt_in(True, persist=False)
        self.assertTrue(platform_supported())
        runtime_id = identity(detected)
        self.assertEqual(json.loads(runtime_id)[0], POLICY_VERSION)
        self.assertEqual(runtime_id, runtime_identity(detected))

        scene_result, proof = test_package(detected, spec, package, snapshot)
        self.assertEqual(len(scene_result["issues"]), 1)
        self.assertEqual(scene_result["issues"][0]["target_ids"], ["n1"])

        with tempfile.TemporaryDirectory() as folder:
            store = PythonStore(folder)
            item_id = store.save(spec, package, proof, detected)
            loaded = store.load(store.path(item_id), detected)
            rerun = execute(detected, loaded["generated"]["code"], [snapshot], loaded["spec"])[0]
            self.assertEqual(rerun, scene_result)

            # Disabling opt-in immediately blocks re-execution and runtime-checked load.
            set_macos_local_opt_in(False, persist=False)
            with self.assertRaisesRegex(ContractError, "Windows専用"):
                store.load(store.path(item_id), detected)
            with self.assertRaisesRegex(ContractError, "Windows専用"):
                execute(detected, loaded["generated"]["code"], [snapshot], loaded["spec"])

    def test_ui_macos_opt_in_toggles_controls_and_invalidates_proof(self):
        with tempfile.TemporaryDirectory() as folder:
            tab = PythonValidatorTab(
                root=Path(folder) / "python",
                scene_query=EmptySceneQuery(),
                settings_provider=lambda: {},
            )
            self.addCleanup(tab.close)
            self.assertFalse(tab.macos_opt_in.isChecked())
            self.assertTrue(tab.python.isReadOnly())
            tab.code_edit.setPlainText("{}")
            self.assertFalse(tab.test_btn.isEnabled())

            with patch("python_validation.runtime._write_maya_opt_in"):
                tab.macos_opt_in.setChecked(True)
                self.assertTrue(platform_supported())
                self.assertFalse(tab.python.isReadOnly())
                self.assertTrue(tab.test_btn.isEnabled())
                self.assertIn("macOSローカル軽量隔離", tab.runtime_help.text())
                tab.proof = object()
                tab.macos_opt_in.setChecked(False)
                self.assertFalse(platform_supported())
                self.assertIsNone(tab.proof)
                self.assertTrue(tab.python.isReadOnly())
                self.assertFalse(tab.test_btn.isEnabled())


if __name__ == "__main__":
    unittest.main()
