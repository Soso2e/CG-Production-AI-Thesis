# -*- coding: utf-8 -*-
"""上下逆さま防止・3面図ランドマーク・重要度マップ手動修正UIの単体テスト."""

from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from pathlib import Path

TOOL_ROOT = Path(__file__).resolve().parents[1]
if str(TOOL_ROOT) not in sys.path:
    sys.path.insert(0, str(TOOL_ROOT))

from scripts.semantic import (
    contract,
    landmarks,
    part_labeler,
    part_render,
    segmentation,
)


def _bottom_heavy_pyramid():
    """下側が大きく張り出した Y-up メッシュ（従来 PCA skew で逆さまになっていた形状）."""
    vertices = [
        (-2.0, 0.0, -2.0),  # 0: 底面
        (2.0, 0.0, -2.0),   # 1
        (2.0, 0.0, 2.0),    # 2
        (-2.0, 0.0, 2.0),   # 3
        (-0.3, 4.0, -0.3),  # 4: 上端（細い頭側）
        (0.3, 4.0, -0.3),   # 5
        (0.3, 4.0, 0.3),    # 6
        (-0.3, 4.0, 0.3),   # 7
    ]
    faces = [
        [0, 3, 2, 1],  # 底面（y=0、面積大）
        [4, 5, 6, 7],  # 上面（y=4、面積小）
        [0, 1, 5, 4],
        [1, 2, 6, 5],
        [2, 3, 7, 6],
        [3, 0, 4, 7],
    ]
    return vertices, faces


class UprightAndLandmarkTests(unittest.TestCase):
    """正立3面図・ランドマーク逆投影・AI連携・手動修正UIの検証."""

    def test_pca_frame_respects_up_axis_for_bottom_heavy_mesh(self) -> None:
        vertices, faces = _bottom_heavy_pyramid()
        graph = segmentation.MeshGraph(vertices, faces)
        frame = graph.pca_frame(up_axis=(0.0, 1.0, 0.0))
        self.assertGreater(frame["axes"][0][1], 0.0)

    def test_world_frame_renders_top_of_mesh_at_top_of_image(self) -> None:
        vertices, faces = _bottom_heavy_pyramid()
        frame = part_render.world_frame(vertices, up_axis=(0.0, 1.0, 0.0))
        buf = part_render.rasterize(vertices, faces, frame, "pca_front", size=64)
        # 上側（y が小さい側）に細い上端が、下側（y が大きい側）に広い底面が来る
        top_hits = sum(1 for y in range(0, 24) for x in range(64) if buf["face_ids"][y * 64 + x] >= 0)
        bottom_hits = sum(1 for y in range(40, 64) for x in range(64) if buf["face_ids"][y * 64 + x] >= 0)
        self.assertGreater(top_hits, 0)
        self.assertGreater(bottom_hits, top_hits)

    def test_landmark_pick_brush_and_ai_prompt_integration(self) -> None:
        vertices, faces = _bottom_heavy_pyramid()
        frame = part_render.world_frame(vertices, up_axis=(0.0, 1.0, 0.0))
        buf = part_render.rasterize(vertices, faces, frame, "pca_front", size=64)
        face_id = landmarks.pick_face_at_pixel(buf, 32, 32)
        self.assertGreaterEqual(face_id, 0)

        brushed = landmarks.pick_faces_in_brush(buf, 32, 32, radius_px=12)
        self.assertIn(face_id, brushed)

        face_region = ["part_0"] * len(faces)
        enriched = landmarks.attach_landmarks_to_regions(
            [{"label": "顔・頭", "category": "head", "side": "center", "importance": 0.95,
              "view": "pca_front", "x": 32, "y": 16, "face_id": face_id}],
            face_region,
            ["part_0"],
        )
        self.assertEqual(enriched[0]["region_id"], "part_0")
        self.assertEqual(enriched[0]["region_number_in_image"], 0)

        doc = contract.new_document({"node": "|test", "face_count": len(faces), "triangle_count": 12, "component_count": 1})
        doc["regions"] = [{"region_id": "part_0", "partition": True, "role": "core", "face_indices": list(range(len(faces)))}]
        doc["user_landmarks"] = enriched
        messages = part_labeler.build_messages(doc, "顔を保護", "character")
        self.assertIn("user_landmarks", messages[1]["content"])
        self.assertIn("顔・頭", messages[1]["content"])

        part_labeler.apply_fallback(doc, "offline")
        sem = doc["regions"][0]["semantic"]
        self.assertEqual(sem["label"], "顔・頭")
        self.assertEqual(sem["label_source"], "user")
        self.assertGreaterEqual(sem["importance"]["semantic_importance"], 0.95)

    @unittest.skipUnless(
        importlib.util.find_spec("PySide6"),
        "PySide6 is checked by SonaTools Pure Python Regression and mayapy smoke",
    )
    def test_landmark_and_map_editor_dialog_pin_paint_and_undo(self) -> None:
        from PySide6 import QtWidgets
        from scripts.landmark_map_editor import LandmarkAndMapEditorDialog

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        vertices, faces = _bottom_heavy_pyramid()
        mesh_data = {
            "vertices": vertices,
            "polygons": faces,
            "face_edges": {i: [i] for i in range(len(faces))},
            "edge_count": 12,
        }
        dialog = LandmarkAndMapEditorDialog(
            source="|pyramid",
            mesh_data=mesh_data,
            report=None,
            render_size=64,
        )
        # 1) ランドマーク配置
        dialog._on_canvas_clicked("pca_front", 32, 32)
        self.assertEqual(len(dialog.landmarks), 1)
        self.assertEqual(dialog.landmarks[0]["label"], "顔・頭")

        # 2) 重要度マップペイント＆Undo
        dialog.mode_tabs.setCurrentIndex(1)
        dialog.paint_value_spin.setValue(0.95)
        dialog._push_undo()
        dialog._on_canvas_painted("pca_front", 32, 32)
        report = dialog.final_report()
        self.assertIsNotNone(report)
        self.assertTrue(len(report["semantic_map"]["manual_overrides"]) > 0)
        self.assertIn("component_projection", report["semantic_map"])

        dialog._undo()
        self.assertEqual(len(dialog.working_report["semantic_map"]["manual_overrides"]), 0)
        dialog.close()
        app.processEvents()


if __name__ == "__main__":
    unittest.main()
