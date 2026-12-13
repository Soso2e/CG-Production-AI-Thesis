# -*- coding: utf-8 -*-
"""Per-region triangle budget allocation and feedback reallocation.

Author: Sona

Separates geometric/policy minimum floors from semantic importance, resolves
floor-vs-target conflicts under Strict / Balanced / Quality First policies,
and produces ``budget`` payloads compliant with ``ai_lod.region_contract`` v1.
Pure Python, no Maya imports.
"""

from __future__ import annotations

import math
from copy import deepcopy
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

try:
    from ..semantic import contract
except (ImportError, ValueError):
    from semantic import contract  # type: ignore

ALLOCATOR_ID = "antigravity_budget_v1"

OPTIMIZATION_POLICIES = ("strict", "balanced", "quality_first")

POLICY_CONFIG: Dict[str, Dict[str, float]] = {
    "strict": {
        "max_target_overrun_ratio": 0.0,
        "target_region_score": 55.0,
        "feedback_boost_step": 0.25,
    },
    "balanced": {
        "max_target_overrun_ratio": 0.15,
        "target_region_score": 65.0,
        "feedback_boost_step": 0.35,
    },
    "quality_first": {
        "max_target_overrun_ratio": 1.0,
        "target_region_score": 75.0,
        "feedback_boost_step": 0.50,
    },
}

DEFAULT_UI_CHANNEL_WEIGHTS: Dict[str, float] = {
    "semantic_importance": 1.0,
    "silhouette_importance": 1.0,
    "deformation_importance": 1.0,
    "texture_importance": 0.6,
    "gameplay_importance": 1.0,
}


def normalize_policy(policy: Optional[str]) -> str:
    """Normalize an optimization policy string to a supported value.

    Args:
        policy: Raw policy name from settings or caller.

    Returns:
        One of ``"strict"``, ``"balanced"``, or ``"quality_first"``.
    """
    value = str(policy or "balanced").strip().lower().replace("-", "_").replace(" ", "_")
    if value in OPTIMIZATION_POLICIES:
        return value
    return "balanced"


def compute_region_importance(
    region: Mapping[str, Any],
    ui_channel_weights: Optional[Mapping[str, float]] = None,
) -> float:
    """Compute a normalized [0, 1] semantic priority score independent of floors.

    Args:
        region: Partition region dictionary from ``ai_lod.region_contract``.
        ui_channel_weights: Optional per-channel user multipliers.

    Returns:
        Scalar importance score in ``[0.0, 1.0]``.
    """
    semantic = region.get("semantic") or {}
    importance = semantic.get("importance") or {}
    merged_weights = dict(DEFAULT_UI_CHANNEL_WEIGHTS)
    if ui_channel_weights:
        for channel, weight in ui_channel_weights.items():
            if channel in merged_weights:
                merged_weights[channel] = max(0.0, float(weight))

    total_weight = sum(merged_weights.values())
    if total_weight <= 1.0e-12:
        return 0.5

    weighted_sum = 0.0
    peak = 0.0
    max_channel_weight = max(merged_weights.values()) or 1.0
    for channel, channel_weight in merged_weights.items():
        if channel_weight <= 0.0:
            continue
        channel_value = contract.clamp01(importance.get(channel, 0.5), default=0.5)
        weighted_sum += channel_weight * channel_value
        scaled = channel_value * min(1.2, (channel_weight / max_channel_weight) * 1.1)
        if scaled > peak:
            peak = scaled

    mean_term = weighted_sum / total_weight
    return round(contract.clamp01(0.55 * contract.clamp01(peak) + 0.45 * mean_term), 6)


def compute_region_floors(region: Mapping[str, Any]) -> Dict[str, int]:
    """Extract independent geometric floor and contract policy floor for a region.

    Args:
        region: Partition region dictionary from ``ai_lod.region_contract``.

    Returns:
        Dictionary containing ``source_triangles``, ``geometric_floor``, and
        ``policy_floor``.
    """
    source_triangles = max(0, int(region.get("triangle_count", 0) or 0))
    constraints = region.get("constraints") or {}
    min_triangles = max(0, int(constraints.get("min_triangles", 0) or 0))
    min_ratio = contract.clamp01(constraints.get("min_remaining_ratio", 0.0))
    geometric_floor = min(
        source_triangles,
        max(min_triangles, int(round(source_triangles * min_ratio))),
    )
    policy_floor = contract.policy_floor(region)
    return {
        "source_triangles": source_triangles,
        "geometric_floor": geometric_floor,
        "policy_floor": max(geometric_floor, policy_floor),
    }


def _waterfill_integer_surplus(
    surplus: int,
    capacities: Mapping[str, int],
    weights: Mapping[str, float],
) -> Dict[str, int]:
    """Distribute integer surplus across regions respecting per-region capacities.

    Args:
        surplus: Non-negative integer triangle count to distribute.
        capacities: Maximum additional triangles each region can absorb.
        weights: Relative positive priority weight per region.

    Returns:
        Integer additions per region whose sum equals ``min(surplus, sum(capacities))``.
    """
    allocations = {region_id: 0 for region_id in capacities}
    remaining = max(0, int(surplus))
    if remaining <= 0:
        return allocations

    active = [rid for rid, cap in capacities.items() if cap > 0]
    while remaining > 0 and active:
        total_cap = sum(capacities[rid] - allocations[rid] for rid in active)
        if total_cap <= 0:
            break
        if remaining >= total_cap:
            for rid in active:
                allocations[rid] = capacities[rid]
            remaining -= total_cap
            break

        weight_sum = sum(max(1.0e-6, float(weights.get(rid, 1.0))) for rid in active)
        raw_shares: Dict[str, float] = {}
        saturated: List[str] = []
        for rid in active:
            cap_left = capacities[rid] - allocations[rid]
            share = remaining * (max(1.0e-6, float(weights.get(rid, 1.0))) / weight_sum)
            if share >= cap_left:
                saturated.append(rid)
            raw_shares[rid] = share

        if saturated:
            for rid in saturated:
                cap_left = capacities[rid] - allocations[rid]
                allocations[rid] += cap_left
                remaining -= cap_left
            active = [rid for rid in active if rid not in saturated]
            continue

        # No saturation: assign integer floors and distribute remainders by largest fraction.
        fractions: List[Tuple[float, str]] = []
        distributed = 0
        for rid in active:
            whole = int(math.floor(raw_shares[rid]))
            allocations[rid] += whole
            distributed += whole
            fractions.append((raw_shares[rid] - whole, rid))
        remaining -= distributed
        fractions.sort(key=lambda item: (-item[0], item[1]))
        for _, rid in fractions:
            if remaining <= 0:
                break
            if allocations[rid] < capacities[rid]:
                allocations[rid] += 1
                remaining -= 1
        break

    return allocations


def _compress_floors(
    region_order: Sequence[str],
    base_floors: Mapping[str, int],
    hard_minimums: Mapping[str, int],
    importances: Mapping[str, float],
    target_total: int,
) -> Dict[str, int]:
    """Compress floor allocations down to ``target_total`` while protecting high-priority regions.

    Lower-importance regions absorb reduction first; ``hard_minimums`` are respected
    whenever ``sum(hard_minimums) <= target_total``.

    Args:
        region_order: Deterministic ordering of region IDs.
        base_floors: Starting floor triangles per region.
        hard_minimums: Preferred lower bound per region (e.g., geometric floors).
        importances: Importance score in ``[0, 1]`` per region.
        target_total: Desired total triangles after compression.

    Returns:
        Compressed integer triangle count per region.
    """
    current = {rid: int(base_floors[rid]) for rid in region_order}
    excess = sum(current.values()) - max(0, int(target_total))
    if excess <= 0:
        return current

    # Pass 1: Trim reducible slack above hard_minimums (lower importance trims more).
    slack = {rid: max(0, current[rid] - int(hard_minimums.get(rid, 0))) for rid in region_order}
    slack_weights = {
        rid: max(0.05, 1.15 - float(importances.get(rid, 0.5))) * max(1, slack[rid])
        for rid in region_order
    }
    trim_pass1 = _waterfill_integer_surplus(excess, slack, slack_weights)
    for rid, trimmed in trim_pass1.items():
        current[rid] -= trimmed
    excess = sum(current.values()) - max(0, int(target_total))
    if excess <= 0:
        return current

    # Pass 2: Even geometric floors exceed target; trim down while trying to keep >= 4 tris.
    soft_min = {rid: min(current[rid], 4 if current[rid] >= 4 else current[rid]) for rid in region_order}
    slack2 = {rid: max(0, current[rid] - soft_min[rid]) for rid in region_order}
    trim_pass2 = _waterfill_integer_surplus(excess, slack2, slack_weights)
    for rid, trimmed in trim_pass2.items():
        current[rid] -= trimmed
    excess = sum(current.values()) - max(0, int(target_total))
    if excess <= 0:
        return current

    # Pass 3: Extreme low-budget edge case; keep at least 1 triangle where possible.
    slack3 = {rid: max(0, current[rid] - (1 if current[rid] > 0 else 0)) for rid in region_order}
    trim_pass3 = _waterfill_integer_surplus(excess, slack3, slack_weights)
    for rid, trimmed in trim_pass3.items():
        current[rid] -= trimmed
    return current


def allocate_lod_budget(
    document: Mapping[str, Any],
    remaining_ratio: float,
    *,
    policy: str = "balanced",
    ui_channel_weights: Optional[Mapping[str, float]] = None,
    region_boosts: Optional[Mapping[str, float]] = None,
    override_target_triangles: Optional[int] = None,
) -> Dict[str, Any]:
    """Allocate per-region triangle budgets for one LOD level.

    Allocates geometric and policy floors first, then distributes remaining budget
    according to independent semantic importance. Detects and resolves floor-vs-target
    conflicts according to ``policy``.

    Args:
        document: ``ai_lod.region_contract`` v1 document.
        remaining_ratio: Target remaining triangle ratio in ``(0, 1)``.
        policy: One of ``"strict"``, ``"balanced"``, ``"quality_first"``.
        ui_channel_weights: Optional channel weight overrides from UI.
        region_boosts: Optional per-region importance/floor boost factors ``>= 0``
            used during quality feedback iterations.
        override_target_triangles: Optional explicit total target triangles.

    Returns:
        Allocation dictionary suitable for ``budget.per_lod[str(level)]``.
    """
    normalized_policy = normalize_policy(policy)
    cfg = POLICY_CONFIG[normalized_policy]
    ratio = max(0.01, min(0.99, float(remaining_ratio)))
    regions = contract.partition_regions(document)

    source_triangles = sum(max(0, int(r.get("triangle_count", 0) or 0)) for r in regions)
    if source_triangles <= 0:
        source_triangles = max(0, int((document.get("source") or {}).get("triangle_count", 0) or 0))
    if override_target_triangles is not None:
        requested_target = max(4, min(source_triangles, int(override_target_triangles)))
    else:
        requested_target = max(4, min(source_triangles, int(round(source_triangles * ratio))))

    region_order = [str(r["region_id"]) for r in regions]
    floors_by_id: Dict[str, Dict[str, int]] = {}
    importance_by_id: Dict[str, float] = {}
    boosts = region_boosts or {}

    for region in regions:
        rid = str(region["region_id"])
        floors_by_id[rid] = compute_region_floors(region)
        base_imp = compute_region_importance(region, ui_channel_weights)
        boost = max(0.0, float(boosts.get(rid, 0.0)))
        importance_by_id[rid] = round(min(1.0, base_imp + boost * 0.35), 6)

    policy_floors = {rid: floors_by_id[rid]["policy_floor"] for rid in region_order}
    geom_floors = {rid: floors_by_id[rid]["geometric_floor"] for rid in region_order}
    source_counts = {rid: floors_by_id[rid]["source_triangles"] for rid in region_order}

    # Apply feedback boost floor lift for regions explicitly marked as failing quality.
    effective_floors = dict(policy_floors)
    for rid in region_order:
        boost = max(0.0, float(boosts.get(rid, 0.0)))
        if boost > 0.0 and source_counts[rid] > effective_floors[rid]:
            extra = int(round((source_counts[rid] - effective_floors[rid]) * min(0.65, boost * 0.3)))
            effective_floors[rid] = min(source_counts[rid], effective_floors[rid] + max(2, extra))

    total_policy_floor = sum(policy_floors.values())
    total_geom_floor = sum(geom_floors.values())
    total_effective_floor = sum(effective_floors.values())
    floor_exceeds_target = total_policy_floor > requested_target

    notes: List[str] = []
    warnings: List[str] = []
    waived_reasons: Dict[str, str] = {}
    allocated_by: Dict[str, str] = {}
    targets: Dict[str, int] = {}

    if total_effective_floor <= requested_target:
        # No conflict: allocate floors first, then distribute surplus by importance.
        surplus = requested_target - total_effective_floor
        capacities = {rid: max(0, source_counts[rid] - effective_floors[rid]) for rid in region_order}
        # Weight surplus by importance^(1.5) * capacity_scale so large high-priority regions
        # absorb surplus smoothly without starving medium regions.
        surplus_weights = {
            rid: (0.15 + (importance_by_id[rid] ** 1.5)) * math.sqrt(max(1.0, float(capacities[rid])))
            for rid in region_order
        }
        additions = _waterfill_integer_surplus(surplus, capacities, surplus_weights)
        for rid in region_order:
            targets[rid] = effective_floors[rid] + additions[rid]
            allocated_by[rid] = "importance+floor" if additions[rid] > 0 else "floor_only"
        effective_target = sum(targets.values())
    else:
        # Conflict between floors (or feedback-boosted floors) and requested_target.
        if normalized_policy == "strict":
            effective_target = requested_target
            targets = _compress_floors(
                region_order,
                effective_floors,
                geom_floors,
                importance_by_id,
                effective_target,
            )
            reason = (
                "strict policy enforces target %d triangles < floor sum %d"
                % (requested_target, total_policy_floor)
            )
            notes.append(reason)
            if floor_exceeds_target:
                warnings.append(
                    "Strict方針により目標三角形数(%d)を優先し、最低保証合計(%d)を圧縮しました。"
                    % (requested_target, total_policy_floor)
                )
            for rid in region_order:
                if targets[rid] < policy_floors[rid]:
                    waived_reasons[rid] = reason
                    allocated_by[rid] = "floor_compressed"
                else:
                    allocated_by[rid] = "floor_only"
        elif normalized_policy == "quality_first":
            targets = dict(effective_floors)
            effective_target = sum(targets.values())
            note = (
                "quality_first preserves all region floors (%d triangles > requested target %d)"
                % (effective_target, requested_target)
            )
            notes.append(note)
            if effective_target > requested_target:
                warnings.append(
                    "Quality First方針により全部位の最低保証を優先したため、目標三角形数(%d)を超過します(配分合計: %d)。"
                    % (requested_target, effective_target)
                )
            for rid in region_order:
                allocated_by[rid] = "floor_priority"
        else:
            # Balanced: allow bounded overrun up to max_target_overrun_ratio to honor
            # geometric floors first, compressing only policy slack above geometric floors.
            max_balanced_target = min(
                source_triangles,
                int(math.ceil(requested_target * (1.0 + cfg["max_target_overrun_ratio"]))),
            )
            # Always protect geometric floors if possible within max_balanced_target,
            # or lift slightly if geometric floors alone exceed requested_target.
            desired_target = min(total_effective_floor, max(max_balanced_target, total_geom_floor))
            desired_target = min(source_triangles, desired_target)
            targets = _compress_floors(
                region_order,
                effective_floors,
                geom_floors,
                importance_by_id,
                desired_target,
            )
            effective_target = sum(targets.values())
            reason = (
                "balanced policy reconciled target %d with floor sum %d -> effective %d"
                % (requested_target, total_policy_floor, effective_target)
            )
            notes.append(reason)
            if floor_exceeds_target:
                warnings.append(
                    "目標三角形数(%d)と部位最低保証合計(%d)が競合したため、Balanced方針で調整しました(配分合計: %d)。"
                    % (requested_target, total_policy_floor, effective_target)
                )
            for rid in region_order:
                if targets[rid] < policy_floors[rid]:
                    waived_reasons[rid] = reason
                    allocated_by[rid] = "floor_compressed"
                else:
                    allocated_by[rid] = "floor_only"

    region_entries: Dict[str, Dict[str, Any]] = {}
    for region in regions:
        rid = str(region["region_id"])
        src_tri = source_counts[rid]
        tgt_tri = int(targets.get(rid, 0))
        entry: Dict[str, Any] = {
            "source_triangles": src_tri,
            "geometric_floor_triangles": geom_floors[rid],
            "floor_triangles": policy_floors[rid],
            "importance_score": importance_by_id[rid],
            "target_triangles": tgt_tri,
            "target_remaining_ratio": round(tgt_tri / float(src_tri), 6) if src_tri > 0 else 0.0,
            "allocated_by": allocated_by.get(rid, "floor_only"),
            "floor_waived_reason": waived_reasons.get(rid, ""),
            "protection_policy": str((region.get("semantic") or {}).get("protection_policy", "balanced")),
            "role": str(region.get("role", "core")),
        }
        region_entries[rid] = entry

    return {
        "policy": normalized_policy,
        "requested_remaining_ratio": ratio,
        "source_triangles": source_triangles,
        "target_triangles": requested_target,
        "effective_target_triangles": effective_target,
        "effective_remaining_ratio": round(effective_target / float(source_triangles), 6)
        if source_triangles > 0
        else ratio,
        "total_geometric_floor_triangles": total_geom_floor,
        "total_floor_triangles": total_policy_floor,
        "floor_exceeds_target": floor_exceeds_target,
        "notes": notes,
        "warnings": warnings,
        "regions": region_entries,
    }


def evaluate_budget_feedback(
    allocation: Mapping[str, Any],
    region_evaluation: Mapping[str, Any],
    *,
    policy: str = "balanced",
    previous_boosts: Optional[Mapping[str, float]] = None,
) -> Dict[str, Any]:
    """Inspect Claude's per-region evaluation and compute reallocation boosts.

    Args:
        allocation: Current LOD allocation dictionary from ``allocate_lod_budget``.
        region_evaluation: Output dictionary from ``region_quality.evaluate()``.
        policy: Optimization policy (``"strict"``, ``"balanced"``, ``"quality_first"``).
        previous_boosts: Boost map used in the previous attempt.

    Returns:
        Dictionary with ``needs_retry``, ``failing_regions``, ``next_boosts``,
        and ``reasons``.
    """
    normalized_policy = normalize_policy(policy)
    cfg = POLICY_CONFIG[normalized_policy]
    target_score = cfg["target_region_score"]
    boost_step = cfg["feedback_boost_step"]

    next_boosts = {str(k): float(v) for k, v in (previous_boosts or {}).items()}
    eval_regions = region_evaluation.get("regions") or {}
    alloc_regions = allocation.get("regions") or {}

    failing: List[str] = []
    reasons: List[str] = []

    for rid, res in eval_regions.items():
        if rid not in alloc_regions:
            continue
        is_lost = bool(res.get("lost"))
        floor_violated = bool(res.get("floor_violation"))
        score = res.get("score")
        low_score = isinstance(score, (int, float)) and float(score) < target_score
        thickness = res.get("thickness_retention")
        thin_collapse = isinstance(thickness, (int, float)) and float(thickness) < 0.65
        alloc_entry = alloc_regions[rid]
        # Skip floor violation complaint if floor was intentionally waived under strict policy.
        waived = bool(alloc_entry.get("floor_waived_reason"))

        # Skip minor triangle rounding variance when visual/geometric region score is already high.
        cand_tris = res.get("candidate_triangles")
        floor_tris = res.get("floor_triangles") or alloc_entry.get("floor_triangles") or 0
        minor_floor_variance = (
            isinstance(score, (int, float))
            and float(score) >= (target_score + 12.0)
            and isinstance(cand_tris, (int, float))
            and floor_tris > 0
            and float(cand_tris) >= float(floor_tris) * 0.88
            and not is_lost
            and not thin_collapse
        )

        region_issues: List[str] = []
        severity = 0.0
        if is_lost:
            region_issues.append("lost")
            severity = max(severity, 1.0)
        if floor_violated and not waived and not minor_floor_variance:
            region_issues.append("floor_violation")
            severity = max(severity, 0.8)
        if thin_collapse:
            region_issues.append("thickness_collapse")
            severity = max(severity, 0.75)
        if low_score:
            region_issues.append("low_score(%.1f<%.1f)" % (float(score), target_score))
            gap = (target_score - float(score)) / max(1.0, target_score)
            severity = max(severity, 0.4 + 0.6 * gap)

        if region_issues:
            failing.append(rid)
            reasons.append("%s: %s" % (rid, ", ".join(region_issues)))
            increment = boost_step * max(0.5, severity)
            next_boosts[rid] = round(min(2.0, next_boosts.get(rid, 0.0) + increment), 4)

    return {
        "needs_retry": bool(failing),
        "failing_regions": sorted(failing),
        "next_boosts": next_boosts,
        "reasons": reasons,
    }


def build_contract_budget_section(
    per_lod_allocations: Mapping[int, Mapping[str, Any]],
    policy: str = "balanced",
) -> Dict[str, Any]:
    """Assemble the contract-compliant ``budget`` section for ``ai_lod.region_contract``.

    Args:
        per_lod_allocations: Mapping of LOD level (e.g. ``1``, ``2``, ``3``) to
            allocation dictionaries returned by ``allocate_lod_budget``.
        policy: Optimization policy name.

    Returns:
        Dictionary compliant with ``SEMANTIC_DATA_CONTRACT.md`` section 4.
    """
    per_lod: Dict[str, Any] = {}
    for level in sorted(per_lod_allocations):
        per_lod[str(level)] = deepcopy(dict(per_lod_allocations[level]))
    return {
        "allocator": ALLOCATOR_ID,
        "policy": normalize_policy(policy),
        "per_lod": per_lod,
    }
