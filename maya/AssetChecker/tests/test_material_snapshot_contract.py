"""Regression for the read-only subset required by PR #55."""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from python_validation.contracts import ContractError, spec_checked, snapshot_checked
from python_validation.engine import collect
from test_python_material_capability import Query


def spec():
    return dict(name="Material", scope="scene", target="mesh_shape",
                requirements=["nodes", "materials"],
                rules=[dict(id="R1", condition="equivalent", severity="warning")],
                exceptions="", assumptions="")


class SnapshotContractTests(unittest.TestCase):
    def test_no_generated_code_or_unknown_requirement(self):
        for change in ({"code": "print('bad')"}, {"requirements": ["nodes", "python"]},
                       {"target": "joint"}):
            data = spec()
            data.update(change)
            with self.assertRaises(ContractError):
                spec_checked(data)

    def test_intermediate_mesh_excluded(self):
        query = Query()
        old = query.cmds.getAttr
        query.cmds.getAttr = lambda plug: True if plug == "|A|A_shape.intermediateObject" else old(plug)
        result = collect(query, spec())
        self.assertEqual([n["path"] for n in result["nodes"]], ["|B|B_shape"])

    def test_connected_attributes_excluded_from_signature(self):
        query = Query()
        query.cmds.connectionInfo = lambda *args, **kwargs: True
        result = collect(query, spec())
        self.assertEqual(result["nodes"][0]["materials"][0]["signature"], "{}")

    def test_snapshot_rejects_duplicate_ids_and_extra_data(self):
        data = collect(Query(), spec())
        bad = copy.deepcopy(data)
        bad["nodes"][1]["id"] = bad["nodes"][0]["id"]
        with self.assertRaises(ContractError):
            snapshot_checked(bad, spec())
        bad = copy.deepcopy(data)
        bad["nodes"][0]["secret"] = "unrequested"
        with self.assertRaises(ContractError):
            snapshot_checked(bad, spec())

    def test_missing_identity_is_error(self):
        query = Query()
        query.cmds.ls = lambda *args, **kwargs: []
        with self.assertRaises(ContractError):
            collect(query, spec())
