# -*- coding: utf-8 -*-
"""viewport_capture / phase3_maya_metrics のカメラ非破壊・復元安全性テスト."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TOOL_ROOT = Path(__file__).resolve().parents[1]
if str(TOOL_ROOT) not in sys.path:
    sys.path.insert(0, str(TOOL_ROOT))

from scripts import phase3_maya_metrics, viewport_capture


class _FakeMayaCmds:
    """カメラ・パネル・playblast 操作を記録する最小 Maya cmds モック."""

    def __init__(self, fail_on_playblast: bool = False) -> None:
        self.fail_on_playblast = fail_on_playblast
        self.panel_camera = "|persp"
        self.isolate_state = False
        self.selection = ["|meshA"]
        self.nodes = {"|persp", "|persp|perspShape", "|meshA", "|meshA_lod1"}
        self.attrs = {
            "|persp|perspShape.orthographic": False,
            "|persp|perspShape.centerOfInterest": 10.0,
            "|persp|perspShape.orthographicWidth": 30.0,
            "|persp|perspShape.focalLength": 35.0,
            "|persp|perspShape.tumblePivot": [(0.0, 1.0, 0.0)],
        }
        self.matrices = {"|persp": [1.0] * 16}
        self.view_set_calls: list[tuple[str, dict]] = []
        self.view_fit_calls: list[str] = []
        self.xform_writes: list[str] = []
        self.created_cameras: list[str] = []
        self.deleted_nodes: list[str] = []

    def getPanel(self, **kwargs):
        if kwargs.get("withFocus"):
            return "modelPanel4"
        if kwargs.get("typeOf") == "modelPanel4":
            return "modelPanel"
        return ["modelPanel4"]

    def modelPanel(self, panel, query=False, edit=False, camera=None):
        if query:
            return self.panel_camera
        if edit and camera is not None:
            self.panel_camera = camera
        return panel

    def ls(self, *args, **kwargs):
        if kwargs.get("selection"):
            return list(self.selection)
        if args:
            name = args[0]
            return [name if name.startswith("|") else "|" + name]
        return []

    def nodeType(self, node):
        if "Shape" in node:
            return "camera"
        return "transform"

    def listRelatives(self, node, shapes=False, parent=False, **kwargs):
        if shapes:
            return [node + "|" + node.lstrip("|") + "Shape"]
        if parent:
            return [node.rsplit("|", 1)[0]]
        return []

    def isolateSelect(self, panel, query=False, state=None, **kwargs):
        if query and state:
            return self.isolate_state
        if state is not None:
            self.isolate_state = bool(state)
        return self.isolate_state

    def objExists(self, name):
        if "." in name:
            return name in self.attrs
        return name in self.nodes

    def getAttr(self, plug):
        return self.attrs[plug]

    def setAttr(self, plug, *values, **kwargs):
        if len(values) == 1:
            self.attrs[plug] = values[0]
        else:
            self.attrs[plug] = [tuple(values)]

    def xform(self, node, query=False, matrix=None, **kwargs):
        if query:
            return list(self.matrices.get(node, [1.0] * 16))
        self.xform_writes.append(node)
        self.matrices[node] = list(matrix)

    def camera(self, *args, edit=False, orthographic=None, name=None, **kwargs):
        if edit:
            shape = args[0]
            if orthographic is not None:
                self.attrs[shape + ".orthographic"] = bool(orthographic)
            return
        idx = len(self.created_cameras) + 1
        cam_t = f"|sona_ai_lod_capture_cam{idx}"
        cam_s = f"{cam_t}|sona_ai_lod_capture_cam{idx}Shape"
        self.nodes.update({cam_t, cam_s})
        self.attrs[cam_s + ".orthographic"] = False
        self.attrs[cam_s + ".centerOfInterest"] = 5.0
        self.attrs[cam_s + ".orthographicWidth"] = 10.0
        self.attrs[cam_s + ".focalLength"] = 35.0
        self.matrices[cam_t] = [1.0] * 16
        self.created_cameras.append(cam_t)
        return [cam_t, cam_s]

    def delete(self, node):
        self.deleted_nodes.append(node)
        self.nodes.discard(node)

    def select(self, *args, clear=False, **kwargs):
        if clear:
            self.selection = []
        elif args:
            first = args[0]
            self.selection = list(first) if isinstance(first, (list, tuple)) else [first]

    def currentTime(self, query=False):
        return 1.0

    def viewSet(self, camera, animate=False, **kwargs):
        self.view_set_calls.append((camera, dict(kwargs)))
        shape = camera + "|" + camera.lstrip("|") + "Shape"
        if any(kwargs.get(k) for k in ("front", "rightSide", "top")):
            self.attrs[shape + ".orthographic"] = True

    def viewFit(self, camera, **kwargs):
        self.view_fit_calls.append(camera)

    def playblast(self, filename="", **kwargs):
        if self.fail_on_playblast:
            raise RuntimeError("playblast failed")
        out = filename + ".0001.png"
        Path(out).write_bytes(b"png")
        return out


class ViewportCaptureSafetyTests(unittest.TestCase):
    """AI LOD のビューポート撮影がユーザーカメラを壊さないことを検証する."""

    def test_restore_state_restores_orthographic_flag(self) -> None:
        fake = _FakeMayaCmds()
        with patch.object(viewport_capture, "_cmds", return_value=fake):
            state = viewport_capture._camera_state("modelPanel4")
            fake.attrs["|persp|perspShape.orthographic"] = True
            viewport_capture._restore_state(state)
        self.assertFalse(fake.attrs["|persp|perspShape.orthographic"])
        self.assertEqual(fake.panel_camera, "|persp")

    def test_multiview_uses_temp_camera_and_never_mutates_user_persp(self) -> None:
        fake = _FakeMayaCmds()
        with patch.object(viewport_capture, "_cmds", return_value=fake), \
             patch.object(phase3_maya_metrics, "_cmds", return_value=fake), \
             patch.object(phase3_maya_metrics, "_silhouette_for_paths", return_value=0.05):
            result = phase3_maya_metrics.capture_multiview_silhouette(
                "|meshA", "|meshA_lod1", size=64, keep_images=False
            )
        self.assertEqual(result["view_count"], 4)
        self.assertEqual(fake.panel_camera, "|persp")
        self.assertFalse(fake.attrs["|persp|perspShape.orthographic"])
        # ユーザーの persp カメラには viewSet も viewFit も一切呼ばれないこと
        self.assertTrue(all(cam != "|persp" for cam, _ in fake.view_set_calls))
        self.assertTrue(all(cam != "|persp" for cam in fake.view_fit_calls))
        # 一時カメラは終了後にすべて削除されること
        self.assertEqual(set(fake.created_cameras), set(fake.deleted_nodes))

    def test_multiview_restores_user_camera_even_on_playblast_error(self) -> None:
        fake = _FakeMayaCmds(fail_on_playblast=True)
        with patch.object(viewport_capture, "_cmds", return_value=fake), \
             patch.object(phase3_maya_metrics, "_cmds", return_value=fake):
            result = phase3_maya_metrics.capture_multiview_silhouette(
                "|meshA", "|meshA_lod1", size=64, keep_images=False
            )
        self.assertEqual(result["view_count"], 0)
        self.assertEqual(fake.panel_camera, "|persp")
        self.assertFalse(fake.attrs["|persp|perspShape.orthographic"])
        self.assertEqual(set(fake.created_cameras), set(fake.deleted_nodes))


if __name__ == "__main__":
    unittest.main()
