"""Tests for scene.summary capability and research-mode scene object counting."""
from __future__ import annotations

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
from MayaAgent.scripts.host import inspect_scene_summary


class _FakeSceneCmds:
    """Minimal Maya cmds double for scene.summary counting tests."""

    def __init__(self):
        self._transforms = [
            "|persp",
            "|top",
            "|front",
            "|side",
            "|pCube1",
            "|pSphere1",
            "|hidden_mesh",
            "|empty_grp",
            "|root_jnt",
        ]
        self._visible_transforms = {
            "|persp",
            "|top",
            "|front",
            "|pCube1",
            "|pSphere1",
            "|root_jnt",
        }
        self._node_types = {
            "|persp": "transform",
            "|persp|perspShape": "camera",
            "|top": "transform",
            "|top|topShape": "camera",
            "|front": "transform",
            "|front|frontShape": "camera",
            "|side": "transform",
            "|side|sideShape": "camera",
            "|pCube1": "transform",
            "|pCube1|pCubeShape1": "mesh",
            "|pSphere1": "transform",
            "|pSphere1|pSphereShape1": "mesh",
            "|hidden_mesh": "transform",
            "|hidden_mesh|hidden_meshShape": "mesh",
            "|empty_grp": "transform",
            "|root_jnt": "joint",
        }
        self._shapes = {
            "|persp": ["|persp|perspShape"],
            "|top": ["|top|topShape"],
            "|front": ["|front|frontShape"],
            "|side": ["|side|sideShape"],
            "|pCube1": ["|pCube1|pCubeShape1"],
            "|pSphere1": ["|pSphere1|pSphereShape1"],
            "|hidden_mesh": ["|hidden_mesh|hidden_meshShape"],
            "|empty_grp": [],
            "|root_jnt": [],
        }
        self._startup_cameras = {
            "|persp|perspShape",
            "|top|topShape",
            "|front|frontShape",
            "|side|sideShape",
        }

    def ls(self, *args, **kwargs):
        """Return transforms, DAG nodes, or all DG nodes depending on flags."""
        if kwargs.get("transforms"):
            if kwargs.get("visible"):
                return [n for n in self._transforms if n in self._visible_transforms]
            return list(self._transforms)
        if kwargs.get("dag"):
            return list(self._node_types.keys())
        return list(self._node_types.keys()) + ["lambert1", "initialShadingGroup"]

    def nodeType(self, node):
        """Return the mocked Maya node type."""
        return self._node_types[node]

    def listRelatives(self, node, **kwargs):
        """Return shapes for a transform, optionally filtered by type."""
        shapes = list(self._shapes.get(node, ()))
        want_type = kwargs.get("type")
        if want_type:
            shapes = [s for s in shapes if self._node_types.get(s) == want_type]
        return shapes

    def camera(self, shape, **kwargs):
        """Return whether a camera shape is a startup camera."""
        if kwargs.get("q") and kwargs.get("startupCamera"):
            return shape in self._startup_cameras
        return False


def _make_scene_provider(targets=()):
    """Create a CapabilityProvider wired with inspect_scene_summary using fake Maya cmds."""
    fake_cmds = _FakeSceneCmds()
    maya_mod = types.ModuleType("maya")
    maya_mod.cmds = fake_cmds

    def run_summary(request_id):
        with patch.dict(sys.modules, {"maya": maya_mod, "maya.cmds": fake_cmds}):
            return inspect_scene_summary(request_id)

    return CapabilityProvider(
        {"products": [], "bindings": []},
        lambda fn: fn(),
        grounding=lambda: {"targets": list(targets)},
        inspector=lambda ts: {"nodes": [{"target": t, "type": "transform"} for t in ts]},
        scene_summary=run_summary,
    )


class SceneSummaryTests(unittest.TestCase):
    """Verify scene.summary counts and research-mode execution."""

    def test_inspect_scene_summary_counts_visible_hidden_and_startup_cameras(self):
        """inspect_scene_summary counts total, visible, hidden, and user objects accurately."""
        fake_cmds = _FakeSceneCmds()
        maya_mod = types.ModuleType("maya")
        maya_mod.cmds = fake_cmds
        with patch.dict(sys.modules, {"maya": maya_mod, "maya.cmds": fake_cmds}):
            result = inspect_scene_summary("req-test-1")

        metrics = {item["metric"]: item["value"] for item in result["findings"]}
        self.assertEqual(metrics["transforms_total_including_hidden"], 9)
        self.assertEqual(metrics["transforms_visible"], 6)
        self.assertEqual(metrics["transforms_hidden"], 3)
        self.assertEqual(metrics["startup_cameras_count"], 4)
        self.assertEqual(metrics["user_objects_total_including_hidden"], 5)
        self.assertEqual(metrics["user_objects_visible"], 3)
        self.assertEqual(metrics["user_objects_hidden"], 2)
        self.assertEqual(metrics["meshes_total_including_hidden"], 3)
        self.assertEqual(metrics["meshes_visible"], 2)
        self.assertEqual(metrics["meshes_hidden"], 1)
        self.assertEqual(metrics["user_object_type_breakdown"], {"mesh": 3, "group": 1, "joint": 1})
        self.assertEqual(metrics["dag_nodes_total"], 16)
        self.assertEqual(metrics["all_dg_nodes_total"], 18)

    def test_research_mode_scene_object_count_without_selection(self):
        """Research mode answers scene object count queries without requiring selection."""
        provider = _make_scene_provider(targets=())
        agent = MayaAIAgent(provider, mode="research")
        result = agent.run("シーンないのオブジェクトの数は？非表示もあわせて")

        self.assertEqual(result.status, "observed")
        self.assertEqual(result.errors, ())
        self.assertEqual({e.capability for e in result.evidence}, {"scene.summary"})
        self.assertIn("user_objects_total_including_hidden = 5", result.answer)
        self.assertIn("transforms_total_including_hidden = 9", result.answer)
        self.assertNotIn("Game Ready", result.answer)

    def test_research_mode_scene_object_count_with_selection(self):
        """Research mode allows scene.summary findings even when objects are selected."""
        provider = _make_scene_provider(targets=("|pCube1",))
        agent = MayaAIAgent(provider, mode="research")
        result = agent.run("シーン内のオブジェクトの数は？非表示もあわせて")

        self.assertEqual(result.status, "observed")
        self.assertEqual(result.errors, ())
        self.assertEqual({e.capability for e in result.evidence}, {"scene.summary"})

    def test_research_mode_scene_object_count_with_llm(self):
        """Research mode passes scene.summary observations to the AI provider."""
        captured = {}

        class _FakeLLM:
            def chat(self, messages):
                captured["messages"] = messages
                return "非表示を含めたオブジェクトは全9件（標準カメラ除く5件、うち表示3件・非表示2件）です。"

        provider = _make_scene_provider(targets=())
        agent = MayaAIAgent(provider, ai_provider=_FakeLLM(), mode="research")
        result = agent.run("シーンないのオブジェクトの数は？非表示もあわせて")

        self.assertEqual(result.status, "observed")
        self.assertIn("全9件", result.answer)
        self.assertNotIn("最終判定は未実施", result.answer)
        self.assertIn("user_objects_total_including_hidden", captured["messages"][1]["content"])


if __name__ == "__main__":
    unittest.main()
