from copy import deepcopy
import json
import unittest
import os
import tempfile
from unittest.mock import patch
from test_requirements import SPEC, RUNTIME, ready
from test_python_validator import example
from ai.requirements import checked_plan
from ai.python_agent import PythonAgent
from python_validation.contracts import ContractError, generated_checked, check_code
from python_validation.templates import extrema_package, extrema_code, independent_tests
from python_validation.runtime import find_python
from python_validation.engine import PythonStore, test_package, execute


from fixture_worker import fixture_backend


class TemplateTests(unittest.TestCase):
    def spec(self, operation="maximum", ties="all", excluded=None):
        return dict(deepcopy(SPEC), logic={"operation": operation, "ties": ties, "metric": "triangle_count",
                                         "exclude_names": excluded or []})

    def test_extrema_code_against_independent_oracles(self):
        # Execute only the host template, never AI code, in this unit test.
        for op in ("maximum", "minimum"):
            for ties in ("all", "first"):
                for excluded in ([], ["fixture1"], ["quote'\\\n"]):
                    spec = self.spec(op, ties, excluded)
                    package = extrema_package(spec)
                    check_code(package["code"])
                    namespace = {}
                    exec(extrema_code(spec), namespace)
                    for test in independent_tests(spec):
                        result = namespace["validate"](test["snapshot"], {})
                        actual = [{k: v for k, v in i.items() if k != "message"} for i in result["issues"]]
                        self.assertEqual(actual, test["expected"], (op, ties, test["name"]))

    def test_modified_code_rejected_even_if_ai_tests_agree(self):
        spec = self.spec()
        package = extrema_package(spec)
        package["code"] = "def validate(snapshot, params):\n    return {'issues': []}\n"
        with self.assertRaisesRegex(ContractError, "確定条件"):
            generated_checked(package, spec)

    def test_template_avoids_ai_generation(self):
        class Client:
            def __init__(self, *args, **kwargs): pass
            def chat_json(self, **kwargs): raise AssertionError("AI must not generate template code")
        agent = PythonAgent(RUNTIME, client_factory=Client)
        self.assertEqual(agent.generate(self.spec()), extrema_package(self.spec()))

    @fixture_backend()
    def test_template_mock_worker_save_reload_and_offline_run(self):
        spec = self.spec(excluded=["excluded"])
        package = extrema_package(spec)
        executable = find_python()
        snapshot = package["tests"][0]["snapshot"]
        with tempfile.TemporaryDirectory() as root, \
             patch("ai.client.OpenAICompatibleClient._request_json", side_effect=AssertionError("Offline")):
            result, proof = test_package(executable, spec, package, snapshot)
            self.assertEqual(result["issues"][0]["target_ids"], ["n1"])
            store = PythonStore(root)
            item_id = store.save(spec, package, proof, executable)
            saved = store.load(store.path(item_id), executable)
            rerun = execute(executable, saved["generated"]["code"], [snapshot], saved["spec"])[0]
            self.assertEqual(result, rerun)

    def test_review_describes_executable_extrema_conditions(self):
        response = ready()
        response["logic"] = self.spec("minimum", "first", ["excluded"])["logic"]
        result = checked_plan(response, RUNTIME, "最小の対象")
        self.assertIn("が最小", result["spec"]["rules"][0]["condition"])
        self.assertIn("先頭1つ", result["spec"]["rules"][0]["condition"])
        self.assertIn("excluded", result["spec"]["exceptions"])

    def test_python_repairs_with_bounded_attempts_without_changing_spec(self):
        spec, package, _ = example()
        bad = dict(package, code="import os")
        agent = PythonAgent(RUNTIME)
        with patch.object(agent.client, "chat_json", side_effect=[bad, package]) as call:
            self.assertEqual(agent.generate(spec), package)
            self.assertEqual(call.call_count, 2)
            self.assertEqual(
                json.loads(call.call_args.kwargs["messages"][1]["content"])["spec"],
                spec,
            )
            self.assertIn("error", call.call_args.kwargs["messages"][-1]["content"])
        with patch.object(agent.client, "chat_json", return_value=bad) as call:
            with self.assertRaisesRegex(ContractError, "4回の作成・修正"):
                agent.generate(spec)
            self.assertEqual(call.call_count, 4)
