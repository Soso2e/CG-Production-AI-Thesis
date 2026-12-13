# -*- coding: utf-8 -*-
"""Create source-safe Maya overlays for semantic importance channels."""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Tuple

from .presets import CHANNELS


def _cmds():
    try:
        import maya.cmds as cmds
    except ImportError as exc:
        raise RuntimeError("semantic visualization must run inside Maya.") from exc
    return cmds


def _safe_name(value: str) -> str:
    short = str(value).rsplit("|", 1)[-1].split(":")[-1]
    return re.sub(r"[^0-9A-Za-z_]+", "_", short).strip("_") or "Mesh"


def importance_color(value: float) -> Tuple[float, float, float]:
    value = max(0.0, min(1.0, float(value)))
    if value <= 0.5:
        local = value * 2.0
        return (0.0, local, 1.0 - local)
    local = (value - 0.5) * 2.0
    return (local, 1.0 - local, 0.0)


def create_overlay(transform: str, semantic_map: Dict[str, Any], channel: str) -> str:
    if channel != "combined" and channel not in CHANNELS:
        raise ValueError("Unknown semantic channel: {0}".format(channel))
    cmds = _cmds()
    if channel == "combined":  # Importance Map v2 single final map
        values: List[float] = list(semantic_map.get("combined") or [])
    else:
        values = list((semantic_map.get("channels") or {}).get(channel) or [])
    if not values:
        raise ValueError("Importance map is empty for channel: {0}".format(channel))

    base = _safe_name(transform)
    name = "{0}_Semantic_{1}".format(base, channel.replace("_importance", ""))
    if cmds.objExists(name):
        cmds.delete(name)
    overlay = cmds.duplicate(
        transform,
        returnRootsOnly=True,
        renameChildren=True,
        upstreamNodes=False,
        name=name,
    )[0]
    try:
        cmds.delete(overlay, constructionHistory=True)
    except RuntimeError:
        pass

    color_set = "semanticLOD"
    shapes = cmds.listRelatives(overlay, shapes=True, noIntermediate=True, fullPath=True, type="mesh") or []
    for shape in shapes:
        try:
            existing = cmds.polyColorSet(shape, query=True, allColorSets=True) or []
            if color_set not in existing:
                cmds.polyColorSet(shape, create=True, colorSet=color_set, representation="RGB")
            cmds.polyColorSet(shape, currentColorSet=True, colorSet=color_set)
            cmds.setAttr(shape + ".displayColors", 1)
        except (RuntimeError, TypeError):
            pass

    for face_index, value in enumerate(values):
        color = importance_color(value)
        try:
            cmds.polyColorPerVertex(
                "{0}.f[{1}]".format(overlay, face_index),
                rgb=color,
                colorDisplayOption=True,
            )
        except RuntimeError:
            continue

    try:
        pivot = cmds.xform(overlay, query=True, worldSpace=True, rotatePivot=True)
        cmds.scale(1.001, 1.001, 1.001, overlay, relative=True, pivot=pivot)
    except (RuntimeError, TypeError, ValueError):
        pass
    cmds.addAttr(overlay, longName="semanticSource", dataType="string")
    cmds.setAttr(overlay + ".semanticSource", transform, type="string")
    cmds.addAttr(overlay, longName="semanticChannel", dataType="string")
    cmds.setAttr(overlay + ".semanticChannel", channel, type="string")
    cmds.select(overlay, replace=True)
    return overlay


def remove_overlays(transforms: Iterable[str]) -> None:
    cmds = _cmds()
    for node in transforms:
        if node and cmds.objExists(node):
            cmds.delete(node)


def create_region_overlay(transform: str, document: Dict[str, Any], mode: str = "region",
                          channel: str = "silhouette_importance") -> str:
    """Duplicate overlay coloured per geometry part (source is never edited).

    mode: "region" (part colours, same palette as the numbered preview sheet),
    "importance" (``channel`` of the AI/user semantic), "confidence" (label
    confidence; grey = unknown). Uses one OpenMaya setFaceColors call.
    """
    import maya.api.OpenMaya as om
    from . import contract, part_render
    cmds = _cmds()
    regions = contract.partition_regions(document)
    face_region = document.get("face_region") or []
    if int(cmds.polyEvaluate(transform, face=True) or 0) != len(face_region):
        raise ValueError("Region metadata is stale for this mesh (face count changed).")
    index_of = {r["region_id"]: i for i, r in enumerate(regions)}
    colours = part_render.palette(len(regions))
    per_region = []
    for i, region in enumerate(regions):
        semantic = region.get("semantic") or {}
        if mode == "importance":
            per_region.append(importance_color((semantic.get("importance") or {}).get(channel, 0.5)))
        elif mode == "confidence":
            if contract.effective_category(semantic) == "unknown":
                per_region.append((0.45, 0.45, 0.45))
            else:
                per_region.append(importance_color(semantic.get("confidence", 0.0)))
        else:
            per_region.append(tuple(c / 255.0 for c in colours[i]))
    name = "{0}_Regions_{1}".format(_safe_name(transform), mode)
    if cmds.objExists(name):
        cmds.delete(name)
    overlay = cmds.duplicate(transform, returnRootsOnly=True, renameChildren=True, upstreamNodes=False, name=name)[0]
    try:
        cmds.delete(overlay, constructionHistory=True)
    except RuntimeError:
        pass
    selection = om.MSelectionList()
    selection.add(overlay)
    path = selection.getDagPath(0)
    path.extendToShape()
    mesh = om.MFnMesh(path)
    color_set = "semanticRegions"
    if color_set not in mesh.getColorSetNames():
        mesh.createColorSet(color_set, False)
    mesh.setCurrentColorSetName(color_set)
    face_colors = om.MColorArray()
    faces = om.MIntArray()
    for face, region_id in enumerate(face_region):
        r, g, b = per_region[index_of.get(region_id, 0)]
        face_colors.append(om.MColor((r, g, b, 1.0)))
        faces.append(face)
    mesh.setFaceColors(face_colors, faces)
    shape = path.fullPathName()
    cmds.setAttr(shape + ".displayColors", 1)
    cmds.addAttr(overlay, longName="semanticSource", dataType="string")
    cmds.setAttr(overlay + ".semanticSource", transform, type="string")
    cmds.addAttr(overlay, longName="semanticRegionMode", dataType="string")
    cmds.setAttr(overlay + ".semanticRegionMode", mode, type="string")
    cmds.select(overlay, replace=True)
    return overlay
