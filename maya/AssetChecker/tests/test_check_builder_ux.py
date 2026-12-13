"""Exercise the first-use journey without Maya, network, or generated-code execution."""
from __future__ import annotations

import os as _os
_os.environ.setdefault("ASSETCHECKER_STRICT_VERIFY", "1")  # these tests pin the strict verified-only contract
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_agent_tab_persistence import EmptySceneQuery, final_definition
from PySide6 import QtCore, QtWidgets
from ai.validator_agent import AgentResult
from custom_validation.store import CustomValidatorStore
from ui.agent_tab import AgentTab
from ui.python_validator_tab import PythonValidatorTab
from ui.check_builder_tab import CheckBuilderTab
from ui.check_presentation import needs_python, condition_text


class IssueScene(EmptySceneQuery):
    def list_targets(self, scope, kind):
        return ["|modelA", "|modelB"]

    def get_metric(self, target, metric):
        return 100001


class CheckBuilderUXTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        self.supported = patch("ui.python_validator_tab.platform_supported", return_value=True)
        self.supported.start()
        self.addCleanup(self.supported.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.store = CustomValidatorStore(Path(self.temp.name) / "custom")
        self.agent = AgentTab(store=self.store, scene_query=IssueScene(), existing_catalog=[], settings_provider=lambda: {})
        self.python = PythonValidatorTab(root=Path(self.temp.name) / "python", scene_query=IssueScene(), settings_provider=lambda: {})
        self.builder = CheckBuilderTab(self.agent, self.python)
        self.builder.resize(960, 800)
        self.builder.show()
        self.app.processEvents()

    def tearDown(self):
        self.builder.cancel()
        self.builder.close()
        self.temp.cleanup()

    def draft(self):
        self.builder.prompt.setPlainText("三角形数が10万を超えたら問題")
        self.agent._generated(AgentResult(status="ok", definition=final_definition()))
        self.builder.stack.show()
        self.builder.sync()
        self.app.processEvents()

    def test_first_use_has_one_primary_and_no_engine_choice(self):
        self.assertEqual(self.builder.primary.text(), "チェック項目を作成")
        self.assertFalse(self.builder.primary.isEnabled())
        self.assertFalse(self.builder.stack.isVisible())
        self.assertFalse(self.agent.python_btn.isVisible())
        self.builder.prompt.setPlainText("三角形数が10万を超えたら問題")
        self.assertTrue(self.builder.primary.isEnabled())
        self.assertIn("① 内容を入力</b>", self.builder.steps.text())

    def test_problem_detection_is_successful_test_then_explicit_save(self):
        self.draft()
        self.assertEqual(self.builder.primary.text(), "現在のシーンでテスト")
        self.assertEqual(self.store.scan(), [])
        self.assertEqual(self.agent.condition_value.text(), "三角形数が次の値を超える: 100000")
        self.assertFalse(self.agent.json_edit.isVisible())
        self.builder.advance()
        self.assertIn("テスト完了：2件の問題を検出", self.agent.status_label.text())
        self.assertEqual(self.agent.results.item(0, 0).text(), "|modelA")
        self.assertIn("100001", self.agent.results.item(0, 1).text())
        self.assertEqual(self.builder.primary.text(), "チェック項目を保存")
        self.builder.advance()
        self.assertEqual(len(self.store.scan()), 1)
        self.assertEqual(self.agent.status_label.text(), "チェック項目を保存しました")
        self.assertTrue(self.builder.after_save.isVisible())
        self.assertFalse(self.builder.primary.isVisible())
        requests = []
        self.builder.view_saved.connect(lambda kind, item: requests.append((kind, item)))
        self.builder.view_btn.click()
        self.assertEqual(requests, [("declarative", "triangle_limit_repaired")])
        self.builder.run_btn.click()
        self.assertIn("実行完了：2件", self.agent.status_label.text())
        self.builder.new_btn.click()
        self.assertEqual(self.builder.prompt.toPlainText(), "")
        self.assertFalse(self.builder.after_save.isVisible())

    def test_execution_error_never_enables_save(self):
        self.draft()
        with patch.object(self.agent.scene_query, "get_metric", side_effect=RuntimeError("値を取得できません")):
            self.builder.advance()
        self.assertIn("テスト実行エラー", self.agent.status_label.text())
        self.assertFalse(self.agent._tested)
        self.assertEqual(self.builder.primary.text(), "現在のシーンでテスト")
        self.agent.save_definition()
        self.assertEqual(self.store.scan(), [])

    def test_detail_edit_requires_new_test(self):
        self.draft()
        self.builder.advance()
        definition = final_definition()
        definition["condition"]["value"] = 200000
        self.agent.json_edit.setPlainText(json.dumps(definition))
        self.assertFalse(self.agent._tested)
        self.assertEqual(self.builder.primary.text(), "現在のシーンでテスト")
        self.builder.advance()
        self.assertIn("テスト完了：0件", self.agent.status_label.text())

    def test_request_change_discards_old_proof(self):
        self.draft()
        self.builder.advance()
        self.builder.prompt.setPlainText("名前にprefixがない場合に問題")
        self.assertFalse(self.agent._tested)
        self.assertEqual(self.builder.primary.text(), "チェック項目を作成")
        self.assertEqual(self.store.scan(), [])

    def test_complex_request_routes_without_mode_choice(self):
        self.builder.prompt.setPlainText("LOD1とLOD0を比較したい")
        with patch.object(self.builder, "analyze") as analyze, patch.object(self.python, "create") as create:
            self.builder.advance()
        analyze.assert_called_once()
        create.assert_not_called()

    def test_simple_request_uses_existing_declarative_agent(self):
        self.builder.prompt.setPlainText("UVセットが2個以上ある場合に要確認")
        with patch.object(self.builder, "analyze") as analyze, patch.object(self.agent, "generate") as create:
            self.builder.advance()
        analyze.assert_called_once()
        create.assert_not_called()
        self.assertIs(self.builder.active, self.agent)

    def test_unsupported_declarative_request_falls_back_to_existing_python(self):
        self.draft()
        with patch.object(self.builder, "analyze") as analyze, patch.object(self.python, "create") as create:
            self.agent._generated(AgentResult(status="unsupported", definition=None, reason="複数条件"))
        analyze.assert_called_once()
        create.assert_not_called()
        self.assertEqual(self.store.scan(), [])

    def test_busy_disables_request_and_next_action(self):
        self.draft()
        self.agent._set_busy(True)
        self.assertFalse(self.builder.prompt.isEnabled())
        self.assertFalse(self.builder.primary.isEnabled())
        self.assertTrue(self.builder.cancel_btn.isVisible())
        self.builder.cancel()
        self.assertTrue(self.builder.prompt.isEnabled())

    def test_python_edits_and_runtime_changes_invalidate_test(self):
        self.builder.active = self.python
        self.python.code_edit.setPlainText("{}")
        self.python.proof = object()
        self.python._actions()
        self.assertEqual(self.builder.primary.text(), "チェック項目を保存")
        self.python.python.setText("changed-python")
        self.assertIsNone(self.python.proof)
        self.assertEqual(self.builder.primary.text(), "現在のシーンでテスト")

    @patch("python_validation.runtime.platform_supported", new=lambda: False)
    def test_disabled_python_explains_reason_without_collecting_scene_or_issuing_proof(self):
        from python_validation.runtime import disabled_reason
        from test_python_validator import example
        spec, package, _ = example()
        self.python._set_spec(spec)
        self.python.code_edit.setPlainText(json.dumps(package))
        expected_reason = disabled_reason()
        with patch("ui.python_validator_tab.collect") as collect, \
             patch("ui.python_validator_tab.test_package") as test, \
             patch("ui.python_validator_tab.execute") as execute:
            self.python.test()
            self.assertIn(expected_reason, self.python.status.text())
            self.python.run_saved("legacy.python.json")
            self.assertIn(expected_reason, self.python.status.text())
            collect.assert_not_called()
            test.assert_not_called()
            execute.assert_not_called()
        self.assertIsNone(self.python.proof)
        self.assertFalse(self.python.save_btn.isEnabled())

    @patch("ui.python_validator_tab.require_backend")
    def test_python_scene_test_uses_mock_backend(self, gate):
        from test_python_validator import example
        from python_validation.engine import test_package
        spec, package, snapshot = example()
        self.python._set_spec(spec)
        self.python.code_edit.setPlainText(json.dumps(package))

        def run(*args):
            self.assertEqual(QtCore.QThread.currentThread(), self.app.thread())
            from fixture_worker import fixture_backend
            with fixture_backend():
                return test_package(*args)

        with patch.object(self.python.tasks, "start", side_effect=self.immediate) as background, \
             patch("ui.python_validator_tab.collect", return_value=snapshot), \
             patch("ui.python_validator_tab.test_package", side_effect=run):
            self.python.test()
            background.assert_called_once()
        self.assertIsNotNone(self.python.proof, self.python.status.text())
        self.assertFalse(self.python.python.isReadOnly())
        self.assertIn("自動検出", self.python.runtime_help.text())
        with patch("python_validation.engine.identity", return_value="MOCK-fixture-runtime"):
            self.python.save()
        self.assertEqual(self.python.saved.count(), 1)
        self.assertFalse((self.python.store.root / "runtime.json").exists())

    @patch("ui.python_validator_tab.require_backend")
    def test_real_background_task_keeps_scene_collection_on_ui_and_ignores_cancelled_result(self, gate):
        import threading
        import time
        from test_python_validator import example
        from python_validation.engine import Verification
        spec, package, snapshot = example()
        self.python._set_spec(spec)
        self.python.code_edit.setPlainText(json.dumps(package))
        started, release = threading.Event(), threading.Event()
        ui_thread = self.app.thread()
        def collect(query, wanted):
            self.assertEqual(QtCore.QThread.currentThread(), ui_thread)
            return snapshot
        def worker(*args):
            self.assertNotEqual(QtCore.QThread.currentThread(), ui_thread)
            started.set()
            release.wait(3)
            return {"issues": []}, Verification("fixture", "mock")
        with patch("ui.python_validator_tab.collect", side_effect=collect), \
             patch("ui.python_validator_tab.test_package", side_effect=worker):
            try:
                self.python.test()
                deadline = time.monotonic() + 2
                while not started.is_set() and time.monotonic() < deadline:
                    self.app.processEvents(); time.sleep(0.005)
                self.assertTrue(started.is_set())
                self.assertTrue(self.python.busy)
                self.python.cancel()
                release.set()
                deadline = time.monotonic() + 2
                while self.python.tasks._tasks and time.monotonic() < deadline:
                    self.app.processEvents(); time.sleep(0.005)
                self.assertFalse(self.python.tasks._tasks)
                self.assertIsNone(self.python.proof)
                self.assertIn("キャンセル", self.python.status.text())
            finally:
                release.set()

    def test_unsupported_os_has_no_active_python_test_button(self):
        from test_python_validator import example
        spec, package, _ = example()
        self.builder.active = self.python
        self.python._set_spec(spec)
        self.python.code_edit.setPlainText(json.dumps(package))
        with patch("ui.python_validator_tab.platform_supported", return_value=False):
            self.python._actions()
            self.builder.sync()
            self.assertFalse(self.python.test_btn.isEnabled())
            self.assertFalse(self.builder.primary.isEnabled())
            self.assertIn("未対応", self.builder.primary.text())

    def test_opening_saved_definition_cancels_pending_generation(self):
        from unittest.mock import Mock
        controller = self.agent.tasks
        worker, thread = object(), Mock()
        stale = final_definition()
        stale["name"] = "遅延した生成結果"
        generation = controller._generation
        controller._tasks[worker] = (thread, generation, self.agent._generated, Mock(), Mock())
        self.agent._set_busy(True)
        try:
            self.builder.open_definition(final_definition())
            thread.requestInterruption.assert_called()
            # Deliver an already queued response through the real generation guard.
            with patch.object(controller, "sender", return_value=worker):
                controller._on_succeeded(AgentResult(status="ok", definition=stale))
            self.assertEqual(self.agent.name_value.text(), "三角形数上限")
            self.assertFalse(self.agent.busy)
        finally:
            controller._tasks.pop(worker, None)

    def test_run_now_uses_saved_id_independent_of_library_selection(self):
        self.builder.active = self.python
        self.builder.saved_id = "a" * 32
        self.python.saved.addItem("別のチェック", str(self.python.store.path("b" * 32)))
        self.python.saved.setCurrentIndex(self.python.saved.count() - 1)
        with patch.object(self.python, "run_saved") as run:
            self.builder.run_saved()
        run.assert_called_once_with(self.python.store.path("a" * 32))

    @patch("ui.python_validator_tab.require_backend")
    def test_running_library_item_replaces_previous_draft_content(self, gate):
        from test_python_validator import example
        spec, package, snapshot = example()
        self.python.spec_edit.setPlainText("previous draft")
        self.python.code_edit.setPlainText("previous code")
        value = {"id": "a" * 32, "spec": spec, "generated": package}
        result = {"issues": []}
        with patch.object(self.python.store, "load", return_value=value), \
             patch.object(self.python.tasks, "start", side_effect=self.immediate), \
             patch("ui.python_validator_tab.collect", return_value=snapshot), \
             patch("ui.python_validator_tab.execute", return_value=[result]):
            self.python.run_saved(self.python.store.path(value["id"]))
        self.assertEqual(json.loads(self.python.spec_edit.toPlainText()), spec)
        self.assertEqual(json.loads(self.python.code_edit.toPlainText()), package)
        self.assertIn("実行完了", self.python.status.text())
        self.assertIsNone(self.python.proof)

    @staticmethod
    def immediate(function, *, on_success, on_error, on_finished):
        try:
            on_success(function())
        except Exception as error:
            on_error(str(error))
        finally:
            on_finished()

    @patch("ui.python_validator_tab.require_backend")
    def test_python_one_creation_action_test_save_and_reopen(self, gate):
        from test_python_validator import example
        from python_validation.contracts import fingerprint
        from python_validation.engine import Verification
        spec, package, snapshot = example()
        result = {"issues": [{"target_ids": ["n1"], "rule_id": "R1", "severity": "fail", "message": "LOD1が50%を超えています"}]}
        self.builder.prompt.setPlainText("LOD0とLOD1を比較")
        with patch("ui.python_validator_tab.PythonAgent") as agent_class, \
             patch("ui.check_builder_tab.RequirementPlanner") as planner_class, \
             patch.object(self.builder.tasks, "start", side_effect=self.immediate), \
             patch.object(self.python.tasks, "start", side_effect=self.immediate), \
             patch("ui.python_validator_tab.collect", return_value=snapshot), \
             patch("ui.python_validator_tab.test_package", return_value=(result, Verification(fingerprint(spec, package), "runtime-id"))) as test, \
             patch("python_validation.engine.identity", return_value="runtime-id"):
            ai = agent_class.return_value
            from test_requirements import ready
            planner_class.return_value.plan.return_value = dict(ready(), spec=spec)
            ai.generate.return_value = package
            self.builder.advance()
            ai.generate.assert_not_called()
            self.assertEqual(self.builder.primary.text(), "この仕様で生成")
            self.builder.advance()
            ai.generate.assert_called_once_with(spec)
            self.assertEqual(self.builder.primary.text(), "現在のシーンでテスト")
            self.assertIn("チェック名: LOD比較", self.python.spec_summary.text())
            self.assertIn("Fail（修正が必要）", self.python.spec_summary.text())
            self.assertFalse(self.python.spec_edit.isVisible())
            self.assertFalse(self.python.code_edit.isVisible())
            self.builder.advance()
            test.assert_called_once()
            self.assertIn("テスト完了：1件の問題を検出", self.python.status.text())
            self.assertEqual(self.python.results.item(0, 0).text(), snapshot["nodes"][1]["path"])
            self.assertEqual(self.python.results.item(0, 2).text(), "Fail（修正が必要）")
            self.assertEqual(self.builder.primary.text(), "チェック項目を保存")
            self.builder.advance()
            self.assertTrue(self.builder.saved_id)
            self.assertEqual(self.python.status.text(), "チェック項目を保存しました")
            self.assertTrue(self.builder.after_save.isVisible())
            value = self.python.store.load(self.python.saved.currentData(), self.python.python.text())
            self.assertEqual(value["spec"], spec)
            self.assertEqual(value["generated"], package)
            self.python.load()
            self.assertIsNone(self.python.proof)
            self.assertFalse(self.builder.after_save.isVisible())
            self.assertEqual(self.builder.primary.text(), "現在のシーンでテスト")

    def test_python_clarification_does_not_generate_or_allow_test(self):
        self.builder.prompt.setPlainText("LODを比較")
        with patch("ui.python_validator_tab.PythonAgent") as agent_class, \
             patch("ui.check_builder_tab.RequirementPlanner") as planner_class, \
             patch.object(self.builder.tasks, "start", side_effect=self.immediate):
            ai = agent_class.return_value
            from test_requirements import clarify, question
            q = question("ratio", "number")
            q["label"] = "比率は何%ですか？"
            planner_class.return_value.plan.return_value = dict(clarify(), questions=[q])
            self.builder.advance()
            ai.generate.assert_not_called()
            self.assertEqual(self.builder.requirements.editors["ratio"].question["label"], "比率は何%ですか？")
            self.assertEqual(self.builder.primary.text(), "条件を再解析")
            self.assertIsNone(self.python.proof)
            self.assertFalse(self.python.save_btn.isEnabled())

    def test_python_execution_error_blocks_save(self):
        from test_python_validator import example
        spec, package, snapshot = example()
        self.builder.active = self.python
        self.python._set_spec(spec)
        self.python.code_edit.setPlainText(json.dumps(package))
        with patch.object(self.python.tasks, "start", side_effect=self.immediate), \
             patch("ui.python_validator_tab.collect", return_value=snapshot), \
             patch.object(self.python.tasks, "start", side_effect=self.immediate), \
             patch("ui.python_validator_tab.test_package", side_effect=RuntimeError("実行環境を確認してください")):
            self.builder.advance()
        self.assertIsNone(self.python.proof)
        self.assertIn("処理を完了できません", self.python.status.text())
        self.assertEqual(self.builder.primary.text(), "現在のシーンでテスト")
        self.assertEqual(list(self.python.store.root.glob("*.python.json")), [])

    def test_window_uses_one_builder_and_saved_library(self):
        import importlib
        import sys
        import types
        maya = types.ModuleType("maya")
        maya.__path__ = []
        omui = types.ModuleType("maya.OpenMayaUI")
        maya.OpenMayaUI = omui
        with patch.dict(sys.modules, {"maya": maya, "maya.OpenMayaUI": omui}):
            window_module = importlib.import_module("ui.window")

        class Settings(QtWidgets.QWidget):
            def current_runtime_settings(self):
                return {}

        owner = QtWidgets.QWidget()
        with patch.object(window_module, "MayaSceneQuery", return_value=IssueScene()), \
             patch.object(window_module, "CustomValidatorStore", return_value=self.store), \
             patch.object(window_module, "AISettingsTab", Settings):
            window = window_module.Window([], parent=owner)
        window.show()
        self.app.processEvents()
        self.assertEqual([window.tab_widget.tabText(i) for i in range(window.tab_widget.count())],
                         ["チェック項目を作成", "保存したチェック", "AI設定"])
        definition = final_definition()
        window._open_agent_editor(definition)
        self.assertIs(window.tab_widget.currentWidget(), window.builder_tab)
        self.assertEqual(window.builder_tab.primary.text(), "現在のシーンでテスト")
        window.builder_tab.advance()
        window.builder_tab.advance()
        window.builder_tab.view_btn.click()
        self.assertIs(window.tab_widget.currentWidget(), window.library_tab)
        self.assertEqual(window.custom_tab._selected_id(), definition["id"])
        # Python checks are listed in the same saved-check table, not a separate panel.
        self.assertIs(window.custom_tab.python_store, window.python_tab.store)
        self.assertTrue(window.python_tab.saved_panel.isHidden())
        window.close()
        owner.close()

    def test_routing_handles_english_and_simple_metric(self):
        for request in ("compare LOD0 and LOD1", "名前と三角形数の複数条件", "平均を確認"):
            self.assertTrue(needs_python(request), request)
        for request in ("三角形数上限", "三角形数を100000と比較", "属性値を0と比較", "名前のprefix", "UVセット数"):
            self.assertFalse(needs_python(request), request)

    def test_condition_translates_presence_and_name_rules(self):
        self.assertEqual(condition_text({"type": "attribute_exists", "attribute": "tag", "expected": False}), "属性「tag」が存在しない")
        self.assertIn("一致しない", condition_text({"type": "name_matches", "pattern": "^mdl_", "expected": False}))

    def test_first_saved_check_execution_links_build_run_and_prompts_review_once(self):
        import importlib
        import sys
        import tempfile
        import types
        from _installer_core.feedback.client import Client
        from _installer_core.feedback.metrics import validator_id as feedback_validator_id
        from _installer_core.feedback.ui import begin

        maya = types.ModuleType("maya")
        maya.__path__ = []
        omui = types.ModuleType("maya.OpenMayaUI")
        maya.OpenMayaUI = omui
        with patch.dict(sys.modules, {"maya": maya, "maya.OpenMayaUI": omui}):
            window_module = importlib.import_module("ui.window")

        class Settings(QtWidgets.QWidget):
            def current_runtime_settings(self):
                return {}

        class CleanScene(EmptySceneQuery):
            def list_meshes(self, selection_only=False):
                return ["|pCube1"]

            def get_polygon_metrics(self, node_name):
                return {"triangle_count": 100}

        owner = QtWidgets.QWidget()
        with tempfile.TemporaryDirectory() as tmp:
            client = Client(tmp, connection={})
            client.set_enabled(True)
            with patch.object(window_module, "MayaSceneQuery", return_value=CleanScene()), \
                 patch.object(window_module, "CustomValidatorStore", return_value=self.store), \
                 patch.object(window_module, "AISettingsTab", Settings), \
                 patch("_installer_core.feedback.ui.get_client", return_value=client):
                window = window_module.Window([], parent=owner)
                definition = final_definition()
                build_run = begin(window, "build_check", {"stage": "requirements"})
                window.builder_tab._feedback_builder = build_run
                window.builder_tab.agent._definition = definition
                window.builder_tab.agent._validated = True
                window.builder_tab.agent._tested = True
                window.builder_tab.agent.save_definition()
                window.custom_tab.reload()

                expected_check_id = feedback_validator_id(window.custom_tab._validation_widget.validators[0])
                with patch.object(window.feedback_bar, "show_review") as show_review:
                    window.custom_tab._validation_widget._run_rows([0])
                    show_review.assert_called_once()
                    first_run = client.recent("AssetChecker")[0]
                    self.assertEqual(first_run["parent_run_id"], build_run.id)
                    self.assertEqual(first_run["metrics"]["checks"][0]["check_id"], expected_check_id)

                    window.custom_tab._validation_widget._run_rows([0])
                    self.assertEqual(show_review.call_count, 1)
                window.close()
            client.close()
        owner.close()

    def test_stepper_pills_and_compact_prompt_track_progress(self):
        self.assertTrue(self.builder.prompt_title.isVisible())
        self.assertTrue(self.builder.examples.isVisible())
        self.assertIn("ステップ 1/6", self.builder.step_guide.text())
        self.assertNotIn("[済]", self.builder._step_pills[0].text())

        self.draft()
        self.assertFalse(self.builder.prompt_title.isVisible())
        self.assertFalse(self.builder.examples.isVisible())
        self.assertIn("ステップ 5/6", self.builder.step_guide.text())
        for index in range(4):
            self.assertIn("[済]", self.builder._step_pills[index].text())
        self.assertNotIn("[済]", self.builder._step_pills[4].text())

        self.builder.advance()
        self.assertIn("ステップ 6/6", self.builder.step_guide.text())
        for index in range(5):
            self.assertIn("[済]", self.builder._step_pills[index].text())

        self.builder.new_btn.click() if self.builder.after_save.isVisible() else self.builder.new_check()
        self.assertTrue(self.builder.prompt_title.isVisible())
        self.assertIn("ステップ 1/6", self.builder.step_guide.text())


if __name__ == "__main__":
    unittest.main()
