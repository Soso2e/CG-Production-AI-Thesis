"""node.type is the Maya nodeType; target names must not silently skip every node."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from python_validation.contracts import CAPABILITIES, ContractError, check_code, generated_checked

SPEC = {"name": "mesh", "scope": "scene", "target": "mesh_shape", "requirements": ["nodes"],
        "rules": [{"id": "R1", "condition": "any mesh", "severity": "fail"}],
        "exceptions": "", "assumptions": ""}


def code(body):
    return "def validate(snapshot, params):\n    for node in snapshot['nodes']:\n        " + body + \
        "\n            continue\n    return {'issues': []}\n"


class NodeTypeContractTests(unittest.TestCase):
    def test_comparison_with_target_name_is_rejected(self):
        for condition in ("if node.get('type') != 'mesh_shape':",
                          "if node['type'] not in ('mesh_shape', 'joint'):",
                          "if node.get('type') == 'mesh_transform':"):
            with self.subTest(condition=condition), self.assertRaisesRegex(ContractError, "node.type"):
                check_code(code(condition))

    def test_maya_node_type_is_accepted(self):
        check_code(code("if node.get('type') != 'mesh':"))

    def test_synthetic_test_cannot_invent_target_name_type(self):
        snapshot = {"version": "snapshot-python-2",
                    "nodes": [{"id": "n0", "uuid": "u", "name": "a", "path": "|a", "type": "mesh_shape"}]}
        generated = {"code": code("if node.get('type') != 'mesh':"),
                     "tests": [{"name": "t", "snapshot": snapshot, "expected": []}]}
        with self.assertRaisesRegex(ContractError, "nodeType"):
            generated_checked(generated, SPEC)

    def test_capability_documents_values(self):
        self.assertIn("'mesh'", CAPABILITIES["nodes"])


if __name__ == "__main__":
    unittest.main()
