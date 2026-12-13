# -*- coding: utf-8 -*-
"""Unit tests for the Geometry Optimization Engine (budget, adaptive weights, local-scale loops, feedback).

Author: Sona
"""

from __future__ import annotations

import math
import sys
import unittest
from copy import deepcopy
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1]))

import mesh_fixtures  # noqa: E402
from reducers import (  # noqa: E402
    feedback_optimizer,
    maya_poly_reduce,
    quad_edge_loop_core,
    region_budget,
    semantic_vertex_weights,
)
from unittest.mock import MagicMock, patch  # noqa: E402
from semantic import contract, part_labeler, segmentation  # noqa: E402


def _build_contract(fixture_name: str = "humanoid", resolution: int = 2):
    vertices, faces, labels = mesh_fixtures.FIXTURES[fixture_name](resolution=resolution)
    seg = segmentation.segment(vertices, faces)
    doc = contract.new_document(
        {
            "node": "|test_" + fixture_name,
            "face_count": seg["face_count"],
            "triangle_count": seg["triangle_count"],
            "component_count": seg["component_count"],
        }
    )
    doc["regions"] = seg["regions"]
    doc["face_region"] = seg["face_region"]
    doc["segmentation"] = {"pca_frame": seg["pca_frame"]}
    part_labeler.apply_fallback(doc, "unit_test")
    return doc, vertices, faces, labels


def _make_closed_tube_torus(major_steps: int = 14, minor_steps: int = 6, r_major: float = 6.0, r_minor: float = 0.5):
    """Build a thin closed tubular torus where minor loops are cross-section rings."""
    vertices = []
    for i in range(major_steps):
        theta = 2.0 * math.pi * i / float(major_steps)
        ct, st = math.cos(theta), math.sin(theta)
        for j in range(minor_steps):
            phi = 2.0 * math.pi * j / float(minor_steps)
            cp, sp = math.cos(phi), math.sin(phi)
            rad = r_major + r_minor * cp
            vertices.append((rad * ct, r_minor * sp, rad * st))
    faces = []
    for i in range(major_steps):
        ni = (i + 1) % major_steps
        for j in range(minor_steps):
            nj = (j + 1) % minor_steps
            faces.append(
                (
                    i * minor_steps + j,
                    ni * minor_steps + j,
                    ni * minor_steps + nj,
                    i * minor_steps + nj,
                )
            )
    return vertices, faces


class RegionBudgetTests(unittest.TestCase):
    def test_floors_and_importance_are_allocated_independently_and_validate(self):
        doc, _, _, _ = _build_contract("humanoid", resolution=2)
        alloc50 = region_budget.allocate_lod_budget(doc, 0.50, policy="balanced")
        alloc25 = region_budget.allocate_lod_budget(doc, 0.25, policy="balanced")
        alloc10 = region_budget.allocate_lod_budget(doc, 0.10, policy="balanced")

        # 50% has ample surplus: total matches requested target and every floor is respected.
        self.assertFalse(alloc50["floor_exceeds_target"])
        self.assertEqual(alloc50["effective_target_triangles"], alloc50["target_triangles"])
        for rid, entry in alloc50["regions"].items():
            self.assertGreaterEqual(entry["target_triangles"], entry["floor_triangles"], rid)

        # Contract validation must pass with zero violations across all policies.
        for pol in ("strict", "balanced", "quality_first"):
            per_lod = {
                1: region_budget.allocate_lod_budget(doc, 0.50, policy=pol),
                2: region_budget.allocate_lod_budget(doc, 0.25, policy=pol),
                3: region_budget.allocate_lod_budget(doc, 0.10, policy=pol),
            }
            doc_copy = deepcopy(doc)
            doc_copy["budget"] = region_budget.build_contract_budget_section(per_lod, policy=pol)
            self.assertEqual(contract.validate(doc_copy), [], pol)

        # Monotonic effective targets: 50% >= 25% >= 10%
        self.assertGreaterEqual(alloc50["effective_target_triangles"], alloc25["effective_target_triangles"])
        self.assertGreaterEqual(alloc25["effective_target_triangles"], alloc10["effective_target_triangles"])

    def test_floor_conflict_behavior_differs_across_strict_balanced_quality_first(self):
        doc, _, _, _ = _build_contract("humanoid", resolution=2)
        # Force a clear conflict at 10% by marking multiple parts preserve_shape
        for region in contract.partition_regions(doc):
            region["semantic"]["protection_policy"] = "preserve_shape"

        strict_alloc = region_budget.allocate_lod_budget(doc, 0.10, policy="strict")
        bal_alloc = region_budget.allocate_lod_budget(doc, 0.10, policy="balanced")
        qf_alloc = region_budget.allocate_lod_budget(doc, 0.10, policy="quality_first")

        self.assertTrue(strict_alloc["floor_exceeds_target"])
        self.assertEqual(strict_alloc["effective_target_triangles"], strict_alloc["target_triangles"])
        self.assertTrue(strict_alloc["warnings"])
        self.assertTrue(
            any(e["floor_waived_reason"] for e in strict_alloc["regions"].values())
        )

        self.assertEqual(qf_alloc["effective_target_triangles"], qf_alloc["total_floor_triangles"])
        self.assertGreater(qf_alloc["effective_target_triangles"], strict_alloc["effective_target_triangles"])
        self.assertGreaterEqual(bal_alloc["effective_target_triangles"], strict_alloc["effective_target_triangles"])
        self.assertLessEqual(bal_alloc["effective_target_triangles"], qf_alloc["effective_target_triangles"])

        # All three must pass contract.validate
        for pol, alloc in (("strict", strict_alloc), ("balanced", bal_alloc), ("quality_first", qf_alloc)):
            copy_doc = deepcopy(doc)
            copy_doc["budget"] = region_budget.build_contract_budget_section({3: alloc}, policy=pol)
            self.assertEqual(contract.validate(copy_doc), [], pol)


class AdaptiveWeightTests(unittest.TestCase):
    def test_adaptive_profile_compresses_range_and_softens_coeff_at_low_ratios(self):
        p50 = semantic_vertex_weights.compute_adaptive_weight_profile(0.50, policy="balanced")
        p25 = semantic_vertex_weights.compute_adaptive_weight_profile(0.25, policy="balanced")
        p10 = semantic_vertex_weights.compute_adaptive_weight_profile(0.10, policy="balanced")

        self.assertLess(p50["weight_min"], p25["weight_min"])
        self.assertLess(p25["weight_min"], p10["weight_min"])
        self.assertGreater(p50["vertex_weight_coefficient"], p25["vertex_weight_coefficient"])
        self.assertGreater(p25["vertex_weight_coefficient"], p10["vertex_weight_coefficient"])

    def test_budget_guided_weights_elevate_thin_floor_regions_without_locking_all_boundaries(self):
        doc, vertices, faces, _ = _build_contract("humanoid", resolution=2)
        alloc = region_budget.allocate_lod_budget(doc, 0.10, policy="balanced")
        res = semantic_vertex_weights.compute_budget_guided_vertex_weights(
            None,
            len(vertices),
            0.10,
            policy="balanced",
            budget_allocation=alloc,
            faces=faces,
            face_region=doc["face_region"],
        )
        weights = res["vertex_weights"]
        self.assertEqual(len(weights), len(vertices))
        self.assertTrue(res["adaptive_profile"]["budget_guided"])
        # Protrusion regions (limbs) receive substantial protection drive over surplus core
        protrusions = [r["region_id"] for r in contract.partition_regions(doc) if r["role"] == "protrusion"]
        self.assertTrue(protrusions)
        for rid in protrusions:
            self.assertGreaterEqual(res["region_target_weights"][rid], 0.55)

        # Without budget allocation (legacy semantic-only path), adaptive compression prevents starvation
        legacy_res = semantic_vertex_weights.compute_budget_guided_vertex_weights(
            None, len(vertices), 0.10, policy="balanced"
        )
        self.assertFalse(legacy_res["adaptive_profile"]["budget_guided"])
        self.assertGreaterEqual(min(legacy_res["vertex_weights"]), 0.35)


class LocalScaleAndTubularLoopTests(unittest.TestCase):
    def test_axial_loops_are_blocked_at_min_cross_section_and_longitudinal_rings_preferred(self):
        # 6-sided thin tube bent into torus: minor_steps=6 (rings of length 6), major_steps=14 (axial length 14)
        vertices, faces = _make_closed_tube_torus(major_steps=14, minor_steps=6, r_major=6.0, r_minor=0.45)
        face_regions = ["part:limb"] * len(faces)
        region_meta = {
            "part:limb": {
                "role": "protrusion",
                "diameter_median": 0.90,
                "elongation": 5.0,
                "min_cross_section_segments": 6,
                "lock_boundary": False,
                "importance_peak": 0.6,
            }
        }
        loops = quad_edge_loop_core.discover_removable_quad_loops(
            vertices,
            faces,
            max_chord_error_ratio=0.20,
            face_regions=face_regions,
            region_metadata=region_meta,
        )
        self.assertTrue(loops)
        # All 14-edge axial loops must be blocked because cross_section_segments == 6 <= min(6)
        for lp in loops:
            self.assertNotEqual(lp["loop_orientation"], "axial_cross_section")
            self.assertEqual(len(lp["edges"]), 6)

    def test_region_boundary_soft_penalty_allows_reduction_while_lock_boundary_blocks(self):
        # Cylinder split into two halves at h=3; horizontal ring at h=3 is the region boundary.
        radial, rings = 8, 6
        vertices = []
        for h in range(rings):
            for r in range(radial):
                ang = 2.0 * math.pi * r / float(radial)
                vertices.append((math.cos(ang), float(h), math.sin(ang)))
        faces = []
        face_regions = []
        for h in range(rings - 1):
            for r in range(radial):
                nr = (r + 1) % radial
                faces.append((h * radial + r, h * radial + nr, (h + 1) * radial + nr, (h + 1) * radial + r))
                face_regions.append("part:bot" if h < 2 else "part:top")

        meta_soft = {
            "part:bot": {"role": "core", "lock_boundary": False, "importance_peak": 0.3},
            "part:top": {"role": "core", "lock_boundary": False, "importance_peak": 0.8},
        }
        loops_soft = quad_edge_loop_core.discover_removable_quad_loops(
            vertices, faces, max_chord_error_ratio=0.2, face_regions=face_regions, region_metadata=meta_soft
        )
        # Boundary ring at h=2 is still removable (not hard-locked), but carries a higher cost than interior rings
        boundary_loops = [lp for lp in loops_soft if lp["boundary_ratio"] > 0.5]
        interior_loops = [lp for lp in loops_soft if lp["boundary_ratio"] == 0.0]
        self.assertEqual(len(boundary_loops), 1)
        self.assertTrue(interior_loops)
        self.assertGreater(boundary_loops[0]["cost"], interior_loops[0]["cost"])

        # When lock_boundary=True, the boundary ring must be excluded
        meta_locked = {
            "part:bot": {"role": "core", "lock_boundary": True, "importance_peak": 0.3},
            "part:top": {"role": "core", "lock_boundary": False, "importance_peak": 0.8},
        }
        loops_locked = quad_edge_loop_core.discover_removable_quad_loops(
            vertices, faces, max_chord_error_ratio=0.2, face_regions=face_regions, region_metadata=meta_locked
        )
        self.assertFalse(any(lp["boundary_ratio"] > 0.5 for lp in loops_locked))

    def test_batch_selection_respects_per_region_floor(self):
        radial, rings = 8, 8
        vertices = [
            (math.cos(2.0 * math.pi * r / radial), float(h), math.sin(2.0 * math.pi * r / radial))
            for h in range(rings)
            for r in range(radial)
        ]
        faces = []
        face_regions = []
        for h in range(rings - 1):
            for r in range(radial):
                nr = (r + 1) % radial
                faces.append((h * radial + r, h * radial + nr, (h + 1) * radial + nr, (h + 1) * radial + r))
                face_regions.append("part:a" if h < 3 else "part:b")
        loops = quad_edge_loop_core.discover_removable_quad_loops(
            vertices, faces, max_chord_error_ratio=0.2, face_regions=face_regions
        )
        # part:a has 3*8*2 = 48 tris; set floor to 48 so no loop touching part:a can be removed
        batch = quad_edge_loop_core.select_independent_loop_batch(
            loops,
            current_triangles=2 * len(faces),
            target_triangles=2 * len(faces) - 48,
            region_current_triangles={"part:a": 48, "part:b": 64},
            region_floor_triangles={"part:a": 48, "part:b": 16},
        )
        self.assertTrue(batch)
        for lp in batch:
            self.assertNotIn("part:a", lp["region_triangle_deltas"])


class FeedbackOptimizerTests(unittest.TestCase):
    def test_feedback_reallocates_failing_region_and_respects_retry_limit(self):
        doc, _, _, _ = _build_contract("humanoid", resolution=2)
        protrusion_id = next(r["region_id"] for r in contract.partition_regions(doc) if r["role"] == "protrusion")
        seen_allocs = []
        deleted = []

        def fake_reduce(attempt, alloc, boosts):
            seen_allocs.append((attempt, alloc["regions"][protrusion_id]["target_triangles"], dict(boosts)))
            return {
                "node": "cand_%d" % attempt,
                "triangles": alloc["effective_target_triangles"],
                "reducer": {"attempt": attempt},
            }

        def fake_eval(node, alloc):
            attempt = int(node.split("_")[1])
            # Fail on attempt 0, pass on attempt 1
            if attempt == 0:
                return {
                    "status": "measured",
                    "overall_score": 38.0,
                    "worst_region_id": protrusion_id,
                    "worst_region_score": 15.0,
                    "lost_region_ids": [protrusion_id],
                    "important_lost_region_ids": [protrusion_id],
                    "regions": {
                        protrusion_id: {
                            "score": 15.0,
                            "lost": True,
                            "floor_violation": True,
                            "thickness_retention": 0.30,
                        }
                    },
                }
            return {
                "status": "measured",
                "overall_score": 84.0,
                "worst_region_id": protrusion_id,
                "worst_region_score": 76.0,
                "lost_region_ids": [],
                "important_lost_region_ids": [],
                "regions": {
                    protrusion_id: {
                        "score": 76.0,
                        "lost": False,
                        "floor_violation": False,
                        "thickness_retention": 0.90,
                    }
                },
            }

        res = feedback_optimizer.run_feedback_loop(
            doc,
            0.25,
            fake_reduce,
            fake_eval,
            cleanup_fn=deleted.append,
            policy="balanced",
            max_retries=2,
        )
        self.assertTrue(res["converged"])
        self.assertEqual(res["attempts"], 2)
        self.assertEqual(res["node"], "cand_1")
        self.assertEqual(deleted, ["cand_0"])
        # Budget for failing protrusion must increase on retry
        self.assertGreater(seen_allocs[1][1], seen_allocs[0][1])

    def test_unachievable_goal_stops_at_max_retries_and_reports_warnings(self):
        doc, _, _, _ = _build_contract("humanoid", resolution=2)
        protrusion_id = next(r["region_id"] for r in contract.partition_regions(doc) if r["role"] == "protrusion")

        def fake_reduce(attempt, alloc, _boosts):
            return {"node": "bad_%d" % attempt, "triangles": alloc["effective_target_triangles"], "reducer": {}}

        def always_lost(_node, _alloc):
            return {
                "status": "measured",
                "overall_score": 30.0,
                "worst_region_id": protrusion_id,
                "worst_region_score": 0.0,
                "lost_region_ids": [protrusion_id],
                "important_lost_region_ids": [protrusion_id],
                "regions": {protrusion_id: {"score": 0.0, "lost": True, "floor_violation": True}},
            }

        res = feedback_optimizer.run_feedback_loop(
            doc, 0.10, fake_reduce, always_lost, policy="strict", max_retries=2
        )
        self.assertFalse(res["converged"])
        self.assertEqual(res["attempts"], 3)
        self.assertTrue(res["unachievable_warnings"])


class PartialFaceFallbackTests(unittest.TestCase):
    def test_reduce_mesh_faces_compresses_ranges_and_keeps_borders(self):
        fake = MagicMock()
        fake.polyReduce.return_value = ["polyReduceSub1"]
        fake.polyEvaluate.return_value = 2
        fake.listRelatives.return_value = ["|mesh|meshShape"]
        with patch.object(maya_poly_reduce, "_cmds", return_value=fake), patch.object(
            maya_poly_reduce,
            "measure_face_topology",
            return_value={"total_faces": 50, "quad_faces": 46, "triangle_faces": 4, "ngon_faces": 0, "quad_ratio": 0.92},
        ):
            out = maya_poly_reduce.reduce_mesh_faces(
                "|mesh",
                [0, 1, 2, 5, 6, 10],
                0.5,
                {"uv_border": True, "hard_edge": True},
                vertex_weights=[0.5, 0.8],
                vertex_weight_coefficient=0.6,
            )
        args = fake.polyReduce.call_args.args
        kwargs = fake.polyReduce.call_args.kwargs
        self.assertEqual(args[0], ["|mesh.f[0:2]", "|mesh.f[5:6]", "|mesh.f[10]"])
        self.assertTrue(kwargs["keepBorder"])
        self.assertTrue(kwargs["preserveTopology"])
        self.assertEqual(out["selected_face_count"], 6)
        self.assertEqual(out["algorithm"], "maya.cmds.polyReduce(region_subset)")

    def test_reduce_mesh_faces_empty_is_safe_noop(self):
        fake = MagicMock()
        with patch.object(maya_poly_reduce, "_cmds", return_value=fake), patch.object(
            maya_poly_reduce,
            "measure_face_topology",
            return_value={"total_faces": 10, "quad_faces": 10, "triangle_faces": 0, "ngon_faces": 0, "quad_ratio": 1.0},
        ):
            out = maya_poly_reduce.reduce_mesh_faces("|mesh", [], 0.5, {})
        fake.polyReduce.assert_not_called()
        self.assertEqual(out["selected_face_count"], 0)


if __name__ == "__main__":
    unittest.main()
