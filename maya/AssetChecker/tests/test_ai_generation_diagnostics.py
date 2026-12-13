"""Regression tests for AI attempt diagnostics, AST ergonomics, and self-repair feedback."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ai.python_agent import PythonAgent
from ai.requirements import RequirementPlanner, RequirementSession
from ai.schemas import agent_response_example
from python_validation.collector_source import Interpreter, checked_tree, runtime_catalog, source_checked
from python_validation.contracts import ContractError, check_code
from python_validation.worker_entry import evaluate
from test_python_validator import example
from test_requirements import RUNTIME, ready


class CollectorSourceErgonomicsAndDiagnosticsTests(unittest.TestCase):
    def test_common_safe_python_idioms_execute_in_collector_source(self):
        code = """def collect(read):
    pos = read('maya.xform', flags={'translation': True, 'worldSpace': True})
    vals = list(read('mesh_face_vertex_counts'))
    vals.sort(reverse=True)
    top = vals.pop(0) if vals else 0
    dist = ((pos[0] ** 2 + pos[1] ** 2 + pos[2] ** 2) ** 0.5) if isinstance(pos, list) and len(pos) == 3 else 0.0
    label = f"top={top}"
    has_eq = label.find('=') >= 0
    zeros = [0 for _ in range(2)]
    common = len(set(['a', 'b']).intersection(set(['b', 'c'])))
    return {'top': top, 'dist': round(dist, 2), 'has_eq': has_eq, 'zeros': len(zeros), 'common': common}
"""
        checked_tree(code)

        def fake_read(query, attribute="", flags=None):
            if query == "maya.xform":
                return [3.0, 4.0, 0.0]
            if query == "mesh_face_vertex_counts":
                return [3, 5, 4]
            raise AssertionError(query)

        actual = Interpreter(code, fake_read).run()
        self.assertEqual(actual, {"top": 5, "dist": 5.0, "has_eq": True, "zeros": 2, "common": 1})

    def test_disallowed_calls_report_exact_symbol_line_and_allowed_list(self):
        with self.assertRaises(ContractError) as caught:
            checked_tree("def collect(read):\n    return {'x': math.sqrt(4)}\n")
        message = str(caught.exception)
        self.assertIn("math.sqrt", message)
        self.assertIn("行2", message)
        self.assertIn("** 0.5", message)

        with self.assertRaises(ContractError) as caught:
            checked_tree("def collect(read):\n    return {'x': type(1)}\n")
        message = str(caught.exception)
        self.assertIn("type", message)
        self.assertIn("isinstance", message)

        with self.assertRaises(ContractError) as caught:
            checked_tree("def collect(read):\n    return {'s': 'a{}'.format(1)}\n")
        self.assertIn("str.format", str(caught.exception))

    def test_security_boundaries_remain_blocked_for_new_features(self):
        hostile = [
            "return {'x': 10 ** 1000}",
            "return {'x': pow(10, 1000)}",
            "return {'x': f\"{'a':>999999}\"}",
            "return {'x': isinstance(1, object)}",
            "vals = [1, 2]\n    vals.sort(key=len)\n    return {'x': vals}",
            "return {'x': sorted([1, 2], key=len)}",
            "return {'x': _secret}",
            "return {'x': 'a{}'.format(1)}",
        ]
        for body in hostile:
            with self.subTest(body=body), self.assertRaises(ContractError):
                Interpreter("def collect(read):\n    " + body + "\n", lambda *a, **k: []).run()

    def test_synthetic_test_mismatch_reports_actual_expected_and_unused_reads(self):
        src = {
            "version": "collector-python-1",
            "description": "テスト",
            "code": "def collect(read):\n    return {'n': len(read('mesh_face_vertex_counts'))}\n",
            "fields": [{"name": "n", "label": "面数", "type": "integer"}],
            "tests": [
                {
                    "name": "不一致ケース",
                    "reads": [{"query": "mesh_face_vertex_counts", "attribute": "", "value_json": "[3, 4]"}],
                    "expected_json": '{"n": 99}',
                },
                {
                    "name": "正常ケース",
                    "reads": [{"query": "mesh_face_vertex_counts", "attribute": "", "value_json": "[3]"}],
                    "expected_json": '{"n": 1}',
                },
            ],
        }
        with self.assertRaises(ContractError) as caught:
            source_checked(src)
        self.assertIn("actual=", str(caught.exception))
        self.assertIn("expected=", str(caught.exception))

        src["tests"][0]["expected_json"] = '{"n": 2}'
        src["tests"][0]["reads"].append({"query": "history_nodes", "attribute": "", "value_json": "[]"})
        with self.assertRaises(ContractError) as caught:
            source_checked(src)
        self.assertIn("未使用", str(caught.exception))

    def test_validate_code_supports_isinstance_and_reports_disallowed_call_name(self):
        spec, package, snapshot = example()
        code = (
            "def validate(snapshot, params):\n"
            "    issues = []\n"
            "    for _ in range(1):\n"
            "        for node in snapshot['nodes']:\n"
            "            if isinstance(node['triangle_count'], int) and node['name'].find('LOD1') >= 0:\n"
            "                issues.append({'target_ids': [node['id']], 'rule_id': 'R1', 'severity': 'fail', 'message': 'NG'})\n"
            "    return {'issues': issues}\n"
        )
        check_code(code)
        results = evaluate({"payload": {"code": code, "snapshots": [snapshot], "spec": spec}})
        self.assertEqual(len(results[0]["issues"]), 1)

        with self.assertRaises(ContractError) as caught:
            check_code("def validate(snapshot, params):\n    return {'issues': math.sqrt(4)}\n")
        self.assertIn("math.sqrt", str(caught.exception))
        self.assertIn("行2", str(caught.exception))


class AttemptLoggingAndRecoveryTests(unittest.TestCase):
    def test_planner_sends_runtime_catalog_and_logs_attempts_and_history(self):
        logs = []
        cb = logs.append
        runtime = dict(RUNTIME, trace_logging_enabled=True)
        planner = RequirementPlanner(runtime, log_callback=cb)
        self.assertIs(planner.client.log_callback, cb)

        bad_source_response = ready()
        bad_source_response["spec"] = {
            "name": "法線チェック",
            "scope": "scene",
            "target": "mesh_shape",
            "requirements": ["nodes", "collector"],
            "collector_source": {
                "version": "collector-python-1",
                "description": "法線長を取得",
                "code": "def collect(read):\n    return {'v': math.sqrt(4)}\n",
                "fields": [{"name": "v", "label": "値", "type": "number"}],
                "tests": [
                    {"name": "t1", "reads": [{"query": "mesh_face_vertex_counts", "attribute": "", "value_json": "[3]"}], "expected_json": '{"v": 2.0}'},
                    {"name": "t2", "reads": [{"query": "mesh_face_vertex_counts", "attribute": "", "value_json": "[4]"}], "expected_json": '{"v": 2.0}'},
                ],
            },
            "rules": [{"id": "R1", "condition": "問題条件", "severity": "warning"}],
            "exceptions": "なし",
            "assumptions": "なし",
        }
        context = RequirementSession("法線チェック").snapshot()[1]
        with patch.object(planner.client, "chat_json", side_effect=[bad_source_response, ready()]) as call:
            result = planner.plan(context)

        self.assertEqual(result["status"], "ready")
        first_payload = json.loads(call.call_args_list[0].kwargs["messages"][1]["content"])
        self.assertEqual(first_payload["collector_python_runtime"], runtime_catalog())
        feedback = json.loads(call.call_args_list[1].kwargs["messages"][-1]["content"])
        self.assertIn("math.sqrt", feedback["error"])
        self.assertEqual(len(feedback["previous_errors"]), 1)
        self.assertTrue(any("[AI ATTEMPT 1/4 FAILED]" in entry and "math.sqrt" in entry for entry in logs))
        self.assertTrue(any("[AI ATTEMPT 2/4 OK]" in entry for entry in logs))

    def test_declarative_definition_error_is_retried_instead_of_aborting(self):
        logs = []
        planner = RequirementPlanner(RUNTIME, log_callback=logs.append)
        bad_def = agent_response_example()["definition"]
        bad_def["issue_template"] = "{asset} has {triangle_count}"  # invalid placeholder -> DefinitionError
        good_def = agent_response_example()["definition"]
        first = dict(ready(), spec=None, definition=bad_def)
        second = dict(ready(), spec=None, definition=good_def)

        with patch.object(planner.client, "chat_json", side_effect=[first, second]) as call:
            result = planner.plan(RequirementSession("サンプル").snapshot()[1])
        self.assertEqual(result["status"], "ready")
        self.assertEqual(call.call_count, 2)
        self.assertTrue(any("DefinitionError" in entry for entry in logs))

    def test_python_agent_wires_trace_log_callback(self):
        logs = []
        cb = logs.append
        spec, package, _ = example()
        agent = PythonAgent(dict(RUNTIME, trace_logging_enabled=True), log_callback=cb)
        self.assertIs(agent.client.log_callback, cb)
        with patch.object(agent.client, "chat_json", return_value=package):
            self.assertEqual(agent.generate(spec), package)
        self.assertTrue(any("[AI ATTEMPT 1/4 OK]" in entry for entry in logs))


if __name__ == "__main__":
    unittest.main()
