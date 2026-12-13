"""macOS default direct mode: no isolation, save and run without a passing test."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from PySide6 import QtWidgets

from test_agent_tab_persistence import EmptySceneQuery
from test_python_validator import example
from python_validation.contracts import ContractError
from python_validation.engine import PythonStore, execute, identity, test_package
from python_validation.runtime import (
    MACOS_DIRECT_IDENTITY,
    allow_unverified_save,
    platform_supported,
    require_backend,
    reset_macos_local_opt_in,
    set_macos_local_opt_in,
)
from ui.python_validator_tab import PythonValidatorTab

RELAXED = {"ASSETCHECKER_STRICT_VERIFY": "0"}


@unittest.skipUnless(sys.platform == "darwin", "macOS only")
class MacOSDirectModeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        env = patch.dict(os.environ, RELAXED)
        env.start()
        self.addCleanup(env.stop)
        reset_macos_local_opt_in()
        self.addCleanup(reset_macos_local_opt_in)
        set_macos_local_opt_in(False, persist=False)

    def test_supported_without_opt_in_or_external_python(self):
        self.assertTrue(platform_supported())
        self.assertTrue(allow_unverified_save())
        self.assertEqual(require_backend(python_exe=""), "")
        self.assertEqual(identity(""), MACOS_DIRECT_IDENTITY)

    def test_runs_in_process_without_launching_subprocess(self):
        spec, package, snapshot = example()
        with patch("subprocess.Popen", side_effect=AssertionError("no subprocess in direct mode")):
            result, proof = test_package("", spec, package, snapshot)
            rerun = execute("", package["code"], [snapshot], spec)[0]
        self.assertEqual(result["issues"][0]["target_ids"], ["n1"])
        self.assertEqual(rerun, result)
        self.assertEqual(proof.runtime, MACOS_DIRECT_IDENTITY)

    def test_failing_code_reports_error_instead_of_crashing(self):
        spec, package, snapshot = example()
        broken = dict(package, code='def validate(snapshot, params):\n    return 1 // 0\n')
        with self.assertRaises(ContractError):
            execute("", broken["code"], [snapshot], spec)

    def test_save_without_test_and_load_after_runtime_change(self):
        spec, package, snapshot = example()
        with tempfile.TemporaryDirectory() as folder:
            store = PythonStore(folder)
            item_id = store.save(spec, package, None, "")
            # A different runtime (e.g. opt-in toggled) must not block loading or running.
            with patch("python_validation.engine.identity", return_value="other-runtime"):
                loaded = store.load(store.path(item_id), "")
            self.assertEqual(execute("", loaded["generated"]["code"], [snapshot], loaded["spec"])[0]["issues"][0]["rule_id"], "R1")
            # On-disk tampering is still detected.
            raw = json.loads(store.path(item_id).read_text(encoding="utf-8"))
            raw["generated"]["code"] += "\n"
            store.path(item_id).write_text(json.dumps(raw), encoding="utf-8")
            with self.assertRaisesRegex(ContractError, "保存後"):
                store.load(store.path(item_id), "")

    def test_ui_save_button_enabled_without_test(self):
        spec, package, _ = example()
        with tempfile.TemporaryDirectory() as folder:
            tab = PythonValidatorTab(root=Path(folder) / "python", scene_query=EmptySceneQuery(),
                                     settings_provider=lambda: {})
            self.addCleanup(tab.close)
            self.assertFalse(tab.python.isReadOnly())
            self.assertIn("直接実行", tab.runtime_help.text())
            tab._set_spec(spec)
            tab.code_edit.setPlainText(json.dumps(package))
            self.assertIsNone(tab.proof)
            self.assertTrue(tab.save_btn.isEnabled())
            self.assertTrue(tab.test_btn.isEnabled())
            tab.save()
            self.assertEqual(tab.saved.count(), 1)
            self.assertIn("未テスト", tab.status.text())

    def test_builder_offers_save_without_test(self):
        from custom_validation.store import CustomValidatorStore
        from ui.agent_tab import AgentTab
        from ui.check_builder_tab import CheckBuilderTab
        spec, package, _ = example()
        with tempfile.TemporaryDirectory() as folder:
            agent = AgentTab(store=CustomValidatorStore(Path(folder) / "custom"), scene_query=EmptySceneQuery(),
                             existing_catalog=[], settings_provider=lambda: {})
            python = PythonValidatorTab(root=Path(folder) / "python", scene_query=EmptySceneQuery(),
                                        settings_provider=lambda: {})
            builder = CheckBuilderTab(agent, python)
            self.addCleanup(builder.close)
            builder.active = python
            builder.show()
            python._set_spec(spec)
            python.code_edit.setPlainText(json.dumps(package))
            builder.sync()
            self.assertTrue(builder.save_untested_btn.isVisible())
            builder.save_untested_btn.click()
            self.assertEqual(python.saved.count(), 1)
            self.assertTrue(builder.saved_id)
            self.assertFalse(builder.save_untested_btn.isVisible())


if __name__ == "__main__":
    unittest.main()
