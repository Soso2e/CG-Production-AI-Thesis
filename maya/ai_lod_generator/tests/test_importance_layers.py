# -*- coding: utf-8 -*-
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

from semantic import importance_layers as il  # noqa: E402
from semantic import map_builder  # noqa: E402
from semantic.presets import CHANNELS  # noqa: E402
from reducers import semantic_vertex_weights as svw  # noqa: E402

N = 8
LABELS = ["head"] * 3 + ["arm_l"] * 2 + ["arm_r"] * 2 + ["leg"]
CATS = ["head"] * 3 + ["limb"] * 4 + ["leg"]
SIDES = ["center"] * 3 + ["left"] * 2 + ["right"] * 2 + ["center"]


def make(base=0.4):
    return il.new_layers({c: [base] * N for c in CHANNELS}, LABELS, CATS, SIDES)


class ImportanceLayersTest(unittest.TestCase):
    def test_composite_of_untouched_layers_is_base(self):
        comp = il.composite(make(0.4))
        for ch in CHANNELS:
            self.assertEqual(comp[ch], [0.4] * N)

    def test_paint_set_composite_equals_value(self):
        layers = il.paint(make(0.4), "silhouette_importance", [0, 1], 0.9)
        comp = il.composite(layers)["silhouette_importance"]
        self.assertAlmostEqual(comp[0], 0.9)
        self.assertAlmostEqual(comp[1], 0.9)
        self.assertAlmostEqual(comp[2], 0.4)
        self.assertEqual(layers["user"]["strokes"][0]["label_hint"], "head")

    def test_paint_is_pure(self):
        src = make()
        before = json.dumps(src, sort_keys=True)
        il.paint(src, "silhouette", [0], 1.0)
        self.assertEqual(json.dumps(src, sort_keys=True), before)

    def test_paint_add_and_clamp(self):
        layers = il.paint(make(0.4), "texture_importance", [3], 0.25, mode="add")
        layers = il.paint(layers, "texture_importance", [3], 0.25, mode="add")
        self.assertAlmostEqual(il.composite(layers)["texture_importance"][3], 0.9)
        layers = il.paint(layers, "texture_importance", [3], 0.5, mode="add")
        self.assertEqual(il.composite(layers)["texture_importance"][3], 1.0)
        layers = il.paint(layers, "texture_importance", [3], -2.0, mode="add")
        self.assertEqual(il.composite(layers)["texture_importance"][3], 0.0)

    def test_mirror(self):
        mirror = [0, 1, 2, 5, 6, 3, 4, -1][:N]
        mirror[7] = -1
        layers = il.paint(make(0.4), "semantic_importance", [3], 0.95, mirror_map=mirror)
        comp = il.composite(layers)["semantic_importance"]
        self.assertAlmostEqual(comp[3], 0.95)
        self.assertAlmostEqual(comp[5], 0.95)
        self.assertAlmostEqual(comp[4], 0.4)
        self.assertTrue(layers["user"]["strokes"][0]["mirror"])
        # face without a mirror partner just paints itself
        layers = il.paint(make(0.4), "semantic_importance", [7], 0.1, mirror_map=mirror)
        self.assertAlmostEqual(il.composite(layers)["semantic_importance"][7], 0.1)

    def test_falloff_blends(self):
        layers = il.paint(make(0.0), "semantic_importance", [0], 1.0, falloff={1: 0.5, 0: 1.0})
        comp = il.composite(layers)["semantic_importance"]
        self.assertAlmostEqual(comp[0], 1.0)
        self.assertAlmostEqual(comp[1], 0.5)

    def test_saturated_value_can_be_painted_down_and_survives_ai_recomposition(self):
        layers = make(0.9)
        layers["ai"]["multipliers"] = {"*": {"semantic_importance": 2.0}}
        layers = il.paint(layers, "semantic_importance", [0], 0.0)
        changed = il.apply_suggestions(layers, [{"id": "keep", "target_label": "head",
                                                 "channel": "semantic", "delta": 0.5}])
        self.assertEqual(il.composite(changed)["semantic_importance"][:2], [0.0, 1.0])
        self.assertEqual(il.composite_faces(changed, [0])["semantic_importance"][0], 0.0)

    def test_paint_overrides_adaptive_region_weights_at_full_coverage(self):
        layers = il.paint(make(0.7), "combined", [0], 0.0)
        layers = il.paint(layers, "combined", [1], 1.0)
        report = {"semantic_map": il.to_semantic_map(layers)}
        plan = svw.compute_budget_guided_vertex_weights(
            report, 3, .1, faces=[[0, 1], [1, 2]], face_region=["r", "r"],
            budget_allocation={"regions": {"r": {"source_triangles": 10, "target_triangles": 10}}})
        self.assertEqual(plan["vertex_weights"], [0.0, 0.5, 1.0])

    def test_combined_painting_reaches_target(self):
        layers = il.paint(make(0.2), "combined", [0, 4], 0.8)
        comp = il.composite(layers)
        combined = il.combined(comp, layers["ai"]["channel_mix"])
        self.assertAlmostEqual(combined[0], 0.8, places=2)
        self.assertAlmostEqual(combined[4], 0.8, places=2)
        self.assertAlmostEqual(combined[1], il.combined({c: [0.2] for c in CHANNELS}, None)[0])
        # channels with weight moved together, texture (lower mix) moved less or equal
        self.assertGreater(comp["semantic_importance"][0], 0.2)
        self.assertGreaterEqual(comp["semantic_importance"][0], comp["texture_importance"][0])

    def test_combined_zero_mix_channel_untouched(self):
        layers = make(0.2)
        layers["ai"]["channel_mix"]["texture_importance"] = 0.0
        layers = il.paint(layers, "combined", [0], 0.7)
        self.assertAlmostEqual(il.composite(layers)["texture_importance"][0], 0.2)

    def test_combined_function_uses_reducer_weights(self):
        chans = {c: [0.0, 1.0] for c in CHANNELS}
        out = il.combined(chans, None)
        self.assertEqual(out[0], 0.0)
        self.assertAlmostEqual(out[1], 1.0)
        # single strong channel still protects (max blend)
        single = {c: [0.0] for c in CHANNELS}
        single["silhouette_importance"] = [1.0]
        w = svw.effective_channel_weights(None, None)
        mean = w["silhouette_importance"] / sum(w.values())
        self.assertAlmostEqual(il.combined(single, None)[0], 0.5 * mean + 0.5)
        # mix can switch a channel off
        self.assertAlmostEqual(il.combined(single, {"silhouette_importance": 0.0})[0], 0.0)

    def test_multipliers(self):
        layers = make(0.4)
        layers["ai"]["multipliers"] = {"head": {"semantic_importance": 1.5}, "limb": {"semantic_importance": 0.5}}
        comp = il.composite(layers)["semantic_importance"]
        self.assertAlmostEqual(comp[0], 0.6)
        self.assertAlmostEqual(comp[3], 0.2)
        self.assertAlmostEqual(comp[7], 0.4)
        # paint "set" still lands exactly on the value through a multiplier
        layers = il.paint(layers, "semantic_importance", [0, 3], 0.9)
        comp = il.composite(layers)["semantic_importance"]
        self.assertAlmostEqual(comp[0], 0.9)
        self.assertAlmostEqual(comp[3], 0.9)

    def test_suggestions_applied_by_label(self):
        sug = [{"id": "a1", "target_label": "arm_l", "channel": "deformation_importance", "delta": 0.3,
                "reason": "elbow", "source": "ai"},
               {"id": "a2", "target_label": "nope", "channel": "deformation_importance", "delta": 0.3,
                "reason": "", "source": "rule"}]
        layers = il.apply_suggestions(make(0.4), sug)
        comp = il.composite(layers)["deformation_importance"]
        self.assertAlmostEqual(comp[3], 0.7)
        self.assertAlmostEqual(comp[4], 0.7)
        self.assertAlmostEqual(comp[5], 0.4)
        self.assertEqual([a["id"] for a in layers["ai"]["accepted"]], ["a1"])
        # idempotent by id
        again = il.apply_suggestions(layers, sug)
        self.assertAlmostEqual(il.composite(again)["deformation_importance"][3], 0.7)
        # user delta stacks on top of AI delta
        painted = il.paint(layers, "deformation_importance", [3], 0.5)
        self.assertAlmostEqual(il.composite(painted)["deformation_importance"][3], 0.5)

    def test_json_round_trip_and_int_keys(self):
        layers = il.paint(make(0.4), "silhouette_importance", [1, 2], 0.9)
        layers = il.apply_suggestions(layers, [{"id": "x", "target_label": "leg", "channel": "silhouette",
                                                "delta": -0.2, "reason": "", "source": "rule"}])
        loaded = json.loads(json.dumps(layers))
        self.assertEqual(il.composite(loaded), il.composite(layers))
        self.assertEqual(il.to_semantic_map(loaded)["manual_overrides"], il.to_semantic_map(layers)["manual_overrides"])
        # int keys are accepted too
        loaded["user"]["deltas"]["silhouette_importance"] = {1: 0.5}
        self.assertAlmostEqual(il.composite(loaded)["silhouette_importance"][1], 0.9)
        # painting a round-tripped doc continues to work
        painted = il.paint(loaded, "silhouette_importance", [1], 0.1)
        self.assertAlmostEqual(il.composite(painted)["silhouette_importance"][1], 0.1)

    def test_to_semantic_map_is_superset_of_build_face_map(self):
        legacy = map_builder.build_face_map(N, [], {"global_weights": {}})
        layers = il.paint(make(0.4), "silhouette_importance", [1], 0.9)
        sem = il.to_semantic_map(layers, region_assignments=[{"region_id": "r"}], unresolved=["u2", "u1"])
        for key in legacy:
            self.assertIn(key, sem)
        self.assertEqual(sem["face_count"], N)
        self.assertEqual(sem["layers_version"], 1)
        self.assertEqual(len(sem["combined"]), N)
        self.assertEqual(sem["unresolved_region_ids"], ["u1", "u2"])
        self.assertEqual(sem["manual_overrides"],
                         [{"channel": "silhouette_importance", "face": 1, "value": sem["channels"]["silhouette_importance"][1]}])
        self.assertEqual(set(sem["channel_summaries"]), set(CHANNELS))
        self.assertAlmostEqual(sem["channel_summaries"]["silhouette_importance"]["maximum"], 0.9)

    def test_semantic_map_works_with_reducer_functions(self):
        layers = il.paint(make(0.1), "semantic_importance", [0, 1], 1.0)
        sem = il.to_semantic_map(layers)
        # component projection like workflow does, one vertex per face
        proj = {ch: {"vertex_values": list(sem["channels"][ch])} for ch in CHANNELS}
        report = {"semantic_map": {"component_projection": proj}}
        verts = svw.extract_vertex_channels(report, N)
        self.assertEqual(verts["semantic_importance"], sem["channels"]["semantic_importance"])
        out = svw.compute_vertex_protection_weights(report, N)
        self.assertGreater(out["vertex_weights"][0], out["vertex_weights"][7])
        # region_review style override replay through map_builder
        replay = map_builder.build_face_map(N, [], {"global_weights": {}})
        for ov in sem["manual_overrides"]:
            replay = map_builder.apply_face_override(replay, ov["channel"], [ov["face"]], ov["value"])
        self.assertAlmostEqual(replay["channels"]["semantic_importance"][0], 1.0)

    def test_user_delta_summary(self):
        layers = il.paint(make(0.4), "silhouette_importance", [3, 4], 0.9)  # arm_l +0.5
        layers = il.paint(layers, "silhouette_importance", [0], 0.2)  # head -0.2
        rows = il.user_delta_summary(layers)
        by = {r["label"]: r for r in rows}
        self.assertEqual(by["arm_l"]["faces"], 2)
        self.assertAlmostEqual(by["arm_l"]["mean_delta"], 0.5)
        self.assertEqual(by["arm_l"]["side"], "left")
        self.assertEqual(by["arm_l"]["category"], "limb")
        self.assertAlmostEqual(by["head"]["mean_delta"], -0.2)
        self.assertEqual(by["head"]["channel"], "silhouette_importance")
        self.assertEqual(il.user_delta_summary(make()), [])


class PaintHotPathTest(unittest.TestCase):
    """Brush hot path: in-place painting, stroke merging, incremental composite."""

    def test_inplace_matches_pure_and_reports_touched(self):
        for channel in ("silhouette_importance", "combined"):
            for mode, value in (("set", 0.85), ("add", -0.2)):
                pure = il.paint(make(), channel, [0, 3], value, mode=mode, mirror_map=[-1, -1, -1, 5, -1, 3, -1, -1],
                                falloff={1: 0.5})
                live = make()
                touched = set()
                out = il.paint(live, channel, [0, 3], value, mode=mode, mirror_map=[-1, -1, -1, 5, -1, 3, -1, -1],
                               falloff={1: 0.5}, inplace=True, touched=touched)
                self.assertIs(out, live)
                self.assertEqual(touched, {0, 1, 3, 5})
                self.assertEqual(il.composite(live), il.composite(pure))

    def test_stroke_id_merges_drag_events(self):
        layers = make()
        for face in range(4):
            il.paint(layers, "semantic_importance", [face], 0.9, inplace=True, stroke_id=7)
        il.paint(layers, "semantic_importance", [5], 0.9, inplace=True, stroke_id=8)
        strokes = layers["user"]["strokes"]
        self.assertEqual(len(strokes), 2)
        self.assertEqual(strokes[0]["faces_count"], 4)
        self.assertEqual(strokes[0]["label_hint"], "head")
        json.loads(json.dumps(layers))

    def test_composite_faces_matches_composite(self):
        layers = il.paint(make(0.3), "combined", [1, 4, 6], 0.8)
        layers["ai"]["multipliers"] = {"limb": {"deformation_importance": 1.4}}
        full = il.composite(layers)
        part = il.composite_faces(layers, [1, 4, 6, 99])
        for ch in CHANNELS:
            self.assertEqual(sorted(part[ch]), [1, 4, 6])
            for f, v in part[ch].items():
                self.assertAlmostEqual(v, full[ch][f])


class ChannelMixReductionTests(unittest.TestCase):
    def test_default_mix_does_not_change_reduction_weights(self):
        report = {"importance_layers": {"ai": {"channel_mix": dict(svw.DEFAULT_UI_WEIGHTS)}}}
        self.assertEqual(svw.effective_channel_weights(report), svw.effective_channel_weights(None))

    def test_ai_channel_mix_scales_reduction_weights(self):
        mix = dict(svw.DEFAULT_UI_WEIGHTS)
        mix["silhouette_importance"] = 0.5
        mix["gameplay_importance"] = 0.0  # clamped: never fully off
        report = {"importance_layers": {"ai": {"channel_mix": mix}}}
        base = svw.effective_channel_weights(None)
        scaled = svw.effective_channel_weights(report)
        self.assertAlmostEqual(scaled["silhouette_importance"], base["silhouette_importance"] * 0.5)
        self.assertAlmostEqual(scaled["gameplay_importance"], base["gameplay_importance"] * 0.25)
        self.assertAlmostEqual(scaled["semantic_importance"], base["semantic_importance"])


if __name__ == "__main__":
    unittest.main()
