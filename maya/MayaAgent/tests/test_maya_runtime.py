"""Run under mayapy: real Maya DG, undo and callback acceptance (isolated scene)."""
from pathlib import Path
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
try:
    import maya.standalone
    from maya import cmds
    MAYA = True
except ImportError:
    MAYA = False

from MayaAgent.scripts.maya_backend import MayaBackend
from MayaAgent.scripts.protocol import SafetyError


@unittest.skipUnless(MAYA, "requires mayapy")
class MayaRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            maya.standalone.initialize(name="python")
        except RuntimeError:
            pass

    def setUp(self):
        cmds.file(new=True, force=True)
        cmds.undoInfo(state=True)
        self.backend = MayaBackend()

    def test_creation_selection_inspect_verify_and_undo(self):
        result = self.backend.call("create_primitive", {"kind": "cube", "name": "agentCube"})
        self.assertEqual(result["created"], "|agentCube")
        self.assertTrue(self.backend.call("verify_changes", {})["passed"])
        self.assertEqual(self.backend.call("mesh", {"node": "agentCube"})["meshes"][0]["vertices"], 8)
        self.assertEqual(self.backend.call("inspect_node", {"node": "agentCube"})["type"], "transform")
        self.backend.undo_last()
        self.assertFalse(cmds.objExists("agentCube"))

    def test_attribute_optimistic_guard_and_verification(self):
        cmds.polyCube(name="cube")
        self.backend.call("set_attribute", {"plug": "cube.tx", "expected": 0, "value": 3})
        self.assertTrue(self.backend.call("verify_changes", {})["passed"])
        cmds.setAttr("cube.tx", 5)
        self.assertFalse(self.backend.call("verify_changes", {})["passed"])
        with self.assertRaises(SafetyError):
            self.backend.call("set_attribute", {"plug": "cube.tx", "expected": 3, "value": 7})
        self.assertEqual(cmds.getAttr("cube.tx"), 5)

    def test_locked_connected_and_reference_edit_guards(self):
        cmds.polyCube(name="cube")
        cmds.setAttr("cube.tx", lock=True)
        with self.assertRaises(SafetyError):
            self.backend.call("set_attribute", {"plug": "cube.tx", "expected": 0, "value": 2})
        cmds.setAttr("cube.tx", lock=False)
        cmds.polyCube(name="driver")
        cmds.connectAttr("driver.tx", "cube.tx")
        with self.assertRaises(SafetyError):
            self.backend.call("set_attribute", {"plug": "cube.tx", "expected": 0, "value": 2})

    def test_connection_queries_and_no_overwrite(self):
        cmds.polyCube(name="driver")
        cmds.polyCube(name="target")
        args = {"source": "driver.tx", "destination": "target.tx"}
        self.backend.call("connect", args)
        self.assertTrue(self.backend.call("verify_changes", {})["passed"])
        self.assertEqual(self.backend.call("connections", {"target": "target"})["total"], 1)
        with self.assertRaises(SafetyError):
            self.backend.call("connect", args)
        self.backend.call("disconnect", args)
        self.assertTrue(self.backend.call("verify_changes", {})["passed"])

    def test_failed_chunk_rolls_back_and_empty_failure_preserves_user_edit(self):
        cmds.polyCube(name="userCube")
        with self.assertRaises(RuntimeError):
            with self.backend.transaction():
                cmds.polyCube(name="temporaryCube")
                raise RuntimeError("intentional")
        self.assertFalse(cmds.objExists("temporaryCube"))
        self.assertTrue(cmds.objExists("userCube"))
        with self.assertRaises(RuntimeError):
            with self.backend.transaction():
                raise RuntimeError("empty failure")
        self.assertTrue(cmds.objExists("userCube"))

    def test_undo_refuses_to_undo_user_action(self):
        self.backend.call("create_primitive", {"kind": "cube", "name": "agentCube"})
        cmds.polyCube(name="userCube")
        with self.assertRaises(SafetyError):
            self.backend.undo_last()
        self.assertTrue(cmds.objExists("userCube"))

    def test_undo_disabled_blocks_edit(self):
        cmds.undoInfo(state=False)
        with self.assertRaises(SafetyError):
            self.backend.call("create_primitive", {"kind": "cube", "name": "agentCube"})
        self.assertFalse(cmds.objExists("agentCube"))

    def test_python_mel_outputs_and_postconditions(self):
        self.backend.call("execute_python", {"code": "cmds.polyCube(name='pythonCube'); result = 42",
                                              "checks": [{"kind": "exists", "node": "pythonCube", "value": True}]})
        self.backend.call("execute_mel", {"code": 'setAttr "pythonCube.tx" 4;',
                                           "checks": [{"kind": "attribute", "plug": "pythonCube.tx", "value": 4}]})
        self.assertTrue(self.backend.call("verify_changes", {})["passed"])

    def test_bounded_scene_selection_hierarchy_attributes_animation(self):
        cmds.polyCube(name="cube")
        cmds.group("cube", name="rig")
        self.assertEqual(self.backend.call("hierarchy", {"node": "rig"})["children"]["total"], 1)
        self.assertEqual(len(self.backend.call("attributes", {"node": "cube", "limit": 2})["items"]), 2)
        self.assertEqual(self.backend.call("get_attribute", {"plug": "cube.tx"})["value"], 0)
        cmds.setKeyframe("cube.tx", time=1, value=0)
        cmds.setKeyframe("cube.tx", time=10, value=5)
        self.assertEqual(self.backend.call("animation", {"plug": "cube.tx", "start": 0, "end": 20})["count"], 2)
        self.assertEqual(self.backend.call("scene", {})["maya"], "2026")
        self.backend.call("select", {"nodes": ["cube"]})
        self.assertEqual(self.backend.call("selection", {})["items"], ["|rig|cube"])
        self.assertTrue(self.backend.call("verify_changes", {})["passed"])
        self.backend.call("history", {"node": "cube"})

    def test_callback_lifecycle_and_error_capture(self):
        self.backend.install_callbacks()
        count = len(self.backend.callbacks)
        self.backend.install_callbacks()
        self.assertEqual(len(self.backend.callbacks), count)
        cmds.warning("agent runtime test warning")
        self.assertIn("agent runtime test warning", str(self.backend.call("errors", {})))
        cmds.file(new=True, force=True)
        self.assertEqual(self.backend.epoch, 1)
        self.backend.close()
        self.assertEqual(self.backend.callbacks, [])

    def test_worker_thread_denied(self):
        errors = []
        def invoke():
            try:
                self.backend.call("scene", {})
            except Exception as exc:
                errors.append(exc)
        thread = threading.Thread(target=invoke)
        thread.start()
        thread.join()
        self.assertIsInstance(errors[0], SafetyError)

    def test_reference_node_cannot_be_edited(self):
        with tempfile.TemporaryDirectory() as tmp:
            cmds.polyCube(name="sourceCube")
            path = str(Path(tmp) / "reference.ma")
            cmds.file(path, force=True, type="mayaAscii", exportSelected=True)
            cmds.file(new=True, force=True)
            cmds.file(path, reference=True, namespace="ref")
            with self.assertRaises(SafetyError):
                self.backend.call("set_attribute", {"plug": "ref:sourceCube.tx", "value": 2, "expected": 0})
            self.assertEqual(cmds.getAttr("ref:sourceCube.tx"), 0)

    def test_failed_approved_code_is_fatal_and_rolls_back(self):
        from MayaAgent.scripts.protocol import FatalSafetyError
        with self.assertRaises(FatalSafetyError):
            self.backend.call("execute_python", {
                "code": "cmds.polyCube(name='badCube'); raise SystemExit('test')",
                "checks": [{"kind": "exists", "node": "badCube", "value": True}]})
        self.assertFalse(cmds.objExists("badCube"))
