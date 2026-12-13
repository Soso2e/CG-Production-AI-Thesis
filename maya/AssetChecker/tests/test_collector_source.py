"""Generated read-Python: contracts, bounded interpretation and end-to-end retention."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ai.requirements import RequirementPlanner, RequirementSession
from ai.requirements import checked_plan
from ai.python_agent import PythonAgent
from python_validation.collector_source import Interpreter, SourceExecutor, source_checked
from python_validation.collectors import CollectorExecutor, PLAN_VERSION
from python_validation.contracts import VERSION, ContractError, generated_checked, spec_checked
from python_validation.engine import collect, PythonStore, test_package as verify_package
from fixture_worker import fixture_backend
from test_requirements import RUNTIME


def source():
    code = """def collect(read):
    counts = read('mesh_face_vertex_counts')
    return {'counts': counts, 'ngons': sum(1 for count in counts if count >= 5)}
"""
    return {"version": "collector-python-1", "description": "各フェースの頂点数と五角形以上の面数",
        "code": code, "fields": [{"name": "counts", "label": "各フェースの頂点数", "type": "integer_list"},
                                   {"name": "ngons", "label": "五角形以上の面数", "type": "integer"}],
        "tests": [{"name": name, "reads": [{"query": "mesh_face_vertex_counts", "attribute": "", "value_json": json.dumps(counts)}],
                   "expected_json": json.dumps({"counts": counts, "ngons": ngons})}
                  for name, counts, ngons in (("三角形・四角形", [3, 4], 0), ("五角形の境界", [4, 5], 1), ("六角形", [6], 1))]}


def spec():
    return {"name": "五角形以上のフェース", "scope": "scene", "target": "mesh_shape",
        "requirements": ["nodes", "collector"], "collector_source": source(),
        "rules": [{"id": "R1", "condition": "1つでも頂点数が5以上のフェースがあれば失敗", "severity": "fail"}],
        "exceptions": "なし", "assumptions": "中間メッシュを除外"}


def response():
    return {"status": "ready", "questions": [], "reason": "", "alternative": "", "resolved_answers": [],
            "definition": None, "spec": spec(), "logic": None}


def package():
    def snapshot(counts):
        return {"version": VERSION, "nodes": [{"id": "n0", "uuid": "fixture", "name": "mesh",
            "path": "|mesh", "type": "mesh", "collected": {"counts": counts, "ngons": sum(c >= 5 for c in counts)}}]}
    code = """def validate(snapshot, params):
    return {'issues': [{'target_ids': [node['id']], 'rule_id': 'R1', 'severity': 'fail',
                        'message': '五角形以上のフェースがあります。'}
                       for node in snapshot['nodes'] if node['collected']['ngons'] > 0]}
"""
    return {"code": code, "tests": [{"name": name, "snapshot": snapshot(counts),
        "expected": [{"target_ids": ["n0"], "rule_id": "R1", "severity": "fail"}] if problem else []}
        for name, counts, problem in (("四角形は正常", [4], False), ("五角形は失敗", [5], True), ("三角形は正常", [3], False))]}


class Cmds:
    def __init__(self, counts=(3, 4, 5)):
        self.counts = counts
        self.calls = []

    def nodeType(self, target): return "mesh"
    def ls(self, target=None, **flags): return ["private-uuid"]
    def getAttr(self, plug): return False
    def polyEvaluate(self, target, **flags):
        self.calls.append(("polyEvaluate", target, flags))
        return len(self.counts) if flags.get("face") else max(self.counts, default=0)
    def polyInfo(self, target, **flags):
        self.calls.append(("polyInfo", target, flags))
        index = int(target.rsplit("[", 1)[1][:-1])
        return ["FACE %s: %s" % (index, " ".join(str(i) for i in range(self.counts[index])))]


class Query:
    def __init__(self, counts=(3, 4, 5)): self.cmds = Cmds(counts)
    def list_targets(self, scope, target): return ["|private-mesh"]
    def get_metric(self, target, metric): return "mesh"


class SourceTests(unittest.TestCase):
    def test_wrong_metric_question_is_repaired_without_losing_request(self):
        calls = []
        wrong = dict(response(), status="needs_clarification", spec=None, questions=[{
            "id": "polygon_metric", "label": "どの計測値で判定しますか？", "kind": "single",
            "options": [{"value": "face_count", "label": "面数"}], "recommended": ["face_count"]}])
        class Client:
            def __init__(self, *args, **kwargs): pass
            def chat_json(self, **kwargs):
                calls.append(kwargs)
                return wrong if len(calls) == 1 else response()
        request = "五角形以上のポリゴンがあるオブジェクトをしっぱいとして扱う"
        context = RequirementSession(request).snapshot()[1]
        actual = RequirementPlanner(RUNTIME, Client).plan(context)
        self.assertEqual(actual["status"], "ready")
        self.assertEqual(len(calls), 2)
        self.assertEqual(json.loads(calls[-1]["messages"][1]["content"])["original_request"], request)
        self.assertIn("mesh_face_vertex_counts", calls[-1]["messages"][-1]["content"])

    def test_explicit_fail_cannot_be_downgraded_or_asked_again(self):
        wrong = response()
        wrong["spec"]["rules"][0]["severity"] = "warning"
        with self.assertRaises(ContractError): checked_plan(wrong, RUNTIME, "五角形以上は失敗")
        wrong = dict(response(), status="needs_clarification", spec=None, questions=[{
            "id": "severity", "label": "問題の扱いは？", "kind": "single",
            "options": [{"value": "fail", "label": "失敗"}, {"value": "warning", "label": "警告"}], "recommended": ["fail"]}])
        with self.assertRaises(ContractError): checked_plan(wrong, RUNTIME, "五角形以上は失敗")

    def test_later_user_correction_overrides_original_severity(self):
        corrected = response()
        corrected["spec"]["rules"][0]["severity"] = "warning"
        checked_plan(corrected, RUNTIME, "五角形以上は失敗", context={"answers": {"severity": "warning"}})
        checked_plan(corrected, RUNTIME, "五角形以上は失敗", context={"supplement": "失敗ではなく警告として扱う"})

    def test_real_host_path_uses_only_target_bound_reads_and_never_exec(self):
        with patch("builtins.exec", side_effect=AssertionError("Generated source must be interpreted")):
            result = collect(Query(), spec())
        self.assertEqual(result["nodes"][0]["collected"], {"counts": [3, 4, 5], "ngons": 1})

    def test_plan_and_source_agree_on_face_boundaries(self):
        plan = {"version": PLAN_VERSION, "steps": [{"field": "counts", "query": "mesh_face_vertex_counts", "attribute": ""}]}
        for counts, ngons in (([], 0), ([3, 4], 0), ([5], 1), ([4, 6, 5], 2)):
            with self.subTest(counts=counts):
                cmds = Cmds(counts)
                self.assertEqual(CollectorExecutor(cmds, plan).collect("|mesh")["counts"], list(counts))
                self.assertEqual(SourceExecutor(cmds, source()).collect("|mesh")["ngons"], ngons)

    def test_no_network_scene_data_and_exact_source_survives_save_and_reload(self):
        calls = []
        class Client:
            def __init__(self, *args, **kwargs): pass
            def chat_json(self, **kwargs):
                calls.append(kwargs)
                return response() if kwargs["schema_name"] == "asset_checker_requirements" else package()
        session = RequirementSession("五角形以上のポリゴンがあるオブジェクトをしっぱいとして扱う")
        planner = RequirementPlanner(RUNTIME, Client, existing_catalog=[{"name": "Nゴン", "tooltip": "5角形以上", "tags": ["ngon"]}])
        session.apply(planner.plan(session.snapshot()[1]), 0)
        approved = session.approve(session.final_prompt())["spec"]
        generated = PythonAgent(RUNTIME, Client).generate(approved)
        snapshot = collect(Query(), approved)
        with fixture_backend(), tempfile.TemporaryDirectory() as directory:
            result, proof = verify_package("fixture-python", approved, generated, snapshot)
            self.assertEqual(len(result["issues"]), 1)
            store = PythonStore(directory)
            item_id = store.save(approved, generated, proof, "fixture-python")
            retained = store.load(store.path(item_id), "fixture-python")
            self.assertEqual(retained["spec"]["collector_source"], source())
            self.assertEqual(collect(Query(), retained["spec"]), snapshot)
            # A still-valid edit must invalidate the stored verification hash.
            saved = json.loads(store.path(item_id).read_text(encoding="utf-8"))
            saved["spec"]["collector_source"]["description"] += "変更"
            store.path(item_id).write_text(json.dumps(saved), encoding="utf-8")
            with self.assertRaisesRegex(ContractError, "保存後"):
                store.load(store.path(item_id), "fixture-python")
        sent = json.dumps(calls, ensure_ascii=False, default=str)
        self.assertIn("Nゴン", sent)
        for private in ("private-mesh", "private-uuid"):
            self.assertNotIn(private, sent)

    def test_interpreter_supports_processing_and_control_flow(self):
        code = """def collect(read):
    data = read('mesh_face_vertex_counts')
    result = []
    total = 0
    for index, count in enumerate(data):
        if count < 4:
            continue
        result.append(count)
        total += count
        if total > 10:
            break
    grouped = {str(i): value for i, value in enumerate(result)}
    return {'values': sorted(grouped.values()), 'total': total, 'some': any(v >= 5 for v in result)}
"""
        self.assertEqual(Interpreter(code, lambda query: [3, 4, 5, 6, 7]).run(), {"values": [4, 5, 6], "total": 15, "some": True})

    def test_hostile_code_and_resource_expansion_rejected(self):
        bodies = ["import os\n    return {}", "return read.__class__", "return {'x': open('file')}",
            "while True:\n        pass", "read = 1\n    return {}", "return {'x': 'a' * 1000000000}",
            "return {'x': list(range(1000000000))}", "return {'x': '%1000000000s' % 'x'}",
            "return {'x': (1).__class__}", "a = []\n    a.append(a)\n    return {'a': a}",
            "return {'x': [x for x in range(10000) for y in range(10000)]}",
            "s = 'a' * 90000\n    return {'x': [s + str(i) for i in range(1000)]}"]
        for body in bodies:
            with self.subTest(body=body), self.assertRaises(ContractError):
                Interpreter("def collect(read):\n    " + body + "\n", lambda query: []).run()

    def test_wrong_fixtures_types_unknown_reads_and_conflicting_modes_rejected(self):
        invalid = source()
        invalid["tests"][0]["expected_json"] = '{"counts": [3, 4], "ngons": 1}'
        with self.assertRaises(ContractError): source_checked(invalid)
        invalid = source()
        invalid["tests"][0]["reads"][0]["query"] = "delete"
        with self.assertRaises(ContractError): source_checked(invalid)
        invalid = source()
        invalid["tests"] = [invalid["tests"][0]] * 2
        with self.assertRaises(ContractError): source_checked(invalid)
        invalid = spec()
        invalid["collector_plan"] = {"version": PLAN_VERSION, "steps": [{"field": "counts", "query": "mesh_face_vertex_counts", "attribute": ""}]}
        with self.assertRaises(ContractError): spec_checked(invalid)

    def test_missing_mesh_data_is_error_not_an_empty_pass(self):
        cmds = Cmds()
        cmds.polyInfo = lambda *args, **kwargs: None
        with self.assertRaises(ContractError): SourceExecutor(cmds, source()).collect("|mesh")
        cmds = Cmds()
        cmds.nodeType = lambda target: "transform"
        with self.assertRaises(ContractError): SourceExecutor(cmds, source()).collect("|mesh")

    def test_stale_verification_cannot_be_used_after_source_change(self):
        generated_checked(package(), spec())
        altered = source()
        altered["code"] = altered["code"].replace(">= 5", "> 5")
        with self.assertRaises(ContractError): source_checked(altered)

    def test_extended_mode_rejects_unknown_read_query_statically(self):
        bad = {
            "version": "collector-python-2",
            "description": "未対応クエリを呼ぶ拡張コード",
            "fields": [{"name": "count", "label": "数", "type": "integer"}],
            "code": "def collect(read):\n    return {'count': len(read('mesh_materials'))}",
            "tests": [],
        }
        with self.assertRaises(ContractError) as ctx:
            source_checked(bad, allow_extended=True)
        self.assertIn("未対応の read() query です", str(ctx.exception))
        self.assertIn("cmds", str(ctx.exception))

        bad_kw = dict(bad, code="def collect(read):\n    return {'count': len(read(query='mesh_materials'))}")
        with self.assertRaises(ContractError) as ctx_kw:
            source_checked(bad_kw, allow_extended=True)
        self.assertIn("未対応の read() query です", str(ctx_kw.exception))

    def test_dynamic_unknown_read_query_reports_clear_error_at_runtime(self):
        bad_dynamic = {
            "version": "collector-python-2",
            "description": "動的未対応クエリを呼ぶ拡張コード",
            "fields": [{"name": "count", "label": "数", "type": "integer"}],
            "code": "def collect(read):\n    q = 'mesh_' + 'materials'\n    return {'count': len(read(q))}",
            "tests": [],
        }
        cmds = SimpleNamespace(nodeType=lambda _t: "mesh")
        with self.assertRaises(ContractError) as ctx:
            SourceExecutor(cmds, bad_dynamic).collect("|mesh")
        self.assertIn("未対応の読み取りqueryです", str(ctx.exception))
        self.assertNotIn("取得プラン", str(ctx.exception))

    def test_extended_mode_rejects_mismatched_rows_and_list_return_shapes(self):
        base = {
            "version": "collector-python-2",
            "description": "テクスチャ一覧",
            "fields": [{"name": "textures", "label": "テクスチャ", "type": "string_rows"}],
            "tests": [],
        }
        for bad_code in (
            "def collect(read):\n    return {'textures': [{'node': 'file1'} for _ in [1]]}",
            "def collect(read):\n    return {'textures': [('file1', 'a.png')]}",
            "def collect(read):\n    return {'textures': ['file1']}",
            "def collect(read):\n    return {'textures': {'file1': 'a.png'}}",
        ):
            with self.subTest(code=bad_code):
                with self.assertRaises(ContractError):
                    source_checked(dict(base, code=bad_code), allow_extended=True)

        valid_rows = dict(base, code="def collect(read):\n    return {'textures': [[n, 'a.png'] for n in cmds.ls(type='file')]}")
        source_checked(valid_rows, allow_extended=True)

        bad_list = {
            "version": "collector-python-2",
            "description": "名前一覧",
            "fields": [{"name": "names", "label": "名前", "type": "string_list"}],
            "code": "def collect(read):\n    return {'names': [['a', 'b']]}",
            "tests": [],
        }
        with self.assertRaises(ContractError):
            source_checked(bad_list, allow_extended=True)


if __name__ == "__main__":
    unittest.main()
