import os as _os
_os.environ.setdefault("ASSETCHECKER_STRICT_VERIFY", "1")  # these tests pin the strict verified-only contract
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ai.python_agent import PythonAgent
from python_validation.contracts import (VERSION, ContractError, check_code, fingerprint,
                                        generated_checked, result_checked, spec_checked)
from python_validation.engine import PythonStore, Verification, identity, test_package
from python_validation.runtime import find_python


def example():
    spec = {"name": "LOD比較", "scope": "scene", "target": "mesh_shape",
            "requirements": ["nodes", "hierarchy", "mesh_summary"],
            "rules": [{"id": "R1", "condition": "LOD1の三角形数がLOD0の50%を超えたら失敗", "severity": "fail"},
                      {"id": "R2", "condition": "LOD0がない、重複または0なら要確認", "severity": "warning"}],
            "exceptions": "なし", "assumptions": "同じ祖父階層とnamespace付き親名でグループ化"}
    code = '''def validate(snapshot, params):
    groups = {}
    for node in snapshot["nodes"]:
        name = node["parent_name"]
        if name.endswith("_LOD0") or name.endswith("_LOD1"):
            key = (node["parent_path"].rsplit("|", 1)[0], name[:-5])
            groups.setdefault(key, []).append(node)
    issues = []
    for group in groups.values():
        first = [n for n in group if n["parent_name"].endswith("_LOD0")]
        second = [n for n in group if n["parent_name"].endswith("_LOD1")]
        for node in second:
            if len(first) != 1 or first[0]["triangle_count"] == 0:
                issues.append({"target_ids": [node["id"]], "rule_id": "R2", "severity": "warning", "message": "比較の基準が不足しています"})
            elif node["triangle_count"] > first[0]["triangle_count"] * 0.5:
                issues.append({"target_ids": [node["id"]], "rule_id": "R1", "severity": "fail", "message": "LOD1が50%を超えています"})
    return {"issues": issues}
'''

    def snapshot(count):
        return {"version": VERSION, "nodes": [
            {"id": f"n{i}", "uuid": f"synthetic-{i}", "name": f"item_LOD{i}Shape", "path": f"|grp|item_LOD{i}|item_LOD{i}Shape",
             "type": "mesh", "parent_path": f"|grp|item_LOD{i}", "parent_name": f"item_LOD{i}",
             "child_paths": [], "vertex_count": 20, "face_count": 30, "triangle_count": triangles}
            for i, triangles in enumerate([100, count])]}
    generated = {"code": code, "tests": [
        {"name": "境界50%は正常", "snapshot": snapshot(50), "expected": []},
        {"name": "51%は失敗", "snapshot": snapshot(51), "expected": [{"target_ids": ["n1"], "rule_id": "R1", "severity": "fail"}]},
    ]}
    return spec, generated, snapshot(70)


class ContractTests(unittest.TestCase):
    def test_example_contract(self):
        spec, generated, _ = example()
        self.assertEqual(spec_checked(spec), spec)
        self.assertEqual(generated_checked(generated, spec), generated)

    def test_unsafe_code_rejected(self):
        for body in ("import os", "return open('file')", "return snapshot.__class__", "return eval('1')", "return getattr(snapshot, 'x')",
                     "return [x for x in ().__class__.__bases__]", "return validate(snapshot, params)"):
            with self.subTest(body=body), self.assertRaises(ContractError):
                check_code("def validate(snapshot, params):\n    " + body)

    def test_unknown_capability_and_field_rejected(self):
        spec, generated, _ = example()
        spec["requirements"].append("mesh_uv")
        with self.assertRaises(ContractError):
            spec_checked(spec)
        spec, generated, _ = example()
        generated["enabled"] = True
        with self.assertRaises(ContractError):
            generated_checked(generated, spec)

    def test_missing_snapshot_data_rejected_and_optional_tests_accepted(self):
        spec, generated, _ = example()
        del generated["tests"][0]["snapshot"]["nodes"][0]["triangle_count"]
        with self.assertRaises(ContractError):
            generated_checked(generated, spec)
        spec, generated, _ = example()
        generated["tests"] = []
        self.assertEqual(generated_checked(generated, spec)["tests"], [])

    def test_result_invented_target_and_wrong_severity_rejected(self):
        spec, _, snapshot = example()
        for targets, severity in [(["invented"], "fail"), (["n0"], "warning")]:
            with self.assertRaises(ContractError):
                result_checked({"issues": [{"target_ids": targets, "rule_id": "R1", "severity": severity, "message": "x"}]}, snapshot, spec)

    def test_agent_contract_and_no_snapshot_in_request(self):
        spec, generated, snapshot = example()
        calls = []
        class FakeClient:
            def __init__(self, *args, **kwargs):
                pass
            def chat_json(self, **kwargs):
                calls.append(kwargs)
                if kwargs["schema_name"] == "python_plan":
                    return {"status": "ready", "spec": spec, "questions": [], "reason": ""}
                return generated
        agent = PythonAgent({"base_url": "http://localhost:1/v1", "timeout_seconds": 1, "api_key": "synthetic-key",
                             "model": "fake", "provider": "local"}, FakeClient)
        self.assertEqual(agent.plan("LODを比較")["status"], "ready")
        self.assertEqual(agent.generate(spec), generated)
        sent = json.dumps(calls)
        self.assertNotIn("synthetic-key", sent)
        self.assertNotIn(snapshot["nodes"][0]["path"], sent)


from fixture_worker import fixture_backend


class WorkflowTests(unittest.TestCase):
    @fixture_backend()
    def test_lod_comparison_store_reload_and_invalidation(self):
        spec, generated, snapshot = example()
        executable = find_python()
        result, proof = test_package(executable, spec, generated, snapshot)
        self.assertEqual(result["issues"][0]["target_ids"], ["n1"])
        with tempfile.TemporaryDirectory(prefix="assetchecker-store-test-") as directory:
            store = PythonStore(directory)
            item_id = store.save(spec, generated, proof, executable)
            saved = store.load(store.path(item_id), executable)
            self.assertEqual(saved["spec"], spec)
            changed = deepcopy(generated)
            changed["code"] += "\n"
            with self.assertRaises(ContractError):
                store.save(spec, changed, proof, executable, item_id)
            saved["generated"]["code"] += "\n"
            store.path(item_id).write_text(json.dumps(saved), encoding="utf-8")
            with self.assertRaises(ContractError):
                store.load(store.path(item_id), executable)

    @fixture_backend()
    def test_false_generated_expected_result_does_not_verify(self):
        spec, generated, snapshot = example()
        generated["tests"][1]["expected"][0]["target_ids"] = ["n0"]
        with self.assertRaises(ContractError):
            test_package(find_python(), spec, generated, snapshot)

    @fixture_backend()
    def test_empty_scene_and_empty_tests_can_verify_and_save(self):
        spec, generated, _ = example()
        generated["tests"] = []
        executable = find_python()
        result, proof = test_package(executable, spec, generated, {"version": VERSION, "nodes": []})
        self.assertEqual(result["issues"], [])
        with tempfile.TemporaryDirectory(prefix="assetchecker-store-test-") as directory:
            store = PythonStore(directory)
            item_id = store.save(spec, generated, proof, executable)
            self.assertEqual(store.load(store.path(item_id), executable)["generated"]["tests"], [])

    def test_unverified_draft_cannot_be_saved(self):
        spec, generated, _ = example()
        with tempfile.TemporaryDirectory(prefix="assetchecker-store-test-") as directory:
            with self.assertRaises(ContractError):
                PythonStore(directory).save(spec, generated, None, find_python())

    @fixture_backend()
    def test_external_runtime_proof_requires_retest_but_can_be_opened_for_editing(self):
        spec, generated, snapshot = example()
        executable = find_python()
        _, proof = test_package(executable, spec, generated, snapshot)
        with tempfile.TemporaryDirectory() as directory:
            store = PythonStore(directory)
            item = store.save(spec, generated, proof, executable)
            path = store.path(item)
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload["runtime"] = "legacy-windows-runtime"
            path.write_text(json.dumps(payload), encoding="utf-8")
            with self.assertRaisesRegex(ContractError, "再試験"):
                store.load(path, executable)
            self.assertEqual(store.load(path, executable, check_runtime=False)["spec"], spec)

    @fixture_backend()
    def test_runtime_identity_digest_change_with_same_python_stays_compatible(self):
        spec, generated, snapshot = example()
        executable = find_python()
        _, proof = test_package(executable, spec, generated, snapshot)
        with tempfile.TemporaryDirectory() as directory:
            store = PythonStore(directory)
            item = store.save(spec, generated, proof, executable)
            path = store.path(item)
            payload = json.loads(path.read_text(encoding="utf-8"))
            current = json.dumps(["appcontainer-job-2", executable, [3, 13, 3], "a" * 64], separators=(",", ":"))
            same_env_old_digest = json.dumps(["appcontainer-job-2", executable, [3, 13, 3], "0" * 64], separators=(",", ":"))
            different_version = json.dumps(["appcontainer-job-2", executable, [3, 99, 0], "0" * 64], separators=(",", ":"))
            different_policy = json.dumps(["appcontainer-job-1", executable, [3, 13, 3], "0" * 64], separators=(",", ":"))

            with patch("python_validation.engine.identity", return_value=current):
                payload["runtime"] = same_env_old_digest
                path.write_text(json.dumps(payload), encoding="utf-8")
                self.assertEqual(store.load(path, executable)["spec"], spec)

                for incompatible in (different_version, different_policy):
                    payload["runtime"] = incompatible
                    path.write_text(json.dumps(payload), encoding="utf-8")
                    with self.assertRaisesRegex(ContractError, "再試験"):
                        store.load(path, executable)


if __name__ == "__main__":
    unittest.main()
