# -*- coding: utf-8 -*-
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS.parent))

from scripts import phase3_ai, phase3_export, phase3_metrics  # noqa: E402


class FakeClient(object):
    def chat_json(self, **_kwargs):
        return {
            "action": "modify_weights",
            "reason": "silhouette is worse than baseline",
            "confidence": 0.8,
            "weight_deltas": {
                "semantic_importance": 0.0,
                "silhouette_importance": 0.25,
                "deformation_importance": 0.0,
                "texture_importance": 0.0,
                "gameplay_importance": 0.0,
            },
            "importance_scale": 1.0,
            "retry_remaining_ratio_delta": 0.0,
        }


class Phase3MetricsTests(unittest.TestCase):
    def test_identical_surface_has_zero_distance(self):
        points = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
        result = phase3_metrics.surface_distance_metrics(points, points)
        self.assertEqual(result["chamfer_distance"], 0.0)
        self.assertEqual(result["hausdorff_distance"], 0.0)

    def test_displaced_surface_is_normalized(self):
        source = [(0, 0, 0), (1, 0, 0)]
        candidate = [(0, 1, 0), (1, 1, 0)]
        result = phase3_metrics.surface_distance_metrics(
            source, candidate, normalization_scale=2.0
        )
        self.assertEqual(result["chamfer_distance"], 0.5)
        self.assertEqual(result["hausdorff_distance"], 0.5)

    def test_spatial_normal_comparison_ignores_vertex_order(self):
        source_points = [(0, 0, 0), (10, 0, 0)]
        source_normals = [(1, 0, 0), (0, 1, 0)]
        candidate_points = list(reversed(source_points))
        candidate_normals = list(reversed(source_normals))
        self.assertEqual(
            phase3_metrics.spatial_normal_difference(
                source_points,
                candidate_points,
                source_normals,
                candidate_normals,
            ),
            0.0,
        )

    def test_silhouette_difference_uses_iou(self):
        source = [True, True, False, False]
        candidate = [True, False, True, False]
        self.assertAlmostEqual(
            phase3_metrics.silhouette_difference(source, candidate),
            2.0 / 3.0,
            places=7,
        )

    def test_ai_decision_is_bounded(self):
        payload = {
            "action": "modify_weights",
            "reason": "test",
            "confidence": 4.0,
            "weight_deltas": {"silhouette_importance": 99.0},
            "importance_scale": 99.0,
            "retry_remaining_ratio_delta": 99.0,
        }
        result = phase3_ai.validate_decision(payload)
        self.assertEqual(result["confidence"], 1.0)
        self.assertEqual(result["weight_deltas"]["silhouette_importance"], 0.5)
        self.assertEqual(result["importance_scale"], 1.0)
        self.assertEqual(result["retry_remaining_ratio_delta"], 0.0)

    def test_importance_scale_updates_qem_component_projection(self):
        report = {
            "semantic_map": {
                "channels": {channel: [0.4, 0.8] for channel in phase3_ai.CHANNELS},
                "component_projection": {
                    channel: {
                        "vertex_values": [0.4, 0.8],
                        "edge_values": [0.2, 0.6],
                    }
                    for channel in phase3_ai.CHANNELS
                },
            }
        }
        decision = {
            "action": "modify_importance",
            "reason": "increase protected regions",
            "confidence": 1.0,
            "weight_deltas": {},
            "importance_scale": 1.25,
            "retry_remaining_ratio_delta": 0.0,
        }
        changed = phase3_ai.apply_importance_scale(report, decision)
        projection = changed["semantic_map"]["component_projection"]["semantic_importance"]
        self.assertEqual(projection["vertex_values"], [0.5, 1.0])
        self.assertEqual(projection["edge_values"], [0.25, 0.75])

    def test_max_attempt_forces_accept_without_client(self):
        result = phase3_ai.review_experiment(
            "test",
            {},
            {},
            {"evaluation_mode": "ai_assisted"},
            attempt_index=2,
            max_attempts=2,
            client=FakeClient(),
        )
        self.assertEqual(result["action"], "accept")

    def test_ai_weight_change_stays_in_ui_range(self):
        decision = phase3_ai.review_experiment(
            "test",
            {},
            {channel: 4.9 for channel in phase3_ai.CHANNELS},
            {
                "evaluation_mode": "ai_assisted",
                "base_url": "http://127.0.0.1:1234/v1",
                "planner_model": "test-model",
            },
            attempt_index=0,
            max_attempts=1,
            client=FakeClient(),
        )
        updated = phase3_ai.apply_weight_deltas(
            {channel: 4.9 for channel in phase3_ai.CHANNELS}, decision
        )
        self.assertEqual(updated["silhouette_importance"], 5.0)

    def test_csv_export_has_research_columns(self):
        report = {
            "experiment_id": "test",
            "generated_at": "now",
            "scenarios": [{
                "source": "mesh",
                "preset": "dialogue_character",
                "production_intent": "face",
                "final_decision": {"action": "accept", "reason": "ok"},
                "attempts": [{
                    "attempt": 0,
                    "results": [{
                        "method": "semantic_qem",
                        "lod_level": 1,
                        "target_remaining_ratio": 0.5,
                        "candidate_triangles": 50,
                        "generation_seconds": 1.0,
                        "phase3_metrics": {"quality_score": 90.0},
                    }],
                }],
            }],
            "human_evaluations": [],
        }
        with tempfile.TemporaryDirectory() as directory:
            path = phase3_export.save_csv(report, str(Path(directory) / "result.csv"))
            text = Path(path).read_text(encoding="utf-8-sig")
        self.assertIn("quality_score", text)
        self.assertIn("semantic_qem", text)


if __name__ == "__main__":
    unittest.main()
