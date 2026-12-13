"""Real Qt widgets with mocked HTTP; no Maya required."""
from copy import deepcopy
from unittest.mock import patch, Mock
import unittest
import test_check_builder_ux as fixtures
from test_requirements import ready, clarify, question
from ai.requirements import RequirementSession
from ui.requirement_panel import QuestionEditor


class RequirementUITests(unittest.TestCase):
    setUpClass = classmethod(fixtures.CheckBuilderUXTests.setUpClass.__func__)
    setUp = fixtures.CheckBuilderUXTests.setUp
    tearDown = fixtures.CheckBuilderUXTests.tearDown
    immediate = staticmethod(fixtures.CheckBuilderUXTests.immediate)
    def test_first_use_example_fills_complete_request_without_starting_network(self):
        with patch.object(self.builder, "analyze") as analyze:
            self.builder.use_example(1)
        self.assertIn("頂点数が5以上", self.builder.prompt.toPlainText())
        self.assertIn("失敗", self.builder.prompt.toPlainText())
        self.assertEqual(self.builder.examples.currentIndex(), 0)
        analyze.assert_not_called()

    def test_unsupported_hides_answer_actions_and_does_not_mark_question_step(self):
        self.plan_result(clarify())
        session = self.builder.session
        session.answer({"metric": "triangle_count"})
        result = dict(ready(session.answers), status="unsupported", spec=None,
                      reason="必要な読み取りAPIがありません", alternative="")
        session.apply(result, session.revision)
        self.builder.requirements.display(session)
        self.builder.sync()
        self.app.processEvents()
        self.assertFalse(self.builder.requirements.submit_btn.isVisible())
        self.assertFalse(self.builder.requirements.recommend_btn.isVisible())
        self.assertIn("回答不足ではありません", self.builder.requirements.status.text())
        self.assertNotIn("② 質問に回答</b>", self.builder.steps.text())
        self.assertFalse(self.builder.requirements.editors["metric"].isEnabled())

    def test_ready_answers_can_still_be_changed_and_reanalyzed(self):
        self.plan_result(clarify())
        session = self.builder.session
        session.answer({"metric": "triangle_count"})
        session.apply(ready(session.answers), session.revision)
        self.builder.requirements.display(session)
        self.builder.sync()
        self.app.processEvents()
        self.assertTrue(self.builder.requirements.submit_btn.isVisible())
        self.assertEqual(self.builder.requirements.submit_btn.text(), "回答を変更して再解析")
        self.assertTrue(self.builder.requirements.editors["metric"].isEnabled())

    def test_source_review_keeps_code_hidden_and_routes_to_python_without_mode_choice(self):
        from test_collector_source import response
        self.plan_result(response())
        self.assertIn("各フェースの頂点数", self.builder.requirements.summary.text())
        self.assertFalse(self.builder.requirements.final_edit.isVisible())
        with patch.object(self.python, "generate") as generate:
            self.builder.advance()
        generate.assert_called_once()
        self.assertEqual(self.builder.kind, "python")
        self.assertIn("collector_source", self.python.spec_edit.toPlainText())
        self.assertIn("各フェースの頂点数", self.python.spec_summary.text())
        self.assertFalse(self.python.code_edit.isVisible())
    def plan_result(self, result):
        self.builder.prompt.setPlainText("最大値を検出")
        with patch("ui.check_builder_tab.RequirementPlanner") as planner, \
             patch.object(self.builder.tasks, "start", side_effect=self.immediate):
            planner.return_value.plan.return_value = result
            self.builder.advance()

    def test_collector_review_and_approval_route_to_python(self):
        from test_collector_plans import response
        self.plan_result(response())
        self.assertIn("キーフレーム時刻", self.builder.requirements.summary.text())
        self.assertIn("フレームレート", self.builder.requirements.summary.text())
        self.assertIsNone(self.builder.session.approved_revision)
        with patch.object(self.python, "generate") as generate:
            self.builder.advance()
            generate.assert_called_once()
        self.assertEqual(self.builder.kind, "python")
        self.assertIn("collector_plan", self.python.spec_edit.toPlainText())
        self.assertIn("フレームレート", self.python.spec_summary.text())

    def test_questions_no_silent_recommendation_and_multiple_turns(self):
        self.plan_result(clarify())
        editor = self.builder.requirements.editors["metric"]
        self.assertFalse(editor.choices["triangle_count"].isChecked())
        self.builder.requirements.recommend_btn.click()
        self.assertTrue(editor.choices["triangle_count"].isChecked())
        self.assertEqual(self.builder.session.answers, {})
        with patch("ui.check_builder_tab.RequirementPlanner") as planner, \
             patch.object(self.builder.tasks, "start", side_effect=self.immediate):
            planner.return_value.plan.return_value = clarify("ties", {"metric": "triangle_count"})
            self.builder.requirements.submit_btn.click()
            context = planner.return_value.plan.call_args.args[0]
            self.assertEqual(context["answers"], {"metric": "triangle_count"})
            self.assertEqual(context["original_request"], "最大値を検出")
        self.assertIn("ties", self.builder.requirements.editors)

    def test_number_multiple_text_and_other(self):
        for kind, value in (("number", "12.5"), ("text", "自由回答")):
            editor = QuestionEditor(question("q", kind))
            editor.input.setText(value)
            self.assertEqual(editor.value(), value)
        editor = QuestionEditor(question("q", "multiple"))
        editor.recommend()
        self.assertEqual(editor.value(), '["triangle_count"]')
        editor.choices["__other__"].setChecked(True)
        editor.other.setText("別の計測")
        restored = QuestionEditor(question("q", "multiple"), editor.value())
        self.assertTrue(restored.choices["__other__"].isChecked())
        self.assertEqual(restored.other.text(), "別の計測")

    def test_prompt_edit_reanalyzes_before_generation(self):
        self.plan_result(ready())
        self.builder.requirements.final_edit.appendPlainText("選択範囲へ変更")
        with patch("ui.check_builder_tab.RequirementPlanner") as planner, \
             patch.object(self.builder.tasks, "start", side_effect=self.immediate), \
             patch.object(self.python, "generate") as generate:
            planner.return_value.plan.return_value = ready()
            self.builder.advance()
            generate.assert_not_called()
            self.assertIn("選択範囲へ変更", planner.return_value.plan.call_args.args[0]["supplement"])
        self.assertIsNone(self.builder.session.approved_revision)

    def test_cancel_ignores_queued_plan(self):
        self.builder.prompt.setPlainText("依頼")
        self.builder.session = RequirementSession("依頼")
        controller = self.builder.tasks
        worker, thread = object(), Mock()
        revision = self.builder.session.revision
        controller._tasks[worker] = (thread, controller._generation,
            lambda result: self.builder.session.apply(result, revision), Mock(), Mock())
        try:
            self.builder.planning = True
            self.builder.cancel()
            with patch.object(controller, "sender", return_value=worker):
                controller._on_succeeded(ready())
            self.assertIsNone(self.builder.session.result)
            self.assertFalse(self.builder.planning)
            self.assertTrue(self.builder.primary.isEnabled())
        finally:
            controller._tasks.pop(worker, None)

    def test_communication_error_can_retry(self):
        self.builder.prompt.setPlainText("依頼")
        with patch("ui.check_builder_tab.RequirementPlanner") as planner, \
             patch.object(self.builder.tasks, "start", side_effect=self.immediate):
            planner.return_value.plan.side_effect = RuntimeError("接続できません")
            self.builder.advance()
        self.assertEqual(self.builder.session.status, "error")
        self.assertIn("再解析", self.builder.requirements.status.text())
        self.assertFalse(self.builder.planning)

    def test_declarative_approval_keeps_exact_threshold_without_second_ai_call(self):
        from ai.requirements import checked_plan
        from test_requirements import RUNTIME
        from test_ai_validator_builder import draft_response
        response = dict(ready(), spec=None, definition=draft_response()["definition"])
        result = checked_plan(response, RUNTIME, "三角形数が100000を超えたら問題")
        with patch.object(self.agent, "generate") as generate:
            self.plan_result(result)
            self.assertEqual(self.agent.json_edit.toPlainText(), "")
            self.assertEqual(self.builder.primary.text(), "この仕様で生成")
            self.builder.advance()
            generate.assert_not_called()
        self.assertEqual(self.agent._definition["condition"], result["definition"]["condition"])
        self.assertEqual(self.builder.primary.text(), "現在のシーンでテスト")

    def test_manual_limit_primary_uses_edited_supplement(self):
        self.plan_result(clarify())
        self.builder.session.status = "manual"
        self.builder.requirements.supplement.setPlainText("同数はすべて。範囲はシーン全体。")
        with patch("ui.check_builder_tab.RequirementPlanner") as planner, \
             patch.object(self.builder.tasks, "start", side_effect=self.immediate):
            planner.return_value.plan.return_value = ready()
            self.builder.advance()
            self.assertIn("同数はすべて", planner.return_value.plan.call_args.args[0]["supplement"])
