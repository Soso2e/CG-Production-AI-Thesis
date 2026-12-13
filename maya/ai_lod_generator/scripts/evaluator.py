# -*- coding: utf-8 -*-
"""LOD候補の基本品質評価とルールベース選択。"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List


def _safe_ratio(value: float, base: float, default: float = 0.0) -> float:
    return float(value) / float(base) if base else default


def calculate_metrics(
    source_stats: Dict[str, Any],
    candidate_stats: Dict[str, Any],
    target_remaining_ratio: float,
    elapsed_seconds: float = 0.0,
) -> Dict[str, Any]:
    source_triangles = int(source_stats.get("triangles", 0))
    candidate_triangles = int(candidate_stats.get("triangles", 0))
    actual_ratio = _safe_ratio(candidate_triangles, source_triangles, 1.0)
    target_error = abs(actual_ratio - float(target_remaining_ratio))

    bbox_ratio = _safe_ratio(
        candidate_stats.get("bounding_box_diagonal", 0.0),
        source_stats.get("bounding_box_diagonal", 0.0),
        1.0,
    )
    bbox_deviation = abs(1.0 - bbox_ratio)

    area_ratio = _safe_ratio(
        candidate_stats.get("world_area", 0.0),
        source_stats.get("world_area", 0.0),
        1.0,
    )
    area_deviation = abs(1.0 - area_ratio)

    uv_ratio = _safe_ratio(
        candidate_stats.get("uv_coordinates", 0),
        source_stats.get("uv_coordinates", 0),
        1.0,
    )
    uv_deviation = abs(1.0 - uv_ratio)

    topology_issues = sum(int(candidate_stats.get(key, 0)) for key in (
        "non_manifold_vertices", "non_manifold_edges", "lamina_faces"
    ))

    target_penalty = min(45.0, target_error * 180.0)
    bbox_penalty = min(20.0, bbox_deviation * 200.0)
    area_penalty = min(15.0, area_deviation * 40.0)
    uv_penalty = min(10.0, uv_deviation * 100.0)
    topology_penalty = min(30.0, topology_issues * 5.0)
    score = max(
        0.0,
        100.0 - target_penalty - bbox_penalty - area_penalty - uv_penalty - topology_penalty,
    )

    return {
        "source_triangles": source_triangles,
        "candidate_triangles": candidate_triangles,
        "target_remaining_ratio": round(float(target_remaining_ratio), 6),
        "actual_remaining_ratio": round(actual_ratio, 6),
        "triangle_reduction_ratio": round(1.0 - actual_ratio, 6),
        "target_error": round(target_error, 6),
        "bounding_box_deviation": round(bbox_deviation, 6),
        "surface_area_deviation": round(area_deviation, 6),
        "uv_coordinate_deviation": round(uv_deviation, 6),
        "topology_issue_count": topology_issues,
        "generation_seconds": round(float(elapsed_seconds), 4),
        "score": round(score, 3),
    }


def select_best(candidates: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    valid: List[Dict[str, Any]] = [
        candidate for candidate in candidates
        if candidate.get("status") == "ok" and candidate.get("metrics")
    ]
    if not valid:
        raise ValueError("評価可能なLOD候補がありません。")

    return sorted(
        valid,
        key=lambda item: (
            -float(item["metrics"].get("score", 0.0)),
            float(item["metrics"].get("target_error", 1.0)),
            int(item["metrics"].get("candidate_triangles", 0)),
        ),
    )[0]


def add_numeric_quality(source, candidate, metrics):
    """Reuse Phase 3 approximations before normal candidate selection."""
    from . import phase3_maya_metrics
    result = dict(metrics)
    try:
        measured = phase3_maya_metrics.evaluate_pair(source, candidate,
                              capture_multiview=False, keep_images=False)
        result['numeric'] = measured['metrics']
        result['numeric_status'] = 'measured'
        result['basic_score'] = result['score']
        result['score'] = min(result['score'], measured['metrics']['quality_score'])
    except Exception as exc:
        result['numeric_status'] = 'failed'
        result['numeric_reason'] = str(exc)
    return result
