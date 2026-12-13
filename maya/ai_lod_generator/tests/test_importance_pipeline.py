# -*- coding: utf-8 -*-
"""Importance pipeline (module F): template path, non-humanoid fallback, rebuild keeping user layers."""
import statistics
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from mesh_fixtures import humanoid_tpose, sphere_mesh  # noqa: E402
from semantic import importance_layers, importance_pipeline  # noqa: E402

RULE = {"evaluation_mode": "rule_based"}


def _avg(values, faces):
    return sum(values[i] for i in faces) / float(len(faces))


class PipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        v, p, labels = humanoid_tpose()
        cls.mesh = {"vertices": v, "polygons": p}
        cls.truth = labels
        cls.layers, cls.info = importance_pipeline.build_layers(cls.mesh, (0, 1, 0), ai_settings=RULE)

    def test_humanoid_uses_template_with_variance(self):
        self.assertTrue(self.info["is_humanoid"])
        self.assertTrue(self.info["template_used"])
        self.assertEqual(self.info["mode"], "fallback")
        comp = importance_layers.composite(self.layers)
        combined = importance_layers.combined(comp, self.layers["ai"]["channel_mix"])
        self.assertGreater(statistics.pstdev(combined), 0.1)
        self.assertEqual(self.layers["face_count"], len(self.mesh["polygons"]))

    def test_user_edited_part_overrides_template_on_humanoid(self):
        from semantic.presets import CHANNELS
        n = len(self.mesh["polygons"])
        head = [i for i, name in enumerate(self.truth) if name == "head"]
        others = [i for i in range(n) if i not in set(head)]

        def document(label_source):
            regions = [
                {"region_id": "part:00", "partition": True, "face_indices": head,
                 "semantic": {"label": "x", "category": "head", "side": "center", "label_source": label_source,
                              "importance": {c: 0.0 for c in CHANNELS}}},
                {"region_id": "part:01", "partition": True, "face_indices": others,
                 "semantic": {"label": "y", "category": "torso", "side": "center", "label_source": "ai",
                              "importance": {c: 0.5 for c in CHANNELS}}}]
            region_of = ["part:01"] * n
            for i in head:
                region_of[i] = "part:00"
            return {"face_region": region_of, "regions": regions}

        untouched, _ = importance_pipeline.build_layers(self.mesh, (0, 1, 0), region_contract=document("ai"),
                                                        base_only=True)
        edited, info = importance_pipeline.build_layers(self.mesh, (0, 1, 0), region_contract=document("user"),
                                                        base_only=True)
        self.assertEqual(info["user_part_faces"], len(head))
        self.assertGreater(_avg(untouched["base"]["semantic_importance"], head), 0.5)
        self.assertAlmostEqual(_avg(edited["base"]["semantic_importance"], head), 0.0, places=6)
        # faces outside the edited part keep the template values
        self.assertEqual([edited["base"]["semantic_importance"][i] for i in others],
                         [untouched["base"]["semantic_importance"][i] for i in others])

    def test_head_and_hands_beat_torso_back(self):
        comp = importance_layers.composite(self.layers)
        combined = importance_layers.combined(comp, self.layers["ai"]["channel_mix"])
        verts = self.mesh["vertices"]
        polys = self.mesh["polygons"]
        by = {}
        for i, name in enumerate(self.truth):
            by.setdefault(name, []).append(i)
        back = [i for i in by["torso"] if sum(verts[k][2] for k in polys[i]) / len(polys[i]) < -0.05]
        self.assertTrue(back)
        torso_back = _avg(combined, back)
        self.assertGreater(_avg(combined, by["head"]), torso_back)
        self.assertGreater(_avg(combined, by["l_hand"] + by["r_hand"]), torso_back)

    def test_elbow_deformation_beats_forearm_mid(self):
        deform = importance_layers.composite(self.layers)["deformation_importance"]
        verts = self.mesh["vertices"]
        polys = self.mesh["polygons"]
        arm = [i for i, n in enumerate(self.truth) if n in ("l_upper_arm", "l_forearm")]

        def x(i):
            return sum(verts[k][0] for k in polys[i]) / len(polys[i])
        elbow = [i for i in arm if abs(x(i) - 0.14 - 0.39) < 0.05]
        mid = [i for i in arm if abs(x(i) - 0.14 - 0.53) < 0.05 or abs(x(i) - 0.14 - 0.55) < 0.05]
        self.assertTrue(elbow and mid)
        self.assertGreater(_avg(deform, elbow), _avg(deform, mid))

    def test_pins_are_enriched_and_accepted(self):
        pins = [{"face_id": 0, "label": "顔・頭", "category": "head"}]
        layers, info = importance_pipeline.build_layers(self.mesh, (0, 1, 0), pins=pins, ai_settings=RULE)
        self.assertEqual(info["pins"], 1)
        self.assertEqual(layers["face_count"], len(self.mesh["polygons"]))

    def test_rebuild_base_keeps_user_layer(self):
        mid = len(self.mesh["polygons"]) // 2
        painted = importance_layers.paint(self.layers, "combined", [mid], 0.9)
        fresh, _ = importance_pipeline.build_layers(self.mesh, (0, 1, 0), ai_settings=RULE, base_only=True)
        merged = importance_pipeline.rebuild_base(painted, fresh)
        self.assertEqual(merged["user"], painted["user"])
        self.assertEqual(merged["base"], fresh["base"])

    def test_layer_context(self):
        ctx = importance_pipeline.layer_context(self.mesh, (0, 1, 0))
        n = len(self.mesh["polygons"])
        self.assertEqual(len(ctx["adjacency"]), n)
        self.assertEqual(len(ctx["centroids"]), n)
        self.assertEqual(len(ctx["mirror_map"]), n)
        self.assertIs(ctx, importance_pipeline.layer_context(self.mesh, (0, 1, 0)))


class NonHumanoidTests(unittest.TestCase):
    def test_sphere_does_not_crash_and_silhouette_not_flat(self):
        v, p = sphere_mesh()
        layers, info = importance_pipeline.build_layers({"vertices": v, "polygons": p}, ai_settings=RULE)
        self.assertFalse(info["template_used"])
        sil = layers["base"]["silhouette_importance"]
        self.assertEqual(len(sil), len(p))
        self.assertGreater(max(sil) - min(sil), 0.05)

    def test_region_contract_semantics_are_smoothed(self):
        v, p = sphere_mesh(segments=12, rings=8)
        n = len(p)
        half = n // 2
        sem = lambda label, val: {"label": label, "category": "torso", "side": "center", "confidence": 0.9,
                                  "importance": {c: val for c in importance_layers.CHANNELS}}
        doc = {"face_region": ["a"] * half + ["b"] * (n - half),
               "regions": [
                   {"region_id": "a", "partition": True, "semantic": sem("top", 0.9)},
                   {"region_id": "b", "partition": True, "semantic": sem("bottom", 0.1)}]}
        layers, info = importance_pipeline.build_layers({"vertices": v, "polygons": p}, region_contract=doc,
                                                        skin_deformation=[0.3] * n, ai_settings=RULE)
        self.assertEqual(set(layers["face_labels"]), {"top", "bottom"})
        values = layers["base"]["semantic_importance"]
        self.assertTrue(any(0.15 < x < 0.85 for x in values))
        self.assertGreaterEqual(min(layers["base"]["deformation_importance"]), 0.3 - 1e-9)


if __name__ == "__main__":
    unittest.main()
