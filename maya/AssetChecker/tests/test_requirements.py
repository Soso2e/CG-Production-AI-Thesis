"""Requirement/session contracts run without Maya, Qt, or network."""
import sys
from pathlib import Path
import unittest
from copy import deepcopy

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ai.requirements import RequirementSession, checked_plan, RequirementPlanner
from python_validation.contracts import ContractError, SPEC as SPEC_SCHEMA, validate, spec_checked
from ai.client import AISchemaError


SPEC = {"name": "最大三角形数", "scope": "scene", "target": "mesh_shape",
        "requirements": ["nodes", "mesh_summary"],
        "rules": [{"id": "R1", "condition": "三角形数が最大のものをすべて検出", "severity": "warning"}],
        "exceptions": "なし", "assumptions": "同数はすべて表示"}
RUNTIME = {"provider": "local", "model": "mock", "base_url": "http://localhost:1234/v1",
           "timeout_seconds": 10, "api_key": "local"}


def ready(answers=None):
    return {"status": "ready", "questions": [], "reason": "", "alternative": "",
            "resolved_answers": [{"id": k, "value": v} for k, v in (answers or {}).items()],
            "definition": None, "spec": deepcopy(SPEC), "logic": None}


def question(key="metric", kind="single"):
    return {"id": key, "label": "どの値を調べますか？", "kind": kind,
            "options": [{"value": "triangle_count", "label": "三角形数"}] if kind in ("single", "multiple") else [],
            "recommended": ["triangle_count"] if kind in ("single", "multiple") else []}


def clarify(key="metric", answers=None):
    return dict(ready(answers), status="needs_clarification", spec=None, questions=[question(key)])


class RequirementTests(unittest.TestCase):
    def test_required_name_and_nodes_in_schema(self):
        for value in (dict(SPEC, name=""), dict(SPEC, requirements=["mesh_summary"])):
            with self.assertRaises(ContractError):
                validate(value, SPEC_SCHEMA)
        for value, message in ((dict(SPEC, name=" "), "名前が空"),
                               (dict(SPEC, requirements=["mesh_summary"]), "requirementsにnodes")):
            with self.assertRaisesRegex(ContractError, message):
                spec_checked(value)

    def test_planner_repairs_once_with_reason_and_original_request(self):
        calls = []
        class Client:
            def __init__(self, *args, **kwargs): pass
            def chat_json(inner, **kwargs):
                calls.append(kwargs)
                if len(calls) == 1:
                    return dict(ready(), spec=dict(SPEC, name=" "))
                return ready()
        result = RequirementPlanner(RUNTIME, Client).plan(RequirementSession("最大値を検出").snapshot()[1])
        self.assertEqual(result["status"], "ready")
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["messages"][:2], calls[1]["messages"][:2])
        self.assertIn("名前が空", calls[1]["messages"][-1]["content"])
        self.assertFalse(calls[0]["retry_schema_errors"])

    def test_planner_stops_after_four_schema_failures(self):
        calls = []
        class Client:
            def __init__(self, *args, **kwargs): pass
            def chat_json(inner, **kwargs):
                calls.append(kwargs)
                raise AISchemaError("requirementsにnodesがありません。")
        with self.assertRaisesRegex(ContractError, "4回の作成・修正"):
            RequirementPlanner(RUNTIME, Client).plan(RequirementSession("依頼").snapshot()[1])
        self.assertEqual(len(calls), 4)
        self.assertIn("nodes", calls[-1]["messages"][-1]["content"])

    def test_ready_is_not_approval(self):
        session = RequirementSession("最大値を検出")
        self.assertTrue(session.apply(checked_plan(ready(), RUNTIME, session.original_request), 0))
        self.assertEqual(session.engine, "python")
        self.assertIsNone(session.approved_revision)
        copy = session.approve(session.final_prompt())
        copy["spec"]["scope"] = "selection"
        self.assertEqual(session.result["spec"]["scope"], "scene")

    def test_multiple_rounds_retain_original_and_answers(self):
        session = RequirementSession("最大値を検出")
        session.apply(clarify(), 0)
        session.answer({"metric": "triangle_count"})
        session.apply(clarify("ties", session.answers), session.revision)
        session.answer({"ties": "all"})
        session.apply(ready(session.answers), session.revision)
        _, payload = session.snapshot()
        self.assertEqual(payload["original_request"], "最大値を検出")
        self.assertEqual(payload["answers"], {"metric": "triangle_count", "ties": "all"})

    def test_edit_clears_approval_and_rejects_stale_response(self):
        session = RequirementSession("依頼")
        session.apply(clarify(), 0)
        session.answer({"metric": "triangle_count"})
        old = session.revision
        session.apply(ready(session.answers), old)
        session.approve(session.final_prompt())
        session.answer({"metric": "face_count"})
        self.assertIsNone(session.approved_revision)
        self.assertFalse(session.apply(ready({"metric": "triangle_count"}), old))
        self.assertEqual(session.status, "idle")

    def test_conflicting_answer_receipt_rejected(self):
        session = RequirementSession("依頼")
        session.apply(clarify(), 0)
        session.answer({"metric": "triangle_count"})
        with self.assertRaisesRegex(ContractError, "一致"):
            session.apply(ready({"metric": "face_count"}), session.revision)

    def test_spec_conflicts_with_confirmed_scope(self):
        session = RequirementSession("依頼")
        session.questions["scope"] = question("scope", "text")
        session.answer({"scope": "selection"})
        with self.assertRaisesRegex(ContractError, "矛盾"):
            session.apply(ready(session.answers), session.revision)

    def test_unsupported_has_reason_and_alternative(self):
        session = RequirementSession("移動して")
        result = dict(ready(), status="unsupported", spec=None, reason="シーン操作には未対応", alternative="移動値の検査は可能")
        session.apply(checked_plan(result, RUNTIME, session.original_request), 0)
        self.assertIn("検査", session.alternative)
        with self.assertRaises(ContractError):
            session.approve(session.final_prompt())

    def test_limit_and_duplicate_switch_to_manual(self):
        session = RequirementSession("依頼", max_rounds=1)
        session.apply(clarify(), 0)
        session.answer({"metric": "triangle_count"})
        session.apply(clarify("ties", session.answers), session.revision)
        self.assertEqual(session.status, "manual")
        session = RequirementSession("依頼")
        session.apply(clarify(), 0)
        session.answer({"metric": "triangle_count"})
        session.apply(clarify(answers=session.answers), session.revision)
        self.assertEqual(session.status, "manual")

    def test_edited_prompt_requires_analysis(self):
        session = RequirementSession("依頼")
        session.apply(ready(), 0)
        with self.assertRaisesRegex(ContractError, "再解析"):
            session.approve(session.final_prompt() + "変更")

    def test_invalid_schema_and_capability_rejected(self):
        for result in (dict(ready(), status="unknown"), dict(ready(), questions=[question()]),
                       dict(ready(), spec=dict(SPEC, target="joint")),
                       dict(clarify(), questions=[question(), question()])):
            with self.assertRaises(ContractError):
                checked_plan(result, RUNTIME, "依頼")

    def test_numeric_answer_is_finite(self):
        session = RequirementSession("依頼")
        session.questions["limit"] = question("limit", "number")
        for value in ("nan", "inf", "数値ではない"):
            with self.assertRaises(ContractError):
                session.answer({"limit": value})
        session.answer({"limit": "100"})

    def test_planner_payload_contains_no_scene_or_secrets(self):
        class Client:
            def __init__(self, *args, **kwargs): pass
            def chat_json(inner, **kwargs):
                self.assertNotIn("api_key", kwargs["messages"][1]["content"])
                self.assertNotIn("snapshot", kwargs["messages"][1]["content"].split('"capabilities"')[0])
                return ready()
        planner = RequirementPlanner(RUNTIME, client_factory=Client)
        session = RequirementSession("最大値を検出")
        self.assertEqual(planner.plan(session.snapshot()[1])["status"], "ready")

    def test_planner_offers_basic_engine_vocabulary_first(self):
        import json
        from ai.requirements import INSTRUCTION
        from custom_validation.definition import ALLOWED_METRICS
        sent = {}

        class Client:
            def __init__(self, *args, **kwargs): pass
            def chat_json(inner, **kwargs):
                sent["payload"] = kwargs["messages"][1]["content"]
                return ready()
        RequirementPlanner(RUNTIME, client_factory=Client).plan(RequirementSession("三角形数の上限").snapshot()[1])
        payload = json.loads(sent["payload"])
        self.assertEqual(set(payload["basic_check_vocabulary"]["metrics"]), ALLOWED_METRICS)
        keys = list(payload)
        self.assertLess(keys.index("basic_check_vocabulary"), keys.index("capabilities"))
        self.assertIn("宣言型definitionを優先", INSTRUCTION)

    def test_validate_reports_missing_and_extra_field_names(self):
        from ai.requirements import PLAN, PLAN_EXAMPLE
        validate(PLAN_EXAMPLE, PLAN, "AI応答")
        broken = dict(PLAN_EXAMPLE, unexpected_key=True)
        broken.pop("alternative")
        with self.assertRaises(ContractError) as ctx:
            validate(broken, PLAN, "AI応答")
        self.assertIn("不足=alternative", str(ctx.exception))
        self.assertIn("未対応=unexpected_key", str(ctx.exception))

    def test_planner_passes_json_example_and_previous_on_schema_error(self):
        import json
        from ai.requirements import PLAN_EXAMPLE
        calls = []
        broken = dict(ready())
        broken.pop("alternative")

        class Client:
            def __init__(self, *args, **kwargs): pass
            def chat_json(inner, **kwargs):
                calls.append(kwargs)
                if len(calls) == 1:
                    raise AISchemaError("AI応答: フィールドが不足または未対応です（不足=alternative）。", parsed=broken)
                return ready()

        result = RequirementPlanner(RUNTIME, client_factory=Client).plan(RequirementSession("依頼").snapshot()[1])
        self.assertEqual(result["status"], "ready")
        self.assertEqual(calls[0]["json_example"], PLAN_EXAMPLE)
        feedback = json.loads(calls[1]["messages"][-1]["content"])
        self.assertEqual(feedback["previous"], broken)
        self.assertIn("不足=alternative", feedback["error"])


if __name__ == "__main__":
    unittest.main()
