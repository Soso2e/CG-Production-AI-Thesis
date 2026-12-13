from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

SCRIPTS_ROOT = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_ROOT))

from PySide6 import QtWidgets

from ai.validator_agent import AgentResult
from custom_validation.scene_query import SceneQuery
from custom_validation.store import CustomValidatorStore
from ui.agent_tab import AgentTab
from ui.custom_validation_tab import CustomValidationTab


def final_definition() -> dict:
    return {
        "schema_version": 1,
        "id": "triangle_limit_repaired",
        "name": "三角形数上限",
        "tooltip": "三角形数を確認します。",
        "order": 100,
        "tags": ["geometry", "custom"],
        "severity": "fail",
        "scope": "scene",
        "target": {"kind": "mesh_shape"},
        "condition": {
            "type": "metric_compare",
            "metric": "triangle_count",
            "operator": ">",
            "value": 100000,
        },
        "issue_template": "{asset} actual={actual} expected={expected}",
        "hint": "LODを検討してください。",
        "source": {
            "created_by": "agent",
            "provider": "local",
            "model": "test-model",
            "created_at": "2026-09-02T00:00:00+00:00",
            "prompt": "repair test",
        },
    }


class EmptySceneQuery(SceneQuery):
    def list_targets(self, scope, kind):
        return []

    def get_metric(self, target, metric):
        raise KeyError((target, metric))

    def get_attribute(self, target, attribute):
        raise KeyError((target, attribute))

    def attribute_exists(self, target, attribute):
        return False

    def list_connections(self, target, node_type=""):
        return []

    def child_type_exists(self, target, child_type):
        return False

    def path_exists(self, path):
        return False


class AgentTabPersistenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def test_generated_definition_requires_test_and_explicit_save(self):
        with tempfile.TemporaryDirectory() as temp:
            logs = []
            store = CustomValidatorStore(temp, log_callback=logs.append)
            tab = AgentTab(
                store=store,
                scene_query=EmptySceneQuery(),
                existing_catalog=[],
                settings_provider=lambda: {},
                log_callback=logs.append,
            )
            custom_tab = CustomValidationTab(
                store, EmptySceneQuery(), log_callback=logs.append
            )
            reload_requests = []
            tab.custom_changed.connect(lambda: reload_requests.append(True))
            tab.custom_changed.connect(custom_tab.reload)

            tab._generated(AgentResult(status="ok", definition=final_definition()))

            self.assertEqual(store.scan(), [])
            self.assertFalse(tab.add_btn.isEnabled())
            tab.save_definition()
            self.assertEqual(store.scan(), [])
            tab.test_definition()
            self.assertTrue(tab.add_btn.isEnabled())
            tab.save_definition()
            records = store.scan()
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0].definition["id"], "triangle_limit_repaired")
            reopened_store = CustomValidatorStore(temp)
            self.assertEqual(reopened_store.get("triangle_limit_repaired")["name"], "三角形数上限")
            self.assertEqual(reload_requests, [True])
            self.assertEqual(custom_tab.table.rowCount(), 1)
            self.assertIn("triangle_limit_repaired", custom_tab._definitions)
            self.assertEqual("チェック項目を保存しました", tab.status_label.text())
            self.assertTrue(any("[AI VALIDATOR] final definition ready" in line for line in logs))
            self.assertTrue(any("[VALIDATOR RELOAD] found_files=1" in line for line in logs))

            tab._generated(AgentResult(status="ok", definition=final_definition()))
            self.assertEqual(len(store.scan()), 1)
            self.assertEqual(reload_requests, [True])
            tab.test_definition()
            tab.save_definition()
            self.assertIn("保存失敗", tab.status_label.text())
            self.assertTrue(any("FileExistsError" in line for line in logs))
            tab.close()
            custom_tab.close()


if __name__ == "__main__":
    unittest.main()
