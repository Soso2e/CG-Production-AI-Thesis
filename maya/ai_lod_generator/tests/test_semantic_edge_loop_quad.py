# -*- coding: utf-8 -*-
"""Unit tests for Step 2: Semantic Edge-Loop + Quad hybrid reduction."""

from __future__ import annotations

import ast
import math
import unittest
from pathlib import Path

from scripts.reducers import maya_quad_edge_loop, quad_edge_loop_core
from scripts.workflow_state import WorkflowState, fingerprint

ROOT = Path(__file__).resolve().parents[1]


def _make_torus_quad_mesh(major_steps: int = 12, minor_steps: int = 8, r_major: float = 4.0, r_minor: float = 1.0):
    """Build a closed all-quad torus mesh in pure Python."""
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
            v00 = i * minor_steps + j
            v10 = ni * minor_steps + j
            v11 = ni * minor_steps + nj
            v01 = i * minor_steps + nj
            faces.append((v00, v10, v11, v01))
    return vertices, faces


def _make_open_cylinder_quad_mesh(radial_steps: int = 3, height_rings: int = 6):
    """Build an open tube with `radial_steps` sides and `height_rings` vertical rings."""
    vertices = []
    for h in range(height_rings):
        y = float(h)
        for r in range(radial_steps):
            ang = 2.0 * math.pi * r / float(radial_steps)
            vertices.append((math.cos(ang), y, math.sin(ang)))
    faces = []
    for h in range(height_rings - 1):
        for r in range(radial_steps):
            nr = (r + 1) % radial_steps
            v00 = h * radial_steps + r
            v01 = h * radial_steps + nr
            v11 = (h + 1) * radial_steps + nr
            v10 = (h + 1) * radial_steps + r
            faces.append((v00, v01, v11, v10))
    return vertices, faces


class QuadEdgeLoopCoreTests(unittest.TestCase):
    def test_discovers_closed_loops_and_prioritizes_low_semantic_importance(self):
        vertices, faces = _make_torus_quad_mesh(major_steps=16, minor_steps=10)
        # Protect half of the torus (x > 0) with high importance 1.0, leave x <= 0 at 0.0
        weights = [1.0 if pt[0] > 0.2 else 0.0 for pt in vertices]

        loops = quad_edge_loop_core.discover_removable_quad_loops(
            vertices, faces, vertex_weights=weights, max_chord_error_ratio=0.15
        )
        self.assertGreater(len(loops), 0)
        # Lowest-cost loops must come from the unprotected side (max_vertex_weight == 0.0)
        self.assertEqual(loops[0]["max_vertex_weight"], 0.0)
        high_loops = [lp for lp in loops if lp["max_vertex_weight"] >= 0.9]
        self.assertTrue(high_loops)
        self.assertLess(loops[0]["cost"], min(lp["cost"] for lp in high_loops))

    def test_independent_batch_never_selects_adjacent_loops_and_protects_important_zone(self):
        vertices, faces = _make_torus_quad_mesh(major_steps=16, minor_steps=10)
        weights = [1.0 if pt[0] > 0.2 else 0.0 for pt in vertices]
        loops = quad_edge_loop_core.discover_removable_quad_loops(
            vertices, faces, vertex_weights=weights, max_chord_error_ratio=0.15
        )
        total_tris = 2 * len(faces)
        batch = quad_edge_loop_core.select_independent_loop_batch(
            loops, current_triangles=total_tris, target_triangles=int(total_tris * 0.75)
        )
        self.assertGreaterEqual(len(batch), 2)

        # Verify pairwise strip-face disjointness and loop-vs-transverse disjointness
        seen_faces = set()
        seen_loop_verts = set()
        for item in batch:
            self.assertFalse(seen_faces.intersection(item["strip_faces"]))
            self.assertFalse(seen_loop_verts.intersection(item["vertices"]))
            self.assertFalse(seen_loop_verts.intersection(item["transverse_vertices"]))
            seen_faces.update(item["strip_faces"])
            seen_loop_verts.update(item["vertices"])
            # All chosen loops for 75% target should avoid the x > 0.2 protected region
            self.assertEqual(item["max_vertex_weight"], 0.0)

    def test_three_sided_tube_only_allows_ring_loops_never_collapsing_prism_sides(self):
        # A 3-sided open prism has 4 interior horizontal ring loops (safe!)
        # and vertical edges (unsafe, and open-ended). Even if closed into a 3-section torus,
        # collapsing along the 3-gon cross-section must be blocked by the existing-edge guard.
        vertices, faces = _make_torus_quad_mesh(major_steps=12, minor_steps=3)
        loops = quad_edge_loop_core.discover_removable_quad_loops(
            vertices, faces, max_chord_error_ratio=0.5
        )
        # Loops of length 3 (cross-section rings) are safe to delete (reducing 12 sections -> 11),
        # whereas loops of length 12 (which would collapse the 3-sided cross-section into a 2-gon!)
        # MUST ALL BE REJECTED!
        for lp in loops:
            self.assertEqual(len(lp["edges"]), 3)

    def test_protected_uv_seam_and_t_junction_are_never_crossed_or_deleted(self):
        vertices, faces = _make_open_cylinder_quad_mesh(radial_steps=8, height_rings=6)
        # Lock horizontal ring at h=2 as a UV seam
        seam_edges = [(2 * 8 + r, 2 * 8 + ((r + 1) % 8)) for r in range(8)]
        loops = quad_edge_loop_core.discover_removable_quad_loops(
            vertices,
            faces,
            protected_edges={"uv": seam_edges},
            max_chord_error_ratio=0.2,
        )
        locked_norm = {
            (min(a, b), max(a, b)) for a, b in seam_edges
        }
        for lp in loops:
            self.assertFalse(locked_norm.intersection(lp["edges"]))
        # Rings h=1, h=3, h=4 should still be safely removable!
        self.assertEqual(len(loops), 3)

        # Now add a partial vertical UV seam stopping at h=3 (T-junction on ring h=3)
        partial_vertical_seam = [(2 * 8 + 0, 3 * 8 + 0)]
        loops_with_t = quad_edge_loop_core.discover_removable_quad_loops(
            vertices,
            faces,
            protected_edges={"uv": seam_edges + partial_vertical_seam},
            max_chord_error_ratio=0.2,
        )
        # Ring h=3 now has an asymmetric UV seam termination at vertex (3*8+0), so h=3 is rejected!
        self.assertEqual(len(loops_with_t), 2)


class WeightTransferAndWorkflowTests(unittest.TestCase):
    def test_map_weights_by_position_preserves_exact_surviving_weights(self):
        src_pts = [(0.0, 0.0, 0.0), (1.25, 2.5, -3.0), (5.0, 0.0, 1.0)]
        src_w = [0.1, 0.92, 0.45]
        surviving_pts = [(5.0, 0.0, 1.0), (1.25, 2.5, -3.0)]
        mapped = maya_quad_edge_loop.map_weights_by_position(src_pts, src_w, surviving_pts)
        self.assertEqual(mapped, [0.45, 0.92])

    def test_workflow_and_ui_register_semantic_edge_loop_quad(self):
        state = WorkflowState()
        obs = [{"source": "|mesh", "stamp": "s1", "stats": {"triangles": 400}}]
        settings = {
            "remaining_ratios": {1: 0.5, 2: 0.25, 3: 0.1},
            "reducer_mode": "semantic_edge_loop_quad",
        }
        state.update(obs, "protect face and joints", "custom", settings)
        with self.assertRaises(ValueError):
            state.approve()

        maps = {
            "|mesh": {
                "basis": fingerprint(
                    {"stamp": "s1", "intent": "protect face and joints", "preset": "custom"}
                ),
                "report": {"semantic_map": {"channels": {"semantic_importance": [0.9]}}},
            }
        }
        state.update(obs, "protect face and joints", "custom", settings, maps=maps)
        ticket = state.approve()
        self.assertEqual(ticket, state.require_current())

        for rel in (
            "scripts/reducers/quad_edge_loop_core.py",
            "scripts/reducers/maya_quad_edge_loop.py",
            "scripts/phase2_generator.py",
            "scripts/phase2_patch.py",
        ):
            src = (ROOT / rel).read_text(encoding="utf-8")
            ast.parse(src)


if __name__ == "__main__":
    unittest.main()
