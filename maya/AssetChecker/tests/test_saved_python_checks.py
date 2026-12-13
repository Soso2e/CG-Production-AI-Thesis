"""Saved comparison/aggregate (Python) checks appear in the regular check list."""
from __future__ import annotations

import os as _os
_os.environ.setdefault("ASSETCHECKER_STRICT_VERIFY", "1")  # these tests pin the strict verified-only contract
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from PySide6 import QtWidgets

from framework.contracts import ValidationState
from framework.facade import execute_validator
from python_validation.contracts import VERSION, fingerprint
from python_validation.engine import PythonStore
from python_validation.saved_check import SavedPythonCheck, load_python_checks
from custom_validation.store import CustomValidatorStore
from test_agent_tab_persistence import EmptySceneQuery
from test_python_validator import example
from ui.custom_validation_tab import CustomValidationTab, KIND_PYTHON


def save_package(store, item_id="a" * 32):
    spec, generated, snapshot = example()
    payload = {"version": VERSION, "id": item_id, "spec": spec, "generated": generated,
               "verified_hash": fingerprint(spec, generated), "runtime": "MOCK"}
    store.io._atomic_write(store.path(item_id), payload)
    return snapshot


class SavedPythonCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.python_store = PythonStore(root / "python_validators")
        self.custom_store = CustomValidatorStore(root / "custom")
        self.snapshot = save_package(self.python_store)
        self.tab = CustomValidationTab(self.custom_store, EmptySceneQuery(),
                                       python_store=self.python_store, python_exe_provider=lambda: "py")
        self.addCleanup(self.tab.close)

    def python_rows(self):
        return [row for row in range(self.tab.table.rowCount())
                if self.tab.table.item(row, 2).text() == "比較・集計"]

    def test_saved_python_check_is_listed_and_runnable_as_regular_row(self):
        self.assertEqual(len(self.python_rows()), 1)
        self.assertEqual(self.tab.table.item(self.python_rows()[0], 1).text(), "LOD比較")
        validators = self.tab._validation_widget.validators
        self.assertEqual([type(v) for v in validators], [SavedPythonCheck])
        issue = {"target_ids": ["n1"], "rule_id": "R1", "severity": "fail", "message": "LOD1が50%を超えています"}
        with patch("python_validation.runtime.require_backend"), \
             patch("python_validation.engine.identity", return_value="MOCK"), \
             patch("python_validation.saved_check.collect", return_value=self.snapshot), \
             patch("python_validation.saved_check.execute", return_value=[{"issues": [issue]}]):
            result = execute_validator(validators[0])
        self.assertEqual(result.state, ValidationState.FAIL)
        self.assertEqual(result.details[0].asset, "|grp|item_LOD1|item_LOD1Shape")
        self.assertIn("LOD1の三角形数", result.details[0].hint)

    def test_runtime_change_reports_error_instead_of_running(self):
        check = load_python_checks(self.python_store, EmptySceneQuery(), lambda: "py")[0]
        with patch("python_validation.runtime.require_backend"), \
             patch("python_validation.engine.identity", return_value="OTHER"), \
             patch("python_validation.saved_check.execute") as run:
            result = check.execute()
        run.assert_not_called()
        self.assertEqual(result.state, ValidationState.ERROR)
        self.assertIn("再試験", result.message)

    def test_toggle_duplicate_delete_and_edit(self):
        self.tab.select_item(KIND_PYTHON, "a" * 32)
        self.tab.toggle_selected()
        self.assertEqual(self.tab.table.item(self.python_rows()[0], 0).text(), "No")
        self.assertEqual(self.tab._validation_widget.validators, [])

        self.tab.select_item(KIND_PYTHON, "a" * 32)
        self.tab.toggle_selected()
        self.assertEqual(len(self.tab._validation_widget.validators), 1)

        self.tab.select_item(KIND_PYTHON, "a" * 32)
        self.tab.duplicate_selected()
        self.assertEqual(len(self.python_rows()), 2)
        for path in self.python_store.items():
            self.python_store.load(path, "py", check_runtime=False)

        edited = []
        self.tab.python_edit_requested.connect(edited.append)
        self.tab.select_item(KIND_PYTHON, "a" * 32)
        self.tab.edit_selected()
        self.assertEqual(edited, [str(self.python_store.path("a" * 32))])

        self.tab.select_item(KIND_PYTHON, "a" * 32)
        with patch.object(QtWidgets.QMessageBox, "question", return_value=QtWidgets.QMessageBox.Yes):
            self.tab.delete_selected()
        self.assertEqual(len(self.python_rows()), 1)
        self.assertFalse(self.python_store.path("a" * 32).exists())


if __name__ == "__main__":
    unittest.main()
