# -*- coding: utf-8 -*-
"""Importance Map v2 pipeline: base channels (template / region contract) + AI policy -> layer document.

Pure Python (no Maya imports).  ``build_layers`` produces the layer document
described in ``importance_layers`` and a small ``info`` dict for the report.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from . import ai_director, contract, geometry_channels, humanoid_template, importance_layers, part_labeler
from .presets import CHANNELS

_NEUTRAL = 0.5
_REGION_SMOOTH_ITERATIONS = 3

_CONTEXT_CACHE: Dict[Any, Dict[str, Any]] = {}
_CONTEXT_CACHE_MAX = 4


def _centroid(vertices, face) -> Tuple[float, float, float]:
    n = float(len(face)) or 1.0
    sx = sy = sz = 0.0
    for i in face:
        v = vertices[int(i)]
        sx += float(v[0])
        sy += float(v[1])
        sz += float(v[2])
    return (sx / n, sy / n, sz / n)


def _mesh_key(mesh_data, up_axis):
    vertices = mesh_data["vertices"]
    polygons = mesh_data["polygons"]
    topology = mesh_data.get("stamp") or tuple(map(tuple, polygons))
    return topology, tuple(map(tuple, vertices)), tuple(up_axis)


def layer_context(mesh_data: Mapping[str, Any], up_axis=(0.0, 1.0, 0.0)) -> Dict[str, Any]:
    """Adjacency / centroids / mirror_map for the editor brush (cached for the last few meshes)."""
    key = _mesh_key(mesh_data, up_axis)
    cached = _CONTEXT_CACHE.get(key)
    if cached is not None:
        return cached
    vertices = mesh_data["vertices"]
    polygons = mesh_data["polygons"]
    ctx = {
        "adjacency": geometry_channels.face_adjacency(polygons),
        "centroids": [_centroid(vertices, f) for f in polygons],
        "mirror_map": geometry_channels.mirror_map(vertices, polygons, up_axis),
        "face_count": len(polygons),
    }
    if len(_CONTEXT_CACHE) >= _CONTEXT_CACHE_MAX:
        _CONTEXT_CACHE.pop(next(iter(_CONTEXT_CACHE)))
    _CONTEXT_CACHE[key] = ctx
    return ctx


def _contract_base(region_contract: Mapping[str, Any], face_count: int, *, geometry_only=False):
    """Per-face channels/labels/categories/sides from the partition regions of a region contract."""
    face_region = list(region_contract.get("face_region") or [])
    lookup = {
        str(r.get("region_id")): part_labeler.geometric_semantic(r)
        if geometry_only and (r.get("semantic") or {}).get("label_source") in ("llm", "vlm")
        else (r.get("semantic") or {})
        for r in contract.partition_regions(region_contract)
    }
    channels = {ch: [_NEUTRAL] * face_count for ch in CHANNELS}
    labels = ["unlabeled"] * face_count
    cats = ["unknown"] * face_count
    sides = ["center"] * face_count
    resolved = 0
    for f in range(min(face_count, len(face_region))):
        rid = str(face_region[f])
        semantic = lookup.get(rid)
        if semantic is None:
            continue
        labels[f] = str(semantic.get("label") or rid)
        cats[f] = contract.effective_category(semantic) if semantic else "unknown"
        side = str(semantic.get("side") or "center")
        sides[f] = side if side in ("left", "right", "center") else "center"
        importance = semantic.get("importance") or {}
        for ch in CHANNELS:
            try:
                channels[ch][f] = max(0.0, min(1.0, float(importance[ch])))
            except (KeyError, TypeError, ValueError):
                pass
        resolved += 1
    return channels, labels, cats, sides, resolved


def _category_stats(cats: Sequence[str], labels: Sequence[str]) -> List[Dict[str, Any]]:
    grouped: Dict[str, Dict[str, Any]] = {}
    for cat, label in zip(cats, labels):
        if not cat:
            continue
        item = grouped.setdefault(cat, {"category": cat, "faces": 0, "labels": []})
        item["faces"] += 1
        if label and label not in item["labels"] and len(item["labels"]) < 12:
            item["labels"].append(label)
    return sorted(grouped.values(), key=lambda i: -i["faces"])


def _enrich_pins(pins) -> List[Dict[str, Any]]:
    """Make sure pins carry ``key`` (preset key) when only the preset label is known."""
    from . import landmarks as landmark_utils
    by_label = {p["label"]: p["key"] for p in landmark_utils.HUMANOID_PRESETS}
    out = []
    for pin in pins or []:
        if not isinstance(pin, Mapping):
            continue
        item = dict(pin)
        if not item.get("key"):
            key = by_label.get(str(item.get("label", "")))
            if key:
                item["key"] = key
        out.append(item)
    return out


def _apply_user_parts(base, region_contract, face_count) -> int:
    """Overwrite ``base`` on faces of user-edited partition regions (label_source == "user"). Returns face count."""
    lookup = {str(r.get("region_id")): r for r in contract.partition_regions(region_contract)}
    user_ids = {rid for rid, r in lookup.items() if (r.get("semantic") or {}).get("label_source") == "user"}
    if not user_ids:
        return 0
    channels, _labels, _cats, _sides, _resolved = _contract_base(region_contract, face_count)
    face_region = list(region_contract.get("face_region") or [])
    touched = 0
    for f in range(min(face_count, len(face_region))):
        if str(face_region[f]) in user_ids:
            for ch in CHANNELS:
                if ch in base:
                    base[ch][f] = channels[ch][f]
            touched += 1
    return touched


def build_layers(
    mesh_data: Mapping[str, Any],
    up_axis=(0.0, 1.0, 0.0),
    region_contract: Optional[Mapping[str, Any]] = None,
    skin_deformation=None,
    pins=None,
    user_prompt: str = "",
    preset: str = "custom",
    ai_settings: Optional[Mapping[str, Any]] = None,
    client=None,
    base_only: bool = False,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Build the layer document (base + AI policy) and an info dict.

    ``base_only`` skips the AI policy (multipliers / channel_mix stay default).
    """
    timings: Dict[str, float] = {}
    t_all = time.time()
    vertices = mesh_data["vertices"]
    polygons = mesh_data["polygons"]
    face_count = len(polygons)
    up_axis = tuple(up_axis)
    info: Dict[str, Any] = {"face_count": face_count, "is_humanoid": False, "template_used": False,
                            "joints": {}, "confidence": 0.0, "reason": "", "silhouette": "geometry",
                            "mode": "fallback", "notes": "", "timings": timings}
    if not face_count:
        layers = importance_layers.new_layers({}, [], [], [])
        info["reason"] = "empty mesh"
        return layers, info

    pins = _enrich_pins(pins)
    t = time.time()
    estimate = humanoid_template.estimate_joints(vertices, polygons, up_axis, pins)
    timings["joints"] = time.time() - t
    info.update(is_humanoid=bool(estimate.get("is_humanoid")), confidence=float(estimate.get("confidence", 0.0)),
                reason=str(estimate.get("reason", "")), pins=len(pins))

    ctx = layer_context(mesh_data, up_axis)
    adjacency = ctx["adjacency"]

    t = time.time()
    region_ai = None
    if info["is_humanoid"]:
        joints = estimate["joints"]
        blist = humanoid_template.bones(joints)
        binding = humanoid_template.bind_faces(vertices, polygons, joints, up_axis)
        base = humanoid_template.template_channels(binding, blist)
        labels, cats, sides = list(binding["labels"]), list(binding["categories"]), list(binding["sides"])
        info.update(template_used=True, joints={k: [float(c) for c in v] for k, v in joints.items()},
                    joint_source=dict(estimate.get("source") or {}))
        if region_contract:
            info["region_ids"] = sorted({str(r) for r in (region_contract.get("face_region") or [])})
    else:
        resolved = 0
        if region_contract and (region_contract.get("face_region") or []):
            region_ai, labels, cats, sides, resolved = _contract_base(region_contract, face_count)
            base = _contract_base(region_contract, face_count, geometry_only=True)[0]
            info["region_faces"] = resolved
        else:
            base = {ch: [_NEUTRAL] * face_count for ch in CHANNELS}
            labels, cats, sides = ["body"] * face_count, ["body"] * face_count, ["center"] * face_count
        # region values are piecewise constant: lightly smooth so the map is not a staircase
        for stage in (base, region_ai):
            if stage is not None:
                for ch in stage:
                    stage[ch] = geometry_channels.smooth(stage[ch], adjacency, iterations=_REGION_SMOOTH_ITERATIONS, alpha=0.5)
    timings["base"] = time.time() - t

    t = time.time()
    try:
        base["silhouette_importance"] = geometry_channels.silhouette_channel(vertices, polygons, up_axis)
    except Exception as exc:  # keep the map usable when rendering fails
        base.setdefault("silhouette_importance", [_NEUTRAL] * face_count)
        info["silhouette"] = "failed: %s" % exc
    timings["silhouette"] = time.time() - t

    if skin_deformation:
        try:
            skin = geometry_channels.skin_deformation_channel(skin_deformation, face_count)
            old = base.get("deformation_importance") or [0.0] * face_count
            base["deformation_importance"] = [max(a, b) for a, b in zip(old, skin)]
            if region_ai is not None:
                region_ai["deformation_importance"] = [max(a, b) for a, b in
                                                       zip(region_ai["deformation_importance"], skin)]
            info["skin_deformation"] = True
        except Exception as exc:
            info["skin_deformation"] = "failed: %s" % exc
    for ch in CHANNELS:
        base.setdefault(ch, [_NEUTRAL] * face_count)
    if info["template_used"] and region_contract:
        # Parts the user edited in the part panel keep their values over the template / geometry channels.
        info["user_part_faces"] = _apply_user_parts(base, region_contract, face_count)

    layers = importance_layers.new_layers(base, labels, cats, sides)

    if not base_only:
        t = time.time()
        policy = ai_director.plan_policy(user_prompt, preset, _category_stats(cats, labels), ai_settings, client=client)
        timings["policy"] = time.time() - t
        layers["ai"]["multipliers"] = dict(policy.get("multipliers") or {})
        mix = policy.get("channel_mix")
        if mix:
            layers["ai"]["channel_mix"] = {ch: float(mix.get(ch, importance_layers.DEFAULT_CHANNEL_MIX.get(ch, 1.0)))
                                           for ch in CHANNELS}
        info.update(mode=str(policy.get("mode", "fallback")), notes=str(policy.get("notes", "")),
                    model=str(policy.get("model", "")), policy_reason=str(policy.get("reason", "")))
    if region_ai is not None and not base_only:
        for ch in CHANNELS:
            if ch == "silhouette_importance":
                continue
            layers["ai"]["deltas"][ch] = {
                str(face): (adjusted - original) * importance_layers._multiplier(layers, cats[face], ch)
                for face, (adjusted, original) in enumerate(zip(region_ai[ch], base[ch]))
                if abs(adjusted - original) > 1.0e-9
            }
    timings["total"] = time.time() - t_all
    return layers, info


def rebuild_base(layers: Mapping[str, Any], new_layers: Mapping[str, Any]) -> Dict[str, Any]:
    """Replace ``layers`` base/labels with ``new_layers`` keeping user and AI layers (same topology only)."""
    from copy import deepcopy
    if int(layers.get("face_count", -1)) != int(new_layers.get("face_count", -2)):
        raise ValueError("Layer topology mismatch (%s vs %s faces)" % (layers.get("face_count"),
                                                                       new_layers.get("face_count")))
    out = deepcopy(dict(layers))
    for key in ("base", "face_labels", "face_categories", "face_sides"):
        out[key] = deepcopy(new_layers[key])
    # AI deltas/accepted labels may refer to labels that no longer exist; deltas stay face based so keep them.
    return out
