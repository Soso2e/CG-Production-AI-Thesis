# -*- coding: utf-8 -*-
"""Unit tests for Step 1: Semantic Quad polyReduce (keepQuadsWeight + vertexWeights)."""

from __future__ import annotations

import ast
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from scripts.reducers import maya_poly_reduce, semantic_vertex_weights
from scripts.workflow_state import WorkflowState, fingerprint

ROOT = Path(__file__).resolve().parents[1]


class SemanticVertexWeightTests(unittest.TestCase):
    def _make_report(self, vertex_channels, global_weights=None):
        return {
            "planning": {
                "plan": {
                    "global_weights": global_weights
                    or {ch: 1.0 for ch in semantic_vertex_weights.CHANNELS}
                }
            },
            "semantic_map": {
                "component_projection": {
                    ch: {"vertex_values": list(values)}
                    for ch, values in vertex_channels.items()
                }
            },
        }

    def test_empty_or_missing_report_returns_zeros(self):
        res = semantic_vertex_weights.compute_vertex_protection_weights(None, 5)
        self.assertEqual(res["vertex_weights"], [0.0] * 5)
        self.assertEqual(res["summary"]["protected_count"], 0)

    def test_single_critical_channel_is_not_washed_out(self):
        channels = {ch: [0.0, 0.0, 0.0] for ch in semantic_vertex_weights.CHANNELS}
        channels["deformation_importance"] = [1.0, 0.5, 0.0]
        report = self._make_report(channels)
        res = semantic_vertex_weights.compute_vertex_protection_weights(report, 3)
        weights = res["vertex_weights"]
        self.assertGreater(weights[0], 0.65)
        self.assertGreater(weights[0], weights[1])
        self.assertEqual(weights[2], 0.0)

    def test_ui_channel_weights_modulate_importance(self):
        channels = {ch: [0.0, 0.0] for ch in semantic_vertex_weights.CHANNELS}
        channels["silhouette_importance"] = [0.9, 0.1]
        channels["texture_importance"] = [0.1, 0.9]
        report = self._make_report(channels)

        sil_heavy = semantic_vertex_weights.compute_vertex_protection_weights(
            report,
            2,
            ui_weights={"silhouette_importance": 3.0, "texture_importance": 0.1},
        )["vertex_weights"]
        tex_heavy = semantic_vertex_weights.compute_vertex_protection_weights(
            report,
            2,
            ui_weights={"silhouette_importance": 0.1, "texture_importance": 3.0},
        )["vertex_weights"]
        self.assertGreater(sil_heavy[0], sil_heavy[1])
        self.assertGreater(tex_heavy[1], tex_heavy[0])


class MayaPolyReduceQuadTests(unittest.TestCase):
    def test_legacy_call_remains_history_free(self):
        fake = MagicMock()
        fake.polyReduce.return_value = ["polyReduce1"]
        with patch.object(maya_poly_reduce, "_cmds", return_value=fake):
            out = maya_poly_reduce.reduce_mesh("|mesh", 0.5, {"border": True})
        self.assertEqual(out["algorithm"], "maya.cmds.polyReduce")
        kwargs = fake.polyReduce.call_args.kwargs
        self.assertFalse(kwargs["constructionHistory"])
        self.assertNotIn("keepQuadsWeight", kwargs)
        fake.setAttr.assert_not_called()

    def test_quad_and_vertex_weights_injected_then_history_cleaned(self):
        fake = MagicMock()
        fake.polyReduce.return_value = ["polyReduceQuad1"]
        fake.listRelatives.return_value = ["|mesh|meshShape"]
        fake.polyEvaluate.side_effect = lambda _mesh, **flags: 3 if flags.get("vertex") else 80
        with patch.object(maya_poly_reduce, "_cmds", return_value=fake), patch.object(
            maya_poly_reduce,
            "measure_face_topology",
            return_value={
                "total_faces": 100,
                "quad_faces": 98,
                "triangle_faces": 2,
                "ngon_faces": 0,
                "quad_ratio": 0.98,
            },
        ):
            out = maya_poly_reduce.reduce_mesh(
                "|mesh",
                0.5,
                {"border": True},
                keep_quads_weight=1.0,
                vertex_weights=[1.0, 0.25, 0.0],
                vertex_weight_coefficient=1.2,
            )

        kwargs = fake.polyReduce.call_args.kwargs
        self.assertTrue(kwargs["constructionHistory"])
        self.assertEqual(kwargs["keepQuadsWeight"], 1.0)
        self.assertEqual((kwargs["termination"], kwargs["triangleCount"]), (2, 40))
        self.assertTrue(out["vertex_weights_applied"])
        self.assertEqual(out["face_topology"]["quad_ratio"], 0.98)

        set_calls = [c.args for c in fake.setAttr.call_args_list]
        self.assertIn(("polyReduceQuad1.invertVertexWeights", True), set_calls)
        self.assertIn(("polyReduceQuad1.vertexWeightCoefficient", 1.2), set_calls)
        weight_calls = [
            c
            for c in fake.setAttr.call_args_list
            if c.args and c.args[0] == "polyReduceQuad1.vertexWeights"
        ]
        self.assertEqual(len(weight_calls), 1)
        self.assertEqual(weight_calls[0].args[1], [1.0, 0.25, 0.0])
        self.assertEqual(weight_calls[0].kwargs.get("type"), "doubleArray")
        fake.delete.assert_called_once_with("|mesh", constructionHistory=True)

    def test_bad_vertex_count_stops_before_reduction(self):
        fake = MagicMock()
        fake.polyEvaluate.return_value = 8
        with patch.object(maya_poly_reduce, "_cmds", return_value=fake):
            with self.assertRaisesRegex(ValueError, "vertex weights do not match"):
                maya_poly_reduce.reduce_mesh("|mesh", 0.5, {}, vertex_weights=[1.0])
        fake.polyReduce.assert_not_called()


class WorkflowSemanticQuadModeTests(unittest.TestCase):
    def test_workflow_requires_semantic_map_for_quad_mode(self):
        state = WorkflowState()
        obs = [{"source": "|mesh", "stamp": "s1", "stats": {"triangles": 400}}]
        settings = {
            "remaining_ratios": {1: 0.5, 2: 0.25, 3: 0.1},
            "reducer_mode": "semantic_quad_poly_reduce",
        }
        state.update(obs, "protect face", "custom", settings)
        with self.assertRaises(ValueError):
            state.approve()

        maps = {
            "|mesh": {
                "basis": fingerprint(
                    {"stamp": "s1", "intent": "protect face", "preset": "custom"}
                ),
                "report": {"semantic_map": {"channels": {"semantic_importance": [0.8]}}},
            }
        }
        state.update(obs, "protect face", "custom", settings, maps=maps)
        ticket = state.approve()
        self.assertEqual(ticket, state.require_current())

    def test_ui_exposes_semantic_quad_poly_reduce(self):
        source = (ROOT / "scripts" / "phase2_patch.py").read_text(encoding="utf-8")
        ast.parse(source)
        self.assertIn("semantic_quad_poly_reduce", source)


if __name__ == "__main__":
    unittest.main()
