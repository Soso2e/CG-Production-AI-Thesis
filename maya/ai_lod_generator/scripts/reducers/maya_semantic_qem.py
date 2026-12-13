# -*- coding: utf-8 -*-
"""Maya adapter for the deterministic Semantic QEM core."""
from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from . import qem_core, semantic_vertex_weights


def _maya():
    try:
        import maya.cmds as cmds
        import maya.api.OpenMaya as om
    except ImportError as exc:
        raise RuntimeError("Semantic QEM must run inside Maya 2026.") from exc
    return cmds, om


def _dag_path(node: str):
    _cmds, om = _maya()
    selection = om.MSelectionList()
    selection.add(node)
    path = selection.getDagPath(0)
    if path.apiType() == om.MFn.kTransform:
        path.extendToShape()
    return path


def _transform_object(node: str):
    _cmds, om = _maya()
    selection = om.MSelectionList()
    selection.add(node)
    return selection.getDependNode(0)


def _triangles(fn_mesh: Any) -> List[Tuple[int, int, int]]:
    _counts, vertices = fn_mesh.getTriangles()
    values = [int(item) for item in vertices]
    return [tuple(values[index:index + 3]) for index in range(0, len(values), 3)]


def _material_data(fn_mesh: Any) -> Dict[str, Any]:
    _cmds, om = _maya()
    try:
        shaders, face_shader_indices = fn_mesh.getConnectedShaders(0)
    except RuntimeError:
        return {"shading_engines": [], "face_shader_indices": []}
    names = []
    for shader in shaders:
        try:
            names.append(om.MFnDependencyNode(shader).name())
        except RuntimeError:
            names.append("")
    return {
        "shading_engines": names,
        "face_shader_indices": [int(item) for item in face_shader_indices],
    }


def _uv_seam_edges(path: Any, fn_mesh: Any) -> List[Tuple[int, int]]:
    _cmds, om = _maya()
    try:
        uv_set = fn_mesh.currentUVSetName()
    except RuntimeError:
        return []
    edge_it = om.MItMeshEdge(path)
    poly_it = om.MItMeshPolygon(path)
    result = []
    while not edge_it.isDone():
        connected = list(edge_it.getConnectedFaces())
        if len(connected) == 2:
            pair = (int(edge_it.vertexId(0)), int(edge_it.vertexId(1)))
            face_uvs = []
            for face_id in connected:
                poly_it.setIndex(int(face_id))
                vertices = [int(item) for item in poly_it.getVertices()]
                try:
                    uv_ids = [
                        int(poly_it.getUVIndex(local_index, uv_set))
                        for local_index in range(len(vertices))
                    ]
                except RuntimeError:
                    uv_ids = []
                lookup = {
                    vertex: uv_ids[index]
                    for index, vertex in enumerate(vertices)
                    if index < len(uv_ids)
                }
                face_uvs.append(tuple(lookup.get(vertex, -1) for vertex in pair))
            if face_uvs[0] != face_uvs[1]:
                result.append(pair)
        edge_it.next()
    return result


def extract_mesh(transform: str) -> Dict[str, Any]:
    """Extract triangulated geometry and protected-edge metadata from Maya."""
    _cmds, om = _maya()
    path = _dag_path(transform)
    fn_mesh = om.MFnMesh(path)
    points = fn_mesh.getPoints(om.MSpace.kObject)
    vertices = [(float(point.x), float(point.y), float(point.z)) for point in points]
    protected = {"uv": [], "material": [], "hard_edge": [], "crease": []}
    materials = _material_data(fn_mesh)
    shader_indices = materials["face_shader_indices"]
    edge_it = om.MItMeshEdge(path)
    while not edge_it.isDone():
        pair = (int(edge_it.vertexId(0)), int(edge_it.vertexId(1)))
        connected = [int(item) for item in edge_it.getConnectedFaces()]
        try:
            if not bool(fn_mesh.isEdgeSmooth(edge_it.index())):
                protected["hard_edge"].append(pair)
        except RuntimeError:
            pass
        if len(connected) == 2 and shader_indices:
            first = shader_indices[connected[0]] if connected[0] < len(shader_indices) else -1
            second = shader_indices[connected[1]] if connected[1] < len(shader_indices) else -1
            if first != second:
                protected["material"].append(pair)
        edge_it.next()
    protected["uv"] = _uv_seam_edges(path, fn_mesh)
    try:
        crease_ids, crease_values = fn_mesh.getCreaseEdges()
        edge_it = om.MItMeshEdge(path)
        for edge_id, value in zip(crease_ids, crease_values):
            if float(value) <= 0.0:
                continue
            edge_it.setIndex(int(edge_id))
            protected["crease"].append(
                (int(edge_it.vertexId(0)), int(edge_it.vertexId(1)))
            )
    except (RuntimeError, TypeError, ValueError):
        pass
    return {
        "transform": transform,
        "vertices": vertices,
        "faces": _triangles(fn_mesh),
        "polygons": [tuple(fn_mesh.getPolygonVertices(i)) for i in range(fn_mesh.numPolygons)],
        "protected_edges": protected,
        "material_data": materials,
    }


def semantic_channels(
    semantic_report: Optional[Mapping[str, Any]],
    vertex_count: int,
) -> Dict[str, List[float]]:
    return semantic_vertex_weights.extract_vertex_channels(semantic_report, vertex_count)


def intent_weights(
    semantic_report: Optional[Mapping[str, Any]],
    ui_weights: Optional[Mapping[str, float]] = None,
) -> Dict[str, float]:
    global_weights = {}
    if semantic_report:
        global_weights = (
            semantic_report.get("planning", {}).get("plan", {}).get("global_weights", {})
        ) or {}
    mix_scale = semantic_vertex_weights.channel_mix_scale(semantic_report)
    return {
        channel: max(
            0.0,
            float(global_weights.get(channel, 1.0))
            * float((ui_weights or {}).get(channel, 1.0))
            * mix_scale.get(channel, 1.0),
        )
        for channel in qem_core.CHANNELS
    }


def _bbox_diagonal(vertices: Sequence[Sequence[float]]) -> float:
    mins = [min(float(point[axis]) for point in vertices) for axis in range(3)]
    maxs = [max(float(point[axis]) for point in vertices) for axis in range(3)]
    return max(
        1.0e-8,
        math.sqrt(sum((maxs[axis] - mins[axis]) ** 2 for axis in range(3))),
    )


def _popping(history, start: int, end: int, diagonal: float) -> Dict[str, float]:
    values = [float(item.get("displacement", 0.0)) for item in history[start:end]]
    maximum = max(values) if values else 0.0
    return {
        "collapse_count": len(values),
        "maximum_displacement": maximum,
        "average_displacement": sum(values) / float(len(values)) if values else 0.0,
        "normalized_maximum": maximum / diagonal if values else 0.0,
    }


def simplify_progressive(
    transform: str,
    remaining_ratios: Mapping[int, float],
    semantic_report: Optional[Mapping[str, Any]],
    mode: str,
    preserve: Mapping[str, Any],
    channel_weights: Optional[Mapping[str, float]] = None,
    cancel=None,
    importance_strength: float = 1.0,
) -> Dict[str, Any]:
    """Run one progressive QEM history and return LOD snapshots."""
    extracted = extract_mesh(transform)
    vertices = extracted["vertices"]
    faces = extracted["faces"]
    target_counts = {
        int(level): max(4, int(round(len(faces) * float(ratio))))
        for level, ratio in remaining_ratios.items()
    }
    if mode == "standard_qem":
        semantic_report = None
    channels = semantic_channels(semantic_report, len(vertices))
    painted = semantic_vertex_weights.project_user_paint(
        semantic_report, extracted["polygons"], len(vertices), channel_weights)
    if painted:
        channels = {
            channel: [raw * (1.0 - coverage) + target * coverage
                      for raw, (coverage, target) in zip(values, painted)]
            for channel, values in channels.items()
        }
    effective_weights = intent_weights(semantic_report, channel_weights)
    protected = {"uv": [], "material": [], "hard_edge": [], "crease": []}
    mappings = (
        ("uv_border", "uv"),
        ("material_border", "material"),
        ("hard_edge", "hard_edge"),
        ("crease_edge", "crease"),
    )
    for preserve_key, edge_key in mappings:
        if preserve.get(preserve_key, True):
            protected[edge_key] = extracted["protected_edges"][edge_key]
    penalties = dict(qem_core.DEFAULT_PENALTIES)
    penalties["semantic_scale"] *= max(0.0, float(importance_strength))
    if not preserve.get("border", True):
        penalties["boundary"] = 0.0
    for preserve_key, edge_key in mappings:
        if not preserve.get(preserve_key, True):
            penalties[edge_key] = 0.0
    snapshots = qem_core.simplify_progressive(
        vertices=vertices,
        faces=faces,
        target_face_counts=target_counts,
        vertex_channels=channels,
        channel_weights=effective_weights,
        protected_edges=protected,
        penalties=penalties,
        min_normal_dot=0.0 if preserve.get("topology", True) else -0.35,
        cancel=cancel,
        average_channel_inheritance=bool(painted),
    )
    final_level = max(snapshots, key=lambda level: snapshots[level]["collapse_count"])
    history = snapshots[final_level].pop("history", [])
    previous = 0
    diagonal = _bbox_diagonal(vertices)
    for level in sorted(snapshots):
        current = int(snapshots[level]["collapse_count"])
        snapshots[level].pop("history", None)
        snapshots[level]["history_range"] = [previous, current]
        snapshots[level]["popping_error"] = _popping(history, previous, current, diagonal)
        previous = current
    return {
        "mode": mode,
        "source": transform,
        "source_face_count": len(faces),
        "source_vertex_count": len(vertices),
        "target_face_counts": target_counts,
        "channel_weights": effective_weights,
        "input_vertex_channels": channels,
        "penalties": penalties,
        "user_paint": painted,
        "protected_edge_counts": {key: len(values) for key, values in protected.items()},
        "snapshots": snapshots,
        "collapse_history": history,
    }


def _assign_materials(donor: str, target: str) -> None:
    cmds, om = _maya()
    donor_fn = om.MFnMesh(_dag_path(donor))
    target_path = _dag_path(target)
    target_fn = om.MFnMesh(target_path)
    materials = _material_data(donor_fn)
    shading_engines = materials["shading_engines"]
    source_indices = materials["face_shader_indices"]
    if not shading_engines or not source_indices:
        return
    groups: Dict[str, List[int]] = {}
    poly_it = om.MItMeshPolygon(target_path)
    while not poly_it.isDone():
        face_id = int(poly_it.index())
        center = poly_it.center(om.MSpace.kObject)
        try:
            _point, source_face = donor_fn.getClosestPoint(center, om.MSpace.kObject)
        except RuntimeError:
            poly_it.next()
            continue
        shader_index = source_indices[int(source_face)] if int(source_face) < len(source_indices) else -1
        if 0 <= shader_index < len(shading_engines) and shading_engines[shader_index]:
            groups.setdefault(shading_engines[shader_index], []).append(face_id)
        poly_it.next()
    for shading_engine, face_ids in groups.items():
        try:
            cmds.sets(
                ["{0}.f[{1}]".format(target, face_id) for face_id in face_ids],
                edit=True,
                forceElement=shading_engine,
            )
        except RuntimeError:
            pass


def rebuild_transform(transform: str, snapshot: Mapping[str, Any]) -> str:
    """Replace a duplicate mesh shape and reproject UV/normal/color/material data."""
    cmds, om = _maya()
    donor = cmds.duplicate(
        transform,
        returnRootsOnly=True,
        renameChildren=True,
        upstreamNodes=False,
        name=transform.rsplit("|", 1)[-1] + "_QEM_DONOR_TMP",
    )[0]
    try:
        shapes = cmds.listRelatives(transform, shapes=True, fullPath=True) or []
        if shapes:
            cmds.delete(shapes)
        points = om.MPointArray()
        for point in snapshot["vertices"]:
            points.append(om.MPoint(float(point[0]), float(point[1]), float(point[2])))
        faces = [tuple(int(value) for value in face) for face in snapshot["faces"]]
        mesh_object = om.MFnMesh().create(
            points,
            [len(face) for face in faces],
            [vertex for face in faces for vertex in face],
            parent=_transform_object(transform),
        )
        try:
            om.MFnDependencyNode(mesh_object).setName(
                transform.rsplit("|", 1)[-1] + "Shape"
            )
        except RuntimeError:
            pass
        try:
            cmds.transferAttributes(
                donor,
                transform,
                transferPositions=0,
                transferNormals=1,
                transferUVs=2,
                transferColors=2,
                # QEM changes component IDs; correlate in model space.
                sampleSpace=1,
                searchMethod=3,
                flipUVs=0,
                colorBorders=1,
            )
            cmds.delete(transform, constructionHistory=True)
        except (RuntimeError, TypeError) as exc:
            raise RuntimeError("QEM attribute transfer failed: {0}".format(exc)) from exc
        _assign_materials(donor, transform)
        return transform
    finally:
        if cmds.objExists(donor):
            cmds.delete(donor)
