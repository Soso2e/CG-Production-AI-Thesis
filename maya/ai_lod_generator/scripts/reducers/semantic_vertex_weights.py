# -*- coding: utf-8 -*-
"""Pure-Python conversion from Semantic LOD Phase 1 maps and region budgets to per-vertex protection weights.

Author: Sona

Supports both legacy Phase 1 semantic maps and ``ai_lod.region_contract`` v1
budget-guided adaptive weighting so that low remaining ratios (25%, 10%) do not
starve thin limbs or non-focal regions.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

CHANNELS = (
    "semantic_importance",
    "silhouette_importance",
    "deformation_importance",
    "texture_importance",
    "gameplay_importance",
)

DEFAULT_UI_WEIGHTS = {
    "semantic_importance": 1.0,
    "silhouette_importance": 1.0,
    "deformation_importance": 1.0,
    "texture_importance": 0.6,
    "gameplay_importance": 1.0,
}

# Legacy semantic-only adaptive anchors (no per-region budget allocation):
# Higher ratios allow sharper contrast; lower ratios compress the range and soften
# polyReduce's vertexWeightCoefficient so low-priority limbs never starve.
DEFAULT_ADAPTIVE_CURVE: Tuple[Tuple[float, float, float, float, float], ...] = (
    # (remaining_ratio, w_min, w_max, poly_reduce_coeff, edge_loop_semantic_scale)
    (0.05, 0.45, 0.80, 0.35, 0.22),
    (0.10, 0.40, 0.82, 0.42, 0.26),
    (0.25, 0.30, 0.88, 0.62, 0.32),
    (0.50, 0.15, 0.96, 0.92, 0.38),
    (0.80, 0.05, 1.00, 1.00, 0.40),
)

# Empirically calibrated anchors when per-region budget allocation is active
# (calibrated via Maya 2026 sweep: docs/ai_lod/weight-sweep-2026-11-30.json).
# Because budget allocation already protects thin-limb floors and shifts reduction
# onto surplus core regions, preserving sharper contrast at 10% ensures polyReduce
# actually respects the allocated limb protection rather than collapsing limbs.
BUDGET_GUIDED_ADAPTIVE_CURVE: Tuple[Tuple[float, float, float, float, float], ...] = (
    # (remaining_ratio, w_min, w_max, poly_reduce_coeff, edge_loop_semantic_scale)
    (0.05, 0.08, 0.96, 1.05, 0.28),
    (0.10, 0.10, 0.95, 1.00, 0.30),
    (0.25, 0.25, 0.90, 0.70, 0.32),
    (0.50, 0.20, 0.92, 0.80, 0.36),
    (0.80, 0.10, 0.96, 0.90, 0.38),
)

POLICY_COEFFICIENT_MULTIPLIERS: Dict[str, float] = {
    "strict": 0.85,
    "balanced": 1.00,
    "quality_first": 1.12,
}


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def compute_adaptive_weight_profile(
    remaining_ratio: float,
    *,
    policy: str = "balanced",
    budget_guided: bool = False,
    curve: Optional[Sequence[Tuple[float, float, float, float, float]]] = None,
    overrides: Optional[Mapping[str, float]] = None,
) -> Dict[str, float]:
    """Compute LOD-ratio-adaptive weight range and reducer coefficients.

    Args:
        remaining_ratio: Target remaining triangle ratio in ``(0, 1)``.
        policy: Optimization policy (``"strict"``, ``"balanced"``, ``"quality_first"``).
        budget_guided: Whether per-region budget allocation is driving the vertex weights
            (selects the Maya-calibrated ``BUDGET_GUIDED_ADAPTIVE_CURVE``).
        curve: Optional piecewise-linear anchor table for calibration/sweeps.
        overrides: Optional direct overrides for ``weight_min``, ``weight_max``,
            ``vertex_weight_coefficient``, or ``edge_loop_semantic_scale``.

    Returns:
        Dictionary with ``remaining_ratio``, ``weight_min``, ``weight_max``,
        ``vertex_weight_coefficient``, ``edge_loop_semantic_scale``, and ``budget_guided``.
    """
    ratio = max(0.01, min(0.99, float(remaining_ratio)))
    default_table = BUDGET_GUIDED_ADAPTIVE_CURVE if budget_guided else DEFAULT_ADAPTIVE_CURVE
    anchors = list(curve or default_table)
    anchors.sort(key=lambda item: item[0])

    if ratio <= anchors[0][0]:
        _, w_min, w_max, coeff, loop_scale = anchors[0]
    elif ratio >= anchors[-1][0]:
        _, w_min, w_max, coeff, loop_scale = anchors[-1]
    else:
        w_min, w_max, coeff, loop_scale = anchors[0][1:]
        for left, right in zip(anchors[:-1], anchors[1:]):
            if left[0] <= ratio <= right[0]:
                span = max(1.0e-8, right[0] - left[0])
                t = (ratio - left[0]) / span
                w_min = _lerp(left[1], right[1], t)
                w_max = _lerp(left[2], right[2], t)
                coeff = _lerp(left[3], right[3], t)
                loop_scale = _lerp(left[4], right[4], t)
                break

    policy_key = str(policy or "balanced").strip().lower()
    coeff *= POLICY_COEFFICIENT_MULTIPLIERS.get(policy_key, 1.0)
    coeff = max(0.15, min(1.5, coeff))

    profile = {
        "remaining_ratio": round(ratio, 6),
        "weight_min": round(_clamp01(w_min), 6),
        "weight_max": round(_clamp01(max(w_min, w_max)), 6),
        "vertex_weight_coefficient": round(coeff, 6),
        "edge_loop_semantic_scale": round(max(0.05, loop_scale), 6),
        "budget_guided": bool(budget_guided),
    }
    if overrides:
        for key in ("weight_min", "weight_max", "vertex_weight_coefficient", "edge_loop_semantic_scale"):
            if key in overrides and overrides[key] is not None:
                profile[key] = round(float(overrides[key]), 6)
        profile["weight_min"] = _clamp01(profile["weight_min"])
        profile["weight_max"] = max(profile["weight_min"], _clamp01(profile["weight_max"]))
    return profile


def channel_mix_scale(semantic_report: Optional[Mapping[str, Any]]) -> Dict[str, float]:
    """Per-channel factor from the AI director's ``channel_mix`` (importance layers), relative to the defaults.

    1.0 for every channel when there are no layers or the mix equals ``DEFAULT_UI_WEIGHTS`` (AI off), so the
    reduction is unchanged in that case. Clamped to 0.25..2.0 so one AI answer cannot switch a channel off.
    """
    scale = {channel: 1.0 for channel in CHANNELS}
    mix = (((semantic_report or {}).get("importance_layers") or {}).get("ai") or {}).get("channel_mix") or {}
    for channel in CHANNELS:
        try:
            default = float(DEFAULT_UI_WEIGHTS[channel])
            if default > 0.0 and channel in mix:
                scale[channel] = max(0.25, min(2.0, float(mix[channel]) / default))
        except (TypeError, ValueError):
            continue
    return scale


def effective_channel_weights(
    semantic_report: Optional[Mapping[str, Any]],
    ui_weights: Optional[Mapping[str, float]] = None,
) -> Dict[str, float]:
    """Combine Phase 1 global_weights with user-configured channel weights."""
    global_weights: Mapping[str, Any] = {}
    if semantic_report:
        global_weights = (
            semantic_report.get("planning", {}).get("plan", {}).get("global_weights", {})
        ) or {}
    merged_ui = dict(DEFAULT_UI_WEIGHTS)
    if ui_weights:
        for key, value in ui_weights.items():
            if key in CHANNELS:
                merged_ui[key] = max(0.0, float(value))
    mix_scale = channel_mix_scale(semantic_report)
    return {
        channel: max(0.0, float(global_weights.get(channel, 1.0)) * float(merged_ui[channel]) * mix_scale[channel])
        for channel in CHANNELS
    }


def extract_vertex_channels(
    semantic_report: Optional[Mapping[str, Any]],
    vertex_count: int,
) -> Dict[str, List[float]]:
    """Extract per-vertex [0..1] channel arrays from a Phase 1 semantic report."""
    count = max(0, int(vertex_count))
    result = {channel: [0.0] * count for channel in CHANNELS}
    if not semantic_report or count == 0:
        return result
    projections = (
        semantic_report.get("semantic_map", {}).get("component_projection", {})
    ) or {}
    for channel in CHANNELS:
        raw = projections.get(channel, {}).get("vertex_values") or []
        if raw and len(raw) != count:
            raise ValueError(f"{channel}: expected {count} vertex weights, found {len(raw)}")
        if raw:
            result[channel] = [_clamp01(item) for item in raw]
    return result


def project_user_paint(semantic_report, faces, vertex_count, ui_weights=None):
    """Return painted incident-face coverage and the authored value at each vertex."""
    semantic_map = (semantic_report or {}).get("semantic_map") or {}
    combined = semantic_map.get("combined_overrides") or {}
    overrides = semantic_map.get("manual_overrides") or []
    if not faces or not (combined or overrides):
        return []
    # UI channel toggles are respected. AI channel policy cannot suppress authored values.
    channel_weights = effective_channel_weights(None, ui_weights)
    sums, totals = {}, {}
    for item in overrides:
        face = int(item["face"])
        weight = channel_weights.get(item["channel"], 0.0)
        if weight > 0.0:
            sums[face] = sums.get(face, 0.0) + weight * _clamp01(item["value"])
            totals[face] = totals.get(face, 0.0) + weight
    painted = {face: value / totals[face] for face, value in sums.items()}
    painted.update({int(face): _clamp01(value) for face, value in combined.items()})
    if any(face < 0 or face >= len(faces) for face in painted):
        raise ValueError("User paint does not match the source mesh faces")
    incident = [0] * vertex_count
    authored = [0] * vertex_count
    values = [0.0] * vertex_count
    for face, vertices in enumerate(faces):
        for idx in vertices:
            incident[idx] += 1
            if face in painted:
                authored[idx] += 1
                values[idx] += painted[face]
    return [(n / max(1, count), value / max(1, n))
            for n, count, value in zip(authored, incident, values)]


def compute_vertex_protection_weights(
    semantic_report: Optional[Mapping[str, Any]],
    vertex_count: int,
    ui_weights: Optional[Mapping[str, float]] = None,
) -> Dict[str, Any]:
    """Compute per-vertex protection weights in [0.0, 1.0] for quad-preserving reduction.

    Blends peak channel importance with weighted mean importance so vertices critical
    to a single channel (e.g. joint deformation or facial silhouette) remain strongly
    protected without washing out across inactive channels.
    """
    count = max(0, int(vertex_count))
    weights_by_channel = effective_channel_weights(semantic_report, ui_weights)
    channels = extract_vertex_channels(semantic_report, count)
    weight_sum = sum(weights_by_channel.values())

    if count == 0 or not semantic_report or weight_sum <= 1.0e-12:
        zeros = [0.0] * count
        return {
            "vertex_weights": zeros,
            "channel_weights": weights_by_channel,
            "summary": {
                "vertex_count": count,
                "minimum": 0.0,
                "maximum": 0.0,
                "average": 0.0,
                "protected_count": 0,
            },
        }

    max_channel_weight = max(weights_by_channel.values()) or 1.0
    normalized_scales = {
        channel: weights_by_channel[channel] / max_channel_weight
        for channel in CHANNELS
    }

    combined: List[float] = []
    for index in range(count):
        weighted_sum = 0.0
        peak = 0.0
        for channel in CHANNELS:
            cw = weights_by_channel[channel]
            if cw <= 0.0:
                continue
            val = channels[channel][index]
            weighted_sum += cw * val
            scaled_val = val * min(1.25, normalized_scales[channel] * 1.15)
            if scaled_val > peak:
                peak = scaled_val
        mean_term = weighted_sum / weight_sum
        score = _clamp01(0.6 * _clamp01(peak) + 0.4 * _clamp01(mean_term))
        combined.append(round(score, 6))

    minimum = min(combined) if combined else 0.0
    maximum = max(combined) if combined else 0.0
    average = sum(combined) / float(len(combined)) if combined else 0.0
    protected_count = sum(1 for item in combined if item >= 0.5)

    return {
        "vertex_weights": combined,
        "channel_weights": weights_by_channel,
        "summary": {
            "vertex_count": count,
            "minimum": round(minimum, 6),
            "maximum": round(maximum, 6),
            "average": round(average, 6),
            "protected_count": protected_count,
        },
    }


def _build_vertex_regions(
    vertex_count: int,
    faces: Sequence[Sequence[int]],
    face_region: Sequence[str],
) -> List[Set[str]]:
    """Map each vertex index to the set of partition region IDs touching it."""
    vertex_regions: List[Set[str]] = [set() for _ in range(vertex_count)]
    limit = min(len(faces), len(face_region))
    for face_idx in range(limit):
        rid = str(face_region[face_idx])
        if not rid:
            continue
        for vid in faces[face_idx]:
            idx = int(vid)
            if 0 <= idx < vertex_count:
                vertex_regions[idx].add(rid)
    return vertex_regions


def compute_budget_guided_vertex_weights(
    semantic_report: Optional[Mapping[str, Any]],
    vertex_count: int,
    remaining_ratio: float,
    *,
    ui_weights: Optional[Mapping[str, float]] = None,
    policy: str = "balanced",
    budget_allocation: Optional[Mapping[str, Any]] = None,
    faces: Optional[Sequence[Sequence[int]]] = None,
    face_region: Optional[Sequence[str]] = None,
    current_region_triangles: Optional[Mapping[str, int]] = None,
    region_boosts: Optional[Mapping[str, float]] = None,
    adaptive_overrides: Optional[Mapping[str, float]] = None,
    importance_strength: float = 1.0,
) -> Dict[str, Any]:
    """Compute LOD-adaptive, budget-guided per-vertex protection weights.

    Combines base Phase 1 semantic vertex importance with per-region target retention
    ratios from ``budget_allocation`` and current triangle deficits (e.g. between
    Stage 1 Edge-Loop removal and Stage 2 polyReduce). Region boundary vertices get
    an adaptive soft boost rather than a hard lock to avoid polygon clumping along
    seams.

    Args:
        semantic_report: Phase 1 semantic report (optional).
        vertex_count: Number of vertices on the current mesh.
        remaining_ratio: Target remaining triangle ratio for the current reduction step.
        ui_weights: Optional UI channel weights.
        policy: Optimization policy (``"strict"``, ``"balanced"``, ``"quality_first"``).
        budget_allocation: Allocation dictionary from ``region_budget.allocate_lod_budget``.
        faces: Current polygon vertex lists (required for per-region budget guidance).
        face_region: Region ID per current polygon (same length as ``faces``).
        current_region_triangles: Optional live triangle counts per region (e.g. after Stage 1).
        region_boosts: Optional per-region feedback boost values.
        adaptive_overrides: Optional overrides for adaptive profile parameters.

    Returns:
        Dictionary containing ``vertex_weights``, ``adaptive_profile``,
        ``region_target_weights``, ``channel_weights``, and ``summary``.
    """
    count = max(0, int(vertex_count))
    has_budget = bool(budget_allocation and (budget_allocation.get("regions") or {}))
    profile = compute_adaptive_weight_profile(
        remaining_ratio,
        policy=policy,
        budget_guided=has_budget,
        overrides=adaptive_overrides,
    )
    strength = max(0.0, float(importance_strength))
    profile["vertex_weight_coefficient"] *= strength
    profile["edge_loop_semantic_scale"] *= strength
    base = compute_vertex_protection_weights(semantic_report, count, ui_weights)
    raw_weights = list(base["vertex_weights"])
    if count == 0:
        return {
            "vertex_weights": [],
            "adaptive_profile": profile,
            "region_target_weights": {},
            "channel_weights": base["channel_weights"],
            "summary": base["summary"],
        }

    w_min = profile["weight_min"]
    w_max = profile["weight_max"]
    w_span = max(0.0, w_max - w_min)

    user_paint = project_user_paint(semantic_report, faces, count, ui_weights)

    # Compute per-region protection drive from budget allocation.
    region_weight_map: Dict[str, float] = {}
    budget_regions = (budget_allocation or {}).get("regions") or {}
    global_ratio = max(
        0.01,
        float((budget_allocation or {}).get("effective_remaining_ratio", remaining_ratio)),
    )
    boosts = region_boosts or {}

    if budget_regions:
        for rid, entry in budget_regions.items():
            src_tri = max(1, int(entry.get("source_triangles", 0) or 0))
            tgt_tri = max(0, int(entry.get("target_triangles", 0) or 0))
            floor_tri = max(0, int(entry.get("floor_triangles", 0) or 0))
            if current_region_triangles is not None and rid in current_region_triangles:
                curr_tri = max(1, int(current_region_triangles[rid]))
                needed_ratio = min(1.0, tgt_tri / float(curr_tri))
                floor_pressure = min(1.0, floor_tri / float(curr_tri))
            else:
                needed_ratio = min(1.0, tgt_tri / float(src_tri))
                floor_pressure = min(1.0, floor_tri / float(src_tri))

            # Compare region's needed retention ratio against global target ratio.
            # Regions that must retain a larger share (e.g. thin limbs near floor)
            # receive strong protection automatically.
            relative_need = needed_ratio / max(0.02, global_ratio)
            # Smooth saturation: relative_need=1 -> 0.5, relative_need>=2 -> ~0.92
            budget_drive = _clamp01(relative_need / (relative_need + 1.0) * 1.15)
            # Floor urgency: if current triangles are already at or below target/floor, lock strongly.
            if needed_ratio >= 0.92 or floor_pressure >= 0.90:
                budget_drive = max(budget_drive, 0.96)
            elif floor_pressure >= 0.70:
                budget_drive = max(budget_drive, 0.82)

            role = str(entry.get("role", "core"))
            if role in ("protrusion", "segment") and remaining_ratio <= 0.30:
                budget_drive = max(budget_drive, 0.65)

            imp = _clamp01(float(entry.get("importance_score", 0.5)))
            boost = max(0.0, float(boosts.get(rid, 0.0)))
            region_score = _clamp01(0.68 * budget_drive + 0.32 * imp + 0.25 * boost)
            region_weight_map[rid] = round(region_score, 6)

    vertex_regions: Optional[List[Set[str]]] = None
    if faces and face_region and region_weight_map:
        vertex_regions = _build_vertex_regions(count, faces, face_region)

    final_weights: List[float] = []
    for idx in range(count):
        semantic = raw_weights[idx]
        weight = w_min + w_span * semantic

        if vertex_regions is not None and vertex_regions[idx]:
            rids = vertex_regions[idx]
            r_scores = [region_weight_map[r] for r in rids if r in region_weight_map]
            if r_scores:
                # For boundary vertices shared by multiple regions, use an adaptive blend
                # (weighted toward max, plus a small soft continuity bonus proportional to
                # importance contrast) instead of hard-locking all boundary vertices to 1.0.
                if len(r_scores) > 1:
                    r_max = max(r_scores)
                    r_mean = sum(r_scores) / float(len(r_scores))
                    contrast = r_max - min(r_scores)
                    region_drive = _clamp01(0.70 * r_max + 0.30 * r_mean + 0.08 * contrast)
                else:
                    region_drive = r_scores[0]

                weight = w_min + w_span * (0.75 * semantic + 0.25 * region_drive)
        if user_paint:
            coverage, target = user_paint[idx]
            weight = _lerp(weight, target, coverage)

        final_weights.append(round(_clamp01(weight), 6))

    minimum = min(final_weights)
    maximum = max(final_weights)
    average = sum(final_weights) / float(len(final_weights))
    protected_count = sum(1 for item in final_weights if item >= 0.5)

    return {
        "vertex_weights": final_weights,
        "automatic_vertex_weights": raw_weights,
        "user_paint": user_paint,
        "adaptive_profile": profile,
        "region_target_weights": region_weight_map,
        "channel_weights": base["channel_weights"],
        "summary": {
            "vertex_count": count,
            "minimum": round(minimum, 6),
            "maximum": round(maximum, 6),
            "average": round(average, 6),
            "protected_count": protected_count,
        },
    }
