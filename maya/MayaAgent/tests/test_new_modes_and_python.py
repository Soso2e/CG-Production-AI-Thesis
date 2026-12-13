"""調査モード・作業モードおよびPython限定実行の網羅的テスト。"""
from __future__ import annotations

import asyncio
import unittest
from unittest.mock import MagicMock

from MayaAgent.scripts.action_executor import ActionExecutor
from MayaAgent.scripts.action_types import (
    TypedAction, SetAttrAction, TransformAction, SelectAction,
    CreatePrimitiveAction, ConnectAction, DisconnectAction, DeleteAction,
    ActionPlan, RiskLevel, ActionClassifier
)
from MayaAgent.scripts.agent import MayaAIAgent, AgentResult
from MayaAgent.scripts.capabilities import CapabilityProvider
from MayaAgent.scripts.protocol import AgentError, SafetyError
from MayaAgent.scripts.router import IntentRouter, Route, select_capabilities_for_route
from MayaAgent.scripts.safe_python import SafePythonParser, SafePythonError


class MockCmds:
    """Maya cmds のオフラインモック。"""

    def __init__(self):
        self.objects = {
            "pCube1": {"type": "transform", "uuid": "uuid-cube-1", "ref": False, "locked": False},
            "pCube1.tx": 0.0,
            "pCube1.ty": 0.0,
            "pCube1.tz": 0.0,
            "pCube1.rx": 0.0,
            "pCube1.ry": 0.0,
            "pCube1.rz": 0.0,
            "pCube1.rotateX": 0.0,
            "pCube1.rotateY": 0.0,
            "pCube1.rotateZ": 0.0,
            "pCube1.translateX": 0.0,
            "pCube1.translateY": 0.0,
            "pCube1.translateZ": 0.0,
            "pCube2": {"type": "transform", "uuid": "uuid-cube-2", "ref": False, "locked": False},
            "pCube2.in": 0.0,
            "pRef": {"type": "transform", "uuid": "uuid-ref", "ref": True, "locked": False},
            "pLock": {"type": "transform", "uuid": "uuid-lock", "ref": False, "locked": True},
        }
        self.connections = {}
        self.selection = ["pCube1"]
        self.undo_chunks = []
        self.undo_history = []
        self.undo_state = True

    def objExists(self, name):
        clean_name = name.split(".")[0]
        if clean_name not in self.objects:
            return False
        if "." in name:
            return name in self.objects
        return True

    def ls(self, *args, **kwargs):
        if kwargs.get("selection"):
            return list(self.selection)
        if kwargs.get("uuid"):
            target = args[0] if args else ""
            info = self.objects.get(target)
            return [info["uuid"]] if isinstance(info, dict) and "uuid" in info else [None]
        return [args[0]] if args and self.objExists(args[0]) else []

    def getAttr(self, plug, **kwargs):
        if plug not in self.objects:
            raise RuntimeError(f"Attribute not found: {plug}")
        return self.objects[plug]

    def setAttr(self, plug, val, **kwargs):
        self.objects[plug] = val

    def select(self, nodes, **kwargs):
        if kwargs.get("clear"):
            self.selection = []
        else:
            self.selection = list(nodes)

    def move(self, x, y, z, *args, **kwargs):
        target = args[0] if args else self.selection[0]
        if kwargs.get("relative"):
            self.objects[f"{target}.tx"] = self.objects.get(f"{target}.tx", 0.0) + x
            self.objects[f"{target}.ty"] = self.objects.get(f"{target}.ty", 0.0) + y
            self.objects[f"{target}.tz"] = self.objects.get(f"{target}.tz", 0.0) + z
        else:
            self.objects[f"{target}.tx"] = float(x)
            self.objects[f"{target}.ty"] = float(y)
            self.objects[f"{target}.tz"] = float(z)

    def rotate(self, x, y, z, *args, **kwargs):
        target = args[0] if args else self.selection[0]
        self.objects[f"{target}.rx"] = float(x)
        self.objects[f"{target}.ry"] = float(y)
        self.objects[f"{target}.rz"] = float(z)

    def scale(self, x, y, z, *args, **kwargs):
        pass

    def polyCube(self, **kwargs):
        name = kwargs.get("name", "pCubeNew")
        self.objects[name] = {"type": "transform", "uuid": f"uuid-{name}", "ref": False, "locked": False}
        return [name, "polyCubeCreator"]

    def polySphere(self, **kwargs):
        name = kwargs.get("name", "pSphereNew")
        self.objects[name] = {"type": "transform", "uuid": f"uuid-{name}", "ref": False, "locked": False}
        return [name, "polySphereCreator"]

    def polyPlane(self, **kwargs):
        name = kwargs.get("name", "pPlaneNew")
        self.objects[name] = {"type": "transform", "uuid": f"uuid-{name}", "ref": False, "locked": False}
        return [name, "polyPlaneCreator"]

    def polyCylinder(self, **kwargs):
        name = kwargs.get("name", "pCylNew")
        self.objects[name] = {"type": "transform", "uuid": f"uuid-{name}", "ref": False, "locked": False}
        return [name, "polyCylCreator"]

    def group(self, **kwargs):
        name = kwargs.get("name", "groupNew")
        self.objects[name] = {"type": "transform", "uuid": f"uuid-{name}", "ref": False, "locked": False}
        return name

    def connectAttr(self, src, dst, **kwargs):
        self.connections[dst] = src

    def disconnectAttr(self, src, dst, **kwargs):
        if self.connections.get(dst) == src:
            del self.connections[dst]

    def delete(self, nodes):
        for n in nodes:
            if n in self.objects:
                del self.objects[n]

    def isConnected(self, src, dst):
        return self.connections.get(dst) == src

    def referenceQuery(self, node, **kwargs):
        info = self.objects.get(node)
        return info.get("ref", False) if isinstance(info, dict) else False

    def lockNode(self, node, **kwargs):
        info = self.objects.get(node)
        return [True] if isinstance(info, dict) and info.get("locked") else []

    def undoInfo(self, **kwargs):
        if kwargs.get("state") and kwargs.get("q"):
            return self.undo_state
        if kwargs.get("openChunk"):
            self.undo_chunks.append(kwargs.get("chunkName"))
            self.undo_history.append(kwargs.get("chunkName"))
        elif kwargs.get("closeChunk"):
            if self.undo_chunks:
                self.undo_chunks.pop()
        elif kwargs.get("undoName") and kwargs.get("q"):
            return self.undo_history[-1] if self.undo_history else ""

    def undo(self):
        if self.undo_history:
            self.undo_history.pop()


def make_dummy_capabilities(targets=None):
    if targets is None:
        targets = ["|mesh"]
    from sona_agent_core import InMemoryToolRegistry, MemoryAuditSink, ToolDefinition
    from MayaAgent.scripts.capabilities import read_definition
    from MayaAgent.scripts.skills import game_check_stages

    class DummyProvider:
        def __init__(self):
            self.registry = InMemoryToolRegistry()
            self.diagnostics = []
            def measured(n, r):
                return {'findings': [{'target': '|mesh', 'source': n, 'metric': 'validation_result',
                                       'value': 'ok', 'unit': None, 'conditions': {}, 'status': 'success',
                                       'request_id': r}], 'unchecked': []}
            for cap in ("asset.validate", "lod.analyze"):
                defn = read_definition(cap, "dummy", {}, {})
                self.registry.register(MagicMock(definition=defn), replace=True)
            self_cap = self
            async def call(name, args, request_id, timeout=30):
                call_id = request_id + "-call"
                if name == "scene.selection":
                    return {"targets": targets}, "exec-1", call_id
                elif name == "scene.inspect":
                    return {"nodes": [{"target": t, "type": "transform"} for t in targets]}, "exec-1", call_id
                return measured(name, call_id), "exec-1", call_id
            self.call = call
            self.describe = lambda name: None

    return DummyProvider()


class SafePythonTests(unittest.TestCase):
    """Python安全解析・限定実行のテスト。"""

    def test_allowed_cmds(self):
        code = "cmds.setAttr('pCube1.tx', 5.0)\ncmds.move(1, 2, 3, 'pCube1', relative=True)"
        actions = SafePythonParser.parse_to_actions(code)
        self.assertEqual(len(actions), 2)
        self.assertIsInstance(actions[0], SetAttrAction)
        self.assertEqual(actions[0].plug, "pCube1.tx")
        self.assertEqual(actions[0].value, 5.0)
        self.assertIsInstance(actions[1], TransformAction)
        self.assertEqual(actions[1].node, "pCube1")
        self.assertEqual(actions[1].values, (1.0, 2.0, 3.0))
        self.assertTrue(actions[1].relative)

    def test_unallowed_api(self):
        code = "cmds.file('test.mb', open=True)"
        with self.assertRaises(SafePythonError) as ctx:
            SafePythonParser.parse_to_actions(code)
        self.assertIn("許可されていないMaya API", str(ctx.exception))

    def test_import_forbidden(self):
        for bad in ("import os", "from sys import exit", "import maya.cmds as cmds"):
            with self.assertRaises(SafePythonError) as ctx:
                SafePythonParser.parse_to_actions(bad)
            self.assertIn("import文は禁止", str(ctx.exception))

    def test_forbidden_names_and_eval(self):
        for bad in ("eval('1+1')", "exec('x=1')", "open('passwords.txt')", "__import__('os')"):
            with self.assertRaises(SafePythonError):
                SafePythonParser.parse_to_actions(bad)

    def test_dunder_attribute_forbidden(self):
        code = "x = cmds.__class__"
        with self.assertRaises(SafePythonError):
            SafePythonParser.parse_to_actions(code)

    def test_loops_and_functions_forbidden(self):
        for bad in ("for i in range(10): pass", "def func(): pass", "while True: pass"):
            with self.assertRaises(SafePythonError):
                SafePythonParser.parse_to_actions(bad)

    def test_code_length_limit(self):
        long_code = "cmds.setAttr('a.b', 1)\n" * 600
        with self.assertRaises(SafePythonError) as ctx:
            SafePythonParser.parse_to_actions(long_code)
        self.assertIn("長すぎます", str(ctx.exception))


class RiskClassificationTests(unittest.TestCase):
    """Risk分類（LOW, MEDIUM, HIGH）のテスト。"""

    def test_low_risk(self):
        actions = [
            SetAttrAction("pCube1.tx", 1.0),
            TransformAction("pCube1", "move", (1, 0, 0), relative=True),
            SelectAction(["pCube1", "pCube2"])
        ]
        risk, side_effects = ActionClassifier.classify_plan(actions)
        self.assertEqual(risk, RiskLevel.LOW)

    def test_medium_risk_primitive_and_connection(self):
        plan1 = [CreatePrimitiveAction("cube", "myCube")]
        risk1, _ = ActionClassifier.classify_plan(plan1)
        self.assertEqual(risk1, RiskLevel.MEDIUM)

        plan2 = [ConnectAction("pCube1.tx", "pCube2.in")]
        risk2, _ = ActionClassifier.classify_plan(plan2)
        self.assertEqual(risk2, RiskLevel.MEDIUM)

    def test_medium_risk_too_many_nodes(self):
        # 6ノード（MAX_LOW_NODES=5を超える）
        actions = [SetAttrAction(f"node{i}.tx", 1.0) for i in range(6)]
        risk, _ = ActionClassifier.classify_plan(actions)
        self.assertEqual(risk, RiskLevel.MEDIUM)

    def test_high_risk_delete(self):
        actions = [DeleteAction(["pCube1"])]
        risk, _ = ActionClassifier.classify_plan(actions)
        self.assertEqual(risk, RiskLevel.HIGH)

    def test_high_risk_massive_changes(self):
        # 25ノード（MAX_MEDIUM_NODES=20を超える）
        actions = [SetAttrAction(f"node{i}.tx", 1.0) for i in range(25)]
        risk, _ = ActionClassifier.classify_plan(actions)
        self.assertEqual(risk, RiskLevel.HIGH)


class ResearchModeTests(unittest.TestCase):
    """調査モードのテスト。"""

    def test_action_intent_in_research_mode_redirects(self):
        caps = make_dummy_capabilities()
        agent = MayaAIAgent(caps, mode="research")
        result = agent.run("選択オブジェクトの回転値をリセットして")
        self.assertIn("調査モード（読み取り専用）", result.answer)
        self.assertIn("作業モード", result.answer)
        self.assertIn("action_requested_in_research_mode", result.unchecked)
        self.assertEqual(result.tool_calls, 0)

    def test_tool_selection_for_specific_lod_question(self):
        route = IntentRouter().route("LODの削減状況を調べて")
        self.assertEqual(route.primary, "lod")
        selected = select_capabilities_for_route(route, ["asset.validate", "lod.analyze"])
        self.assertEqual(selected, ("lod.analyze",))

    def test_tool_selection_for_lightweight_polygon_count_question(self):
        for prompt in ("ポリゴン数は？", "頂点数を確認して", "三角ポリゴン数はいくつ？"):
            route = IntentRouter().route(prompt)
            selected = select_capabilities_for_route(
                route,
                ["asset.validate", "lod.analyze"],
                request_text=prompt,
            )
            self.assertEqual(selected, ("lod.analyze",), msg=prompt)

    def test_tool_selection_keeps_asset_validate_for_game_check(self):
        prompt = "選択中のこのキャラクターをゲーム用にチェックして"
        route = IntentRouter().route(prompt)
        selected = select_capabilities_for_route(
            route,
            ["asset.validate", "lod.analyze"],
            request_text=prompt,
        )
        self.assertIn("asset.validate", selected)

    def test_evidence_zero_answer(self):
        caps = make_dummy_capabilities(targets=[])
        agent = MayaAIAgent(caps, mode="research")
        result = agent.run("シーンの品質をチェックして")
        self.assertTrue("未確認" in result.answer or "取得できませんでした" in result.answer or "evidence_zero" in result.unchecked)



class ActionModeTests(unittest.TestCase):
    """作業モードの実行・承認・検証・Undoテスト。"""

    def setUp(self):
        self.cmds = MockCmds()
        self.executor = ActionExecutor(self.cmds)

    def test_low_operation_auto_exec_on(self):
        caps = make_dummy_capabilities()
        # low risk action: rotate reset
        agent = MayaAIAgent(
            caps,
            mode="action",
            allow_auto_python=True,
            action_executor=self.executor,
            approve=lambda p, info: False  # 自動実行ならapproveは呼ばれないはず
        )
        result = agent.run("cmds.setAttr('pCube1.tx', 10.0)")
        self.assertEqual(result.status, "success")
        self.assertEqual(self.cmds.objects["pCube1.tx"], 10.0)

    def test_low_operation_auto_exec_off_requires_approval(self):
        caps = make_dummy_capabilities()
        approved_called = []
        agent = MayaAIAgent(
            caps,
            mode="action",
            allow_auto_python=False,  # OFFなので承認が必要
            action_executor=self.executor,
            approve=lambda p, info: approved_called.append(True) or True
        )
        result = agent.run("cmds.setAttr('pCube1.tx', 15.0)")
        self.assertEqual(result.status, "success")
        self.assertTrue(approved_called)
        self.assertEqual(self.cmds.objects["pCube1.tx"], 15.0)

    def test_approval_rejected_does_not_modify_scene(self):
        caps = make_dummy_capabilities()
        agent = MayaAIAgent(
            caps,
            mode="action",
            allow_auto_python=True,
            action_executor=self.executor,
            approve=lambda p, info: False  # 拒否
        )
        # Medium risk action: create primitive
        result = agent.run("cmds.polyCube(name='newCube')")
        self.assertEqual(result.status, "cancelled")
        self.assertNotIn("newCube", self.cmds.objects)

    def test_reference_node_blocked(self):
        caps = make_dummy_capabilities()
        agent = MayaAIAgent(
            caps,
            mode="action",
            allow_auto_python=True,
            action_executor=self.executor,
            approve=lambda p, info: True
        )
        result = agent.run("cmds.setAttr('pRef.tx', 10.0)")
        self.assertEqual(result.status, "failed")
        self.assertIn("参照ノードは変更できません", result.answer)

    def test_locked_node_blocked(self):
        caps = make_dummy_capabilities()
        agent = MayaAIAgent(
            caps,
            mode="action",
            allow_auto_python=True,
            action_executor=self.executor,
            approve=lambda p, info: True
        )
        result = agent.run("cmds.setAttr('pLock.tx', 10.0)")
        self.assertEqual(result.status, "failed")
        self.assertIn("ロックされたノードは変更できません", result.answer)

    def test_undo_restores_previous_action(self):
        caps = make_dummy_capabilities()
        agent = MayaAIAgent(
            caps,
            mode="action",
            allow_auto_python=True,
            action_executor=self.executor
        )
        result = agent.run("cmds.setAttr('pCube1.tx', 99.0)")
        self.assertEqual(result.status, "success")
        self.assertTrue(bool(self.executor.last_chunk))
        self.executor.undo_last()
        self.assertIsNone(self.executor.last_chunk)

    def test_scene_drift_invalidates_approval(self):
        # 承認後にUUIDやオブジェクトの状態が変更された場合
        plan = ActionPlan(goal="test", actions=[SetAttrAction("pCube1.tx", 20.0)])
        def approve_and_mutate(p, info):
            # 承認ダイアログ中に裏でシーンが変更されたシミュレーション
            self.cmds.objects["pCube1"]["uuid"] = "uuid-changed-externally"
            return True

        with self.assertRaises(SafetyError) as ctx:
            self.executor.execute_plan(plan, allow_auto_python=False, approve_callback=approve_and_mutate)
        self.assertIn("承認後にシーン状態が変更されました", str(ctx.exception))

    def test_preview_is_non_editing_and_execution_reuses_the_plan(self):
        approved = []
        agent = MayaAIAgent(
            make_dummy_capabilities(), mode="action", action_executor=self.executor,
            allow_auto_python=True, approve=lambda plan, info: approved.append(plan) or True,
        )
        question = "cmds.setAttr('pCube1.tx', 15)"
        preview = agent.run(question, preview=True)
        self.assertEqual("planned", preview.status)
        self.assertEqual(0.0, self.cmds.objects["pCube1.tx"])
        self.assertFalse(approved)
        result = agent.run(question, prepared=preview.prepared)
        self.assertEqual("success", result.status)
        self.assertIs(approved[0], preview.plan)
        self.assertEqual(15, self.cmds.objects["pCube1.tx"])

    def test_preview_rejects_attribute_drift_before_prompting(self):
        approved = []
        agent = MayaAIAgent(
            make_dummy_capabilities(), mode="action", action_executor=self.executor,
            approve=lambda *_: approved.append(True) or True,
        )
        question = "cmds.setAttr('pCube1.tx', 15)"
        preview = agent.run(question, preview=True)
        self.cmds.objects["pCube1.tx"] = 5
        result = agent.run(question, prepared=preview.prepared)
        self.assertEqual("failed", result.status)
        self.assertFalse(approved)
        self.assertEqual(5, self.cmds.objects["pCube1.tx"])

    def test_missing_explicit_transform_never_falls_back_to_selection(self):
        agent = MayaAIAgent(
            make_dummy_capabilities(), mode="action", action_executor=self.executor,
            allow_auto_python=True,
        )
        result = agent.run("cmds.move(10, 0, 0, 'doesNotExist')")
        self.assertEqual("failed", result.status)
        self.assertEqual(0.0, self.cmds.objects["pCube1.tx"])

    def test_numeric_move_is_not_parsed_as_reset(self):
        agent = MayaAIAgent(
            make_dummy_capabilities(["pCube1"]), mode="action", action_executor=self.executor,
            allow_auto_python=True,
        )
        result = agent.run("Xに10移動して")
        self.assertEqual(10, self.cmds.objects["pCube1.tx"])
        self.assertEqual("success", result.status)
        self.assertEqual((), result.unchecked)

    def test_stop_after_approval_prevents_edit(self):
        stopped = []
        result = self.executor.execute_plan(
            ActionPlan(goal="test", actions=[SetAttrAction("pCube1.tx", 10)]),
            approve_callback=lambda *_: stopped.append(True) or True,
            cancelled=lambda: bool(stopped),
        )
        self.assertFalse(result["executed"])
        self.assertEqual(0.0, self.cmds.objects["pCube1.tx"])

    def test_malicious_script_proposal_rejected(self):
        caps = make_dummy_capabilities()
        agent = MayaAIAgent(
            caps,
            mode="action",
            allow_auto_python=True,
            action_executor=self.executor
        )
        result = agent.run("import os; os.system('calc.exe')")
        self.assertEqual(result.status, "failed")
        self.assertIn("安全でないか未対応", result.answer)


if __name__ == "__main__":
    unittest.main()
