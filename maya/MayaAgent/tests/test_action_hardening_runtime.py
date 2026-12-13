"""Run under mayapy: ActionExecutorのリグ・参照・一括操作・事後検証・Undoを検証。"""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
try:
    import maya.standalone
    from maya import cmds
    MAYA = True
except ImportError:
    MAYA = False

from MayaAgent.scripts.action_executor import ActionExecutor
from MayaAgent.scripts.agent import MayaAIAgent
from MayaAgent.scripts.host import action_selection, inspect_transform_channels
from MayaAgent.scripts.action_types import (
    ActionPlan,
    ConnectAction,
    CreatePrimitiveAction,
    DeleteAction,
    DisconnectAction,
    RiskLevel,
    SelectAction,
    SetAttrAction,
    TransformAction,
)
from MayaAgent.scripts.protocol import SafetyError


@unittest.skipUnless(MAYA, "requires mayapy")
class ActionHardeningRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            maya.standalone.initialize(name="python")
        except RuntimeError:
            pass

    def setUp(self):
        cmds.file(new=True, force=True)
        cmds.undoInfo(state=True)
        self.executor = ActionExecutor(cmds=cmds, dispatcher=lambda fn: fn())

    def test_transform_relative_and_absolute_verification_and_undo(self):
        cube = cmds.polyCube(name="moveCube")[0]
        cmds.setAttr(f"{cube}.tx", 2.0)
        cmds.setAttr(f"{cube}.sx", 2.0)

        move_plan = ActionPlan(
            goal="Xに3移動",
            actions=[TransformAction(node=cube, transform_type="move", values=(3.0, 0.0, 0.0), relative=True)],
        )
        move_res = self.executor.execute_plan(move_plan, approve_callback=lambda p, i: True)
        self.assertTrue(move_res["executed"])
        self.assertTrue(move_res["verification_passed"])
        self.assertAlmostEqual(cmds.getAttr(f"{cube}.tx"), 5.0, places=4)

        self.executor.undo_last()
        self.assertAlmostEqual(cmds.getAttr(f"{cube}.tx"), 2.0, places=4)

        scale_plan = ActionPlan(
            goal="Xを0.5倍スケール",
            actions=[TransformAction(node=cube, transform_type="scale", values=(0.5, 1.0, 1.0), relative=True)],
        )
        scale_res = self.executor.execute_plan(scale_plan, approve_callback=lambda p, i: True)
        self.assertTrue(scale_res["verification_passed"])
        self.assertAlmostEqual(cmds.getAttr(f"{cube}.sx"), 1.0, places=4)

        rot_plan = ActionPlan(
            goal="Y回転を45度に絶対設定",
            actions=[TransformAction(node=cube, transform_type="rotate", values=(0.0, 45.0, 0.0), relative=False)],
        )
        rot_res = self.executor.execute_plan(rot_plan, approve_callback=lambda p, i: True)
        self.assertTrue(rot_res["verification_passed"])
        self.assertAlmostEqual(cmds.getAttr(f"{cube}.ry"), 45.0, places=4)

    def test_rig_locked_and_connected_plugs_blocked_before_edit(self):
        driver = cmds.polyCube(name="rigDriver")[0]
        joint = cmds.joint(name="rigJoint")
        cmds.connectAttr(f"{driver}.tx", f"{joint}.tx")
        cmds.setAttr(f"{joint}.ry", lock=True)

        # リグ等で入力接続されているTransform属性は事前検証でブロック
        connected_plan = ActionPlan(
            goal="接続済みtxを移動",
            actions=[TransformAction(node=joint, transform_type="move", values=(1.0, 0.0, 0.0), relative=True)],
        )
        with self.assertRaises(SafetyError):
            self.executor.execute_plan(connected_plan, approve_callback=lambda p, i: True)
        self.assertAlmostEqual(cmds.getAttr(f"{joint}.tx"), 0.0, places=4)

        # ロックされた回転属性も事前検証でブロック
        locked_plan = ActionPlan(
            goal="ロック済みryをリセット",
            actions=[SetAttrAction(plug=f"{joint}.ry", value=0.0)],
        )
        with self.assertRaises(SafetyError):
            self.executor.execute_plan(locked_plan, approve_callback=lambda p, i: True)

    def test_reference_node_blocked_even_in_multi_selection(self):
        local_cube = cmds.polyCube(name="localCube")[0]
        with tempfile.TemporaryDirectory() as tmp:
            src = cmds.polyCube(name="refSrc")[0]
            cmds.select(src, replace=True)
            path = str(Path(tmp) / "ref_asset.ma")
            cmds.file(path, force=True, type="mayaAscii", exportSelected=True)
            cmds.file(new=True, force=True)
            local_cube = cmds.polyCube(name="localCube")[0]
            cmds.file(path, reference=True, namespace="char")

            plan = ActionPlan(
                goal="複数対象を移動",
                actions=[
                    SetAttrAction(plug=f"{local_cube}.tx", value=10.0),
                    SetAttrAction(plug="char:refSrc.tx", value=10.0),
                ],
            )
            with self.assertRaises(SafetyError):
                self.executor.execute_plan(plan, approve_callback=lambda p, i: True)
            # 1件目のローカルノードも一切変更されていないこと
            self.assertAlmostEqual(cmds.getAttr(f"{local_cube}.tx"), 0.0, places=4)

    def test_large_batch_from_selection_requires_approval_and_supports_undo(self):
        nodes = [cmds.createNode("transform", name=f"batchNode_{i}") for i in range(100)]
        cmds.select(nodes, replace=True)
        expected = []
        decisions = iter([False, True])

        def approve(plan, info):
            expected.append((plan.risk, len(info["target_nodes"])))
            return next(decisions)

        class Capabilities:
            diagnostics = ()

        agent = MayaAIAgent(Capabilities(), mode="action", action_executor=self.executor)
        plan = ActionPlan("Xに1移動して", agent._rule_based_parse("Xに1移動して", action_selection()))
        rejected = self.executor.execute_plan(plan, allow_auto_python=True, approve_callback=approve)
        self.assertEqual("cancelled", rejected["status"])
        self.assertTrue(all(cmds.getAttr(f"{node}.tx") == 0 for node in nodes))
        executed = self.executor.execute_plan(plan, allow_auto_python=True, approve_callback=approve)
        self.assertEqual("success", executed["status"])
        self.assertEqual([(RiskLevel.HIGH, 100)] * 2, expected)
        self.assertTrue(all(cmds.getAttr(f"{node}.tx") == 1 for node in nodes))
        self.executor.undo_last()
        self.assertTrue(all(cmds.getAttr(f"{node}.tx") == 0 for node in nodes))

    def test_local_reset_skips_locked_and_driven_axes_only(self):
        node = cmds.createNode("transform", name="rigControl")
        driver = cmds.createNode("transform")
        cmds.setAttr(driver + ".rx", 15)
        cmds.connectAttr(driver + ".rx", node + ".rx")
        cmds.setAttr(node + ".ry", 20)
        cmds.setAttr(node + ".rz", 30)
        cmds.setAttr(node + ".rz", lock=True)
        plan = ActionPlan("回転リセット", [
            TransformAction(node, "rotate", (0, 0, 0), local_channels=True),
        ])
        prepared = self.executor.prepare_plan(plan)
        self.assertEqual(RiskLevel.MEDIUM, plan.risk)
        self.assertEqual({node + ".rx", node + ".rz"}, set(prepared.skipped_axes))
        observed = inspect_transform_channels([node], "rotate")["nodes"][0]["channels"]
        self.assertEqual({"value": 20, "blocked_by": None}, observed["ry"])
        self.assertEqual(prepared.skipped_axes[node + ".rx"], observed["rx"]["blocked_by"])
        self.assertEqual(prepared.skipped_axes[node + ".rz"], observed["rz"]["blocked_by"])
        self.assertEqual(20, cmds.getAttr(node + ".ry"))
        self.assertEqual(
            "cancelled", self.executor.execute_plan(plan, allow_auto_python=True, approve_callback=lambda p, i: False)["status"]
        )
        approvals = []
        result = self.executor.execute_plan(
            plan, prepared=prepared, allow_auto_python=True,
            approve_callback=lambda p, info: approvals.append(info) or True,
        )
        self.assertEqual(prepared.skipped_axes, approvals[0]["skipped_axes"])
        self.assertEqual("warning", result["status"])
        self.assertTrue(result["verification_passed"])
        for attr, expected in (("rx", 15), ("ry", 0), ("rz", 30)):
            self.assertAlmostEqual(expected, cmds.getAttr(node + "." + attr))
        self.executor.undo_last()
        self.assertEqual(20, cmds.getAttr(node + ".ry"))

        cmds.setAttr(node + ".rz", lock=False)
        with self.assertRaisesRegex(SafetyError, "プレビュー後"):
            self.executor.execute_plan(plan, prepared=prepared, approve_callback=lambda p, i: self.fail())

        cmds.setAttr(node + ".rz", lock=True)
        cmds.setAttr(node + ".ry", lock=True)
        with self.assertRaisesRegex(SafetyError, "編集できるTransform属性がありません"):
            self.executor.execute_plan(plan, allow_auto_python=True, approve_callback=lambda p, i: self.fail())

    def test_partial_failure_rolls_back_all_prior_actions_in_chunk(self):
        c1 = cmds.polyCube(name="c1")[0]
        c2 = cmds.polyCube(name="c2")[0]
        plan = ActionPlan(
            goal="2つ目を意図的に失敗させる",
            actions=[
                SetAttrAction(plug=f"{c1}.tx", value=9.0),
                SetAttrAction(plug=f"{c2}.tx", value=5.0),
            ],
        )
        prepared = self.executor.prepare_plan(plan)
        # 承認後に2つ目のプラグだけ削除/不正化するのではなく、実行中に失敗するケースを検証
        original_exec = self.executor._execute_single_action
        calls = [0]

        def failing_exec(act, **kwargs):
            calls[0] += 1
            if calls[0] == 2:
                raise RuntimeError("simulated mid-batch failure")
            return original_exec(act, **kwargs)

        self.executor._execute_single_action = failing_exec
        try:
            with self.assertRaises(RuntimeError):
                self.executor.execute_plan(plan, prepared=prepared, approve_callback=lambda p, i: True)
        finally:
            self.executor._execute_single_action = original_exec

        # 1つ目の変更もロールバックされて0.0に戻っていること
        self.assertAlmostEqual(cmds.getAttr(f"{c1}.tx"), 0.0, places=4)
        self.assertAlmostEqual(cmds.getAttr(f"{c2}.tx"), 0.0, places=4)

    def test_connect_disconnect_create_select_delete_verified_and_undoable(self):
        a = cmds.polyCube(name="nodeA")[0]
        b = cmds.polyCube(name="nodeB")[0]
        conn_plan = ActionPlan(goal="接続", actions=[ConnectAction(f"{a}.tx", f"{b}.tx")])
        res = self.executor.execute_plan(conn_plan, approve_callback=lambda p, i: True)
        self.assertTrue(res["verification_passed"])
        self.assertTrue(cmds.isConnected(f"{a}.tx", f"{b}.tx"))

        # 既存接続の上書き接続は事前検証でブロック
        c = cmds.polyCube(name="nodeC")[0]
        with self.assertRaises(SafetyError):
            self.executor.execute_plan(
                ActionPlan(goal="上書き接続", actions=[ConnectAction(f"{c}.tx", f"{b}.tx")]),
                approve_callback=lambda p, i: True,
            )

        disc_plan = ActionPlan(goal="切断", actions=[DisconnectAction(f"{a}.tx", f"{b}.tx")])
        disc_res = self.executor.execute_plan(disc_plan, approve_callback=lambda p, i: True)
        self.assertTrue(disc_res["verification_passed"])
        self.assertFalse(cmds.isConnected(f"{a}.tx", f"{b}.tx"))

        create_plan = ActionPlan(goal="作成", actions=[CreatePrimitiveAction("cube", "newCube")])
        create_res = self.executor.execute_plan(create_plan, approve_callback=lambda p, i: True)
        self.assertTrue(create_res["verification_passed"])
        self.assertTrue(cmds.objExists("newCube"))
        self.executor.undo_last()
        self.assertFalse(cmds.objExists("newCube"))

        sel_plan = ActionPlan(goal="選択", actions=[SelectAction([a, b])])
        sel_res = self.executor.execute_plan(sel_plan, approve_callback=lambda p, i: True)
        self.assertTrue(sel_res["verification_passed"])

        del_plan = ActionPlan(goal="削除", actions=[DeleteAction([c])])
        del_res = self.executor.execute_plan(del_plan, approve_callback=lambda p, i: True)
        self.assertEqual(del_res["risk"], RiskLevel.HIGH.value)
        self.assertTrue(del_res["verification_passed"])
        self.assertFalse(cmds.objExists(c))
        self.executor.undo_last()
        self.assertTrue(cmds.objExists(c))


if __name__ == "__main__":
    unittest.main()
