"""UI retry flow: scene snapshots stay local and no automatic save occurs."""
import os as _os
_os.environ.setdefault("ASSETCHECKER_STRICT_VERIFY", "1")  # these tests pin the strict verified-only contract
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from PySide6 import QtCore
import test_check_builder_ux as fixtures
from test_python_validator import example
from fixture_worker import fixture_backend


class IsolatedRecoveryUITests(unittest.TestCase):
    setUpClass = classmethod(fixtures.CheckBuilderUXTests.setUpClass.__func__)
    setUp = fixtures.CheckBuilderUXTests.setUp
    tearDown = fixtures.CheckBuilderUXTests.tearDown
    immediate = staticmethod(fixtures.CheckBuilderUXTests.immediate)

    def prepare(self):
        spec, package, snapshot = example()
        self.builder.active = self.python
        self.builder.stack.setCurrentWidget(self.builder.pages[self.python])
        self.builder.stack.show()
        self.python._set_spec(spec)
        return spec, package, snapshot

    def flush(self):
        for _ in range(30):
            self.app.processEvents()
            if self.python.proof is not None:
                return

    def test_mismatched_synthetic_test_auto_repairs_but_requires_explicit_save(self):
        spec, package, snapshot = self.prepare()
        broken = dict(package, code='def validate(snapshot, params):\n    return {"issues": []}')
        self.python.code_edit.setPlainText(json.dumps(broken))
        with fixture_backend(), \
             patch("ui.python_validator_tab.require_backend"), \
             patch("ui.python_validator_tab.collect", return_value=snapshot), \
             patch.object(self.python, "_new_agent") as new_agent, \
             patch.object(self.python.tasks, "start", side_effect=self.immediate):
            new_agent.return_value.generate.return_value = package
            self.python.test()
            self.flush()
        call = new_agent.return_value.generate.call_args
        self.assertEqual(call.kwargs["failure"]["stage"], "synthetic")
        self.assertEqual(call.kwargs["failure"]["test_index"], 1)
        self.assertEqual(call.kwargs["previous"], broken)
        self.assertIsNotNone(self.python.proof, self.python.status.text())
        self.assertEqual(list(self.python.store.root.glob("*.python.json")), [])
        self.assertTrue(self.python.save_btn.isEnabled())

    def test_scene_drift_after_repair_prevents_save(self):
        spec, package, snapshot = self.prepare()
        broken = dict(package, code='def validate(snapshot, params):\n    return {"issues": []}')
        self.python.code_edit.setPlainText(json.dumps(broken))
        changed = deepcopy(snapshot)
        changed["nodes"][0]["uuid"] = "changed-uuid"
        with fixture_backend(), \
             patch("ui.python_validator_tab.require_backend"), \
             patch("ui.python_validator_tab.collect", side_effect=[snapshot, snapshot, changed]), \
             patch.object(self.python, "_new_agent") as new_agent, \
             patch.object(self.python.tasks, "start", side_effect=self.immediate):
            new_agent.return_value.generate.return_value = package
            self.python.test()
            self.app.processEvents()
            self.app.processEvents()
        self.assertIsNone(self.python.proof)
        self.assertIn("シーンまたは選択が変わりました", self.python.status.text())

    def test_cancel_during_repair_never_enables_save(self):
        spec, package, snapshot = self.prepare()
        broken = dict(package, code='def validate(snapshot, params):\n    return {"issues": []}')
        self.python.code_edit.setPlainText(json.dumps(broken))

        def abort(*args, **kwargs):
            self.python.cancel()
            return package

        with fixture_backend(), \
             patch("ui.python_validator_tab.require_backend"), \
             patch("ui.python_validator_tab.collect", return_value=snapshot), \
             patch.object(self.python, "_new_agent") as new_agent, \
             patch.object(self.python.tasks, "start", side_effect=self.immediate):
            new_agent.return_value.generate.side_effect = abort
            self.python.test()
            self.app.processEvents()
        self.assertIsNone(self.python.proof)
        self.assertFalse(self.python.save_btn.isEnabled())
        self.assertIn("キャンセル", self.python.status.text())

if __name__ == "__main__":
    unittest.main()
