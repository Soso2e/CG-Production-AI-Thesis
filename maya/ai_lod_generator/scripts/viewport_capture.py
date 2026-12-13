# -*- coding: utf-8 -*-
"""Safe single-view viewport captures for optional VLM comparison."""

from __future__ import annotations

import glob
import os
import shutil
import tempfile
from typing import Dict, Iterable, Optional


def _cmds():
    try:
        import maya.cmds as cmds
    except ImportError as exc:
        raise RuntimeError("viewport_capture must run inside Maya.") from exc
    return cmds


def _active_model_panel() -> str:
    cmds = _cmds()
    focused = cmds.getPanel(withFocus=True)
    if focused and cmds.getPanel(typeOf=focused) == "modelPanel":
        return focused
    visible_panels = cmds.getPanel(visiblePanels=True) or []
    visible = [
        panel for panel in visible_panels
        if cmds.getPanel(typeOf=panel) == "modelPanel"
    ]
    panels = visible or (cmds.getPanel(type="modelPanel") or [])
    if not panels:
        raise RuntimeError("VLMプレビューに利用できるModel Panelがありません。")
    return panels[0]


def _camera_state(panel: str) -> Dict[str, object]:
    cmds = _cmds()
    camera = cmds.modelPanel(panel, query=True, camera=True)
    camera_long = (cmds.ls(camera, long=True) or [camera])[0]
    camera_shape = camera_long
    if cmds.nodeType(camera_long) == "transform":
        shapes = cmds.listRelatives(camera_long, shapes=True, fullPath=True, type="camera") or []
        camera_shape = shapes[0] if shapes else camera_long
    camera_transform = camera_long
    if cmds.nodeType(camera_long) == "camera":
        parents = cmds.listRelatives(camera_long, parent=True, fullPath=True) or []
        camera_transform = parents[0] if parents else camera_long

    isolate_enabled = bool(cmds.isolateSelect(panel, query=True, state=True))
    isolate_members = []
    if isolate_enabled:
        try:
            isolate_set = cmds.isolateSelect(panel, query=True, viewObjects=True)
            if isolate_set:
                isolate_members = cmds.sets(isolate_set, query=True) or []
        except (RuntimeError, TypeError):
            isolate_members = []

    state: Dict[str, object] = {
        "panel": panel,
        "camera": camera_long,
        "camera_transform": camera_transform,
        "camera_shape": camera_shape,
        "matrix": cmds.xform(camera_transform, query=True, matrix=True, worldSpace=True),
        "selection": cmds.ls(selection=True, long=True) or [],
        "isolate": isolate_enabled,
        "isolate_members": isolate_members,
    }
    for attribute in ("orthographic", "centerOfInterest", "orthographicWidth", "focalLength"):
        plug = camera_shape + "." + attribute
        if cmds.objExists(plug):
            state[attribute] = cmds.getAttr(plug)
    tumble_plug = camera_shape + ".tumblePivot"
    if cmds.objExists(tumble_plug):
        try:
            tumble_val = cmds.getAttr(tumble_plug)
            if isinstance(tumble_val, (list, tuple)) and tumble_val:
                state["tumblePivot"] = tuple(tumble_val[0]) if isinstance(tumble_val[0], (list, tuple)) else tuple(tumble_val)
        except (RuntimeError, TypeError):
            pass
    return state


def _restore_state(state: Dict[str, object]) -> None:
    cmds = _cmds()
    panel = str(state["panel"])
    camera_shape = str(state["camera_shape"])
    if "orthographic" in state:
        ortho = bool(state["orthographic"])
        try:
            cmds.camera(camera_shape, edit=True, orthographic=ortho)
        except (RuntimeError, TypeError):
            plug = camera_shape + ".orthographic"
            if cmds.objExists(plug):
                try:
                    cmds.setAttr(plug, ortho)
                except RuntimeError:
                    pass
    try:
        cmds.modelPanel(panel, edit=True, camera=str(state["camera"]))
    except RuntimeError:
        pass
    try:
        cmds.xform(
            str(state["camera_transform"]),
            worldSpace=True,
            matrix=state["matrix"],
        )
    except RuntimeError:
        pass
    for attribute in ("centerOfInterest", "orthographicWidth", "focalLength"):
        if attribute not in state:
            continue
        plug = camera_shape + "." + attribute
        if cmds.objExists(plug):
            try:
                cmds.setAttr(plug, state[attribute])
            except RuntimeError:
                pass
    if "tumblePivot" in state:
        tumble_plug = camera_shape + ".tumblePivot"
        if cmds.objExists(tumble_plug):
            try:
                tx, ty, tz = state["tumblePivot"]
                cmds.setAttr(tumble_plug, tx, ty, tz, type="double3")
            except (RuntimeError, TypeError, ValueError):
                pass
    try:
        cmds.isolateSelect(panel, state=False)
        if bool(state["isolate"]):
            members = [
                node for node in state.get("isolate_members", []) if cmds.objExists(node)
            ]
            if members:
                cmds.select(members, replace=True)
                cmds.isolateSelect(panel, state=True)
                cmds.isolateSelect(panel, loadSelected=True)
            else:
                cmds.isolateSelect(panel, state=True)
    except RuntimeError:
        pass
    selection = [node for node in state.get("selection", []) if cmds.objExists(node)]
    if selection:
        cmds.select(selection, replace=True)
    else:
        cmds.select(clear=True)


def create_temp_camera_from_state(state: Dict[str, object]) -> tuple[str, str]:
    """元カメラの状態を複製した一時カメラを作成する.

    ユーザーのアクティブカメラ（例: persp）を viewSet や viewFit で直接
    変更しないようにするため、撮影専用の一時カメラを生成する。

    Args:
        state: ``_camera_state()`` が返したカメラ状態辞書。

    Returns:
        tuple[str, str]: 作成した一時カメラの ``(transform, shape)`` フルパス。
    """
    cmds = _cmds()
    temp_transform, temp_shape = cmds.camera(name="sona_ai_lod_capture_cam#")
    temp_transform = (cmds.ls(temp_transform, long=True) or [temp_transform])[0]
    temp_shape = (cmds.ls(temp_shape, long=True) or [temp_shape])[0]
    try:
        if "orthographic" in state:
            cmds.camera(temp_shape, edit=True, orthographic=bool(state["orthographic"]))
        if "matrix" in state:
            cmds.xform(temp_transform, worldSpace=True, matrix=state["matrix"])
        for attribute in ("centerOfInterest", "orthographicWidth", "focalLength"):
            if attribute in state and cmds.objExists(temp_shape + "." + attribute):
                cmds.setAttr(temp_shape + "." + attribute, state[attribute])
    except Exception:
        delete_temp_camera(temp_transform)
        raise
    return temp_transform, temp_shape


def delete_temp_camera(camera_transform: Optional[str]) -> None:
    """撮影用の一時カメラを安全に削除する.

    Args:
        camera_transform: 削除対象の一時カメラ Transform 名。
    """
    if not camera_transform:
        return
    cmds = _cmds()
    try:
        if cmds.objExists(camera_transform):
            cmds.delete(camera_transform)
    except RuntimeError:
        pass


def _resolve_playblast_path(result: Optional[str], stem: str) -> str:
    candidates = []
    if result:
        candidates.append(result)
    candidates.extend(glob.glob(stem + "*.png"))
    candidates.extend(glob.glob(stem + "*.jpg"))
    # Maya may return a sequence template (#### / %04d), not an existing file.
    # Filter before stat; otherwise one template invalidates every real image.
    existing = {path for path in candidates if os.path.isfile(path)}
    if existing:
        return max(existing, key=os.path.getmtime)
    raise RuntimeError("Viewportプレビュー画像を生成できませんでした。")


def capture_previews(
    source: str,
    candidates: Iterable[Dict[str, object]],
    size: int = 512,
    output_dir: Optional[str] = None,
    camera_override: Optional[str] = None,
) -> Dict[str, str]:
    """Capture source and candidate nodes from an isolated temporary camera.

    The active camera, selection, and isolate state are never mutated on the
    user's camera and are restored afterward.

    Args:
        source: 元メッシュのノード名。
        candidates: 候補メッシュ辞書（``label``, ``node``）の反復可能オブジェクト。
        size: 出力画像サイズ（正方形ピクセル）。
        output_dir: 出力先ディレクトリ。省略時は一時ディレクトリを作成。
        camera_override: 呼び出し側が用意した一時カメラ Transform。省略時は内部で作成・破棄する。

    Returns:
        Dict[str, str]: ラベルから生成画像パスへの辞書。
    """
    cmds = _cmds()
    panel = _active_model_panel()
    state = _camera_state(panel)
    directory = output_dir or tempfile.mkdtemp(prefix="sona_ai_lod_preview_")
    os.makedirs(directory, exist_ok=True)

    nodes = [("source", source)] + [
        (str(item.get("label")), str(item.get("node")))
        for item in candidates
        if item.get("label") and item.get("node")
    ]
    paths: Dict[str, str] = {}
    current_time = cmds.currentTime(query=True)
    owned_temp_camera: Optional[str] = None
    active_camera = camera_override

    try:
        if active_camera is None:
            owned_temp_camera, _ = create_temp_camera_from_state(state)
            active_camera = owned_temp_camera
        cmds.modelPanel(panel, edit=True, camera=active_camera)

        for index, (label, node) in enumerate(nodes):
            if not cmds.objExists(node):
                continue
            cmds.select(node, replace=True)
            cmds.isolateSelect(panel, state=True)
            cmds.isolateSelect(panel, loadSelected=True)
            # Fit source once; candidates share its camera.
            if index == 0:
                try:
                    cmds.viewFit(
                        active_camera,
                        all=False,
                        animate=False,
                        fitFactor=0.85,
                    )
                except (RuntimeError, TypeError):
                    cmds.viewFit(active_camera, all=False)

            stem = os.path.join(directory, label)
            result = cmds.playblast(
                format="image",
                filename=stem,
                compression="png",
                startTime=current_time,
                endTime=current_time,
                framePadding=4,
                forceOverwrite=True,
                viewer=False,
                showOrnaments=False,
                offScreen=True,
                percent=100,
                widthHeight=(int(size), int(size)),
                quality=100,
            )
            paths[label] = _resolve_playblast_path(result, stem)
        if "source" not in paths:
            raise RuntimeError("元メッシュのViewportプレビューを生成できませんでした。")
        return paths
    finally:
        _restore_state(state)
        delete_temp_camera(owned_temp_camera)


def cleanup_previews(preview_paths: Dict[str, str]) -> None:
    """Remove the common temporary preview directory."""
    paths = [os.path.abspath(path) for path in preview_paths.values() if path]
    if not paths:
        return
    common = os.path.commonpath(paths)
    directory = common if os.path.isdir(common) else os.path.dirname(common)
    if os.path.basename(directory).startswith("sona_ai_lod_preview_"):
        shutil.rmtree(directory, ignore_errors=True)
