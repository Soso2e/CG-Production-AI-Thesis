# -*- coding: utf-8 -*-
"""Discover named mesh regions from Maya sets, materials, joints, and object metadata."""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Set


def _cmds():
    try:
        import maya.cmds as cmds
    except ImportError as exc:
        raise RuntimeError("region_detector must run inside Maya.") from exc
    return cmds


def _safe_name(value: str) -> str:
    short = str(value).rsplit("|", 1)[-1].split(":")[-1]
    return re.sub(r"[^0-9A-Za-z_]+", "_", short).strip("_") or "region"


def _component_index(component: str, token: str) -> Optional[int]:
    marker = ".{0}[".format(token)
    if marker not in component or not component.endswith("]"):
        return None
    try:
        return int(component.split(marker, 1)[1][:-1])
    except ValueError:
        return None


def _face_indices(transform: str, members: Iterable[str]) -> List[int]:
    cmds = _cmds()
    faces: Set[int] = set()
    transform_long = (cmds.ls(transform, long=True) or [transform])[0]
    transform_short = transform_long.rsplit("|", 1)[-1]
    candidates = []
    for member in members:
        node = str(member).split(".", 1)[0]
        node_long = (cmds.ls(node, long=True) or [node])[0] if cmds.objExists(node) else node
        try:
            if cmds.objExists(node_long) and cmds.nodeType(node_long) == "mesh":
                parents = cmds.listRelatives(node_long, parent=True, fullPath=True) or []
                node_long = parents[0] if parents else node_long
        except RuntimeError:
            pass
        if node_long == transform_long or node_long.rsplit("|", 1)[-1] == transform_short:
            candidates.append(str(member))
    if not candidates:
        return []
    try:
        converted = cmds.polyListComponentConversion(candidates, toFace=True) or []
        flattened = cmds.ls(converted, flatten=True, long=True) or []
    except (RuntimeError, TypeError, ValueError):
        flattened = []
    for component in flattened:
        index = _component_index(str(component), "f")
        if index is not None:
            faces.add(index)
    return sorted(faces)


def _skin_cluster(transform: str) -> Optional[str]:
    cmds = _cmds()
    shapes = cmds.listRelatives(transform, shapes=True, noIntermediate=True, fullPath=True, type="mesh") or []
    if not shapes:
        return None
    for node in cmds.listHistory(shapes[0], pruneDagObjects=True) or []:
        try:
            if cmds.nodeType(node) == "skinCluster":
                return str(node)
        except RuntimeError:
            continue
    return None


def discover_region_candidates(transform: str, skin_data=None) -> List[Dict[str, Any]]:
    cmds = _cmds()
    if not cmds.objExists(transform):
        raise ValueError("Mesh does not exist: {0}".format(transform))
    face_count = int(cmds.polyEvaluate(transform, face=True) or 0)
    all_faces = list(range(face_count))
    regions: List[Dict[str, Any]] = []
    seen = set()

    def add(region_id: str, label: str, source: str, faces: Iterable[int], metadata: Optional[Dict[str, Any]] = None) -> None:
        key = str(region_id)
        if not key or key in seen:
            return
        seen.add(key)
        regions.append({
            "id": key,
            "label": str(label),
            "source": str(source),
            "face_indices": sorted(set(int(item) for item in faces if 0 <= int(item) < face_count)),
            "metadata": dict(metadata or {}),
        })

    short = transform.rsplit("|", 1)[-1]
    add("object:{0}".format(_safe_name(short)), short, "object", all_faces, {"whole_object": True})

    shapes = cmds.listRelatives(transform, shapes=True, noIntermediate=True, fullPath=True, type="mesh") or []
    shading_engines = sorted(set(cmds.listConnections(shapes, type="shadingEngine") or []))
    for engine in shading_engines:
        try:
            members = cmds.sets(engine, query=True) or []
        except RuntimeError:
            members = []
        faces = _face_indices(transform, members)
        if not faces and len(shading_engines) == 1:
            faces = all_faces
        add(
            "material:{0}".format(_safe_name(engine)),
            engine,
            "material",
            faces,
            {"shading_engine": engine},
        )

    try:
        set_names = cmds.listSets(object=transform) or []
    except (RuntimeError, TypeError):
        set_names = []
    for set_name in sorted(set(set_names)):
        try:
            if cmds.nodeType(set_name) != "objectSet" or set_name in shading_engines:
                continue
            members = cmds.sets(set_name, query=True) or []
        except RuntimeError:
            continue
        faces = _face_indices(transform, members)
        add("set:{0}".format(_safe_name(set_name)), set_name, "selection_set", faces, {})

    if skin_data is None:
        from .skin_weights import read_skin
        skin_data = read_skin(transform)
    for region in skin_data.get('regions', []):
        add(region['id'], region['label'], region['source'], region['face_indices'], region['metadata'])

    return regions


def topology_adjacency(transform: str) -> Dict[str, Dict[int, List[int]]]:
    """Return face-to-vertex and face-to-edge adjacency for component projection."""
    cmds = _cmds()
    face_count = int(cmds.polyEvaluate(transform, face=True) or 0)
    face_vertices: Dict[int, List[int]] = {}
    face_edges: Dict[int, List[int]] = {}
    for face_index in range(face_count):
        face = "{0}.f[{1}]".format(transform, face_index)
        vertices = cmds.ls(
            cmds.polyListComponentConversion(face, fromFace=True, toVertex=True) or [],
            flatten=True,
        ) or []
        edges = cmds.ls(
            cmds.polyListComponentConversion(face, fromFace=True, toEdge=True) or [],
            flatten=True,
        ) or []
        face_vertices[face_index] = [
            index for index in (_component_index(str(item), "vtx") for item in vertices) if index is not None
        ]
        face_edges[face_index] = [
            index for index in (_component_index(str(item), "e") for item in edges) if index is not None
        ]
    return {"face_vertices": face_vertices, "face_edges": face_edges}


def selected_face_indices(transform: str, selection: Optional[Iterable[str]] = None) -> List[int]:
    cmds = _cmds()
    selected = list(selection) if selection is not None else (cmds.ls(selection=True, flatten=True, long=True) or [])
    return _face_indices(transform, selected)
