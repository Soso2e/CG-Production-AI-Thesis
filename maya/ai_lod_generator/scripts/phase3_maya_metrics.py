# -*- coding: utf-8 -*-
"""Maya adapters for Phase 3 geometric, visual, and preservation metrics."""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from . import phase3_metrics, scene_analyzer, viewport_capture


def _cmds():
    try:
        import maya.cmds as cmds
    except ImportError as exc:
        raise RuntimeError("Phase 3 Maya metrics must run inside Maya.") from exc
    return cmds


def _om():
    try:
        import maya.api.OpenMaya as om
    except ImportError as exc:
        raise RuntimeError("Maya Python API 2.0 is required.") from exc
    return om


def _dag_path(transform: str):
    om = _om()
    selection = om.MSelectionList()
    selection.add(transform)
    path = selection.getDagPath(0)
    if path.apiType() == om.MFn.kTransform:
        path.extendToShape()
    return path


def mesh_points_normals(transform: str) -> Tuple[List[List[float]], List[List[float]]]:
    om = _om()
    mesh = om.MFnMesh(_dag_path(transform))
    points = mesh.getPoints(om.MSpace.kWorld)
    normals = mesh.getVertexNormals(True, om.MSpace.kWorld)
    return (
        [[float(point.x), float(point.y), float(point.z)] for point in points],
        [[float(normal.x), float(normal.y), float(normal.z)] for normal in normals],
    )


def _material_boundary_count(transform: str) -> int:
    om = _om()
    path = _dag_path(transform)
    mesh = om.MFnMesh(path)
    _shaders, face_shader_indices = mesh.getConnectedShaders(path.instanceNumber())
    iterator = om.MItMeshEdge(path)
    count = 0
    while not iterator.isDone():
        faces = iterator.getConnectedFaces()
        if len(faces) == 2:
            first = int(face_shader_indices[faces[0]]) if faces[0] < len(face_shader_indices) else -1
            second = int(face_shader_indices[faces[1]]) if faces[1] < len(face_shader_indices) else -1
            if first != second:
                count += 1
        iterator.next()
    return count


def _uv_seam_count(transform: str) -> int:
    """Count geometric edges whose adjacent faces use different UV IDs."""
    om = _om()
    path = _dag_path(transform)
    mesh = om.MFnMesh(path)
    try:
        uv_set = mesh.currentUVSetName()
    except RuntimeError:
        return 0
    edge_iterator = om.MItMeshEdge(path)
    polygon_iterator = om.MItMeshPolygon(path)
    seam_count = 0
    while not edge_iterator.isDone():
        faces = [int(item) for item in edge_iterator.getConnectedFaces()]
        if len(faces) == 2:
            edge_vertices = (
                int(edge_iterator.vertexId(0)),
                int(edge_iterator.vertexId(1)),
            )
            face_uv_pairs = []
            for face_id in faces:
                polygon_iterator.setIndex(face_id)
                vertices = [int(item) for item in polygon_iterator.getVertices()]
                try:
                    uv_ids = [int(polygon_iterator.getUVIndex(index, uv_set))
                              for index in range(len(vertices))]
                except RuntimeError:
                    uv_ids = []
                lookup = {
                    vertex: uv_ids[index]
                    for index, vertex in enumerate(vertices)
                    if index < len(uv_ids)
                }
                face_uv_pairs.append(tuple(lookup.get(vertex, -1) for vertex in edge_vertices))
            if len(face_uv_pairs) == 2 and face_uv_pairs[0] != face_uv_pairs[1]:
                seam_count += 1
        edge_iterator.next()
    return seam_count


def _rgba_from_file(path: str) -> Sequence[int]:
    om = _om()
    image = om.MImage()
    image.readFromFile(path)
    return list(image.pixels())


def _silhouette_for_paths(source_path: str, candidate_path: str) -> float:
    source_rgba = _rgba_from_file(source_path)
    candidate_rgba = _rgba_from_file(candidate_path)
    source_mask = phase3_metrics.rgba_to_silhouette_mask(source_rgba)
    candidate_mask = phase3_metrics.rgba_to_silhouette_mask(candidate_rgba)
    if len(source_mask) != len(candidate_mask):
        return 1.0
    return phase3_metrics.silhouette_difference(source_mask, candidate_mask)


def capture_multiview_silhouette(
    source: str,
    candidate: str,
    size: int = 384,
    keep_images: bool = True,
) -> Dict[str, Any]:
    """Capture current/front/right/top views using a temporary camera.

    The user's active camera (e.g. persp) is never mutated by ``viewSet`` or
    ``viewFit``, preventing orthographic lock or camera corruption on exit.

    Args:
        source: 元メッシュのノード名。
        candidate: 候補 LOD メッシュのノード名。
        size: 撮影解像度（正方形ピクセル）。
        keep_images: 一時ディレクトリと画像を保持するか。

    Returns:
        Dict[str, Any]: シルエット差分と撮影結果辞書。
    """
    cmds = _cmds()
    panel = viewport_capture._active_model_panel()
    original = viewport_capture._camera_state(panel)
    directory = tempfile.mkdtemp(prefix="sona_ai_lod_phase3_views_")
    views = (
        ("current", None),
        ("front", "front"),
        ("side", "rightSide"),
        ("top", "top"),
    )
    errors: List[str] = []
    differences: List[float] = []
    paths: Dict[str, Dict[str, str]] = {}
    temp_camera: Optional[str] = None
    try:
        temp_camera, _ = viewport_capture.create_temp_camera_from_state(original)
        cmds.modelPanel(panel, edit=True, camera=temp_camera)
        for label, view in views:
            try:
                if view:
                    cmds.viewSet(temp_camera, animate=False, **{view: True})
                view_dir = os.path.join(directory, label)
                captured = viewport_capture.capture_previews(
                    source,
                    [{"label": "candidate", "node": candidate}],
                    size=size,
                    output_dir=view_dir,
                    camera_override=temp_camera,
                )
                if "source" not in captured or "candidate" not in captured:
                    raise RuntimeError("source/candidate image pair was not generated")
                paths[label] = captured
                differences.append(
                    _silhouette_for_paths(captured["source"], captured["candidate"])
                )
            except Exception as exc:
                errors.append("{0}: {1}".format(label, exc))
    finally:
        viewport_capture._restore_state(original)
        viewport_capture.delete_temp_camera(temp_camera)
    result: Dict[str, Any] = {
        "silhouette_difference": (
            round(sum(differences) / float(len(differences)), 8)
            if differences else None
        ),
        "view_count": len(differences),
        "errors": errors,
    }
    if keep_images:
        result["preview_paths"] = paths
        result['preview_directory'] = directory
    else:
        shutil.rmtree(directory, ignore_errors=True)
    return result


def cleanup_visual_images(visual):
    """Delete only this capture helper's owned, top-level temporary directory."""
    value=visual.get('preview_directory')
    if not value: return False
    directory=Path(value).resolve()
    if directory.parent != Path(tempfile.gettempdir()).resolve() or not directory.name.startswith('sona_ai_lod_phase3_views_'):
        return False
    shutil.rmtree(directory, ignore_errors=True)
    return not directory.exists()


def _skin_cluster(transform: str) -> str:
    cmds = _cmds()
    history = cmds.listHistory(transform, pruneDagObjects=True) or []
    clusters = cmds.ls(history, type="skinCluster") or []
    return str(clusters[0]) if clusters else ""


def evaluate_required_poses(
    source: str,
    candidate: str,
    required_poses: Iterable[str],
) -> Dict[str, Any]:
    """Report pose-test availability without mutating unrecognized production rigs."""
    poses = [str(item) for item in required_poses if str(item).strip()]
    if not poses:
        return {"status": "not_required", "poses": [], "skin_deformation_error": None}
    source_skin = _skin_cluster(source)
    candidate_skin = _skin_cluster(candidate)
    if not source_skin or not candidate_skin:
        return {
            "status": "skipped",
            "poses": poses,
            "skin_deformation_error": None,
            "reason": "Source and generated LOD must both have SkinClusters for safe pose evaluation.",
            "source_skin_cluster": source_skin,
            "candidate_skin_cluster": candidate_skin,
        }
    return {
        "status": "manual_pose_required",
        "poses": poses,
        "skin_deformation_error": None,
        "reason": "Rig-specific joint mapping is not inferred automatically; capture the requested poses and rerun evaluation.",
        "source_skin_cluster": source_skin,
        "candidate_skin_cluster": candidate_skin,
    }


def _popping_value(value: Any) -> Optional[float]:
    if isinstance(value, Mapping):
        value = value.get("normalized_maximum")
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return None


def evaluate_pair(
    source: str,
    candidate: str,
    popping_error: Any = None,
    required_poses: Optional[Iterable[str]] = None,
    capture_multiview: bool = True,
    keep_images: bool = True,
) -> Dict[str, Any]:
    source_stats = scene_analyzer.analyze_mesh(source)
    candidate_stats = scene_analyzer.analyze_mesh(candidate)
    source_points, source_normals = mesh_points_normals(source)
    candidate_points, candidate_normals = mesh_points_normals(candidate)
    visual = (
        capture_multiview_silhouette(source, candidate, keep_images=keep_images)
        if capture_multiview else
        {"silhouette_difference": None, "view_count": 0, "errors": []}
    )
    pose = evaluate_required_poses(source, candidate, required_poses or [])
    metrics = phase3_metrics.evaluate_numeric(
        source_points=source_points,
        candidate_points=candidate_points,
        source_normals=source_normals,
        candidate_normals=candidate_normals,
        normalization_scale=float(source_stats.get("bounding_box_diagonal", 1.0) or 1.0),
        source_uv_seams=_uv_seam_count(source),
        candidate_uv_seams=_uv_seam_count(candidate),
        source_material_boundaries=_material_boundary_count(source),
        candidate_material_boundaries=_material_boundary_count(candidate),
        silhouette_error=visual.get("silhouette_difference"),
        skin_deformation_error=pose.get("skin_deformation_error"),
        popping_error=_popping_value(popping_error),
    )
    from .reducers import maya_semantic_qem, mesh_quality
    from . import region_metrics
    extracted = maya_semantic_qem.extract_mesh(candidate)
    metrics['topology_quality'] = mesh_quality.measure(extracted['vertices'], extracted['faces'])
    metrics['surface_distance'] = region_metrics.surface_pair(source,candidate)
    return {
        "metrics": metrics,
        "visual_evaluation": visual,
        "pose_evaluation": pose,
        "source_stats": source_stats,
        "candidate_stats": candidate_stats,
    }
