# -*- coding: utf-8 -*-
"""Build and edit multi-channel importance maps without modifying source meshes."""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict, Iterable, List, Mapping, Optional

from .presets import CHANNELS


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _summary(values: Iterable[float]) -> Dict[str, float]:
    data = [float(item) for item in values]
    if not data:
        return {"minimum": 0.0, "maximum": 0.0, "average": 0.0, "nonzero": 0}
    return {
        "minimum": min(data),
        "maximum": max(data),
        "average": sum(data) / float(len(data)),
        "nonzero": sum(1 for item in data if item > 0.0),
    }


def build_face_map(
    face_count: int,
    regions: Iterable[Dict[str, Any]],
    plan: Dict[str, Any],
    manual_overrides: Optional[Mapping[str, Mapping[int, float]]] = None,
    deformation_importance=None,
) -> Dict[str, Any]:
    count = max(0, int(face_count))
    global_weights = plan.get("global_weights") or {}
    channels = {
        channel: [_clamp(float(global_weights.get(channel, 0.5)) * 0.15) for _ in range(count)]
        for channel in CHANNELS
    }
    region_lookup = {str(item.get("id")): item for item in regions if item.get("id")}
    assignments = []
    unresolved = set(str(item) for item in (plan.get("unresolved_region_ids") or []))

    for priority in plan.get("priority_regions") or []:
        region_id = str(priority.get("region_id", ""))
        region = region_lookup.get(region_id)
        if not region:
            unresolved.add(region_id)
            continue
        faces = sorted(set(int(index) for index in (region.get("face_indices") or []) if 0 <= int(index) < count))
        if not faces:
            unresolved.add(region_id)
            continue
        weights = priority.get("weights") or {}
        for channel in CHANNELS:
            value = _clamp(weights.get(channel, 0.0))
            # Joint membership is not measured deformation risk. Broad root
            # membership must never turn the entire source into a joint lock.
            if region.get('source') == 'skin_influence':
                if channel == 'deformation_importance':
                    continue
                if (region.get('metadata') or {}).get('whole_object'):
                    continue
            for face_index in faces:
                channels[channel][face_index] = max(channels[channel][face_index], value)
        assignments.append({
            "region_id": region_id,
            "face_count": len(faces),
            "confidence": _clamp(priority.get("confidence", 0.0)),
            "reason": str(priority.get("reason", "")),
        })

    if deformation_importance:
        if len(deformation_importance) != count:
            raise ValueError('Skin deformation map does not match face count')
        channels['deformation_importance'] = [max(old, _clamp(new)) for old, new in
                                              zip(channels['deformation_importance'], deformation_importance)]
    applied_overrides = []
    for channel, overrides in (manual_overrides or {}).items():
        if channel not in channels:
            continue
        for raw_index, raw_value in overrides.items():
            face_index = int(raw_index)
            if 0 <= face_index < count:
                value = _clamp(raw_value)
                channels[channel][face_index] = value
                applied_overrides.append({"channel": channel, "face": face_index, "value": value})

    return {
        "face_count": count,
        "channels": channels,
        "channel_summaries": {channel: _summary(values) for channel, values in channels.items()},
        "region_assignments": assignments,
        "manual_overrides": applied_overrides,
        "unresolved_region_ids": sorted(item for item in unresolved if item),
    }


def apply_face_override(
    semantic_map: Dict[str, Any],
    channel: str,
    face_indices: Iterable[int],
    value: float,
) -> Dict[str, Any]:
    if channel not in CHANNELS:
        raise ValueError("Unknown semantic channel: {0}".format(channel))
    result = deepcopy(semantic_map)
    values = result["channels"][channel]
    normalized = _clamp(value)
    existing = {(item["channel"], int(item["face"])): item for item in result.get("manual_overrides") or []}
    for raw_index in face_indices:
        face_index = int(raw_index)
        if 0 <= face_index < len(values):
            values[face_index] = normalized
            existing[(channel, face_index)] = {"channel": channel, "face": face_index, "value": normalized}
    result["manual_overrides"] = sorted(existing.values(), key=lambda item: (item["channel"], item["face"]))
    result["channel_summaries"][channel] = _summary(values)
    return result


def project_faces_to_components(
    face_values: List[float],
    face_vertices: Mapping[int, Iterable[int]],
    face_edges: Mapping[int, Iterable[int]],
    vertex_count: int,
    edge_count: int,
) -> Dict[str, Any]:
    vertices = [0.0 for _ in range(max(0, int(vertex_count)))]
    edges = [0.0 for _ in range(max(0, int(edge_count)))]
    for face_index, value in enumerate(face_values):
        for vertex in face_vertices.get(face_index, []):
            index = int(vertex)
            if 0 <= index < len(vertices):
                vertices[index] = max(vertices[index], float(value))
        for edge in face_edges.get(face_index, []):
            index = int(edge)
            if 0 <= index < len(edges):
                edges[index] = max(edges[index], float(value))
    return {
        "vertex_values": vertices,
        "edge_values": edges,
        "vertex_summary": _summary(vertices),
        "edge_summary": _summary(edges),
    }
