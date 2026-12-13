# -*- coding: utf-8 -*-
import math
import sys
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

from semantic import lod_feedback as lf  # noqa: E402

PNG_SIG = b"\x89PNG\r\n\x1a\n"


def sphere(rings, segs, radius=1.0):
    """Closed quad/tri UV sphere: returns (vertices, polygons)."""
    verts = [(0.0, radius, 0.0)]
    for r in range(1, rings):
        phi = math.pi * r / rings
        for s in range(segs):
            th = 2.0 * math.pi * s / segs
            verts.append((radius * math.sin(phi) * math.cos(th), radius * math.cos(phi),
                          radius * math.sin(phi) * math.sin(th)))
    verts.append((0.0, -radius, 0.0))
    bottom = len(verts) - 1
    polys = []
    for s in range(segs):
        polys.append([0, 1 + (s + 1) % segs, 1 + s])
    for r in range(rings - 2):
        a = 1 + r * segs
        b = a + segs
        for s in range(segs):
            n = (s + 1) % segs
            polys.append([a + s, a + n, b + n, b + s])
    last = 1 + (rings - 2) * segs
    for s in range(segs):
        polys.append([last + s, last + (s + 1) % segs, bottom])
    return verts, polys


class LodFeedbackTest(unittest.TestCase):
    def test_identical_meshes_zero_error(self):
        v, p = sphere(8, 12)
        errors = lf.per_face_error(v, p, v, p)
        self.assertEqual(len(errors), len(p))
        # centroids of curved quads lie slightly off the (identical) surface only for
        # non-planar polys; triangles are exact, quads of a sphere are nearly planar
        self.assertLess(max(errors), 0.01)
        tri = [[a, b, c] for a, b, c in [(0, 1, 2), (1, 3, 2)]]
        tv = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0)]
        self.assertLess(max(lf.per_face_error(tv, tri, tv, tri)), 1e-12)

    def test_error_larger_where_lod_moved(self):
        v, p = sphere(10, 16)
        moved = [(x, y, z) if y < 0.5 else (x * 1.0, y + 0.3, z) for x, y, z in v]
        errors = lf.per_face_error(v, p, moved, p)
        top = [e for e, poly in zip(errors, p) if min(v[i][1] for i in poly) > 0.6]
        bottom = [e for e, poly in zip(errors, p) if max(v[i][1] for i in poly) < 0.0]
        self.assertTrue(top and bottom)
        self.assertGreater(sum(top) / len(top), 0.05)
        self.assertLess(max(bottom), 0.01)

    def test_decimated_lod_has_error_and_matches_brute_force(self):
        v, p = sphere(12, 16)
        lv, lp = sphere(4, 6)
        errors = lf.per_face_error(v, p, lv, lp)
        self.assertGreater(sum(errors) / len(errors), 0.005)
        # brute force reference on a few faces
        tris = lf._triangulate(lv, lp)
        grid_tris = [(lv[a][0], lv[a][1], lv[a][2], lv[b][0] - lv[a][0], lv[b][1] - lv[a][1], lv[b][2] - lv[a][2],
                      lv[c][0] - lv[a][0], lv[c][1] - lv[a][1], lv[c][2] - lv[a][2]) for a, b, c in tris]
        diag = lf._diagonal(v)
        for fi in (0, 17, 60, 120, len(p) - 1):
            poly = p[fi]
            cx = sum(v[i][0] for i in poly) / len(poly)
            cy = sum(v[i][1] for i in poly) / len(poly)
            cz = sum(v[i][2] for i in poly) / len(poly)
            best = min(lf._tri_dist_sq(cx, cy, cz, t) for t in grid_tris)
            self.assertAlmostEqual(errors[fi], math.sqrt(best) / diag, places=9)

    def test_empty_lod_and_extra_samples(self):
        v, p = sphere(6, 8)
        self.assertEqual(lf.per_face_error(v, p, [], []), [1.0] * len(p))
        e = lf.per_face_error(v, p, v, p, samples_per_face=3)
        self.assertEqual(len(e), len(p))

    def test_performance_20k_vs_5k(self):
        v, p = sphere(126, 160)  # ~20k faces
        lv, lp = sphere(63, 80)  # ~5k faces
        self.assertGreater(len(p), 19000)
        start = time.time()
        errors = lf.per_face_error(v, p, lv, lp)
        elapsed = time.time() - start
        self.assertEqual(len(errors), len(p))
        self.assertLess(elapsed, 60.0)

    def test_label_stats_aggregates(self):
        errors = [0.0, 0.1, 0.2, 0.3, 0.4, 0.0]
        labels = ["a", "a", "b", "b", "b", "c"]
        stats = lf.label_stats(errors, labels, ["x", "x", "y", "y", "y", "z"], ["left", "left", "right", "right", "right", "center"])
        by = {s["label"]: s for s in stats}
        self.assertEqual(stats[0]["label"], "b")
        self.assertAlmostEqual(by["a"]["mean"], 0.05)
        self.assertAlmostEqual(by["b"]["mean"], 0.3)
        self.assertAlmostEqual(by["b"]["p95"], 0.4)
        self.assertEqual(by["b"]["faces"], 3)
        self.assertEqual(by["b"]["category"], "y")
        self.assertEqual(by["b"]["side"], "right")
        self.assertEqual(by["c"]["faces"], 1)

    def test_images_are_png(self):
        v, p = sphere(8, 12)
        lv, lp = sphere(4, 6)
        errors = lf.per_face_error(v, p, lv, lp)
        img = lf.error_images(v, p, errors, (0.0, 1.0, 0.0), size=64)
        self.assertTrue(img.startswith(PNG_SIG))
        sheet = lf.comparison_sheet(v, p, lv, lp, None, size=64)
        self.assertTrue(sheet.startswith(PNG_SIG))
        self.assertNotEqual(img, sheet)
        # width = 3 views * 64 + 4 gaps * 4
        self.assertEqual(int.from_bytes(sheet[16:20], "big"), 3 * 64 + 4 * 4)
        self.assertEqual(int.from_bytes(sheet[20:24], "big"), 2 * 64 + 3 * 4)

    def test_evaluate(self):
        v, p = sphere(8, 12)
        lv, lp = sphere(4, 6)
        labels = ["top" if min(v[i][1] for i in poly) > 0.0 else "bottom" for poly in p]
        layers = {"face_labels": labels, "face_categories": ["c"] * len(p), "face_sides": ["center"] * len(p)}
        out = lf.evaluate({"vertices": v, "polygons": p}, {"vertices": lv, "polygons": lp}, layers, (0, 1, 0),
                          with_images=True)
        self.assertEqual(len(out["errors"]), len(p))
        self.assertEqual({s["label"] for s in out["stats"]}, {"top", "bottom"})
        self.assertEqual(out["summary"]["source_faces"], len(p))
        self.assertEqual(out["summary"]["lod_faces"], len(lp))
        self.assertGreater(out["summary"]["max_error"], 0.0)
        self.assertTrue(out["images"]["error_png"].startswith(PNG_SIG))
        same = lf.evaluate({"vertices": lv, "polygons": lp}, {"vertices": lv, "polygons": lp}, None)
        self.assertEqual(same["stats"][0]["label"], "all")
        self.assertLess(same["summary"]["max_error"], 0.01)


if __name__ == "__main__":
    unittest.main()
