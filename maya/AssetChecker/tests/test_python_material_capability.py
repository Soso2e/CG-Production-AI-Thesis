import json
import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from python_validation.contracts import VERSION, spec_checked, snapshot_checked
from python_validation.engine import collect


class FakeCmds:
    def __init__(self):
        self.nodes = {
            "|A|A_shape": {"uuid": "u-a", "type": "mesh"},
            "|B|B_shape": {"uuid": "u-b", "type": "mesh"},
        }

    def getAttr(self, plug):
        if plug.endswith(".intermediateObject"):
            return False
        values = {
            "matA.base": 0.5,
            "matB.base": 0.5,
        }
        return values[plug]

    def ls(self, target=None, uuid=False, **kwargs):
        if uuid:
            return [self.nodes[target]["uuid"]]
        return []

    def nodeType(self, target):
        if target in self.nodes:
            return self.nodes[target]["type"]
        if target in {"matA", "matB"}:
            return "standardSurface"
        if target in {"sgA", "sgB"}:
            return "shadingEngine"
        raise KeyError(target)

    def listConnections(self, target, type=None, source=None, destination=None):
        if type == "shadingEngine":
            return {"|A|A_shape": ["sgA"], "|B|B_shape": ["sgB"]}.get(target, [])
        if target == "sgA.surfaceShader":
            return ["matA"]
        if target == "sgB.surfaceShader":
            return ["matB"]
        return []

    def listAttr(self, material, **kwargs):
        return ["base"]

    def connectionInfo(self, plug, isDestination=False):
        return False


class Query:
    def __init__(self):
        self.cmds = FakeCmds()

    def list_targets(self, scope, kind):
        return ["|A|A_shape", "|B|B_shape"]

    def get_metric(self, target, metric):
        if metric == "node_type":
            return "mesh"
        raise KeyError(metric)


class MaterialCapabilityTests(unittest.TestCase):
    def test_material_capability_collects_equivalent_signatures_with_distinct_nodes(self):
        spec = spec_checked({
            "name": "重複Material Node候補",
            "scope": "scene",
            "target": "mesh_shape",
            "requirements": ["nodes", "materials"],
            "rules": [{"id": "R1", "condition": "signatureが同じでMaterial Node名が異なる対象", "severity": "warning"}],
            "exceptions": "",
            "assumptions": "同一設定の候補を検出する",
        })
        snapshot = collect(Query(), spec)
        snapshot_checked(snapshot, spec)
        self.assertEqual(snapshot["version"], VERSION)
        a = snapshot["nodes"][0]["materials"][0]
        b = snapshot["nodes"][1]["materials"][0]
        self.assertNotEqual(a["material_node"], b["material_node"])
        self.assertEqual(a["signature"], b["signature"])
        self.assertEqual(json.loads(a["signature"])["base"], 0.5)


if __name__ == "__main__":
    unittest.main()
