"""AI plan -> approved spec -> typed collection -> verified persistence."""
import os as _os
_os.environ.setdefault("ASSETCHECKER_STRICT_VERIFY", "1")  # these tests pin the strict verified-only contract
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ai.requirements import RequirementPlanner, RequirementSession, checked_plan
from ai.python_agent import PythonAgent
from python_validation import collectors
from python_validation.contracts import (VERSION, ContractError, fingerprint, generated_checked,
                                        generated_schema, snapshot_checked, spec_checked)
from python_validation.engine import collect, PythonStore, Verification, test_package as verify_package
from fixture_worker import fixture_backend


RUNTIME = {"provider": "local", "model": "fake", "base_url": "http://localhost:1",
           "timeout_seconds": 1, "api_key": "private-key"}


def spec():
    return {"name": "キーフレーム密度", "scope": "selection", "target": "transform",
            "requirements": ["nodes", "collector"],
            "collector_plan": {"version": collectors.PLAN_VERSION, "steps": [
                {"field": "curves", "query": "animation_keys", "attribute": ""},
                {"field": "fps", "query": "frames_per_second", "attribute": ""}]},
            "rules": [{"id": "R1", "condition": "各曲線の連続キー間隔が1秒未満なら失敗", "severity": "fail"}],
            "exceptions": "キーなしは正常", "assumptions": "選択Transformの直接アニメーション曲線だけ"}


def response():
    return {"status": "ready", "questions": [], "reason": "", "alternative": "", "resolved_answers": [],
            "definition": None, "spec": spec(), "logic": None}


class Cmds:
    def __init__(self):
        self.times = [0.0, 12.0, 24.0]
        self.curve_type = "animCurveTL"
        self.calls = []

    def ls(self, target=None, uuid=False, **flags):
        return ["real-scene-uuid"] if uuid else []

    def nodeType(self, target):
        return self.curve_type

    def keyframe(self, target, **flags):
        self.calls.append((target, flags))
        if flags.get("name"):
            return ["real-scene-curve"]
        if flags.get("keyframeCount"):
            return len(self.times)
        return self.times

    def currentUnit(self, **flags):
        return "film"

    def attributeQuery(self, attr, **flags):
        return attr == "weight"

    def getAttr(self, plug):
        return 0.5

    def listConnections(self, target, **flags):
        return ["source-b", "source-a", "source-a"]


class Query:
    def __init__(self):
        self.cmds = Cmds()

    def list_targets(self, scope, kind):
        assert (scope, kind) == ("selection", "transform")
        return ["|real-scene-object"]

    def get_metric(self, target, metric):
        return "transform"


def package():
    def snapshot(times):
        return {"version": VERSION, "nodes": [{"id": "n0", "uuid": "fake-uuid", "name": "fake",
            "path": "|fake", "type": "transform",
            "collected": {"curves": [{"curve": "fake_curve", "times": times}], "fps": 24}}]}
    code = '''def validate(snapshot, params):
    issues = []
    for node in snapshot["nodes"]:
        for curve in node["collected"]["curves"]:
            times = curve["times"]
            if any((times[i + 1] - times[i]) / node["collected"]["fps"] < 1 for i in range(len(times) - 1)):
                issues.append({"target_ids": [node["id"]], "rule_id": "R1", "severity": "fail", "message": "キー間隔が1秒未満です"})
                break
    return {"issues": issues}
'''
    return {"code": code, "tests": [
        {"name": "1秒は正常", "snapshot": snapshot([0, 24]), "expected": []},
        {"name": "1秒未満は失敗", "snapshot": snapshot([0, 23]),
         "expected": [{"target_ids": ["n0"], "rule_id": "R1", "severity": "fail"}]}]}


class CollectorPlanTests(unittest.TestCase):
    def test_ai_plan_generation_and_privacy(self):
        calls = []
        class Client:
            def __init__(self, *args, **kwargs): pass
            def chat_json(self, **kwargs):
                calls.append(kwargs)
                return response() if kwargs["schema_name"] == "asset_checker_requirements" else package()
        session = RequirementSession("選択オブジェクトのキー間隔が1秒未満なら失敗")
        planner = RequirementPlanner(RUNTIME, Client)
        session.apply(planner.plan(session.snapshot()[1]), 0)
        self.assertEqual(session.engine, "python")
        approved = session.approve(session.final_prompt())
        generated = PythonAgent(RUNTIME, Client).generate(approved["spec"])
        snapshot = collect(Query(), approved["spec"])
        self.assertEqual(snapshot["nodes"][0]["collected"]["fps"], 24)
        self.assertEqual(generated, package())
        self.assertIn("collector_queries", calls[0]["messages"][1]["content"])
        self.assertEqual(calls[1]["schema"], generated_schema(spec()))
        sent = json.dumps(calls, default=str)
        for private in ("private-key", "real-scene-object", "real-scene-curve", "real-scene-uuid"):
            self.assertNotIn(private, sent)

    def test_queries_force_read_only_and_ignore_active_keys(self):
        query = Query()
        snapshot = collect(query, spec())
        self.assertEqual(snapshot["nodes"][0]["collected"]["curves"][0]["times"], [0, 12, 24])
        for _, flags in query.cmds.calls:
            self.assertTrue(flags["query"])
            self.assertFalse(flags["selected"])
            self.assertNotIn("animation", flags)
            self.assertNotIn("edit", flags)
        self.assertFalse(query.cmds.calls[0][1]["shape"])

    def test_animation_layers_include_base_and_layer_without_switching_selection(self):
        query = Query()
        query.cmds.ls = lambda target=None, uuid=False, **flags: ["u"] if uuid else ["BaseAnimation", "Layer"]
        query.cmds.listAttr = lambda target, **flags: ["translateX"]
        calls = []
        def layer_curve(layer, **flags):
            calls.append(flags)
            return ["base_curve"] if layer == "BaseAnimation" else "real-scene-curve"
        query.cmds.animLayer = layer_curve
        curves = collect(query, spec())["nodes"][0]["collected"]["curves"]
        self.assertEqual([c["curve"] for c in curves], ["base_curve", "real-scene-curve"])
        for flags in calls:
            self.assertEqual(flags, {"query": True, "findCurveForPlug": "|real-scene-object.translateX"})

    def test_arbitrary_commands_flags_and_attributes_rejected(self):
        for update in ({"query": "setKeyframe"}, {"attribute": "translateX", "query": "animation_keys"},
                       {"query": "attribute_number", "attribute": "other.node"},
                       {"query": "attribute_number", "attribute": "x[0]"}, {"field": "__class__"},
                       {"query": "attribute_number", "attribute": ""}, {"edit": True}):
            value = spec()
            value["collector_plan"]["steps"][0].update(update)
            with self.subTest(update=update), self.assertRaises(ContractError):
                spec_checked(value)

    def test_version_duplicate_fields_and_unbound_plan_rejected(self):
        cases = [spec(), spec(), spec(), spec()]
        cases[0]["collector_plan"]["version"] = "unknown"
        cases[1]["collector_plan"]["steps"][1]["field"] = "curves"
        cases[2]["requirements"].remove("collector")
        del cases[3]["collector_plan"]
        for value in cases:
            with self.assertRaises(ContractError): spec_checked(value)

    def test_plan_output_schema_rejects_missing_extra_and_wrong_types(self):
        original = collect(Query(), spec())
        for data in ({"curves": []}, {"curves": [], "fps": "film"},
                     {"curves": [], "fps": 24, "invented": 1},
                     {"curves": [], "fps": 0},
                     {"curves": [{"curve": "c", "times": [12, 0]}], "fps": 24},
                     {"curves": [{"curve": "c", "times": [0, 0]}], "fps": 24},
                     {"curves": [{"curve": "c", "times": [float("nan")]}], "fps": 24}):
            value = deepcopy(original)
            value["nodes"][0]["collected"] = data
            with self.assertRaises(ContractError): snapshot_checked(value, spec())

    def test_synthetic_tests_use_the_same_schema(self):
        generated_checked(package(), spec())
        value = package()
        del value["tests"][0]["snapshot"]["nodes"][0]["collected"]["fps"]
        with self.assertRaises(ContractError): generated_checked(value, spec())

    def test_attributes_connections_and_no_animation_are_valid(self):
        value = spec()
        value["collector_plan"]["steps"] = [
            {"field": "weight", "query": "attribute_number", "attribute": "weight"},
            {"field": "present", "query": "attribute_exists", "attribute": "missing"},
            {"field": "inputs", "query": "incoming_nodes", "attribute": ""}]
        data = collect(Query(), value)["nodes"][0]["collected"]
        self.assertEqual(data, {"weight": 0.5, "present": False, "inputs": ["source-a", "source-b"]})
        query = Query()
        query.cmds.times = []
        self.assertEqual(collect(query, spec())["nodes"][0]["collected"]["curves"][0]["times"], [])

    def test_missing_or_wrong_attribute_value_stops_collection(self):
        value = spec()
        value["collector_plan"]["steps"] = [{"field": "x", "query": "attribute_number", "attribute": "missing"}]
        with self.assertRaisesRegex(ContractError, "属性"): collect(Query(), value)
        value["collector_plan"]["steps"][0]["attribute"] = "weight"
        query = Query()
        query.cmds.getAttr = lambda plug: True
        with self.assertRaises(ContractError): collect(query, value)

    def test_key_limit_prevents_time_array_fetch(self):
        query = Query()
        query.cmds.times = list(range(collectors.MAX_KEYS + 1))
        with self.assertRaisesRegex(ContractError, "上限"): collect(query, spec())
        self.assertFalse(any(flags.get("timeChange") for _, flags in query.cmds.calls))

    def test_shared_item_target_byte_and_time_budgets(self):
        cases = (
            ("MAX_ITEMS", 2, "件数上限"),
            ("MAX_TARGETS", 0, "対象上限"),
            ("MAX_BYTES", 10, "サイズ上限"),
            ("MAX_SECONDS", -1, "時間上限"),
        )
        for name, value, pattern in cases:
            with self.subTest(limit=name), patch.object(collectors, name, value), self.assertRaisesRegex(ContractError, pattern):
                collect(Query(), spec())

    def test_driven_keys_query_failure_and_changed_count_fail_closed(self):
        query = Query()
        query.cmds.curve_type = "animCurveUU"
        with self.assertRaisesRegex(ContractError, "ドリブン"): collect(query, spec())
        with patch.object(query.cmds, "keyframe", side_effect=RuntimeError("query failure")):
            with self.assertRaisesRegex(ContractError, "実行に失敗"): collect(query, spec())
        query = Query()
        original = query.cmds.keyframe
        query.cmds.keyframe = lambda target, **flags: 4 if flags.get("keyframeCount") else original(target, **flags)
        with self.assertRaisesRegex(ContractError, "変わりました"): collect(query, spec())

    def test_fps_named_fractional_and_unknown_units(self):
        for unit, expected in (("ntsc", 30), ("23.976fps", 23.976), ("29.97df", 29.97), ("sec", 1)):
            query = Query()
            query.cmds.currentUnit = lambda **flags: unit
            self.assertEqual(collect(query, spec())["nodes"][0]["collected"]["fps"], expected)
        query.cmds.currentUnit = lambda **flags: "invented"
        with self.assertRaisesRegex(ContractError, "時間単位"): collect(query, spec())

    @patch("python_validation.engine.identity", return_value="MOCK-fixture-runtime")
    def test_persisted_plan_is_bound_to_verification_and_tamper_checked(self, runtime):
        value, generated = spec(), package()
        with tempfile.TemporaryDirectory() as directory:
            store = PythonStore(directory)
            proof = Verification(fingerprint(value, generated), "MOCK-fixture-runtime")
            item = store.save(value, generated, proof, sys.executable)
            loaded = store.load(store.path(item), sys.executable)
            self.assertEqual(loaded["spec"]["collector_plan"], value["collector_plan"])
            changed = deepcopy(value)
            changed["collector_plan"]["steps"][1]["field"] = "rate"
            self.assertNotEqual(fingerprint(changed, generated), proof.digest)
            # A valid alternative plan also needs a new verification, even when
            # its result schema is unchanged.
            changed = deepcopy(value)
            changed["collector_plan"]["steps"][1]["query"] = "attribute_number"
            changed["collector_plan"]["steps"][1]["attribute"] = "weight"
            with self.assertRaisesRegex(ContractError, "再試験"):
                store.save(changed, generated, proof, sys.executable, item)
            loaded["spec"] = changed
            store.path(item).write_text(json.dumps(loaded), encoding="utf-8")
            with self.assertRaisesRegex(ContractError, "保存後"):
                store.load(store.path(item), sys.executable)

    @fixture_backend()
    def test_mock_worker_save_reload_and_false_test_rejection(self):
        result, proof = verify_package(sys.executable, spec(), package(), collect(Query(), spec()))
        self.assertEqual(result["issues"][0]["target_ids"], ["n0"])
        with tempfile.TemporaryDirectory() as directory:
            store = PythonStore(directory)
            item = store.save(spec(), package(), proof, sys.executable)
            self.assertEqual(store.load(store.path(item), sys.executable)["spec"], spec())
        false_package = package()
        false_package["tests"][0]["snapshot"]["nodes"][0]["collected"]["curves"][0]["times"] = [0, 12]
        with self.assertRaisesRegex(ContractError, "合成試験"):
            verify_package(sys.executable, spec(), false_package, collect(Query(), spec()))

    def test_skin_weights_query_collects_influence_counts_and_weight_sums(self):
        class SkinCmds:
            def nodeType(self, target):
                if target == "|meshShape":
                    return "mesh"
                if target == "skinCluster1":
                    return "skinCluster"
                return "tweak"

            def polyEvaluate(self, target, **flags):
                assert target == "|meshShape" and flags == {"vertex": True}
                return 2

            def listHistory(self, target, **flags):
                return ["tweak1", "skinCluster1"]

            def skinCluster(self, sc, **flags):
                assert sc == "skinCluster1" and flags == {"query": True, "influence": True}
                return ["joint1", "joint2", "joint3", "joint4", "joint5"]

            def skinPercent(self, sc, vtx, **flags):
                assert sc == "skinCluster1" and flags == {"query": True, "value": True}
                if vtx.endswith(".vtx[0]"):
                    return [0.5, 0.5, 0.0, 0.0, 0.0]
                return [0.2, 0.2, 0.2, 0.2, 0.1]

        from python_validation.collectors import CollectorExecutor
        executor = CollectorExecutor(SkinCmds(), {
            "version": "collector-plan-1",
            "steps": [{"field": "skin", "query": "skin_weights", "attribute": ""}],
        })
        self.assertEqual(executor.collect("|meshShape"), {
            "skin": {
                "has_skin": True,
                "skin_clusters": ["skinCluster1"],
                "vertex_count": 2,
                "influences": ["joint1", "joint2", "joint3", "joint4", "joint5"],
                "influence_counts": [2, 5],
                "weight_sums": [1.0, 0.9],
            }
        })


if __name__ == "__main__":
    unittest.main()
