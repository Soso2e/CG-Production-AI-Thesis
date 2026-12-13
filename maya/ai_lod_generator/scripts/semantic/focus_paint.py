# -*- coding: utf-8 -*-
"""手動指定 (ピン / 塗り) を中心にした重要度マップ。人型判定は使わない (純粋 Python)。

指定箇所 = 「エリア」。各エリアを面グラフに沿って radius までぼかして広げ、
それ以外は低めの一定値にする。radius / strength は AI (focus_ai) か既定値が決める。
"""
from __future__ import annotations

import math
from copy import deepcopy
from typing import Any, Dict, List, Mapping, Optional, Sequence

from . import geometry_channels, importance_layers, importance_pipeline
from .presets import CHANNELS

BACKGROUND = 0.2
SILHOUETTE_BACKGROUND_SCALE = 0.6
SEED_THRESHOLD = 0.6
MAX_AREAS = 12
# radius はメッシュのバウンディングボックス対角に対する比率
RADIUS_MIN, RADIUS_MAX = 0.005, 0.2
DEFAULT_PIN_RADIUS = 0.05
DEFAULT_PAINT_RADIUS = 0.02


def _clamp(value, low, high):
    return max(low, min(high, float(value)))


def diagonal(vertices) -> float:
    if not vertices:
        return 1.0
    spans = [max(v[i] for v in vertices) - min(v[i] for v in vertices) for i in range(3)]
    return math.sqrt(sum(s * s for s in spans)) or 1.0


def painted_seeds(layers: Optional[Mapping[str, Any]]) -> List[int]:
    """前回の塗りシードに、新しい手塗りを反映する (高く塗った面は追加、低く塗った面は除外)。"""
    if not layers:
        return []
    seeds = set()
    for area in ((layers.get("ai") or {}).get("focus") or {}).get("areas") or []:
        if area.get("kind") == "paint":
            seeds.update(int(f) for f in area.get("seeds") or [])
    user = layers.get("user") or {}
    deltas = user.get("deltas") or {}
    targets = user.get("targets") or {}
    touched = {int(f) for table in deltas.values() for f, d in table.items() if abs(d) > 1.0e-9}
    touched.update(int(f) for table in targets.values() for f in table)
    if touched:
        values = importance_layers.composite_faces(layers, touched)
        for face in touched:
            combined = (targets.get("combined") or {}).get(str(face))
            value = combined if combined is not None else max(
                (values[ch].get(face, 0.0) for ch in values if ch != "silhouette_importance"), default=0.0)
            if value >= SEED_THRESHOLD:
                seeds.add(face)
            else:
                seeds.discard(face)
    return sorted(seeds)


def _components(faces: Sequence[int], adjacency) -> List[List[int]]:
    remaining = set(faces)
    out = []
    while remaining:
        stack = [remaining.pop()]
        group = []
        while stack:
            face = stack.pop()
            group.append(face)
            for other in adjacency[face]:
                if other in remaining:
                    remaining.remove(other)
                    stack.append(other)
        out.append(sorted(group))
    return sorted(out, key=lambda g: (-len(g), g[0]))


def build_areas(mesh_data, pins, seeds, up_axis=(0.0, 1.0, 0.0)) -> List[Dict[str, Any]]:
    """ピンと塗りの連結成分を番号付きエリアにする。小さい塗り片は最後の1エリアにまとめる。"""
    context = importance_pipeline.layer_context(mesh_data, up_axis)
    count = context["face_count"]
    areas = []
    for pin in pins or []:
        face = int(pin.get("face_id", -1))
        if 0 <= face < count:
            areas.append({
                "kind": "pin", "label": str(pin.get("label") or "ピン"), "seeds": [face],
                "radius": DEFAULT_PIN_RADIUS, "strength": _clamp(pin.get("importance", 0.9), 0.0, 1.0),
            })
    groups = _components([f for f in seeds or [] if 0 <= f < count], context["adjacency"])
    room = max(1, MAX_AREAS - len(areas))
    if len(groups) > room:
        groups = groups[:room - 1] + [sorted(f for g in groups[room - 1:] for f in g)]
    for group in groups:
        areas.append({"kind": "paint", "label": "塗った範囲", "seeds": group,
                      "radius": DEFAULT_PAINT_RADIUS, "strength": 0.95})
    for index, area in enumerate(areas):
        area["id"] = index + 1
    return areas


def area_weights(mesh_data, area, up_axis=(0.0, 1.0, 0.0)) -> Dict[int, float]:
    context = importance_pipeline.layer_context(mesh_data, up_axis)
    radius = _clamp(area.get("radius", DEFAULT_PIN_RADIUS), RADIUS_MIN, RADIUS_MAX) * diagonal(mesh_data["vertices"])
    weights = geometry_channels.geodesic_falloff(
        context["adjacency"], context["centroids"], area["seeds"], radius)
    weights.update({f: 1.0 for f in area["seeds"]})
    return weights


def build_layers(mesh_data, areas, up_axis=(0.0, 1.0, 0.0), silhouette=None) -> Dict[str, Any]:
    """エリア定義からレイヤー文書を作る。同じ入力なら同じ結果。"""
    context = importance_pipeline.layer_context(mesh_data, up_axis)
    count = context["face_count"]
    if silhouette is None:
        silhouette = geometry_channels.silhouette_channel(mesh_data["vertices"], mesh_data["polygons"], up_axis)
    focus = [0.0] * count
    labels = ["other"] * count
    for area in areas:
        strength = _clamp(area.get("strength", 0.9), 0.0, 1.0)
        for face, weight in area_weights(mesh_data, area, up_axis).items():
            value = BACKGROUND + (strength - BACKGROUND) * weight
            if value > focus[face]:
                focus[face] = value
                labels[face] = "focus_%d" % area.get("id", 0)
    base = {ch: [max(BACKGROUND, v) for v in focus] for ch in CHANNELS if ch != "silhouette_importance"}
    base["silhouette_importance"] = [
        max(SILHOUETTE_BACKGROUND_SCALE * silhouette[i], focus[i]) for i in range(count)]
    layers = importance_layers.new_layers(base, labels, list(labels), ["center"] * count)
    layers["ai"]["focus"] = {"areas": deepcopy(list(areas))}
    return layers
