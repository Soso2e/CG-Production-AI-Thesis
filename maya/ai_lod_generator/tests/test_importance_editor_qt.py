# -*- coding: utf-8 -*-
"""Importance Map v2 editor (Qt, offscreen) and workflow layer routing."""
import importlib.util
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from mesh_fixtures import humanoid_tpose  # noqa: E402


def _mesh():
    v, p, labels = humanoid_tpose()
    return {"vertices": v, "polygons": p, "face_edges": {i: [i] for i in range(len(p))}, "edge_count": len(p)}, labels


@unittest.skipUnless(importlib.util.find_spec("PySide6") or importlib.util.find_spec("PySide2"), "Qt not installed")
class EditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from scripts.qt_compat import QtWidgets
        cls.QtWidgets = QtWidgets
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        cls.mesh, cls.truth = _mesh()

    def _dialog(self, **kw):
        from scripts.landmark_map_editor import LandmarkAndMapEditorDialog
        return LandmarkAndMapEditorDialog(source="|man", mesh_data=self.mesh, report=None, render_size=96, **kw)

    def test_template_base_without_report_and_paint_modes(self):
        d = self._dialog()
        d.mode_tabs.setCurrentIndex(1)
        self.assertEqual(d.channel_combo.itemData(0), "combined")
        self.assertIsNotNone(d.layers)
        self.assertTrue(d._layer_info["template_used"])
        faces = [i for i, n in enumerate(self.truth) if n == "l_hand"]
        d.mirror_check.setChecked(True)
        d.paint_value_spin.setValue(0.05)
        d._push_undo()
        d._paint_faces(faces)
        report = d.final_report()
        self.assertIn("importance_layers", report)
        self.assertIn("combined", report["semantic_map"])
        right = [i for i, n in enumerate(self.truth) if n == "r_hand"]
        comb = report["semantic_map"]["combined"]
        self.assertLess(sum(comb[i] for i in faces) / len(faces), 0.3)
        self.assertLess(sum(comb[i] for i in right) / len(right), 0.3)  # mirrored
        # add mode (signed)
        d.paint_op_combo.setCurrentIndex(1)
        self.assertEqual(d.paint_value_spin.minimum(), -1.0)
        d.paint_value_spin.setValue(-0.2)
        d._push_undo()
        d._paint_faces(faces[:5])
        # view layers / diverging
        for i in range(d.view_layer_combo.count()):
            d.view_layer_combo.setCurrentIndex(i)
        d.view_layer_combo.setCurrentIndex(3)
        values, is_delta = d._view_values("combined", "user")
        self.assertTrue(is_delta)
        self.assertTrue(any(abs(v) > 0.05 for v in values))
        d._undo()
        d._undo()
        self.assertEqual(len(d.working_report["semantic_map"]["manual_overrides"]), 0)
        d.close()

    def test_region_click_selects_whole_label_and_suggestions(self):
        d = self._dialog(on_propose_from_paint=lambda rep: {"mode": "fallback", "suggestions": [
            {"id": "x", "target_label": d.layers["face_labels"][0], "channel": "silhouette_importance",
             "delta": 0.2, "reason": "r", "source": "rule"}]})
        d.mode_tabs.setCurrentIndex(1)
        d.paint_mode_combo.setCurrentIndex(1)
        buf = d.buffers["pca_front"]
        face = next(f for f in buf["face_ids"] if f >= 0)
        label = d.layers["face_labels"][face]
        faces, _ = d._region_faces(face)
        self.assertEqual(set(faces), {i for i, n in enumerate(d.layers["face_labels"]) if n == label})
        d._push_undo()
        d._paint_faces(faces, use_falloff=False)
        d.smooth_check.setChecked(True)
        d._paint_faces(faces[:3])
        d._ai_interpret_paint()
        self.assertEqual(d.suggestion_list.count(), 1)
        d._accept_suggestions()
        self.assertEqual(d.suggestion_list.count(), 0)
        self.assertEqual(len(d.layers["ai"]["accepted"]), 1)
        d._rebuild_template()
        self.assertTrue(d.layers["user"]["targets"]["semantic_importance"])
        d.close()

    def test_incremental_brush_matches_full_redraw(self):
        from scripts.semantic import importance_layers
        d = self._dialog()
        d.mode_tabs.setCurrentIndex(1)
        d.mirror_check.setChecked(True)
        d.smooth_check.setChecked(True)
        view = "pca_front"
        for layer_index in (0, 3):  # 最終 / 手塗り差分
            d.view_layer_combo.setCurrentIndex(layer_index)
            d._push_undo()
            for x in range(40, 56, 3):
                d._on_canvas_painted(view, x, 30)
            incremental = {name: bytes(raw) for name, raw in d._view_raw.items()}
            cached = {ch: list(v) for ch, v in d._comp_cache["final"].items()}
            self.assertEqual(cached, importance_layers.composite(d.layers))
            d._bump()
            d._refresh_canvases()
            for name, raw in d._view_raw.items():
                self.assertEqual(incremental[name], bytes(raw), name)
        d._undo()
        d._undo()
        self.assertEqual(d.layers["user"]["deltas"].get("semantic_importance", {}), {})
        d.close()


class WorkflowRoutingTests(unittest.TestCase):
    def test_apply_suggestions_and_paint_route(self):
        from scripts.semantic import importance_layers, importance_pipeline, workflow
        mesh, _ = _mesh()
        layers, _ = importance_pipeline.build_layers(mesh, ai_settings={"evaluation_mode": "rule_based"})
        n = len(mesh["polygons"])
        report = {"source": "|man", "source_stats": {"faces": n, "vertices": len(mesh["vertices"]), "edges": n},
                  "importance_layers": layers, "semantic_map": importance_layers.to_semantic_map(layers)}
        original = workflow._project_components
        workflow._project_components = lambda rep, smap, mesh=None: smap.setdefault("component_projection", {})
        self.addCleanup(setattr, workflow, "_project_components", original)
        label = layers["face_labels"][0]
        out = workflow.apply_suggestions(report, [{"id": "a", "target_label": label, "channel": "silhouette",
                                                   "delta": 0.3, "source": "rule"}])
        self.assertEqual(len(out["importance_layers"]["ai"]["accepted"]), 1)
        self.assertEqual(report["importance_layers"]["ai"]["accepted"], [])
        out = workflow.apply_manual_override(out, "semantic_importance", [0, 1], 0.99)
        self.assertAlmostEqual(out["semantic_map"]["channels"]["semantic_importance"][0], 0.99, places=6)
        self.assertTrue(out["semantic_map"]["manual_overrides"])
        res = workflow.propose_from_paint(out, {"evaluation_mode": "rule_based"})
        self.assertIn("suggestions", res)


if __name__ == "__main__":
    unittest.main()
