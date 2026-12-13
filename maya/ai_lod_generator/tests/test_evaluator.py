# -*- coding: utf-8 -*-
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import evaluator  # noqa: E402


SOURCE = {
    "triangles": 1000,
    "bounding_box_diagonal": 10.0,
    "world_area": 100.0,
    "uv_coordinates": 500,
}


class EvaluatorTests(unittest.TestCase):
    def test_candidate_near_target_scores_higher(self):
        good = dict(SOURCE, triangles=500, world_area=99.0, uv_coordinates=490)
        bad = dict(SOURCE, triangles=760, world_area=70.0, uv_coordinates=300)
        good_metrics = evaluator.calculate_metrics(SOURCE, good, 0.5)
        bad_metrics = evaluator.calculate_metrics(SOURCE, bad, 0.5)
        self.assertGreater(good_metrics["score"], bad_metrics["score"])

    def test_topology_issues_are_penalized(self):
        clean = dict(SOURCE, triangles=500, non_manifold_vertices=0, non_manifold_edges=0, lamina_faces=0)
        broken = dict(clean, non_manifold_edges=5)
        self.assertGreater(
            evaluator.calculate_metrics(SOURCE, clean, 0.5)["score"],
            evaluator.calculate_metrics(SOURCE, broken, 0.5)["score"],
        )


if __name__ == "__main__":
    unittest.main()
