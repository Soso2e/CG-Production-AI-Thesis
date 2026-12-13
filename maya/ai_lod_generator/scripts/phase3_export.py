# -*- coding: utf-8 -*-
"""CSV/JSON export helpers for reproducible Phase 3 experiment records."""
from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping


CSV_FIELDS = (
    "experiment_id",
    "generated_at",
    "source",
    "preset",
    "production_intent",
    "attempt",
    "method",
    "lod_level",
    "target_remaining_ratio",
    "candidate_triangles",
    "quality_score",
    "chamfer_distance",
    "hausdorff_distance",
    "silhouette_difference",
    "normal_difference",
    "uv_seam_error",
    "material_boundary_error",
    "skin_deformation_error",
    "popping_error",
    "generation_seconds",
    "ai_action",
    "ai_reason",
    "human_rating",
    "human_notes",
    "vlm_status", "vlm_reason", "vlm_model", "vlm_acceptable", "vlm_views",
    "triangle_quality_min", "triangle_quality_mean", "aspect_ratio_p95", "sliver_ratio",
    "area_cv", "edge_length_cv", "valence_mean", "degenerate_faces", "non_manifold_edges",
    "sampled_surface_mean", "topology_metrics_json", "region_metrics_json",
)


def _flatten_rows(report: Mapping[str, Any]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    human_lookup = {}
    for item in report.get("human_evaluations") or []:
        key = (
            str(item.get("source", "")),
            str(item.get("preset", "")),
            str(item.get("method", "")),
            int(item.get("lod_level", 0)),
        )
        human_lookup[key] = item
    for scenario in report.get("scenarios") or []:
        decision = scenario.get("final_decision") or {}
        for attempt in scenario.get("attempts") or []:
            for result in attempt.get("results") or []:
                metrics = result.get("phase3_metrics") or {}
                key = (
                    str(scenario.get("source", "")),
                    str(scenario.get("preset", "")),
                    str(result.get("method", "")),
                    int(result.get("lod_level", 0)),
                )
                human = human_lookup.get(key, {})
                rows.append({
                    "experiment_id": report.get("experiment_id", ""),
                    "generated_at": report.get("generated_at", ""),
                    "source": scenario.get("source", ""),
                    "preset": scenario.get("preset", ""),
                    "production_intent": scenario.get("production_intent", ""),
                    "attempt": attempt.get("attempt", 0),
                    "method": result.get("method", ""),
                    "lod_level": result.get("lod_level", 0),
                    "target_remaining_ratio": result.get("target_remaining_ratio", ""),
                    "candidate_triangles": result.get("candidate_triangles", ""),
                    "quality_score": metrics.get("quality_score", ""),
                    "chamfer_distance": metrics.get("chamfer_distance", ""),
                    "hausdorff_distance": metrics.get("hausdorff_distance", ""),
                    "silhouette_difference": metrics.get("silhouette_difference", ""),
                    "normal_difference": metrics.get("normal_difference", ""),
                    "uv_seam_error": metrics.get("uv_seam_error", ""),
                    "material_boundary_error": metrics.get("material_boundary_error", ""),
                    "skin_deformation_error": metrics.get("skin_deformation_error", ""),
                    "popping_error": metrics.get("popping_error", ""),
                    "generation_seconds": result.get("generation_seconds", ""),
                    "ai_action": decision.get("action", ""),
                    "ai_reason": decision.get("reason", ""),
                    "human_rating": human.get("rating", ""),
                    "human_notes": human.get("notes", ""),
                    "vlm_status": (result.get('vlm_review') or {}).get('status',''),
                    "vlm_reason": (result.get('vlm_review') or {}).get('reason',''),
                    "vlm_model": (result.get('vlm_review') or {}).get('model',''),
                    "vlm_acceptable": (result.get('vlm_review') or {}).get('acceptable',''),
                    "vlm_views": '|'.join((result.get('vlm_review') or {}).get('views') or
                                          (result.get('visual_evaluation') or {}).get('preview_paths',{})),
                    "triangle_quality_min": metrics.get('topology_quality',{}).get('triangle_quality',{}).get('minimum',''),
                    "triangle_quality_mean": metrics.get('topology_quality',{}).get('triangle_quality',{}).get('mean',''),
                    "aspect_ratio_p95": metrics.get('topology_quality',{}).get('aspect_ratio',{}).get('p95',''),
                    "sliver_ratio": metrics.get('topology_quality',{}).get('sliver_ratio',''),
                    "area_cv": metrics.get('topology_quality',{}).get('triangle_area',{}).get('cv',''),
                    "edge_length_cv": metrics.get('topology_quality',{}).get('edge_length',{}).get('cv',''),
                    "valence_mean": metrics.get('topology_quality',{}).get('vertex_valence',{}).get('mean',''),
                    "degenerate_faces": metrics.get('topology_quality',{}).get('degenerate_faces',''),
                    "non_manifold_edges": metrics.get('topology_quality',{}).get('non_manifold_edges',''),
                    "sampled_surface_mean": metrics.get('surface_distance',{}).get('symmetric_mean',''),
                    "topology_metrics_json":json.dumps(metrics.get('topology_quality',{}),ensure_ascii=False),
                    "region_metrics_json":json.dumps(result.get('region_quality',{}),ensure_ascii=False),
                })
    return rows


def save_csv(report: Mapping[str, Any], path: str) -> str:
    output = Path(path).expanduser()
    output.parent.mkdir(parents=True, exist_ok=True)
    rows = _flatten_rows(report)
    with output.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(CSV_FIELDS), extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return str(output)


def save_json(report: Mapping[str, Any], path: str) -> str:
    output = Path(path).expanduser()
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8") as stream:
        json.dump(dict(report), stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    return str(output)


def comparison_table(report: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Return one best row per scenario/method/LOD for UI tables and charts."""
    best: Dict[Any, Dict[str, Any]] = {}
    for row in _flatten_rows(report):
        key = (row["source"], row["preset"], row["method"], row["lod_level"])
        current = best.get(key)
        score = float(row["quality_score"] or 0.0)
        current_score = float(current["quality_score"] or 0.0) if current else -1.0
        if current is None or score > current_score:
            best[key] = row
    return [best[key] for key in sorted(best)]
