# -*- coding: utf-8 -*-
"""Closed-loop quality feedback optimizer connecting region budgets, reducers, and region evaluation.

Author: Sona

Consumes Claude's per-region evaluation (`region_quality.evaluate`) without
modifying evaluation logic, reallocates per-region triangle budgets for failing
or collapsed parts up to `max_retries`, selects the best candidate under
Strict / Balanced / Quality First policies, and reports explicit warnings when
target ratios and geometric floors are mutually unachievable.
Pure Python core with dependency injection for Maya reducer / evaluator hooks.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from . import region_budget

ReduceCallback = Callable[[int, Dict[str, Any], Dict[str, float]], Dict[str, Any]]
EvaluateCallback = Callable[[str, Dict[str, Any]], Dict[str, Any]]
CleanupCallback = Callable[[str], None]


def _candidate_rank(
    policy: str,
    requested_target_triangles: int,
    actual_triangles: int,
    evaluation: Optional[Mapping[str, Any]],
) -> Tuple[Any, ...]:
    """Build a sortable tuple where smaller is strictly better under ``policy``.

    Args:
        policy: Normalized optimization policy (``"strict"``, ``"balanced"``, ``"quality_first"``).
        requested_target_triangles: User-requested global triangle target.
        actual_triangles: Achieved triangle count of the candidate mesh.
        evaluation: Optional ``region_quality.evaluate()`` result dictionary.

    Returns:
        Comparison tuple (lower compares better).
    """
    ev = evaluation or {}
    lost_important = len(ev.get("important_lost_region_ids") or [])
    lost_all = len(ev.get("lost_region_ids") or [])
    eval_regions = ev.get("regions") or {}
    floor_violations = sum(1 for r in eval_regions.values() if r.get("floor_violation"))

    overall_score = ev.get("overall_score")
    score_val = float(overall_score) if isinstance(overall_score, (int, float)) else 0.0
    worst_score = ev.get("worst_region_score")
    worst_val = float(worst_score) if isinstance(worst_score, (int, float)) else 0.0

    req = max(1, int(requested_target_triangles))
    rel_target_err = abs(int(actual_triangles) - req) / float(req)
    over_strict_cap = 1 if (int(actual_triangles) > int(round(req * 1.05))) else 0
    over_balanced_cap = 1 if (int(actual_triangles) > int(round(req * 1.18))) else 0

    if policy == "strict":
        return (
            over_strict_cap,
            lost_important,
            lost_all,
            round(rel_target_err, 4),
            -round(score_val, 3),
            -round(worst_val, 3),
        )
    if policy == "quality_first":
        return (
            lost_important,
            lost_all,
            floor_violations,
            -round(worst_val, 3),
            -round(score_val, 3),
            round(rel_target_err, 4),
        )
    # balanced
    return (
        lost_important,
        lost_all,
        over_balanced_cap,
        floor_violations,
        -round(score_val, 3),
        -round(worst_val, 3),
        round(rel_target_err, 4),
    )


def _build_unachievable_warnings(
    policy: str,
    allocation: Mapping[str, Any],
    actual_triangles: int,
    evaluation: Optional[Mapping[str, Any]],
    attempts_used: int,
    max_retries: int,
    converged: bool,
) -> List[str]:
    """Generate clear user-facing warnings when target and quality constraints cannot both be met."""
    warnings: List[str] = list(allocation.get("warnings") or [])
    requested_tris = int(allocation.get("target_triangles", 0) or 0)
    if requested_tris > 0:
        overrun = (int(actual_triangles) - requested_tris) / float(requested_tris)
        if overrun > 0.05:
            warnings.append(
                "目標三角形数(%d)を超過しました(達成: %d, +%.1f%%, 方針: %s)。"
                % (requested_tris, int(actual_triangles), overrun * 100.0, policy)
            )

    ev = evaluation or {}
    lost_ids = list(ev.get("lost_region_ids") or [])
    if lost_ids:
        warnings.append(
            "再試行(%d/%d)後も部位消失の疑いが残存しています: %s (達成三角形数: %d)"
            % (attempts_used - 1, max_retries, ", ".join(lost_ids), int(actual_triangles))
        )
    elif not converged and attempts_used > 1:
        worst_id = ev.get("worst_region_id") or "unknown"
        worst_score = ev.get("worst_region_score")
        warnings.append(
            "再試行上限(%d回)到達。最悪部位 %s (score=%s)、達成三角形数 %d / 目標 %d。"
            % (max_retries, worst_id, worst_score, int(actual_triangles), requested_tris)
        )
    return list(dict.fromkeys(warnings))


def run_feedback_loop(
    document: Mapping[str, Any],
    remaining_ratio: float,
    reduce_fn: ReduceCallback,
    evaluate_fn: Optional[EvaluateCallback],
    cleanup_fn: Optional[CleanupCallback] = None,
    *,
    policy: str = "balanced",
    max_retries: int = 2,
    ui_channel_weights: Optional[Mapping[str, float]] = None,
) -> Dict[str, Any]:
    """Run iterative budget-allocated reduction with per-region quality feedback.

    Args:
        document: ``ai_lod.region_contract`` v1 document (read-only; never mutated).
        remaining_ratio: User-requested remaining triangle ratio in ``(0, 1)``.
        reduce_fn: Callback ``(attempt_index, budget_allocation, region_boosts) -> dict``
            that produces a candidate mesh and returns at least ``{"node": str,
            "triangles": int, "reducer": dict}``.
        evaluate_fn: Optional callback ``(candidate_node, budget_allocation) -> dict``
            wrapping Claude's ``region_quality.evaluate``. If ``None``, executes one pass.
        cleanup_fn: Optional callback ``(node_name) -> None`` to delete losing candidates.
        policy: Optimization policy (``"strict"``, ``"balanced"``, ``"quality_first"``).
        max_retries: Maximum number of feedback retries beyond the initial attempt (0..4).
        ui_channel_weights: Optional per-channel user weights.

    Returns:
        Dictionary containing the selected ``best_attempt``, ``budget_allocation``,
        ``region_evaluation``, ``history``, ``converged``, ``attempts``, and
        ``unachievable_warnings``.
    """
    normalized_policy = region_budget.normalize_policy(policy)
    retry_limit = max(0, min(4, int(max_retries)))
    boosts: Dict[str, float] = {}
    history: List[Dict[str, Any]] = []

    best_entry: Optional[Dict[str, Any]] = None
    best_rank: Optional[Tuple[Any, ...]] = None
    converged = False

    total_attempts = 1 + retry_limit
    for attempt in range(total_attempts):
        allocation = region_budget.allocate_lod_budget(
            document,
            remaining_ratio,
            policy=normalized_policy,
            ui_channel_weights=ui_channel_weights,
            region_boosts=boosts if boosts else None,
        )
        reduced = reduce_fn(attempt, allocation, dict(boosts))
        node = str(reduced.get("node", ""))
        actual_triangles = int(reduced.get("triangles", 0) or 0)

        evaluation: Optional[Dict[str, Any]] = None
        if evaluate_fn is not None and node:
            evaluation = evaluate_fn(node, allocation)

        rank = _candidate_rank(
            normalized_policy,
            int(allocation.get("target_triangles", 0) or 0),
            actual_triangles,
            evaluation,
        )

        entry = {
            "attempt": attempt,
            "node": node,
            "triangles": actual_triangles,
            "budget_allocation": allocation,
            "boosts": dict(boosts),
            "reducer": reduced.get("reducer") or {},
            "evaluation": evaluation,
            "rank": list(rank),
        }

        if best_rank is None or rank < best_rank:
            if best_entry is not None and cleanup_fn is not None and best_entry["node"] and best_entry["node"] != node:
                cleanup_fn(best_entry["node"])
            best_entry = entry
            best_rank = rank
        else:
            if cleanup_fn is not None and node and (best_entry is None or node != best_entry["node"]):
                cleanup_fn(node)

        feedback_decision: Dict[str, Any] = {
            "needs_retry": False,
            "failing_regions": [],
            "next_boosts": dict(boosts),
            "reasons": [],
        }
        if evaluation is not None and evaluation.get("status") == "measured":
            feedback_decision = region_budget.evaluate_budget_feedback(
                allocation,
                evaluation,
                policy=normalized_policy,
                previous_boosts=boosts,
            )

        history.append(
            {
                "attempt": attempt,
                "triangles": actual_triangles,
                "effective_target_triangles": allocation.get("effective_target_triangles"),
                "overall_score": (evaluation or {}).get("overall_score"),
                "worst_region_id": (evaluation or {}).get("worst_region_id"),
                "worst_region_score": (evaluation or {}).get("worst_region_score"),
                "lost_region_ids": list((evaluation or {}).get("lost_region_ids") or []),
                "failing_regions": list(feedback_decision["failing_regions"]),
                "reasons": list(feedback_decision["reasons"]),
                "boosts": dict(boosts),
                "adopted_as_best": best_entry is entry,
            }
        )

        if not feedback_decision["needs_retry"]:
            converged = True
            break
        if attempt >= retry_limit:
            break
        # Stop early if boosts no longer change (saturated).
        if feedback_decision["next_boosts"] == boosts:
            break
        boosts = dict(feedback_decision["next_boosts"])

    assert best_entry is not None
    warnings = _build_unachievable_warnings(
        normalized_policy,
        best_entry["budget_allocation"],
        best_entry["triangles"],
        best_entry["evaluation"],
        len(history),
        retry_limit,
        converged,
    )
    return {
        "policy": normalized_policy,
        "node": best_entry["node"],
        "triangles": best_entry["triangles"],
        "reducer": best_entry["reducer"],
        "budget_allocation": deepcopy(best_entry["budget_allocation"]),
        "region_evaluation": best_entry["evaluation"],
        "attempts": len(history),
        "max_retries": retry_limit,
        "converged": converged,
        "history": history,
        "unachievable_warnings": warnings,
    }
