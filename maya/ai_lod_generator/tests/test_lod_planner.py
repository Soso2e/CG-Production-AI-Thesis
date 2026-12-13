# -*- coding: utf-8 -*-
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import lod_planner  # noqa: E402


class LODPlannerTests(unittest.TestCase):
    def test_builds_three_levels_and_three_candidates(self):
        plan = lod_planner.build_plan({
            "remaining_ratios": {1: 0.5, 2: 0.25, 3: 0.1},
            "candidate_spread": 0.08,
        })
        self.assertEqual([item["level"] for item in plan["levels"]], [1, 2, 3])
        self.assertEqual(len(plan["levels"][0]["candidates"]), 3)
        self.assertEqual(plan["ai"]["evaluation_mode"], "rule_based")

    def test_rejects_non_descending_ratios(self):
        with self.assertRaises(ValueError):
            lod_planner.build_plan({
                "remaining_ratios": {1: 0.2, 2: 0.5, 3: 0.1},
            })

    def test_public_plan_redacts_token(self):
        plan = lod_planner.build_plan({
            "ai": {"evaluation_mode": "rule_based", "api_token": "secret"},
        })
        self.assertNotIn("api_token", lod_planner.public_plan(plan)["ai"])


if __name__ == "__main__":
    unittest.main()
