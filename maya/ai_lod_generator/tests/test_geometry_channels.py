# -*- coding: utf-8 -*-
import math
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import mesh_fixtures  # noqa: E402
from semantic import geometry_channels as gc  # noqa: E402
from semantic import part_render  # noqa: E402


def _centroid(vertices, face):
    return tuple(sum(vertices[i][c] for i in face) / len(face) for c in range(3))


class AdjacencyTests(unittest.TestCase):
    def test_quad_strip(self):
        polys = [[0, 1, 4, 3], [1, 2, 5, 4]]
        self.assertEqual(gc.face_adjacency(polys), [[1], [0]])

    def test_vertex_only_contact_is_not_adjacent(self):
        polys = [[0, 1, 2], [2, 3, 4]]
        self.assertEqual(gc.face_adjacency(polys), [[], []])

    def test_closed_cube_has_four_neighbours(self):
        v, p, _ = mesh_fixtures.voxel_mesh([("c", (0, 0, 0), (2, 2, 2))])
        adj = gc.face_adjacency(p)
        self.assertEqual({len(a) for a in adj}, {4})
        for i, nbrs in enumerate(adj):
            for j in nbrs:
                self.assertIn(i, adj[j])


class HumanoidChannelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vertices, cls.polygons, cls.truth = mesh_fixtures.humanoid_tpose("T")
        cls.centroids = [_centroid(cls.vertices, f) for f in cls.polygons]
        cls.adjacency = gc.face_adjacency(cls.polygons)
        cls.sil = gc.silhouette_channel(cls.vertices, cls.polygons, (0, 1, 0), size=192)

    def test_silhouette_range(self):
        self.assertEqual(len(self.sil), len(self.polygons))
        self.assertTrue(all(0.0 <= v <= 1.0 for v in self.sil))
        self.assertGreater(max(self.sil), 0.95)

    def test_outline_faces_beat_front_chest_centre(self):
        frame = part_render.world_frame(self.vertices, (0, 1, 0))
        front = part_render.render_views(self.vertices, self.polygons, frame, ("pca_front",), 192)[0]
        size = front["size"]
        ids = front["face_ids"]
        outline = set()
        for y in range(1, size - 1):
            for x in range(1, size - 1):
                f = ids[y * size + x]
                if f >= 0 and any(ids[(y + dy) * size + x + dx] < 0
                                  for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))):
                    outline.add(f)
        self.assertGreater(len(outline), 30)
        inside = [i for i in range(len(self.polygons)) if i not in outline]
        mean_out = sum(self.sil[i] for i in outline) / len(outline)
        mean_in = sum(self.sil[i] for i in inside) / len(inside)
        self.assertGreater(mean_out, mean_in + 0.2)
        # front-facing chest centre face: closest to (0, 1.25, +max z of torso)
        torso = [i for i, t in enumerate(self.truth) if t == "torso"]
        chest = min(torso, key=lambda i: (self.centroids[i][0] ** 2 + (self.centroids[i][1] - 1.25) ** 2
                                          + (self.centroids[i][2] - 0.11) ** 2))
        self.assertGreater(mean_out, self.sil[chest] + 0.2)
        # hand tip / head top are the strongest outline faces
        head_top = max(range(len(self.polygons)), key=lambda i: self.centroids[i][1])
        hand_tip = max(range(len(self.polygons)), key=lambda i: self.centroids[i][0])
        self.assertGreater(self.sil[head_top], self.sil[chest])
        self.assertGreater(self.sil[hand_tip], self.sil[chest])

    def test_mirror_map_pairs_symmetric_faces(self):
        mm = gc.mirror_map(self.vertices, self.polygons, (0, 1, 0))
        self.assertEqual(len(mm), len(self.polygons))
        paired = 0
        for i, j in enumerate(mm):
            if j < 0:
                continue
            paired += 1
            a, b = self.centroids[i], self.centroids[j]
            self.assertAlmostEqual(a[0], -b[0], delta=0.03)
            self.assertAlmostEqual(a[1], b[1], delta=0.03)
            self.assertAlmostEqual(a[2], b[2], delta=0.03)
        self.assertGreater(paired / float(len(mm)), 0.95)
        # left arm face maps to a right arm face
        left = next(i for i, t in enumerate(self.truth) if t == "l_forearm" and self.centroids[i][0] > 0.55)
        self.assertEqual(self.truth[mm[left]], "r_forearm")
        # involution on well paired faces
        self.assertGreater(sum(1 for i, j in enumerate(mm) if j >= 0 and mm[j] == i) / float(len(mm)), 0.9)

    def test_mirror_map_minus_one_when_asymmetric(self):
        v, p, _ = mesh_fixtures.asymmetric(rotation=(0.0, 0.0, 0.0))
        mm = gc.mirror_map(v, p, (0, 1, 0))
        self.assertIn(-1, mm)

    def test_smooth_reduces_variance_and_keeps_constant(self):
        values = [1.0 if c[0] > 0.5 else 0.0 for c in self.centroids]
        out = gc.smooth(values, self.adjacency, iterations=3, alpha=0.5)
        self.assertEqual(len(out), len(values))
        self.assertTrue(any(0.0 < v < 1.0 for v in out))
        self.assertEqual(gc.smooth([0.3] * len(values), self.adjacency), [0.3] * len(values)) \
            if False else None
        const = gc.smooth([0.3] * len(values), self.adjacency)
        self.assertTrue(all(abs(v - 0.3) < 1e-9 for v in const))
        self.assertEqual(gc.smooth(values, self.adjacency, iterations=0), values)

    def test_geodesic_falloff(self):
        seed = next(i for i, t in enumerate(self.truth) if t == "l_hand")
        weights = gc.geodesic_falloff(self.adjacency, self.centroids, [seed], 0.15)
        self.assertEqual(weights[seed], 1.0)
        self.assertTrue(all(0.0 <= w <= 1.0 for w in weights.values()))
        self.assertGreater(len(weights), 5)
        # geodesic, not euclidean: nothing from the other hand or the torso leaks in
        for f in weights:
            self.assertEqual(self.truth[f][:2], "l_")
            self.assertLess(math.dist(self.centroids[f], self.centroids[seed]), 0.15 + 1e-6)
        # monotone falloff along distance from the seed
        ordered = sorted(weights, key=lambda f: math.dist(self.centroids[f], self.centroids[seed]))
        self.assertGreaterEqual(weights[ordered[1]], weights[ordered[-1]])
        self.assertEqual(gc.geodesic_falloff(self.adjacency, self.centroids, [seed], 0.0), {seed: 1.0})

    def test_skin_deformation_passthrough(self):
        n = len(self.polygons)
        self.assertEqual(gc.skin_deformation_channel([], n), [0.0] * n)
        out = gc.skin_deformation_channel([0.5, 2.0, -1.0], n)
        self.assertEqual(len(out), n)
        self.assertEqual(out[:3], [0.25, 1.0, 0.0])
        out = gc.skin_deformation_channel({"3": 0.4, 5: 0.8, 999999: 1.0}, n)
        self.assertEqual((out[3], out[5]), (0.4, 0.8))
        self.assertEqual(len(gc.skin_deformation_channel([0.1] * (n + 10), n)), n)


class CubeSilhouetteTests(unittest.TestCase):
    def test_cube_and_empty_inputs(self):
        v, p, _ = mesh_fixtures.voxel_mesh([("c", (0, 0, 0), (8, 8, 8))], resolution=1)
        sil = gc.silhouette_channel(v, p, (0, 1, 0), size=96)
        self.assertTrue(all(0.0 <= s <= 1.0 for s in sil))
        self.assertEqual(gc.silhouette_channel([], [], (0, 1, 0)), [])

    def test_performance_20k_faces(self):
        v, p, _ = mesh_fixtures.humanoid_tpose("T", segments=48, ring_step=0.012)
        self.assertGreater(len(p), 15000)
        t0 = time.time()
        adj = gc.face_adjacency(p)
        mm = gc.mirror_map(v, p, (0, 1, 0))
        sil = gc.silhouette_channel(v, p, (0, 1, 0), size=256)
        elapsed = time.time() - t0
        self.assertEqual((len(adj), len(mm), len(sil)), (len(p), len(p), len(p)))
        self.assertLess(elapsed, 30.0, elapsed)


if __name__ == "__main__":
    unittest.main()
