"""New collection algorithms can query raw Maya reads without adding a named query."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from python_validation.collector_source import SourceExecutor, source_checked
from python_validation.contracts import ContractError
from python_validation.read_facade import COMMANDS, MAX_UV_RANGE, catalog, execute, request_checked


def source():
    return {"version": "collector-python-1", "description": "移動距離の二乗を計算",
        "code": "def collect(read):\n    values = read('maya.getAttr', attribute='translate')[0]\n    return {'squared': sum(v * v for v in values)}\n",
        "fields": [{"name": "squared", "label": "移動距離の二乗", "type": "number"}],
        "tests": [{"name": name, "reads": [{"query": "maya.getAttr", "attribute": "translate", "value_json": json.dumps([value])}],
                   "expected_json": json.dumps({"squared": expected})}
                  for name, value, expected in (("原点", [0, 0, 0], 0), ("3-4-5", [3, 4, 0], 25))]}


class ReadFacadeTests(unittest.TestCase):
    def test_attribute_name_filter_accepts_string_not_boolean(self):
        request_checked("maya.listAttr", "", {"string": "translate.*", "keyable": True})
        with self.assertRaises(ContractError):
            request_checked("maya.listAttr", "", {"string": True})

    def test_new_extraction_algorithm_without_a_dedicated_query(self):
        class Cmds:
            def getAttr(self, plug):
                assert plug == "|target.translate"
                return [(3.0, 4.0, 0.0)]
        self.assertEqual(SourceExecutor(Cmds(), source()).collect("|target"), {"squared": 25.0})

    def test_query_mode_and_target_are_owned_by_host(self):
        calls = []
        class Cmds:
            def xform(self, target, **flags):
                calls.append((target, flags))
                return (1.0, 2.0, 3.0)
        result = execute(Cmds(), "|target", "maya.xform", "", {"translation": True, "worldSpace": True}, lambda items=0: None)
        self.assertEqual(result, [1.0, 2.0, 3.0])
        self.assertEqual(calls, [("|target", {"translation": True, "worldSpace": True, "query": True})])

    def test_mutation_flags_commands_target_escapes_and_short_flags_are_rejected(self):
        bad = [("maya.delete", "", {}), ("maya.file", "", {"save": True}), ("maya.xform", "", {"query": False}),
            ("maya.xform", "", {"q": False}), ("maya.xform", "", {"translation": [1, 2, 3]}),
            ("maya.xform", "", {"zeroTransformPivots": True}), ("maya.xform", "", {"edit": True}),
            ("maya.getAttr", "|other.translate", {}), ("maya.getAttr", "translate;evil", {}),
            ("maya.getAttr", "translate", {"time": 0}), ("maya.polyInfo", "f[*]", {}),
            ("maya.nodeType", "", {"inherited": 1})]
        for query, attr, flags in bad:
            with self.subTest(query=query, attr=attr, flags=flags), self.assertRaises(ContractError):
                request_checked(query, attr, flags)

    def test_generic_read_flags_are_replayed_by_synthetic_tests(self):
        value = source()
        value["code"] = "def collect(read):\n    return {'squared': len(read('maya.polyInfo', flags={'faceNormals': True}) or [])}\n"
        for test, raw in zip(value["tests"], ([], ["FACE 0: 0 0 1"])):
            test["reads"] = [{"query": "maya.polyInfo", "attribute": "", "flags_json": '{"faceNormals": true}', "value_json": json.dumps(raw)}]
            test["expected_json"] = json.dumps({"squared": len(raw)})
        source_checked(value)
        broken = deepcopy(value)
        broken["tests"][0]["reads"][0]["flags_json"] = '{"faceNormals": false}'
        with self.assertRaises(ContractError): source_checked(broken)

    def test_wrong_output_types_and_oversized_reads_fail(self):
        class Cmds:
            def getAttr(self, plug): return object()
        with self.assertRaises(ContractError): SourceExecutor(Cmds(), source()).collect("|target")
        class Cmds:
            def getAttr(self, plug): return [0] * 100001
        with self.assertRaises(ContractError): SourceExecutor(Cmds(), source()).collect("|target")

    def test_poly_edit_uv_enforces_query_mode_and_bounded_map_components(self):
        calls = []

        class Cmds:
            def polyEditUV(self, component, **flags):
                calls.append((component, flags))
                return [0.25, 0.5, 1.2, 0.75]

        result = execute(Cmds(), "|meshShape", "maya.polyEditUV", "map[0:1]", {"uValue": True}, lambda items=0: None)
        self.assertEqual(result, [0.25, 0.5, 1.2, 0.75])
        self.assertEqual(calls, [("|meshShape.map[0:1]", {"uValue": True, "query": True})])

        request_checked("maya.polyEditUV", "map[0]", {})
        request_checked("maya.polyEditUV", f"map[0:{MAX_UV_RANGE - 1}]", {"vValue": True})

        bad = [
            ("maya.polyEditUV", "", {}),
            ("maya.polyEditUV", "vtx[0]", {}),
            ("maya.polyEditUV", "map[*]", {}),
            ("maya.polyEditUV", "map[5:2]", {}),
            ("maya.polyEditUV", f"map[0:{MAX_UV_RANGE}]", {}),
            ("maya.polyEditUV", "map[0]", {"query": False}),
            ("maya.polyEditUV", "map[0]", {"relative": True}),
            ("maya.polyEditUV", "map[0]", {"uValue": 0.5}),
            ("maya.polyEditUV", "map[0]", {"uvSetName": "map1"}),
        ]
        for query, attr, flags in bad:
            with self.subTest(query=query, attr=attr, flags=flags), self.assertRaises(ContractError):
                request_checked(query, attr, flags)

    def test_catalog_includes_descriptions_for_all_commands(self):
        info = catalog()
        self.assertEqual(set(info), set(COMMANDS))
        for name, entry in info.items():
            self.assertIsInstance(entry.get("description"), str, name)
            self.assertTrue(entry["description"].strip(), name)
        self.assertIn("boundingBox2d", info["maya.polyEvaluate"]["description"])
        self.assertIn("map[start:end]", info["maya.polyEditUV"]["attribute"])

    def test_uv_range_and_coordinates_can_be_collected_by_source_executor(self):
        uv_source = {
            "version": "collector-python-1",
            "description": "UVの2D範囲と先頭UV座標を取得",
            "code": (
                "def collect(read):\n"
                "    bbox = read('maya.polyEvaluate', flags={'boundingBox2d': True, 'uvSetName': 'map1'})\n"
                "    coords = read('maya.polyEditUV', attribute='map[0:1]')\n"
                "    return {'u_max': float(bbox[0][1]), 'first_uv': [float(v) for v in coords]}\n"
            ),
            "fields": [
                {"name": "u_max", "label": "U最大値", "type": "number"},
                {"name": "first_uv", "label": "UV座標", "type": "number_list"},
            ],
            "tests": [
                {
                    "name": "範囲内",
                    "reads": [
                        {"query": "maya.polyEvaluate", "attribute": "", "flags_json": '{"boundingBox2d": true, "uvSetName": "map1"}', "value_json": "[[0.0, 1.0], [0.0, 1.0]]"},
                        {"query": "maya.polyEditUV", "attribute": "map[0:1]", "value_json": "[0.0, 0.0, 1.0, 1.0]"},
                    ],
                    "expected_json": '{"u_max": 1.0, "first_uv": [0.0, 0.0, 1.0, 1.0]}',
                },
                {
                    "name": "範囲外",
                    "reads": [
                        {"query": "maya.polyEvaluate", "attribute": "", "flags_json": '{"boundingBox2d": true, "uvSetName": "map1"}', "value_json": "[[0.0, 1.5], [0.0, 1.0]]"},
                        {"query": "maya.polyEditUV", "attribute": "map[0:1]", "value_json": "[0.0, 0.0, 1.5, 1.0]"},
                    ],
                    "expected_json": '{"u_max": 1.5, "first_uv": [0.0, 0.0, 1.5, 1.0]}',
                },
            ],
        }
        source_checked(uv_source)

        class Cmds:
            def polyEvaluate(self, target, **flags):
                assert target == "|meshShape" and flags == {"boundingBox2d": True, "uvSetName": "map1"}
                return ((0.0, 1.25), (0.0, 0.9))

            def polyEditUV(self, component, **flags):
                assert component == "|meshShape.map[0:1]" and flags == {"query": True}
                return [0.1, 0.2, 1.25, 0.9]

        self.assertEqual(
            SourceExecutor(Cmds(), uv_source).collect("|meshShape"),
            {"u_max": 1.25, "first_uv": [0.1, 0.2, 1.25, 0.9]},
        )

    def test_explicit_node_parameter_allows_chained_related_node_reads(self):
        chained_source = {
            "version": "collector-python-1",
            "description": "関連するskinClusterの最大影響数とファイルパスを取得",
            "code": (
                "def collect(read):\n"
                "    hist = read('maya.listHistory', flags={'pruneDagObjects': True}) or []\n"
                "    sc = [n for n in hist if read('maya.nodeType', node=n) == 'skinCluster'][0]\n"
                "    max_inf = read('maya.skinCluster', node=sc, flags={'maximumInfluences': True})\n"
                "    fps_unit = read('maya.currentUnit', flags={'time': True})\n"
                "    return {'max_inf': int(max_inf), 'unit': str(fps_unit)}\n"
            ),
            "fields": [
                {"name": "max_inf", "label": "最大影響数", "type": "integer"},
                {"name": "unit", "label": "時間単位", "type": "string"},
            ],
            "tests": [
                {
                    "name": "4本制限",
                    "reads": [
                        {"query": "maya.listHistory", "attribute": "", "flags_json": '{"pruneDagObjects": true}', "value_json": '["skinCluster1"]'},
                        {"query": "maya.nodeType", "attribute": "", "node": "skinCluster1", "value_json": '"skinCluster"'},
                        {"query": "maya.skinCluster", "attribute": "", "node": "skinCluster1", "flags_json": '{"maximumInfluences": true}', "value_json": "4"},
                        {"query": "maya.currentUnit", "attribute": "", "flags_json": '{"time": true}', "value_json": '"film"'},
                    ],
                    "expected_json": '{"max_inf": 4, "unit": "film"}',
                },
                {
                    "name": "8本制限",
                    "reads": [
                        {"query": "maya.listHistory", "attribute": "", "flags_json": '{"pruneDagObjects": true}', "value_json": '["skinCluster2"]'},
                        {"query": "maya.nodeType", "attribute": "", "node": "skinCluster2", "value_json": '"skinCluster"'},
                        {"query": "maya.skinCluster", "attribute": "", "node": "skinCluster2", "flags_json": '{"maximumInfluences": true}', "value_json": "8"},
                        {"query": "maya.currentUnit", "attribute": "", "flags_json": '{"time": true}', "value_json": '"ntsc"'},
                    ],
                    "expected_json": '{"max_inf": 8, "unit": "ntsc"}',
                },
            ],
        }
        source_checked(chained_source)

        class Cmds:
            def listHistory(self, target, **flags):
                assert target == "|meshShape" and flags == {"pruneDagObjects": True}
                return ["skinCluster1", "tweak1"]

            def nodeType(self, target, **flags):
                return "skinCluster" if target == "skinCluster1" else "tweak"

            def skinCluster(self, target, **flags):
                assert target == "skinCluster1" and flags == {"maximumInfluences": True, "query": True}
                return 4

            def currentUnit(self, **flags):
                assert flags == {"time": True, "query": True}
                return "film"

        self.assertEqual(
            SourceExecutor(Cmds(), chained_source).collect("|meshShape"),
            {"max_inf": 4, "unit": "film"},
        )

    def test_invalid_node_names_and_node_on_global_commands_are_rejected(self):
        bad = [
            ("maya.getAttr", "translate", {}, "bad;node"),
            ("maya.getAttr", "translate", {}, "node.attr"),
            ("maya.ls", "", {"type": "mesh"}, "|meshShape"),
            ("maya.currentUnit", "", {"time": True}, "|meshShape"),
            ("maya.file", "", {"sceneName": True}, "|meshShape"),
            ("maya.skinPercent", "bad", {}, "skinCluster1"),
        ]
        for query, attr, flags, node in bad:
            with self.subTest(query=query, attr=attr, flags=flags, node=node), self.assertRaises(ContractError):
                request_checked(query, attr, flags, node=node)

    def test_new_global_and_deformer_commands_execute_read_only(self):
        calls = []

        class Cmds:
            def ls(self, **flags):
                calls.append(("ls", flags))
                return ["skinCluster1"]

            def skinPercent(self, sc, vtx, **flags):
                calls.append(("skinPercent", sc, vtx, flags))
                return [0.5, 0.5]

            def listSets(self, **flags):
                calls.append(("listSets", flags))
                return ["initialShadingGroup"]

        self.assertEqual(execute(Cmds(), "|mesh", "maya.ls", "", {"type": "skinCluster"}, lambda i=0: None), ["skinCluster1"])
        self.assertEqual(execute(Cmds(), "|mesh", "maya.skinPercent", "vtx[0]", {"value": True}, lambda i=0: None, node="skinCluster1"), [0.5, 0.5])
        self.assertEqual(execute(Cmds(), "|mesh", "maya.listSets", "", {}, lambda i=0: None), ["initialShadingGroup"])
        self.assertEqual(calls, [
            ("ls", {"type": "skinCluster"}),
            ("skinPercent", "skinCluster1", "|mesh.vtx[0]", {"value": True, "query": True}),
            ("listSets", {"object": "|mesh"}),
        ])

    def test_extended_mode_reads_texture_existence_workspace_and_image_size(self):
        import struct
        import tempfile
        import zlib

        def make_png(w, h):
            def chunk(tag, data):
                return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
            ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
            return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IEND", b"")

        with tempfile.TemporaryDirectory() as tmp:
            tex_path = Path(tmp) / "sourceimages" / "albedo.png"
            tex_path.parent.mkdir(parents=True)
            tex_path.write_bytes(make_png(5120, 2048))

            ext_source = {
                "version": "collector-python-2",
                "description": "テクスチャの実在・プロジェクト内判定・画像解像度を取得",
                "code": (
                    "def collect(read):\n"
                    "    ws = os_path.normpath(cmds.workspace(query=True, rootDirectory=True))\n"
                    "    files = cmds.ls(type='file') or []\n"
                    "    missing = []\n"
                    "    outside = []\n"
                    "    oversized = []\n"
                    "    for f in files:\n"
                    "        p = cmds.getAttr(f'{f}.fileTextureName') or ''\n"
                    "        if not os_path.isfile(p):\n"
                    "            missing.append(f)\n"
                    "            continue\n"
                    "        if not os_path.normpath(p).lower().startswith(ws.lower()):\n"
                    "            outside.append(f)\n"
                    "        sz = image_size(p)\n"
                    "        if sz and max(sz[0], sz[1]) > 4096:\n"
                    "            oversized.append(f)\n"
                    "    return {'missing': missing, 'outside': outside, 'oversized': oversized}\n"
                ),
                "fields": [
                    {"name": "missing", "label": "リンク切れ", "type": "string_list"},
                    {"name": "outside", "label": "プロジェクト外", "type": "string_list"},
                    {"name": "oversized", "label": "4096超", "type": "string_list"},
                ],
                "tests": [],
            }
            with self.assertRaises(ContractError):
                source_checked(ext_source, allow_extended=False)
            source_checked(ext_source, allow_extended=True)

            class Cmds:
                def workspace(self, **flags):
                    assert flags.get("query") and flags.get("rootDirectory")
                    return tmp

                def ls(self, **flags):
                    return ["file1", "file2"]

                def getAttr(self, plug):
                    if plug == "file1.fileTextureName":
                        return str(tex_path)
                    return str(Path(tmp) / "missing.png")

            result = SourceExecutor(Cmds(), ext_source).collect("|meshShape")
            self.assertEqual(result, {
                "missing": ["file2"],
                "outside": [],
                "oversized": ["file1"],
            })

    def test_extended_mode_blocks_destructive_cmds_and_unsafe_syntax(self):
        class Cmds:
            def delete(self, *args):
                raise AssertionError("should not reach cmds.delete")

            def file(self, **flags):
                raise AssertionError("should not reach cmds.file(save=True)")

        for bad_code in (
            "def collect(read):\n    cmds.delete('|pCube1')\n    return {'x': 1}\n",
            "def collect(read):\n    cmds.file(save=True)\n    return {'x': 1}\n",
            "def collect(read):\n    cmds.xform('|pCube1', edit=True)\n    return {'x': 1}\n",
        ):
            src = {
                "version": "collector-python-2",
                "description": "危険操作テスト",
                "code": bad_code,
                "fields": [{"name": "x", "label": "X", "type": "integer"}],
                "tests": [],
            }
            with self.assertRaises(ContractError):
                SourceExecutor(Cmds(), src).collect("|pCube1")


if __name__ == "__main__":
    unittest.main()
