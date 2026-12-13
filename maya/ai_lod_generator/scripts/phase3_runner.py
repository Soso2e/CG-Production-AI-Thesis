# -*- coding: utf-8 -*-
"""Reproducible Semantic LOD Phase 3 experiment orchestration inside Maya."""
from __future__ import annotations

import copy
import uuid
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence

from . import (
    phase2_generator,
    phase3_ai,
    phase3_maya_metrics,
    phase3_vlm,
    report,
    scene_analyzer,
)
from .ai.config import public_ai_settings
from .semantic import presets as semantic_presets
from .semantic import workflow as semantic_workflow

ProgressCallback = Optional[Callable[[int, int, str], None]]
DEFAULT_SCENARIOS = (
    "third_person_character",
    "dialogue_character",
    "crowd_character",
)


def _emit(callback: ProgressCallback, current: int, total: int, message: str) -> None:
    if callback:
        callback(int(current), max(1, int(total)), str(message))


def normalize_scenarios(values: Optional[Iterable[Any]]) -> List[Dict[str, str]]:
    scenarios = []
    raw_values = list(values or DEFAULT_SCENARIOS)
    for item in raw_values:
        if isinstance(item, Mapping):
            preset_name = str(item.get("preset", "custom"))
            preset = semantic_presets.get_preset(preset_name)
            prompt = str(item.get("prompt") or preset["prompt"])
        else:
            preset_name = str(item)
            preset = semantic_presets.get_preset(preset_name)
            prompt = str(preset["prompt"])
        scenarios.append({
            "preset": preset_name,
            "label": str(preset["label"]),
            "prompt": prompt,
        })
    if not scenarios:
        raise ValueError("Phase 3 scenarioを1つ以上指定してください。")
    return scenarios


def _phase2_settings(
    base_settings: Mapping[str, Any],
    source: str,
    semantic_report: Mapping[str, Any],
    ratios: Mapping[int, float],
    weights: Mapping[str, float],
    reducer_mode: str,
) -> Dict[str, Any]:
    values = copy.deepcopy(dict(base_settings))
    values.update({
        "reducer_mode": reducer_mode,
        "remaining_ratios": {int(level): float(value) for level, value in ratios.items()},
        "semantic_reports": {source: copy.deepcopy(dict(semantic_report))},
        "semantic_channel_weights": dict(weights),
        "capture_compare_previews": False,
    })
    return values


def _evaluate_phase2_output(
    phase2_output: Mapping[str, Any],
    production_intent: str,
    required_poses: Sequence[str],
    ai_settings: Mapping[str, Any],
    capture_multiview: bool,
    keep_images: bool,
) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    requested_vlm = ai_settings.get('evaluation_mode') == 'ai_assisted' and bool(ai_settings.get('use_vlm', False))
    for mesh in phase2_output.get("meshes") or []:
        source = str(mesh["source"])
        method = str(mesh.get("method", ""))
        for lod in mesh.get("lods") or []:
            node = str(lod["selected_node"])
            reducer = lod.get("reducer") or {}
            evaluated = phase3_maya_metrics.evaluate_pair(
                source=source,
                candidate=node,
                popping_error=reducer.get("popping_error"),
                required_poses=required_poses,
                capture_multiview=capture_multiview or requested_vlm,
                # Retain temporary pairs until review, even if not exporting them.
                keep_images=keep_images or requested_vlm,
            )
            visual_review = phase3_vlm.review_candidate(
                production_intent=production_intent,
                method=method,
                lod_level=int(lod["level"]),
                visual_evaluation=evaluated["visual_evaluation"],
                ai_settings=ai_settings,
            )
            visual=evaluated['visual_evaluation']
            visual_review['views']=list(visual.get('preview_paths',{}))
            if requested_vlm and not keep_images:
                if not phase3_maya_metrics.cleanup_visual_images(visual):
                    visual.setdefault('errors',[]).append('Temporary preview cleanup did not complete.')
                visual.pop('preview_paths',None)
                visual.pop('preview_directory',None)
            selected_metrics = lod.get("selected_metrics") or {}
            results.append({
                "method": method,
                "method_label": mesh.get("method_label", method),
                "lod_level": int(lod["level"]),
                "node": node,
                "target_remaining_ratio": float(lod["target_remaining_ratio"]),
                "candidate_triangles": selected_metrics.get("candidate_triangles"),
                "generation_seconds": selected_metrics.get("generation_seconds"),
                "phase3_metrics": evaluated["metrics"],
                "region_quality": selected_metrics.get('region_quality',{'status':'not_measured'}),
                "visual_evaluation": evaluated["visual_evaluation"],
                "vlm_review": visual_review,
                "pose_evaluation": evaluated["pose_evaluation"],
            })
    return results


def _summary(results: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    methods: Dict[str, Dict[str, Any]] = {}
    for result in results:
        method = str(result.get("method", ""))
        metrics = result.get("phase3_metrics") or {}
        vlm = result.get("vlm_review") or {}
        methods.setdefault(method, {"lods": [], "mean_quality_score": 0.0})["lods"].append({
            "level": int(result.get("lod_level", 0)),
            "quality_score": metrics.get("quality_score"),
            "chamfer_distance": metrics.get("chamfer_distance"),
            "hausdorff_distance": metrics.get("hausdorff_distance"),
            "silhouette_difference": metrics.get("silhouette_difference"),
            "normal_difference": metrics.get("normal_difference"),
            "uv_seam_error": metrics.get("uv_seam_error"),
            "material_boundary_error": metrics.get("material_boundary_error"),
            "skin_deformation_error": metrics.get("skin_deformation_error"),
            "popping_error": metrics.get("popping_error"),
            "vlm_status": vlm.get("status"),
            "vlm_quality_score": vlm.get("quality_score"),
            "vlm_acceptable": vlm.get("acceptable"),
        })
    for value in methods.values():
        scores = [
            float(item["quality_score"])
            for item in value["lods"]
            if item.get("quality_score") is not None
        ]
        value["mean_quality_score"] = round(sum(scores) / len(scores), 3) if scores else 0.0
    baseline = methods.get("standard_qem", {}).get("mean_quality_score")
    semantic = methods.get("semantic_qem", {}).get("mean_quality_score")
    return {
        "methods": methods,
        "semantic_minus_standard_quality": (
            round(float(semantic) - float(baseline), 3)
            if semantic is not None and baseline is not None else None
        ),
    }


def _apply_decision(
    decision: Mapping[str, Any],
    semantic_report: Mapping[str, Any],
    weights: Mapping[str, float],
    ratios: Mapping[int, float],
):
    action = str(decision.get("action", "accept"))
    next_semantic = copy.deepcopy(dict(semantic_report))
    next_weights = dict(weights)
    next_ratios = {int(level): float(value) for level, value in ratios.items()}
    if action == "modify_weights":
        next_weights = phase3_ai.apply_weight_deltas(next_weights, decision)
    elif action == "modify_importance":
        next_semantic = phase3_ai.apply_importance_scale(next_semantic, decision)
    elif action == "retry_within_limits":
        next_ratios = phase3_ai.adjust_remaining_ratios(next_ratios, decision)
    return next_semantic, next_weights, next_ratios


def run_experiments(
    settings: Mapping[str, Any],
    selection: Optional[Iterable[str]] = None,
    progress: ProgressCallback = None,
    tool_version: str = "0.8.0",
) -> Dict[str, Any]:
    """Run baseline comparisons and bounded Semantic QEM improvement attempts."""
    sources = scene_analyzer.resolve_mesh_transforms(selection)
    if not sources:
        raise ValueError("Phase 3の対象ポリゴンメッシュを選択してください。")
    scenarios = normalize_scenarios(settings.get("phase3_scenarios"))
    ratios = {
        int(level): float(value)
        for level, value in (settings.get("remaining_ratios") or {1: 0.5, 2: 0.25, 3: 0.1}).items()
    }
    weights = dict(settings.get("semantic_channel_weights") or {
        channel: 1.0 for channel in phase3_ai.CHANNELS
    })
    max_retries = max(0, min(2, int(settings.get("phase3_max_retries", 1))))
    capture_multiview = bool(settings.get("phase3_capture_multiview", True))
    keep_images = bool(settings.get("phase3_keep_images", True))
    ai_settings = dict(settings.get("ai") or {})
    total = len(sources) * len(scenarios) * (max_retries + 1)
    current = 0
    output: Dict[str, Any] = {
        "tool": "AI LOD Generator",
        "version": tool_version,
        "phase": 3,
        "feature": "production_intent_experiment",
        "experiment_id": "phase3-{0}".format(uuid.uuid4().hex[:12]),
        "generated_at": report.timestamp(),
        "seed": 0,
        "settings": {
            "scenarios": scenarios,
            "remaining_ratios": ratios,
            "semantic_channel_weights": weights,
            "max_retries": max_retries,
            "capture_multiview": capture_multiview,
            "keep_images": keep_images,
            "ai": public_ai_settings(ai_settings),
        },
        "scenarios": [],
        "human_evaluations": [],
        "warnings": [],
        "limitations": [
            "Surface distances use deterministic sampled mesh vertices rather than exact continuous surfaces.",
            "UV seam preservation is measured from adjacent face UV-ID discontinuities.",
            "Skin deformation error is skipped until generated LODs inherit a compatible SkinCluster.",
            "Rig-specific test poses are never guessed or applied to unknown production rigs.",
            "VLM review is optional and numerical evaluation remains authoritative when unavailable.",
        ],
    }
    if len(scenarios) < 3:
        output["warnings"].append(
            "研究比較の受け入れ条件には3種類以上の用途Scenarioを推奨します。"
        )

    for source in sources:
        for scenario in scenarios:
            semantic = semantic_workflow.generate_semantic_map(
                transform=source,
                user_prompt=scenario["prompt"],
                preset_name=scenario["preset"],
                ai_settings=ai_settings,
                tool_version=tool_version,
            )
            required_poses = list(
                semantic.get("planning", {}).get("plan", {}).get("required_test_poses") or []
            )
            current_weights = dict(weights)
            current_ratios = dict(ratios)
            current_semantic = semantic
            scenario_result: Dict[str, Any] = {
                "source": source,
                "preset": scenario["preset"],
                "label": scenario["label"],
                "production_intent": scenario["prompt"],
                "required_test_poses": required_poses,
                "semantic_report": semantic,
                "attempts": [],
                "final_decision": {},
            }
            for attempt_index in range(max_retries + 1):
                current += 1
                _emit(
                    progress,
                    current,
                    total,
                    "{0} / {1} / attempt {2}".format(
                        source.rsplit("|", 1)[-1],
                        scenario["label"],
                        attempt_index + 1,
                    ),
                )
                reducer_mode = "compare_all" if attempt_index == 0 else "semantic_qem"
                phase2_settings = _phase2_settings(
                    settings,
                    source,
                    current_semantic,
                    current_ratios,
                    current_weights,
                    reducer_mode,
                )
                phase2_output = phase2_generator.generate_lods(
                    phase2_settings,
                    selection=[source],
                    progress=None,
                    tool_version=tool_version,
                )
                results = _evaluate_phase2_output(
                    phase2_output=phase2_output,
                    production_intent=scenario["prompt"],
                    required_poses=required_poses,
                    ai_settings=ai_settings,
                    capture_multiview=capture_multiview,
                    keep_images=keep_images,
                )
                summary = _summary(results)
                decision = phase3_ai.review_experiment(
                    production_intent=scenario["prompt"],
                    metrics_summary=summary,
                    current_weights=current_weights,
                    ai_settings=ai_settings,
                    attempt_index=attempt_index,
                    max_attempts=max_retries,
                )
                scenario_result["attempts"].append({
                    "attempt": attempt_index,
                    "reducer_mode": reducer_mode,
                    "channel_weights": dict(current_weights),
                    "remaining_ratios": dict(current_ratios),
                    "semantic_modifications": list(
                        current_semantic.get("phase3_modifications") or []
                    ),
                    "results": results,
                    "metrics_summary": summary,
                    "decision": decision,
                    "phase2_report": phase2_output,
                })
                scenario_result["final_decision"] = decision
                if decision["action"] == "accept" or attempt_index >= max_retries:
                    break
                current_semantic, current_weights, current_ratios = _apply_decision(
                    decision,
                    current_semantic,
                    current_weights,
                    current_ratios,
                )
            output["scenarios"].append(scenario_result)
    return output


def add_human_evaluation(
    experiment_report: Dict[str, Any],
    source: str,
    preset: str,
    method: str,
    lod_level: int,
    rating: int,
    notes: str = "",
) -> Dict[str, Any]:
    """Upsert a 1..5 human rating without altering generated metrics."""
    normalized_rating = max(1, min(5, int(rating)))
    key = (str(source), str(preset), str(method), int(lod_level))
    evaluations = experiment_report.setdefault("human_evaluations", [])
    payload = {
        "source": key[0],
        "preset": key[1],
        "method": key[2],
        "lod_level": key[3],
        "rating": normalized_rating,
        "notes": str(notes).strip(),
        "recorded_at": report.timestamp(),
    }
    for index, item in enumerate(evaluations):
        item_key = (
            str(item.get("source", "")),
            str(item.get("preset", "")),
            str(item.get("method", "")),
            int(item.get("lod_level", 0)),
        )
        if item_key == key:
            evaluations[index] = payload
            break
    else:
        evaluations.append(payload)
    return payload
