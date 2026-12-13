"""Regression: AI-added "nothing selected" tests must not exhaust repair attempts."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ai.python_agent import PythonAgent
from python_validation.contracts import VERSION, ContractError, generated_checked

RUNTIME = {"provider": "local", "model": "fake", "base_url": "http://localhost:1",
           "timeout_seconds": 1, "api_key": "k"}

SPEC = {"name": "選択オブジェクトの三角形数上限チェック", "scope": "selection", "target": "mesh_shape",
        "requirements": ["nodes", "mesh_summary"],
        "rules": [{"id": "R1", "condition": "triangle_count > 50000", "severity": "fail"}],
        "exceptions": "", "assumptions": ""}

CODE = '''def validate(snapshot, params):
    issues = []
    for node in snapshot["nodes"]:
        if node["triangle_count"] > 50000:
            issues.append({"target_ids": [node["id"]], "rule_id": "R1", "severity": "fail", "message": "上限超過"})
    return {"issues": issues}
'''


def node(tris):
    return {"id": "n0", "uuid": "u", "name": "m", "path": "|m|mShape", "type": "mesh",
            "vertex_count": 1, "face_count": 1, "triangle_count": tris}


def package(*, with_empty=True):
    tests = [{"name": "上限ちょうどは正常", "snapshot": {"version": VERSION, "nodes": [node(50000)]}, "expected": []},
             {"name": "上限超過は失敗", "snapshot": {"version": VERSION, "nodes": [node(50001)]},
              "expected": [{"target_ids": ["n0"], "rule_id": "R1", "severity": "fail"}]}]
    if with_empty:
        tests.insert(0, {"name": "未選択は正常", "snapshot": {"version": VERSION, "nodes": []}, "expected": []})
    return {"code": CODE, "tests": tests}


def agent(responses):
    calls = []

    class Client:
        def __init__(self, *a, **k): pass

        def chat_json(self, **kwargs):
            calls.append(kwargs)
            return responses[min(len(calls) - 1, len(responses) - 1)]
    return PythonAgent(RUNTIME, Client), calls


class EmptySyntheticTests(unittest.TestCase):
    def test_empty_node_test_is_dropped_on_first_attempt(self):
        a, calls = agent([package()])
        result = a.generate(SPEC)
        self.assertEqual(len(calls), 1)
        self.assertEqual(result, package(with_empty=False))

    def test_repair_keeps_working_when_model_repeats_empty_test(self):
        a, calls = agent([package()])
        previous = package(with_empty=False)
        result = a.generate(SPEC, previous=previous, failure="x")
        self.assertEqual(result["tests"], previous["tests"])
        self.assertEqual(len(calls), 1)

    def test_empty_tests_list_is_accepted(self):
        a, calls = agent([{"code": CODE, "tests": []}])
        result = a.generate(SPEC)
        self.assertEqual(len(calls), 1)
        self.assertEqual(result, {"code": CODE, "tests": []})

    def test_only_empty_and_one_real_test_succeeds_without_retry(self):
        one_real = package()
        one_real["tests"] = one_real["tests"][:2]
        a, calls = agent([one_real])
        result = a.generate(SPEC)
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(result["tests"]), 1)

    def test_stored_contract_accepts_empty_tests_and_empty_nodes(self):
        self.assertEqual(generated_checked({"code": CODE, "tests": []}, SPEC)["tests"], [])
        self.assertEqual(generated_checked(package(), SPEC), package())


if __name__ == "__main__":
    unittest.main()
