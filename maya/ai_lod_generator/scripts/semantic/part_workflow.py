# -*- coding: utf-8 -*-
"""Maya adapter: mesh -> segmentation -> render -> AI labels -> region contract.

Reads the source through OpenMaya only (no edits, no history). Existing
Material / Selection Set / Skin regions are used as hints and are stored as
non-partition regions of the contract.
"""
from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from . import contract, landmarks as landmark_utils, metadata_store, part_labeler, part_render, segmentation


def _om():
    import maya.api.OpenMaya as om
    return om


def scene_up_axis() -> Tuple[float, float, float]:
    """Maya シーンの Up 軸ベクトルを返す（Maya 外では Y-up を返す）.

    Returns:
        Tuple[float, float, float]: ``(0, 1, 0)``（Y-up）または ``(0, 0, 1)``（Z-up）。
    """
    try:
        import maya.cmds as cmds
        axis = str(cmds.upAxis(query=True, axis=True) or "y").lower()
        if axis == "z":
            return (0.0, 0.0, 1.0)
    except Exception:
        pass
    return (0.0, 1.0, 0.0)


def mesh_data(transform: str) -> Dict[str, Any]:
    """World-space vertices, polygon vertex lists and per-face edge ids."""
    om = _om()
    selection = om.MSelectionList()
    selection.add(transform)
    path = selection.getDagPath(0)
    if path.apiType() == om.MFn.kTransform:
        path.extendToShape()
    mesh = om.MFnMesh(path)
    points = mesh.getPoints(om.MSpace.kWorld)
    counts, ids = mesh.getVertices()
    polygons: List[List[int]] = []
    cursor = 0
    for count in counts:
        polygons.append([int(i) for i in ids[cursor:cursor + count]])
        cursor += count
    face_edges: Dict[int, List[int]] = {}
    iterator = om.MItMeshPolygon(path)
    while not iterator.isDone():
        face_edges[iterator.index()] = [int(e) for e in iterator.getEdges()]
        iterator.next()
    return {
        "vertices": [(p.x, p.y, p.z) for p in points],
        "polygons": polygons,
        "face_edges": face_edges,
        "edge_count": mesh.numEdges,
        "stamp": contract.topology_stamp(list(counts), list(ids)),
    }


def fast_adjacency(data: Mapping[str, Any]) -> Dict[str, Dict[int, List[int]]]:
    """Same shape as region_detector.topology_adjacency, without per-face cmds calls."""
    return {
        "face_vertices": {index: list(face) for index, face in enumerate(data["polygons"])},
        "face_edges": {int(k): list(v) for k, v in data["face_edges"].items()},
    }


_KIND = {"material": "material", "selection_set": "selection_set", "skin_influence": "skin_influence",
         "object": "object", "vision_segmentation": "vision"}


def hint_regions(regions: List[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    output = []
    for item in regions:
        kind = _KIND.get(str(item.get("source")), None)
        if kind is None:
            continue
        output.append({
            "region_id": str(item.get("id")),
            "kind": kind,
            "partition": False,
            "label": str(item.get("label", "")),
            "face_indices": sorted(int(f) for f in item.get("face_indices") or []),
            "metadata": dict(item.get("metadata") or {}),
        })
    return output


def build_document(transform: str, user_prompt: str, preset: str, ai_settings: Mapping[str, Any],
                   hints: Optional[List[Mapping[str, Any]]] = None, data: Optional[Mapping[str, Any]] = None,
                   render_size: int = 256, client=None, cancel: Optional[Callable[[], bool]] = None,
                   image_ref: str = "region_sheet.png", options: Optional[Mapping[str, Any]] = None,
                   reuse: str = "auto", metadata_root=None,
                   user_landmarks: Optional[List[Mapping[str, Any]]] = None,
                   up_axis: Optional[Tuple[float, float, float]] = None) -> Tuple[Dict[str, Any], Optional[bytes]]:
    """Return (region contract document, colour sheet PNG bytes or None).

    reuse: "auto" reuses saved metadata for the same topology as-is (labels,
    user corrections, constraints; no AI call), "user_only" re-segments and
    re-labels but keeps saved user corrections, "off" ignores saved data.
    """
    timings: Dict[str, float] = {}
    started = time.time()
    data = data or mesh_data(transform)
    resolved_up = up_axis or scene_up_axis()
    render_frame = part_render.world_frame(data["vertices"], up_axis=resolved_up)
    timings["read_mesh"] = round(time.time() - started, 3)
    saved = None
    if user_landmarks:
        reuse = "off"
    if reuse in ("auto", "user_only"):
        saved = metadata_store.find(data["stamp"], len(data["polygons"]), metadata_root)
    if saved is not None and reuse == "auto":
        document = saved
        document["source"]["node"] = transform
        document["metadata"] = {"reused": True, "stamp": data["stamp"], "saved_at": saved.get("saved_at")}
        png = None
        try:
            sheet = part_render.region_sheet(
                data["vertices"], data["polygons"], render_frame, document["face_region"],
                [r["region_id"] for r in contract.partition_regions(document)], size=render_size, cancel=cancel)
            png = sheet["png"]
            document["preview"] = {"views": sheet["views"], "legend": sheet["legend"], "colours": sheet["colours"],
                                   "image": image_ref, "size": [sheet["width"], sheet["height"]]}
        except RuntimeError:
            raise
        except Exception as exc:
            document["preview"] = {"error": str(exc)[:300]}
        document["timings"] = dict(timings, reused_metadata=True)
        return document, png
    hints = list(hints or [])
    t = time.time()
    seg = segmentation.segment(data["vertices"], data["polygons"], options=options, cancel=cancel,
                               hints=[{"id": h.get("id"), "face_indices": h.get("face_indices"),
                                       "metadata": h.get("metadata") or {}} for h in hints],
                               up_axis=resolved_up)
    timings["segmentation"] = round(time.time() - t, 3)
    source = {
        "node": transform,
        "face_count": seg["face_count"],
        "triangle_count": seg["triangle_count"],
        "vertex_count": len(data["vertices"]),
        "component_count": seg["component_count"],
        "topology_stamp": data["stamp"],
        "boundary_edges": seg["boundary_edges"],
        "non_manifold_edges": seg["non_manifold_edges"],
    }
    document = contract.new_document(source)
    document["segmentation"] = {k: seg[k] for k in ("method", "options", "pca_frame", "symmetry")}
    document["segmentation"]["render_frame"] = render_frame
    document["regions"] = list(seg["regions"]) + hint_regions(hints)
    document["face_region"] = seg["face_region"]
    region_ids = [r["region_id"] for r in seg["regions"]]
    enriched_landmarks = (
        landmark_utils.attach_landmarks_to_regions(user_landmarks, seg["face_region"], region_ids)
        if user_landmarks else []
    )
    if enriched_landmarks:
        document["user_landmarks"] = enriched_landmarks
    png = None
    t = time.time()
    try:
        sheet = part_render.region_sheet(
            data["vertices"], data["polygons"], render_frame, seg["face_region"],
            region_ids, size=render_size, cancel=cancel,
            markers_by_view=landmark_utils.markers_by_view(enriched_landmarks) if enriched_landmarks else None)
        png = sheet["png"]
        document["preview"] = {"views": sheet["views"], "legend": sheet["legend"], "colours": sheet["colours"],
                               "image": image_ref, "size": [sheet["width"], sheet["height"]]}
    except RuntimeError:
        raise
    except Exception as exc:  # preview is optional; labelling still runs without image
        document["preview"] = {"error": str(exc)[:300]}
    timings["render"] = round(time.time() - t, 3)
    t = time.time()
    part_labeler.label_parts(document, user_prompt, preset, ai_settings, image_png=png, image_ref=image_ref,
                             client=client)
    timings["labelling"] = round(time.time() - t, 3)
    if saved is not None:
        document["metadata"] = {"reused": False, "user_corrections": metadata_store.merge_user_labels(document, saved)}
    document["timings"] = timings
    errors = contract.validate(document)
    if errors:
        raise ValueError("Region contract invalid: " + "; ".join(errors[:5]))
    return document, png


def relabel_region(document: Dict[str, Any], region_id: str, **changes: Any) -> Dict[str, Any]:
    """User correction of one region's semantic (UI). Marks it as user-sourced."""
    region = contract.region_lookup(document)[region_id]
    semantic = dict(region.get("semantic") or contract.default_semantic())
    for key, value in changes.items():
        if key == "importance":
            semantic["importance"] = {c: contract.clamp01((value or {}).get(c, semantic["importance"][c]))
                                      for c in contract.CHANNELS}
        elif key in ("category", "label", "side", "protection_policy", "rationale"):
            semantic[key] = value
        elif key == "confidence":
            semantic[key] = contract.clamp01(value)
    if semantic.get("category") not in contract.CATEGORIES:
        raise ValueError("Unknown category: %s" % semantic.get("category"))
    if semantic.get("protection_policy") not in contract.POLICIES:
        raise ValueError("Unknown protection policy")
    semantic["label_source"] = "user"
    semantic["confidence"] = 1.0
    region["semantic"] = semantic
    return document
