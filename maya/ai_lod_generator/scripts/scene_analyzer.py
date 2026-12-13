# -*- coding: utf-8 -*-
"""Mayaシーン内のポリゴンメッシュ解析。"""

from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Optional


def _cmds():
    try:
        import maya.cmds as cmds
    except ImportError as exc:
        raise RuntimeError("scene_analyzer must run inside Maya.") from exc
    return cmds


def _as_float(value: Any) -> float:
    if isinstance(value, (list, tuple)):
        return float(value[0]) if value else 0.0
    return float(value or 0.0)


def _poly_info_count(node: str, flag: str, strict: bool = False) -> int:
    cmds = _cmds()
    try:
        kwargs = {flag: True}
        return len(cmds.polyInfo(node, **kwargs) or [])
    except (RuntimeError, TypeError, ValueError):
        if strict:
            raise
        return 0


def mesh_shapes(transform: str) -> List[str]:
    cmds = _cmds()
    return cmds.listRelatives(
        transform,
        shapes=True,
        noIntermediate=True,
        fullPath=True,
        type="mesh",
    ) or []


def resolve_mesh_transforms(selection: Optional[Iterable[str]] = None) -> List[str]:
    """オブジェクト・シェイプ・コンポーネント選択をメッシュTransformへ正規化する。"""
    cmds = _cmds()
    raw = list(selection) if selection is not None else (
        cmds.ls(selection=True, long=True, objectsOnly=True) or []
    )
    result: List[str] = []
    seen = set()

    for item in raw:
        node = item.split(".", 1)[0]
        if not cmds.objExists(node):
            continue
        try:
            node_type = cmds.nodeType(node)
        except RuntimeError:
            continue

        transform = node
        if node_type == "mesh":
            parents = cmds.listRelatives(node, parent=True, fullPath=True) or []
            if not parents:
                continue
            transform = parents[0]
        elif node_type != "transform":
            continue

        if not mesh_shapes(transform):
            continue
        long_name = (cmds.ls(transform, long=True) or [transform])[0]
        if long_name not in seen:
            result.append(long_name)
            seen.add(long_name)

    return result


def bounding_box_diagonal(bbox: List[float]) -> float:
    if len(bbox) != 6:
        return 0.0
    dx = bbox[3] - bbox[0]
    dy = bbox[4] - bbox[1]
    dz = bbox[5] - bbox[2]
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def analyze_mesh(transform: str, strict: bool = False) -> Dict[str, Any]:
    """LOD評価に必要な基本統計をJSON互換dictで返す。"""
    cmds = _cmds()
    if not cmds.objExists(transform):
        raise ValueError("Mesh does not exist: {0}".format(transform))

    shapes = mesh_shapes(transform)
    if not shapes:
        raise ValueError("Polygon mesh was not found: {0}".format(transform))

    def measured(flag):
        value = cmds.polyEvaluate(transform, **{flag: True})
        if strict and value is None:
            raise ValueError('unmeasured '+flag)
        return value

    bbox = [float(v) for v in cmds.exactWorldBoundingBox(transform)]
    history = cmds.listHistory(shapes[0], pruneDagObjects=True) or []
    history_types = set()
    for node in history:
        try:
            history_types.add(cmds.nodeType(node))
        except RuntimeError:
            if strict:
                raise

    uv_sets = cmds.polyUVSet(shapes[0], query=True, allUVSets=True) or []
    shading_engines = cmds.listConnections(shapes, type="shadingEngine") or []

    return {
        "transform": transform,
        "short_name": transform.rsplit("|", 1)[-1],
        "shape_count": len(shapes),
        "vertices": int(measured('vertex') or 0),
        "edges": int(measured('edge') or 0),
        "faces": int(measured('face') or 0),
        "triangles": int(measured('triangle') or 0),
        "uv_coordinates": int(measured('uvcoord') or 0),
        "uv_sets": list(uv_sets),
        "material_count": len(set(shading_engines)),
        "world_area": _as_float(measured('worldArea')),
        "bounding_box": bbox,
        "bounding_box_diagonal": bounding_box_diagonal(bbox),
        "non_manifold_vertices": _poly_info_count(transform, "nonManifoldVertices", strict),
        "non_manifold_edges": _poly_info_count(transform, "nonManifoldEdges", strict),
        "lamina_faces": _poly_info_count(transform, "laminaFaces", strict),
        "has_skin_cluster": "skinCluster" in history_types,
        "has_blend_shape": "blendShape" in history_types,
    }


def analyze_selection(selection: Optional[Iterable[str]] = None) -> List[Dict[str, Any]]:
    transforms = resolve_mesh_transforms(selection)
    if not transforms:
        raise ValueError("ポリゴンメッシュを1つ以上選択してください。")
    return [analyze_mesh(transform) for transform in transforms]
