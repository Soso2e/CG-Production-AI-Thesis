"""Recovery uses real local contracts/execution and fake scene-free HTTP."""
from copy import deepcopy
import json
import threading
import unittest
from unittest.mock import patch, Mock

from test_python_validator import example
from test_requirements import RUNTIME, ready, clarify, question
from ai.client import AISchemaError, AITokenLimitError, AIHTTPError, AITransportError
from ai.python_agent import PythonAgent
from ai.requirements import RequirementPlanner, RequirementSession
from python_validation.contracts import ContractError
from python_validation.engine import (execute, test_package as verify_package,
                                      SyntheticTestError, ValidatorExecutionError)
from python_validation.runtime import find_python
from fixture_worker import fixture_backend
from python_validation.worker_contract import VERSION as WORKER_VERSION


class RecoveryTests(unittest.TestCase):
    def planner(self):
        return RequirementPlanner(RUNTIME)

    def test_multiple_failures_recover_with_original_context(self):
        planner = self.planner()
        session = RequirementSession("一番大きいもの")
        context = session.snapshot()[1]
        with patch.object(planner.client, "chat_json", side_effect=[
                AISchemaError("wrong shape"), dict(ready(), spec=dict(ready()["spec"], name="")), ready()]) as call:
            self.assertEqual(planner.plan(context)["status"], "ready")
        self.assertEqual(call.call_count, 3)
        for invocation in call.call_args_list:
            payload = json.loads(invocation.kwargs["messages"][1]["content"])
            self.assertEqual(payload["original_request"], context["original_request"])
            self.assertFalse(invocation.kwargs["retry_schema_errors"])

    def test_unsupported_is_reconsidered_once_then_returns_specific_reason(self):
        planner = self.planner()
        unsupported = dict(ready(), status="unsupported", spec=None, reason="未提供のUV座標が必要")
        with patch.object(planner.client, "chat_json", side_effect=[unsupported, ready()]) as call:
            self.assertIsNotNone(planner.plan(RequirementSession("比較").snapshot()[1])["spec"])
        self.assertEqual(call.call_count, 2)
        with patch.object(planner.client, "chat_json", return_value=unsupported) as call:
            self.assertEqual(planner.plan(RequirementSession("UV").snapshot()[1])["reason"], unsupported["reason"])
        self.assertEqual(call.call_count, 2)

    def test_answer_receipt_and_contradiction_are_repaired_before_ui(self):
        planner = self.planner()
        session = RequirementSession("選択した物だけ", answers={"scope": "selection"},
                                     questions={"scope": question("scope", "text")})
        corrected = ready(session.answers)
        corrected["spec"]["scope"] = "selection"
        with patch.object(planner.client, "chat_json", side_effect=[ready(), ready(session.answers), corrected]) as call:
            result = planner.plan(session.snapshot()[1])
        self.assertEqual(call.call_count, 3)
        self.assertEqual(result["spec"]["scope"], "selection")
        self.assertEqual(session.answers, {"scope": "selection"})

    def test_repeated_answered_question_is_repaired_but_new_question_is_kept(self):
        planner = self.planner()
        session = RequirementSession("比較", answers={"metric": "triangle_count"}, questions={"metric": question()})
        with patch.object(planner.client, "chat_json", side_effect=[
                clarify("metric", session.answers), clarify("ties", session.answers)]) as call:
            result = planner.plan(session.snapshot()[1])
        self.assertEqual(call.call_count, 2)
        self.assertEqual(result["status"], "needs_clarification")
        self.assertEqual(result["questions"][0]["id"], "ties")

    def test_cancel_between_calls_prevents_more_requests(self):
        event = threading.Event()
        planner = RequirementPlanner(RUNTIME, cancel=event)
        def cancelled(**kwargs):
            event.set()
            return ready()
        with patch.object(planner.client, "chat_json", side_effect=cancelled) as call:
            with self.assertRaisesRegex(ContractError, "キャンセル"):
                planner.plan(RequirementSession("比較").snapshot()[1])
        self.assertEqual(call.call_count, 1)

    def test_token_limit_increases_budget_and_auth_is_not_retried(self):
        planner = self.planner()
        with patch.object(planner.client, "chat_json", side_effect=[AITokenLimitError("length"), ready()]) as call:
            planner.plan(RequirementSession("比較").snapshot()[1])
        self.assertEqual(call.call_args_list[-1].kwargs["max_tokens"], 16384)
        with patch.object(planner.client, "chat_json", side_effect=AIHTTPError(401, "private diagnostics")) as call:
            with self.assertRaises(AIHTTPError):
                planner.plan(RequirementSession("比較").snapshot()[1])
        self.assertEqual(call.call_count, 1)

    def test_transient_http_error_recovers_without_echoing_body(self):
        planner = self.planner()
        with patch.object(planner.client, "chat_json", side_effect=[AIHTTPError(503, "secret-body"), ready()]) as call:
            planner.plan(RequirementSession("比較").snapshot()[1])
        self.assertNotIn("secret-body", json.dumps(call.call_args.kwargs, default=str))

    def test_transport_failure_recovers_and_can_cancel_during_backoff(self):
        planner = self.planner()
        with patch.object(planner.client, "chat_json", side_effect=[AITransportError("private host"), ready()]) as call, \
                patch("ai.recovery.time.sleep"):
            self.assertEqual(planner.plan(RequirementSession("比較").snapshot()[1])["status"], "ready")
        self.assertEqual(call.call_count, 2)
        self.assertNotIn("private host", json.dumps(call.call_args.kwargs, default=str))
        event = Mock()
        event.is_set.return_value = False
        event.wait.return_value = True
        planner.cancel = event
        with patch.object(planner.client, "chat_json", side_effect=AITransportError("network")) as call:
            with self.assertRaisesRegex(ContractError, "キャンセル"):
                planner.plan(RequirementSession("比較").snapshot()[1])
        self.assertEqual(call.call_count, 1)

    def test_python_schema_errors_are_repaired_and_spec_stays_fixed(self):
        spec, package, _ = example()
        agent = PythonAgent(RUNTIME)
        with patch.object(agent.client, "chat_json", side_effect=[AISchemaError("bad"),
                dict(package, code="import os"), package]) as call:
            self.assertEqual(agent.generate(spec), package)
        self.assertEqual(call.call_count, 3)
        for invocation in call.call_args_list:
            self.assertEqual(json.loads(invocation.kwargs["messages"][1]["content"])["spec"], spec)

    def test_runtime_repair_cannot_change_tests_to_hide_failure(self):
        spec, package, _ = example()
        wrong = deepcopy(package)
        wrong["tests"][0]["snapshot"]["nodes"][0]["name"] = "changed"
        agent = PythonAgent(RUNTIME)
        with patch.object(agent.client, "chat_json", side_effect=[wrong, package]) as call:
            self.assertEqual(agent.generate(spec, previous=package, failure={"kind": "ValueError"}), package)
        self.assertEqual(call.call_count, 2)

    def test_synthetic_failure_prevents_real_snapshot_execution(self):
        spec, package, snapshot = example()
        package["tests"][1]["expected"][0]["target_ids"] = ["n0"]
        from python_validation import engine
        with fixture_backend(), patch.object(engine, "execute", wraps=engine.execute) as run:
            with self.assertRaises(SyntheticTestError) as caught:
                verify_package(find_python(), spec, package, snapshot)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(len(run.call_args.args[2]), len(package["tests"]))
        self.assertEqual(caught.exception.feedback["test_index"], 1)


    def test_synthetic_then_real_snapshot_run_in_separate_isolated_requests(self):
        spec, package, snapshot = example()
        from python_validation import engine
        with fixture_backend(), patch.object(engine, "execute", wraps=engine.execute) as run:
            result, proof = verify_package(find_python(), spec, package, snapshot)
        self.assertEqual(len(run.call_args_list), 2)
        self.assertEqual(len(run.call_args_list[0].args[2]), len(package["tests"]))
        self.assertEqual(run.call_args_list[1].args[2], [snapshot])
        self.assertEqual(result["issues"][0]["target_ids"], ["n1"])
        self.assertIsNotNone(proof)

    def test_isolated_worker_failure_only_exposes_host_owned_feedback(self):
        spec, package, snapshot = example()
        snapshot["nodes"][0]["name"] = "PRIVATE_MAYA_NODE"
        from python_validation import engine

        def failed_response(request, cancel=None, **kwargs):
            return {
                "version": WORKER_VERSION, "execution_id": request["execution_id"],
                "status": "error", "results": [], "error": "invalid_output",
                "evidence": {
                    "backend": "MOCK-fixture-only", "policy_sha256": "0" * 64,
                    "elapsed_ms": 0, "exit_code": 0, "tree_reaped": True,
                },
            }

        with fixture_backend(), patch.object(engine, "run_request", side_effect=failed_response):
            with self.assertRaises(ValidatorExecutionError) as caught:
                execute(find_python(), package["code"], [snapshot], spec)
        self.assertEqual(caught.exception.feedback["kind"], "invalid_output")
        self.assertNotIn("PRIVATE_MAYA_NODE", json.dumps(caught.exception.feedback))
        self.assertNotIn("PRIVATE_MAYA_NODE", str(caught.exception))

    def test_resource_limit_is_not_ai_repairable(self):
        spec, package, snapshot = example()
        from python_validation import engine

        def limit_response(request, cancel=None, **kwargs):
            return {
                "version": WORKER_VERSION, "execution_id": request["execution_id"],
                "status": "error", "results": [], "error": "memory_limit",
                "evidence": {
                    "backend": "MOCK-fixture-only", "policy_sha256": "0" * 64,
                    "elapsed_ms": 0, "exit_code": 1, "tree_reaped": True,
                },
            }

        with fixture_backend(), patch.object(engine, "run_request", side_effect=limit_response):
            with self.assertRaises(ContractError) as caught:
                execute(find_python(), package["code"], [snapshot], spec)
        self.assertNotIsInstance(caught.exception, ValidatorExecutionError)

if __name__ == "__main__":
    unittest.main()
