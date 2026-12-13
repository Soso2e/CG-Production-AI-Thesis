"""Tests for built-in scene readers, improved routing, and autonomous read-only research loop."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from MayaAgent.scripts.agent import MayaAIAgent
from MayaAgent.scripts.capabilities import CapabilityProvider
from MayaAgent.scripts.router import IntentRouter
from MayaAgent.scripts.scene_readers import default_scene_readers


class _RichFakeCmds:
    """Fake Maya cmds supporting scene info, visibility, lights, attributes, connections, and animation."""

    def __init__(self):
        self.selection = ["|keyLight"]
        self._transforms = ["|persp", "|pCube1", "|hidden_prop", "|keyLight"]
        self._visible_transforms = {"|persp", "|pCube1", "|keyLight"}
        self._types = {
            "|persp": "transform",
            "|persp|perspShape": "camera",
            "|pCube1": "transform",
            "|pCube1|pCubeShape1": "mesh",
            "|hidden_prop": "transform",
            "|hidden_prop|hidden_propShape": "mesh",
            "|keyLight": "transform",
            "|keyLight|keyLightShape": "directionalLight",
            "lambert1": "lambert",
            "pCube1_rotateY": "animCurveTA",
        }
        self._shapes = {
            "|persp": ["|persp|perspShape"],
            "|pCube1": ["|pCube1|pCubeShape1"],
            "|hidden_prop": ["|hidden_prop|hidden_propShape"],
            "|keyLight": ["|keyLight|keyLightShape"],
        }
        self._parents = {
            "|keyLight|keyLightShape": ["|keyLight"],
            "|pCube1|pCubeShape1": ["|pCube1"],
        }
        self._attrs = {
            "|keyLight|keyLightShape.intensity": ("float", 2.5, False),
            "|keyLight.visibility": ("bool", True, False),
            "|hidden_prop.visibility": ("bool", False, False),
            "|pCube1.rotateY": ("doubleAngle", 45.0, False),
        }
        self._connections_in = {
            "|pCube1.rotateY": ["|pCube1.rotateY", "pCube1_rotateY.output"],
            "|pCube1|pCubeShape1": ["|pCube1|pCubeShape1.instObjGroups[0]", "initialShadingGroup.dagSetMembers[0]"],
        }
        self._connections_out = {
            "|pCube1|pCubeShape1": ["|pCube1|pCubeShape1.instObjGroups[0]", "initialShadingGroup.dagSetMembers[0]"],
        }

    def file(self, **kwargs):
        if kwargs.get("sceneName"):
            return "/projects/demo/hero_scene.ma"
        if kwargs.get("modified"):
            return True
        return ""

    def about(self, **kwargs):
        return "2026"

    def currentTime(self, **kwargs):
        return 12.0

    def playbackOptions(self, **kwargs):
        if kwargs.get("minTime") or kwargs.get("animationStartTime"):
            return 1.0
        return 120.0

    def currentUnit(self, **kwargs):
        if kwargs.get("linear"):
            return "cm"
        return "ntsc"

    def objExists(self, name):
        if "." in name:
            return name in self._attrs
        return name in self._types

    def ls(self, *args, **kwargs):
        if kwargs.get("selection"):
            return list(self.selection)
        if kwargs.get("uuid"):
            return [f"uuid-{args[0]}"]
        if args and args[0] != "*":
            target = args[0]
            if target in self._types:
                return [target]
            if f"|{target}" in self._types:
                return [f"|{target}"]
            return []
        if kwargs.get("transforms"):
            if kwargs.get("visible"):
                return [n for n in self._transforms if n in self._visible_transforms]
            return list(self._transforms)
        want_type = kwargs.get("type")
        nodes = list(self._types.keys())
        if want_type:
            nodes = [n for n in nodes if self._types[n] == want_type]
        if kwargs.get("visible"):
            nodes = [n for n in nodes if n in self._visible_transforms]
        return nodes

    def nodeType(self, node):
        return self._types[node]

    def listRelatives(self, node, **kwargs):
        if kwargs.get("allParents"):
            return list(self._parents.get(node, ()))
        if kwargs.get("shapes"):
            shapes = list(self._shapes.get(node, ()))
            want_type = kwargs.get("type")
            if want_type:
                shapes = [s for s in shapes if self._types.get(s) == want_type]
            return shapes
        return []

    def camera(self, shape, **kwargs):
        return shape == "|persp|perspShape"

    def referenceQuery(self, node, **kwargs):
        return False

    def lockNode(self, node, **kwargs):
        return [False]

    def listAttr(self, node, **kwargs):
        return ["translateX", "translateY", "translateZ", "rotateX", "rotateY", "rotateZ", "visibility"]

    def attributeQuery(self, attr, **kwargs):
        return False

    def getAttr(self, plug, **kwargs):
        attr_type, value, locked = self._attrs[plug]
        if kwargs.get("type"):
            return attr_type
        if kwargs.get("lock"):
            return locked
        return value

    def listConnections(self, target, **kwargs):
        if kwargs.get("source") and not kwargs.get("destination"):
            raw = list(self._connections_in.get(target, ()))
            if not kwargs.get("connections"):
                return raw[1::2]
            return raw
        if kwargs.get("destination") and not kwargs.get("source"):
            return list(self._connections_out.get(target, ()))
        return []

    def listHistory(self, node, **kwargs):
        return ["polyCube1"]

    def keyframe(self, plug, **kwargs):
        if kwargs.get("keyframeCount"):
            return 2
        if kwargs.get("timeChange"):
            return [1.0, 24.0]
        if kwargs.get("valueChange"):
            return [0.0, 90.0]
        return []

    def polyEvaluate(self, shape, **kwargs):
        if kwargs.get("vertex"):
            return 8
        if kwargs.get("edge"):
            return 12
        if kwargs.get("face"):
            return 6
        if kwargs.get("triangle"):
            return 12
        return 0

    def polyUVSet(self, shape, **kwargs):
        return ["map1"]

    def exactWorldBoundingBox(self, shape):
        return [-1.0, -1.0, -1.0, 1.0, 1.0, 1.0]


def _make_full_reader_provider(fake_cmds: _RichFakeCmds, *, mesh_targets=()):
    """Build a CapabilityProvider with all built-in read-only scene readers bound to fake_cmds."""
    maya_mod = types.ModuleType("maya")
    maya_mod.cmds = fake_cmds
    raw_readers = default_scene_readers()

    def wrap(fn):
        def _wrapped(args, req_id):
            with patch.dict(sys.modules, {"maya": maya_mod, "maya.cmds": fake_cmds}):
                return fn(args, req_id)
        return _wrapped

    readers = {name: wrap(fn) for name, fn in raw_readers.items()}
    return CapabilityProvider(
        {"products": [], "bindings": []},
        lambda fn: fn(),
        grounding=lambda: {"targets": list(mesh_targets)},
        inspector=lambda ts: {"nodes": [{"target": t, "type": "transform"} for t in ts]},
        scene_readers=readers,
    )


class RouterActionIntentTests(unittest.TestCase):
    """Ensure read-only questions mentioning transform/connection nouns are not misrouted as actions."""

    def test_questions_about_transform_or_connections_are_not_actions(self):
        router = IntentRouter()
        for question in (
            "pCube1 の回転値は？",
            "このノードに何が接続されているか教えて",
            "選択オブジェクトのスケールを確認して",
            "非表示のオブジェクト一覧を見せて",
            "今のフレーム範囲と単位を調べて",
        ):
            route = router.route(question)
            self.assertFalse(route.is_action, f"Question misclassified as action: {question}")

    def test_explicit_edit_requests_remain_actions(self):
        router = IntentRouter()
        for command in (
            "選択オブジェクトの回転値をリセットして",
            "Xに10移動して",
            "キューブを作って",
            "選択ノードを削除して",
            "pCube1のrotateYを0に変更して",
        ):
            route = router.route(command)
            self.assertTrue(route.is_action, f"Edit command not classified as action: {command}")


class SceneReadersAndAutonomousResearchTests(unittest.TestCase):
    """Verify built-in scene readers and multi-step autonomous read-only research."""

    def test_all_scene_readers_return_expected_data(self):
        import asyncio

        fake_cmds = _RichFakeCmds()
        provider = _make_full_reader_provider(fake_cmds)

        info, _, _ = asyncio.run(provider.call("scene.info", {}, "req-1"))
        self.assertEqual(info["maya_version"], "2026")
        self.assertEqual(info["time_unit"], "ntsc")

        hidden, _, _ = asyncio.run(
            provider.call("scene.find_nodes", {"transforms_only": True, "hidden_only": True}, "req-2")
        )
        self.assertEqual(hidden["items"], ["|hidden_prop"])

        sel, _, _ = asyncio.run(provider.call("scene.all_selection", {}, "req-3"))
        self.assertEqual(sel["selection"][0]["node"], "|keyLight")

        details, _, _ = asyncio.run(provider.call("scene.node_details", {"node": "|keyLight"}, "req-4"))
        self.assertEqual(details["shapes"]["items"], ["|keyLight|keyLightShape"])

        attr, _, _ = asyncio.run(
            provider.call("scene.get_attribute", {"plug": "|keyLight|keyLightShape.intensity"}, "req-5")
        )
        self.assertEqual(attr["value"], 2.5)

        anim, _, _ = asyncio.run(provider.call("scene.animation", {"plug": "|pCube1.rotateY"}, "req-6"))
        self.assertEqual(anim["count"], 2)

        mesh, _, _ = asyncio.run(provider.call("scene.mesh_stats", {"node": "|pCube1"}, "req-7"))
        self.assertEqual(mesh["meshes"][0]["triangles"], 12)

    def test_autonomous_research_lists_hidden_objects_without_selection(self):
        fake_cmds = _RichFakeCmds()
        provider = _make_full_reader_provider(fake_cmds, mesh_targets=())

        test_case = self

        class _HiddenListLLM:
            def __init__(self):
                self.turn = 0

            def chat(self, messages):
                self.turn += 1
                if self.turn == 1:
                    return json.dumps({
                        "kind": "observe",
                        "name": "scene.find_nodes",
                        "arguments": {"transforms_only": True, "hidden_only": True},
                    })
                test_case.assertIn("|hidden_prop", messages[-1]["content"])
                return json.dumps({
                    "kind": "answer",
                    "message": "非表示のオブジェクトは |hidden_prop の1件です。",
                })

        agent = MayaAIAgent(provider, ai_provider=_HiddenListLLM(), mode="research")
        result = agent.run("非表示のオブジェクトの名前を教えて")

        self.assertEqual(result.status, "observed")
        self.assertEqual(result.errors, ())
        self.assertIn("|hidden_prop", result.answer)
        self.assertEqual({e.capability for e in result.evidence}, {"scene.find_nodes"})

    def test_autonomous_research_inspects_non_mesh_light_selection_multistep(self):
        fake_cmds = _RichFakeCmds()
        provider = _make_full_reader_provider(fake_cmds, mesh_targets=())

        test_case = self

        class _LightInspectLLM:
            def __init__(self):
                self.turn = 0

            def chat(self, messages):
                self.turn += 1
                if self.turn == 1:
                    return json.dumps({"kind": "observe", "name": "scene.all_selection", "arguments": {}})
                if self.turn == 2:
                    return json.dumps({"kind": "observe", "name": "scene.node_details", "arguments": {"node": "|keyLight"}})
                if self.turn == 3:
                    return json.dumps({
                        "kind": "observe",
                        "name": "scene.get_attribute",
                        "arguments": {"plug": "|keyLight|keyLightShape.intensity"},
                    })
                test_case.assertIn("2.5", messages[-1]["content"])
                return json.dumps({
                    "kind": "answer",
                    "message": "選択中のライト |keyLight の intensity は 2.5 です。",
                })

        agent = MayaAIAgent(provider, ai_provider=_LightInspectLLM(), mode="research")
        result = agent.run("選択中のライトのintensityはいくつ？")

        self.assertEqual(result.status, "observed")
        self.assertIn("2.5", result.answer)
        self.assertEqual(
            {e.capability for e in result.evidence},
            {"scene.all_selection", "scene.node_details", "scene.get_attribute"},
        )

    def test_autonomous_research_rejects_unobserved_guess_and_blocks_unknown_tools(self):
        fake_cmds = _RichFakeCmds()
        provider = _make_full_reader_provider(fake_cmds, mesh_targets=())

        class _NudgeThenObserveLLM:
            def __init__(self):
                self.turn = 0

            def chat(self, messages):
                self.turn += 1
                if self.turn == 1:
                    # Attempt to answer without observing first -> must be rejected
                    return json.dumps({"kind": "answer", "message": "たぶん24fpsです。"})
                if self.turn == 2:
                    # Attempt to call a non-existent/write tool -> must be blocked
                    return json.dumps({"kind": "observe", "name": "execute_python", "arguments": {"code": "1+1"}})
                if self.turn == 3:
                    return json.dumps({"kind": "observe", "name": "scene.info", "arguments": {}})
                return json.dumps({"kind": "answer", "message": "現在のタイム単位は ntsc です。"})

        agent = MayaAIAgent(provider, ai_provider=_NudgeThenObserveLLM(), mode="research")
        result = agent.run("今のタイム単位は？")

        self.assertEqual(result.status, "observed")
        self.assertIn("ntsc", result.answer)
        self.assertEqual({e.capability for e in result.evidence}, {"scene.info"})


if __name__ == "__main__":
    unittest.main()
