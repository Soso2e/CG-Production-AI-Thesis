# -*- coding: utf-8 -*-
"""Semantic LOD Phase 2 generation and baseline comparison orchestration."""
from __future__ import annotations

import re
import tempfile
import time
from copy import deepcopy
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence

from . import evaluator, lod_planner, region_quality, report, scene_analyzer, viewport_capture
from .reducers import (
    feedback_optimizer,
    maya_poly_reduce,
    maya_quad_edge_loop,
    maya_semantic_qem,
    quality_retriangulation,
    region_budget,
    semantic_vertex_weights,
)
from .semantic import contract as region_contract_module

ProgressCallback = Optional[Callable[[int, int, str], None]]
METHOD_LABELS = {
    "maya_poly_reduce": "Maya polyReduce",
    "standard_qem": "Standard QEM",
    "semantic_qem": "Semantic QEM",
    "semantic_quad_poly_reduce": "Semantic Quad polyReduce",
    "semantic_edge_loop_quad": "Semantic Edge-Loop + Quad",
    "quality_retriangulation": "Semantic QEM + Quality Retriangulation (Experimental/static)",
}


def _cmds():
    try:
        import maya.cmds as cmds
    except ImportError as exc:
        raise RuntimeError("Phase 2 generation must run inside Maya.") from exc
    return cmds


def _base_name(transform: str) -> str:
    short = transform.rsplit("|", 1)[-1].split(":")[-1]
    short = re.sub(r"_LOD0$", "", short, flags=re.IGNORECASE)
    return re.sub(r"[^0-9A-Za-z_]+", "_", short).strip("_") or "Mesh"


def _unique(name: str) -> str:
    cmds = _cmds()
    if not cmds.objExists(name):
        return name
    index = 1
    while cmds.objExists("{0}_{1:02d}".format(name, index)):
        index += 1
    return "{0}_{1:02d}".format(name, index)


def _semantic_for_source(
    source: str,
    semantic_reports: Mapping[str, Mapping[str, Any]],
) -> Optional[Mapping[str, Any]]:
    if source in semantic_reports:
        return semantic_reports[source]
    short = source.rsplit("|", 1)[-1]
    for key, value in semantic_reports.items():
        if key.rsplit("|", 1)[-1] == short:
            return value
    return None


def _emit(callback: ProgressCallback, state: List[int], total: int, message: str) -> None:
    state[0] += 1
    if callback:
        callback(state[0], max(1, total), message)


def _metrics(source_stats, node: str, target: float, started: float, semantic_report=None) -> Dict[str, Any]:
    stats = scene_analyzer.analyze_mesh(node)
    metrics = evaluator.calculate_metrics(
        source_stats,
        stats,
        target,
        max(0.0, time.perf_counter() - started),
    )
    metrics = evaluator.add_numeric_quality(source_stats['transform'], node, metrics)
    if semantic_report:
        from . import region_metrics
        metrics['region_quality'] = region_metrics.evaluate(source_stats['transform'],node,semantic_report)
    return {"stats": stats, "metrics": metrics}


def _poly_reduce_method(
    source: str,
    source_stats: Dict[str, Any],
    ratios: Mapping[int, float],
    preserve: Mapping[str, Any],
    progress: ProgressCallback,
    state: List[int],
    total: int,
    levels=(1, 2, 3),
) -> Dict[str, Any]:
    cmds = _cmds()
    base = _base_name(source)
    group = cmds.group(empty=True, name=_unique("{0}_MayaPolyReduce_LOD_Group".format(base)))
    lods = []
    try:
        for level in levels:
            target = float(ratios[level])
            node = cmds.duplicate(
                source,
                returnRootsOnly=True,
                renameChildren=True,
                upstreamNodes=False,
                name=_unique("{0}_MayaPolyReduce_LOD{1}".format(base, level)),
            )[0]
            node = cmds.parent(node, group)[0]
            started = time.perf_counter()
            reducer = maya_poly_reduce.reduce_mesh(node, target, dict(preserve))
            measured = _metrics(source_stats, node, target, started)
            lods.append({
                "level": level,
                "target_remaining_ratio": target,
                "selected_node": node,
                "selected_candidate": "maya_poly_reduce",
                "selected_metrics": measured["metrics"],
                "selection": {
                    "mode": "baseline",
                    "fallback_used": False,
                    "method": "maya_poly_reduce",
                },
                "reducer": reducer,
                "stats": measured["stats"],
            })
            _emit(progress, state, total, "{0} / Maya polyReduce / LOD{1}".format(base, level))
    except Exception:
        if cmds.objExists(group): cmds.delete(group)
        raise
    return {
        "source": source,
        "source_stats": source_stats,
        "method": "maya_poly_reduce",
        "method_label": METHOD_LABELS["maya_poly_reduce"],
        "output_group": group,
        "lods": lods,
        "progressive": False,
        "warnings": ["Maya polyReduceは各LODを独立生成する比較ベースラインです。"],
    }


def _extract_region_contract(
    semantic_report: Optional[Mapping[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Return a valid ``ai_lod.region_contract`` mapping if present on ``semantic_report``."""
    if not semantic_report:
        return None
    doc = semantic_report.get("region_contract")
    if not isinstance(doc, Mapping):
        return None
    if doc.get("schema") != region_contract_module.SCHEMA:
        return None
    if not region_contract_module.partition_regions(doc):
        return None
    return doc


def _build_region_contract_result(
    region_contract: Optional[Mapping[str, Any]],
    per_lod_budgets: Mapping[int, Mapping[str, Any]],
    lods: Sequence[Mapping[str, Any]],
    policy: str,
) -> Optional[Dict[str, Any]]:
    """Create a deep copy of ``region_contract`` populated with owned budget/reduction fields.

    Never mutates the approved input ``region_contract`` so approval fingerprints stay valid.
    """
    if not region_contract:
        return None
    doc_copy = deepcopy(dict(region_contract))
    if per_lod_budgets:
        doc_copy["budget"] = region_budget.build_contract_budget_section(
            per_lod_budgets, policy=policy
        )
    for lod in lods:
        slot = region_contract_module.lod_entry(doc_copy, int(lod["level"]))
        if lod.get("reduction") is not None:
            slot["reduction"] = deepcopy(lod["reduction"])
        if lod.get("region_evaluation") is not None:
            slot["evaluation"] = deepcopy(lod["region_evaluation"])
    return doc_copy


def _semantic_quad_poly_reduce_method(
    source: str,
    source_stats: Dict[str, Any],
    ratios: Mapping[int, float],
    preserve: Mapping[str, Any],
    semantic_report: Optional[Mapping[str, Any]],
    channel_weights: Mapping[str, float],
    progress: ProgressCallback,
    state: List[int],
    total: int,
    levels=(1, 2, 3),
    *,
    policy: str = "balanced",
    max_feedback_retries: int = 2,
    enable_quality_feedback: bool = True,
    adaptive_overrides: Optional[Mapping[str, float]] = None,
    importance_strength: float = 1.0,
) -> Dict[str, Any]:
    cmds = _cmds()
    base = _base_name(source)
    vertex_count = int(source_stats.get("vertices", 0))
    doc = _extract_region_contract(semantic_report)
    normalized_policy = region_budget.normalize_policy(policy)
    source_extracted = maya_quad_edge_loop.extract_polygon_mesh(source, preserve)
    source_face_region = list(doc.get("face_region") or []) if doc else []
    region_eval_cache: Dict[str, Any] = {}
    per_lod_budgets: Dict[int, Dict[str, Any]] = {}
    lods = []

    base_weight_plan = semantic_vertex_weights.compute_vertex_protection_weights(
        semantic_report,
        vertex_count,
        channel_weights,
    )

    group = cmds.group(empty=True, name=_unique("{0}_SemanticQuadReduce_LOD_Group".format(base)))
    try:
        for level in levels:
            target = float(ratios[level])
            started = time.perf_counter()

            if doc is not None and source_extracted is not None:
                def _run_attempt(
                    attempt_idx: int,
                    allocation: Dict[str, Any],
                    boosts: Dict[str, float],
                ) -> Dict[str, Any]:
                    cand = cmds.duplicate(
                        source,
                        returnRootsOnly=True,
                        renameChildren=True,
                        upstreamNodes=False,
                        name=_unique(
                            "{0}_SemanticQuadReduce_LOD{1}_try{2}".format(base, level, attempt_idx)
                        ),
                    )[0]
                    cand = cmds.parent(cand, group)[0]
                    eff_ratio = float(allocation.get("effective_remaining_ratio", target))
                    w_plan = semantic_vertex_weights.compute_budget_guided_vertex_weights(
                        semantic_report,
                        vertex_count,
                        eff_ratio,
                        ui_weights=channel_weights,
                        policy=normalized_policy,
                        budget_allocation=allocation,
                        faces=source_extracted["faces"],
                        face_region=source_face_region,
                        region_boosts=boosts,
                        adaptive_overrides=adaptive_overrides,
                        importance_strength=importance_strength,
                    )
                    coeff = float(w_plan["adaptive_profile"]["vertex_weight_coefficient"])
                    red = maya_poly_reduce.reduce_mesh(
                        cand,
                        eff_ratio,
                        dict(preserve),
                        keep_quads_weight=1.0,
                        vertex_weights=w_plan["vertex_weights"],
                        vertex_weight_coefficient=coeff,
                    )
                    red["vertex_weight_summary"] = w_plan["summary"]
                    red["weight_plan"] = w_plan
                    red["adaptive_profile"] = w_plan["adaptive_profile"]
                    tris = int(cmds.polyEvaluate(cand, triangle=True) or 0)
                    red["reduction"] = {
                        "method": "semantic_quad_poly_reduce",
                        "output_node": cand,
                        "lod_face_region": None,
                    }
                    return {"node": cand, "triangles": tris, "reducer": red}

                def _eval_attempt(cand_node: str, _alloc: Dict[str, Any]) -> Dict[str, Any]:
                    return region_quality.evaluate(
                        source, cand_node, doc, source_cache=region_eval_cache
                    )

                def _cleanup_attempt(cand_node: str) -> None:
                    if cand_node and cmds.objExists(cand_node):
                        try:
                            cmds.delete(cand_node)
                        except RuntimeError:
                            pass

                fb = feedback_optimizer.run_feedback_loop(
                    doc,
                    target,
                    _run_attempt,
                    _eval_attempt if enable_quality_feedback else None,
                    _cleanup_attempt,
                    policy=normalized_policy,
                    max_retries=max_feedback_retries if enable_quality_feedback else 0,
                    ui_channel_weights=channel_weights,
                )
                desired_name = _unique("{0}_SemanticQuadReduce_LOD{1}".format(base, level))
                renamed = cmds.rename(fb["node"], desired_name)
                node = (cmds.ls(renamed, long=True) or [renamed])[0]
                reducer = dict(fb["reducer"])
                reducer["budget_allocation"] = fb["budget_allocation"]
                reducer["feedback_loop"] = {
                    "attempts": fb["attempts"],
                    "max_retries": fb["max_retries"],
                    "converged": fb["converged"],
                    "history": fb["history"],
                }
                reducer["unachievable_warnings"] = list(fb["unachievable_warnings"])
                reduction_meta = dict(reducer.get("reduction") or {})
                reduction_meta["output_node"] = node
                reducer["reduction"] = reduction_meta
                per_lod_budgets[int(level)] = fb["budget_allocation"]
                measured = _metrics(source_stats, node, target, started, semantic_report)
                lod_entry = {
                    "level": level,
                    "target_remaining_ratio": target,
                    "selected_node": node,
                    "selected_candidate": "semantic_quad_poly_reduce",
                    "selected_metrics": measured["metrics"],
                    "selection": {
                        "mode": "semantic_quad_poly_reduce",
                        "fallback_used": False,
                        "method": "semantic_quad_poly_reduce",
                    },
                    "reducer": reducer,
                    "reduction": reduction_meta,
                    "budget_allocation": fb["budget_allocation"],
                    "feedback": reducer["feedback_loop"],
                    "unachievable_warnings": list(fb["unachievable_warnings"]),
                    "stats": measured["stats"],
                }
                if fb.get("region_evaluation") is not None:
                    lod_entry["region_evaluation"] = fb["region_evaluation"]
                lods.append(lod_entry)
            else:
                node = cmds.duplicate(
                    source,
                    returnRootsOnly=True,
                    renameChildren=True,
                    upstreamNodes=False,
                    name=_unique("{0}_SemanticQuadReduce_LOD{1}".format(base, level)),
                )[0]
                node = cmds.parent(node, group)[0]
                w_plan = semantic_vertex_weights.compute_budget_guided_vertex_weights(
                    semantic_report,
                    vertex_count,
                    target,
                    ui_weights=channel_weights,
                    policy=normalized_policy,
                    adaptive_overrides=adaptive_overrides,
                    importance_strength=importance_strength,
                    faces=source_extracted["faces"],
                )
                coeff = float(w_plan["adaptive_profile"]["vertex_weight_coefficient"])
                reducer = maya_poly_reduce.reduce_mesh(
                    node,
                    target,
                    dict(preserve),
                    keep_quads_weight=1.0,
                    vertex_weights=w_plan["vertex_weights"],
                    vertex_weight_coefficient=coeff,
                )
                reducer["vertex_weight_summary"] = w_plan["summary"]
                reducer["weight_plan"] = w_plan
                reducer["adaptive_profile"] = w_plan["adaptive_profile"]
                measured = _metrics(source_stats, node, target, started, semantic_report)
                lods.append({
                    "level": level,
                    "target_remaining_ratio": target,
                    "selected_node": node,
                    "selected_candidate": "semantic_quad_poly_reduce",
                    "selected_metrics": measured["metrics"],
                    "selection": {
                        "mode": "semantic_quad_poly_reduce",
                        "fallback_used": False,
                        "method": "semantic_quad_poly_reduce",
                    },
                    "reducer": reducer,
                    "stats": measured["stats"],
                })
            _emit(
                progress,
                state,
                total,
                "{0} / Semantic Quad polyReduce / LOD{1}".format(base, level),
            )
    except Exception:
        if cmds.objExists(group):
            cmds.delete(group)
        raise

    contract_result = _build_region_contract_result(doc, per_lod_budgets, lods, normalized_policy)
    result: Dict[str, Any] = {
        "source": source,
        "source_stats": source_stats,
        "method": "semantic_quad_poly_reduce",
        "method_label": METHOD_LABELS["semantic_quad_poly_reduce"],
        "output_group": group,
        "lods": lods,
        "progressive": False,
        "optimization_policy": normalized_policy,
        "semantic_vertex_weights": {
            "channel_weights": base_weight_plan["channel_weights"],
            "summary": base_weight_plan["summary"],
        },
        "warnings": [
            "Maya polyReduce(keepQuadsWeight=1.0 + 適応Semantic vertexWeights)で4角形構造とUVを維持して削減します。",
            "高削減率（LOD3等）ではトポロジー維持限界により一部三角形が混在する場合があります。",
            "SkinCluster / BlendShapeは元メッシュを保持しますがLOD側へは継承しません。",
        ],
    }
    if contract_result is not None:
        result["budget"] = contract_result.get("budget")
        result["region_contract_result"] = contract_result
    return result


def _semantic_edge_loop_quad_method(
    source: str,
    source_stats: Dict[str, Any],
    ratios: Mapping[int, float],
    preserve: Mapping[str, Any],
    semantic_report: Optional[Mapping[str, Any]],
    channel_weights: Mapping[str, float],
    progress: ProgressCallback,
    state: List[int],
    total: int,
    levels=(1, 2, 3),
    *,
    policy: str = "balanced",
    max_feedback_retries: int = 2,
    enable_quality_feedback: bool = True,
    adaptive_overrides: Optional[Mapping[str, float]] = None,
    importance_strength: float = 1.0,
) -> Dict[str, Any]:
    cmds = _cmds()
    base = _base_name(source)
    vertex_count = int(source_stats.get("vertices", 0))
    doc = _extract_region_contract(semantic_report)
    normalized_policy = region_budget.normalize_policy(policy)
    source_extracted = maya_quad_edge_loop.extract_polygon_mesh(source, preserve)
    source_face_region = list(doc.get("face_region") or []) if doc else []
    region_eval_cache: Dict[str, Any] = {}
    per_lod_budgets: Dict[int, Dict[str, Any]] = {}
    lods = []

    base_weight_plan = semantic_vertex_weights.compute_vertex_protection_weights(
        semantic_report,
        vertex_count,
        channel_weights,
    )

    group = cmds.group(empty=True, name=_unique("{0}_SemanticEdgeLoopQuad_LOD_Group".format(base)))
    try:
        for level in levels:
            target = float(ratios[level])
            started = time.perf_counter()

            def pulse():
                if progress:
                    progress(
                        state[0],
                        max(1, total),
                        "{0} / Semantic Edge-Loop + Quad / LOD{1}".format(base, level),
                    )
                return False

            if doc is not None and source_extracted is not None:
                def _run_hybrid_attempt(
                    attempt_idx: int,
                    allocation: Dict[str, Any],
                    boosts: Dict[str, float],
                ) -> Dict[str, Any]:
                    cand = cmds.duplicate(
                        source,
                        returnRootsOnly=True,
                        renameChildren=True,
                        upstreamNodes=False,
                        name=_unique(
                            "{0}_SemanticEdgeLoopQuad_LOD{1}_try{2}".format(
                                base, level, attempt_idx
                            )
                        ),
                    )[0]
                    cand = cmds.parent(cand, group)[0]
                    eff_ratio = float(allocation.get("effective_remaining_ratio", target))
                    w_plan = semantic_vertex_weights.compute_budget_guided_vertex_weights(
                        semantic_report,
                        vertex_count,
                        eff_ratio,
                        ui_weights=channel_weights,
                        policy=normalized_policy,
                        budget_allocation=allocation,
                        faces=source_extracted["faces"],
                        face_region=source_face_region,
                        region_boosts=boosts,
                        adaptive_overrides=adaptive_overrides,
                        importance_strength=importance_strength,
                    )
                    red = maya_quad_edge_loop.reduce_mesh_hybrid(
                        cand,
                        target,
                        dict(preserve),
                        source_vertex_weights=w_plan["vertex_weights"],
                        cancel=pulse,
                        source_transform=source,
                        region_contract=doc,
                        budget_allocation=allocation,
                        policy=normalized_policy,
                        adaptive_profile=w_plan["adaptive_profile"],
                        region_boosts=boosts,
                        semantic_report=semantic_report,
                        ui_weights=channel_weights,
                    )
                    red["vertex_weight_summary"] = w_plan["summary"]
                    red["weight_plan"] = w_plan
                    tris = int(cmds.polyEvaluate(cand, triangle=True) or 0)
                    return {"node": cand, "triangles": tris, "reducer": red}

                def _eval_hybrid_attempt(cand_node: str, _alloc: Dict[str, Any]) -> Dict[str, Any]:
                    return region_quality.evaluate(
                        source, cand_node, doc, source_cache=region_eval_cache
                    )

                def _cleanup_hybrid_attempt(cand_node: str) -> None:
                    if cand_node and cmds.objExists(cand_node):
                        try:
                            cmds.delete(cand_node)
                        except RuntimeError:
                            pass

                fb = feedback_optimizer.run_feedback_loop(
                    doc,
                    target,
                    _run_hybrid_attempt,
                    _eval_hybrid_attempt if enable_quality_feedback else None,
                    _cleanup_hybrid_attempt,
                    policy=normalized_policy,
                    max_retries=max_feedback_retries if enable_quality_feedback else 0,
                    ui_channel_weights=channel_weights,
                )
                desired_name = _unique("{0}_SemanticEdgeLoopQuad_LOD{1}".format(base, level))
                renamed = cmds.rename(fb["node"], desired_name)
                node = (cmds.ls(renamed, long=True) or [renamed])[0]
                reducer = dict(fb["reducer"])
                reducer["budget_allocation"] = fb["budget_allocation"]
                reducer["feedback_loop"] = {
                    "attempts": fb["attempts"],
                    "max_retries": fb["max_retries"],
                    "converged": fb["converged"],
                    "history": fb["history"],
                }
                reducer["unachievable_warnings"] = list(fb["unachievable_warnings"])
                reduction_meta = dict(reducer.get("reduction") or {})
                reduction_meta["output_node"] = node
                reducer["reduction"] = reduction_meta
                per_lod_budgets[int(level)] = fb["budget_allocation"]
                measured = _metrics(source_stats, node, target, started, semantic_report)
                lod_entry = {
                    "level": level,
                    "target_remaining_ratio": target,
                    "selected_node": node,
                    "selected_candidate": "semantic_edge_loop_quad",
                    "selected_metrics": measured["metrics"],
                    "selection": {
                        "mode": "semantic_edge_loop_quad",
                        "fallback_used": bool(reducer.get("stage2_applied", False)),
                        "method": "semantic_edge_loop_quad",
                    },
                    "reducer": reducer,
                    "reduction": reduction_meta,
                    "budget_allocation": fb["budget_allocation"],
                    "feedback": reducer["feedback_loop"],
                    "unachievable_warnings": list(fb["unachievable_warnings"]),
                    "stats": measured["stats"],
                }
                if fb.get("region_evaluation") is not None:
                    lod_entry["region_evaluation"] = fb["region_evaluation"]
                lods.append(lod_entry)
            else:
                node = cmds.duplicate(
                    source,
                    returnRootsOnly=True,
                    renameChildren=True,
                    upstreamNodes=False,
                    name=_unique("{0}_SemanticEdgeLoopQuad_LOD{1}".format(base, level)),
                )[0]
                node = cmds.parent(node, group)[0]
                w_plan = semantic_vertex_weights.compute_budget_guided_vertex_weights(
                    semantic_report,
                    vertex_count,
                    target,
                    ui_weights=channel_weights,
                    policy=normalized_policy,
                    adaptive_overrides=adaptive_overrides,
                    importance_strength=importance_strength,
                    faces=source_extracted["faces"],
                )
                reducer = maya_quad_edge_loop.reduce_mesh_hybrid(
                    node,
                    target,
                    dict(preserve),
                    source_vertex_weights=w_plan["vertex_weights"],
                    cancel=pulse,
                    source_transform=source,
                    policy=normalized_policy,
                    adaptive_profile=w_plan["adaptive_profile"],
                    semantic_report=semantic_report,
                    ui_weights=channel_weights,
                )
                reducer["vertex_weight_summary"] = w_plan["summary"]
                reducer["weight_plan"] = w_plan
                measured = _metrics(source_stats, node, target, started, semantic_report)
                lods.append({
                    "level": level,
                    "target_remaining_ratio": target,
                    "selected_node": node,
                    "selected_candidate": "semantic_edge_loop_quad",
                    "selected_metrics": measured["metrics"],
                    "selection": {
                        "mode": "semantic_edge_loop_quad",
                        "fallback_used": bool(reducer.get("stage2_applied", False)),
                        "method": "semantic_edge_loop_quad",
                    },
                    "reducer": reducer,
                    "stats": measured["stats"],
                })
            _emit(
                progress,
                state,
                total,
                "{0} / Semantic Edge-Loop + Quad / LOD{1}".format(base, level),
            )
    except Exception:
        if cmds.objExists(group):
            cmds.delete(group)
        raise

    contract_result = _build_region_contract_result(doc, per_lod_budgets, lods, normalized_policy)
    result = {
        "source": source,
        "source_stats": source_stats,
        "method": "semantic_edge_loop_quad",
        "method_label": METHOD_LABELS["semantic_edge_loop_quad"],
        "output_group": group,
        "lods": lods,
        "progressive": False,
        "optimization_policy": normalized_policy,
        "semantic_vertex_weights": {
            "channel_weights": base_weight_plan["channel_weights"],
            "summary": base_weight_plan["summary"],
        },
        "warnings": [
            "Stage 1: 局所スケール誤差・管状断面保護・部位別予算を考慮して4角形エッジループをpolyDelEdgeで間引きます。",
            "Stage 2: 深い削減時のみ適応Weight・部位別予算連動のQuad polyReduce（必要時は部分削減フォールバック）で仕上げます。",
            "SkinCluster / BlendShapeは元メッシュを保持しますがLOD側へは継承しません。",
        ],
    }
    if contract_result is not None:
        result["budget"] = contract_result.get("budget")
        result["region_contract_result"] = contract_result
    return result


def _qem_method(
    source: str,
    source_stats: Dict[str, Any],
    ratios: Mapping[int, float],
    preserve: Mapping[str, Any],
    semantic_report: Optional[Mapping[str, Any]],
    method: str,
    channel_weights: Mapping[str, float],
    progress: ProgressCallback,
    state: List[int],
    total: int,
    levels=(1, 2, 3),
    *,
    importance_strength: float = 1.0,
) -> Dict[str, Any]:
    cmds = _cmds()
    base = _base_name(source)
    alternative = method == 'quality_retriangulation'
    if alternative and (source_stats.get('has_skin_cluster') or source_stats.get('has_blend_shape')):
        raise ValueError('Quality Retriangulation is static-mesh only; Skin/BlendShape unsupported')
    label = 'QualityRetriangulation' if alternative else ("SemanticQEM" if method == "semantic_qem" else "StandardQEM")
    group = cmds.group(empty=True, name=_unique("{0}_{1}_LOD_Group".format(base, label)))
    started = time.perf_counter()
    try:
        def pulse():
            if progress: progress(state[0],max(1,total),'QEM / '+base)
            return False
        progressive = maya_semantic_qem.simplify_progressive(
            transform=source,
            remaining_ratios={level: ratios[level] for level in levels},
            semantic_report=semantic_report if method != "standard_qem" else None,
            mode='semantic_qem' if alternative else method,
            preserve=preserve,
            channel_weights=channel_weights,
            cancel=pulse,
            importance_strength=importance_strength,
        )
    except Exception:
        if cmds.objExists(group): cmds.delete(group)
        raise
    lods = []
    try:
        for level in levels:
            snapshot = progressive["snapshots"][level]
            if alternative:
                # Preserve ancestry of all feature endpoints through the seed
                # collapse history; a vanished original ID is not a free edge.
                extracted=maya_semantic_qem.extract_mesh(source)
                protected={v for edges in extracted['protected_edges'].values() for edge in edges for v in edge}
                for step in progressive['collapse_history'][:snapshot['collapse_count']]:
                    if protected.intersection(step['kept_original_vertices']): protected.add(step['kept_vertex'])
                locked=[i for i,v in enumerate(snapshot['source_vertex_ids']) if v in protected]
                def cancel():
                    if progress: progress(state[0], max(1,total), 'Quality Retriangulation / LOD%d' % level)
                    return False
                snapshot=quality_retriangulation.improve(snapshot,locked_vertices=locked,cancel=cancel)
            node = cmds.duplicate(
                source,
                returnRootsOnly=True,
                renameChildren=True,
                upstreamNodes=False,
                name=_unique("{0}_{1}_LOD{2}".format(base, label, level)),
            )[0]
            node = cmds.parent(node, group)[0]
            maya_semantic_qem.rebuild_transform(node, snapshot)
            measured = _metrics(source_stats, node, float(ratios[level]), started, semantic_report)
            lods.append({
                "level": level,
                "target_remaining_ratio": float(ratios[level]),
                "selected_node": node,
                "selected_candidate": method,
                "selected_metrics": measured["metrics"],
                "selection": {
                    "mode": method if alternative else ("weighted_qem" if method == "semantic_qem" else "standard_qem"),
                    "fallback_used": False,
                    "method": method,
                },
                "reducer": {
                    "algorithm": method,
                    "target_face_count": progressive["target_face_counts"][level],
                    "actual_face_count": snapshot["face_count"],
                    "collapse_count": snapshot["collapse_count"],
                    "history_range": snapshot["history_range"],
                    "popping_error": snapshot["popping_error"],
                    "topology_optimization": snapshot.get('quality_retriangulation'),
                },
                "stats": measured["stats"],
            })
            _emit(progress, state, total, "{0} / {1} / LOD{2}".format(base, METHOD_LABELS[method], level))
    except Exception:
        if cmds.objExists(group):
            cmds.delete(group)
        raise
    return {
        "source": source,
        "source_stats": source_stats,
        "method": method,
        "method_label": METHOD_LABELS[method],
        "output_group": group,
        "lods": lods,
        "progressive": not alternative,
        "progressive_data": {
            "channel_weights": progressive["channel_weights"],
            "protected_edge_counts": progressive["protected_edge_counts"],
            "penalties": progressive["penalties"],
            "input_vertex_channels": progressive["input_vertex_channels"],
            "user_paint": progressive["user_paint"],
            "target_face_counts": progressive["target_face_counts"],
            "collapse_history": progressive["collapse_history"],
        },
        "warnings": [
            "QEM出力は三角形メッシュです。",
            "UV・法線・頂点カラーはMaya transferAttributesで再投影します。",
            "マテリアルは元メッシュの最近傍Faceから再割り当てします。",
            "SkinCluster / BlendShapeは元メッシュを保持しますがLOD側へは継承しません。",
        ],
    }


def _comparison(meshes: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    by_source: Dict[str, Dict[int, List[Dict[str, Any]]]] = {}
    for mesh in meshes:
        source = str(mesh["source"])
        for lod in mesh.get("lods", []):
            by_source.setdefault(source, {}).setdefault(int(lod["level"]), []).append({
                "method": mesh["method"],
                "method_label": mesh["method_label"],
                "node": lod["selected_node"],
                "triangles": lod["selected_metrics"].get("candidate_triangles"),
                "score": lod["selected_metrics"].get("score"),
                "popping_error": lod.get("reducer", {}).get("popping_error"),
            })
    return [
        {"source": source, "levels": levels}
        for source, levels in sorted(by_source.items())
    ]


def _capture_comparison_previews(output: Dict[str, Any]) -> None:
    for comparison in output.get("comparison", []):
        source = comparison["source"]
        candidates = []
        for level, methods in comparison["levels"].items():
            for item in methods:
                candidates.append({
                    "label": "{0}_LOD{1}".format(item["method"], level),
                    "node": item["node"],
                })
        if not candidates:
            continue
        directory = tempfile.mkdtemp(prefix="sona_ai_lod_phase2_compare_")
        try:
            comparison["preview_paths"] = viewport_capture.capture_previews(
                source,
                candidates,
                size=512,
                output_dir=directory,
            )
        except Exception as exc:
            comparison["preview_error"] = str(exc)


def generate_lods(
    settings: Dict[str, Any],
    selection: Optional[Iterable[str]] = None,
    progress: ProgressCallback = None,
    tool_version: str = "0.7.0",
) -> Dict[str, Any]:
    """Generate Phase 2 QEM LODs or an equal-target baseline comparison."""
    from .phase2_runtime import _install_qem_safety
    _install_qem_safety()
    cmds = _cmds()
    sources = scene_analyzer.resolve_mesh_transforms(selection)
    if not sources:
        raise ValueError("ポリゴンメッシュを1つ以上選択してください。")
    normalized = lod_planner.normalize_settings(settings)
    ratios = normalized["remaining_ratios"]
    preserve = normalized["preserve"]
    reducer_mode = str(settings.get("reducer_mode", "semantic_qem"))
    methods = (
        ["maya_poly_reduce", "standard_qem", "semantic_qem"]
        if reducer_mode == "compare_all"
        else [reducer_mode]
    )
    if any(method not in METHOD_LABELS for method in methods):
        raise ValueError("未知のReducer Modeです: {0}".format(reducer_mode))
    semantic_reports = settings.get("semantic_reports") or {}
    channel_weights = settings.get("semantic_channel_weights") or {}
    optimization_policy = region_budget.normalize_policy(
        settings.get("optimization_policy", "balanced")
    )
    max_feedback_retries = max(0, min(4, int(settings.get("max_feedback_retries", 2))))
    enable_quality_feedback = bool(settings.get("enable_quality_feedback", True))
    adaptive_overrides = settings.get("adaptive_weight_overrides")
    importance_strength = max(0.0, min(5.0, float(settings.get("importance_strength", 1.0))))
    capture_previews = bool(
        settings.get("capture_compare_previews", reducer_mode == "compare_all")
    )
    levels = lod_planner.requested_levels(settings)
    total = len(sources) * len(methods) * len(levels)
    state = [0]
    original_selection = cmds.ls(selection=True, long=True) or []
    created_groups: List[str] = []
    output: Dict[str, Any] = {
        "tool": "AI LOD Generator",
        "version": tool_version,
        "phase": 2,
        "feature": "semantic_weighted_qem",
        "generated_at": report.timestamp(),
        "settings": {
            "reducer_mode": reducer_mode,
            "remaining_ratios": ratios,
            "preserve": preserve,
            "semantic_channel_weights": dict(channel_weights),
            "importance_strength": importance_strength,
            "optimization_policy": optimization_policy,
            "max_feedback_retries": max_feedback_retries,
            "enable_quality_feedback": enable_quality_feedback,
            "capture_compare_previews": capture_previews,
        },
        "meshes": [],
        "comparison": [],
        "limitations": [
            "CPU pure-Python QEM prioritizes auditability over production-scale speed.",
            "QEM output is triangulated; UV and display attributes are reprojected in Maya.",
            "SkinCluster and BlendShape inheritance is not implemented for generated LOD meshes.",
            "Source meshes are duplicated and never modified.",
        ],
    }
    success = False
    cmds.undoInfo(openChunk=True, chunkName="AI LOD Generator Semantic QEM Phase 2")
    try:
        for source in sources:
            source_stats = scene_analyzer.analyze_mesh(source)
            semantic_report = _semantic_for_source(source, semantic_reports)
            for method in methods:
                if method == "maya_poly_reduce":
                    result = _poly_reduce_method(
                        source, source_stats, ratios, preserve, progress, state, total, levels
                    )
                elif method == "semantic_quad_poly_reduce":
                    result = _semantic_quad_poly_reduce_method(
                        source,
                        source_stats,
                        ratios,
                        preserve,
                        semantic_report,
                        channel_weights,
                        progress,
                        state,
                        total,
                        levels,
                        policy=optimization_policy,
                        max_feedback_retries=max_feedback_retries,
                        enable_quality_feedback=enable_quality_feedback,
                        adaptive_overrides=adaptive_overrides,
                        importance_strength=importance_strength,
                    )
                elif method == "semantic_edge_loop_quad":
                    result = _semantic_edge_loop_quad_method(
                        source,
                        source_stats,
                        ratios,
                        preserve,
                        semantic_report,
                        channel_weights,
                        progress,
                        state,
                        total,
                        levels,
                        policy=optimization_policy,
                        max_feedback_retries=max_feedback_retries,
                        enable_quality_feedback=enable_quality_feedback,
                        adaptive_overrides=adaptive_overrides,
                        importance_strength=importance_strength,
                    )
                else:
                    result = _qem_method(
                        source,
                        source_stats,
                        ratios,
                        preserve,
                        semantic_report,
                        method,
                        channel_weights,
                        progress,
                        state,
                        total,
                        levels,
                        importance_strength=importance_strength,
                    )
                output["meshes"].append(result)
                created_groups.append(result["output_group"])
        output["comparison"] = _comparison(output["meshes"])
        if capture_previews and reducer_mode == "compare_all":
            _capture_comparison_previews(output)
        if created_groups:
            cmds.select(created_groups, replace=True)
        success = True
        return output
    except Exception:
        for group in reversed(created_groups):
            if cmds.objExists(group):
                try:
                    cmds.delete(group)
                except RuntimeError:
                    pass
        raise
    finally:
        cmds.undoInfo(closeChunk=True)
        if not success:
            existing = [node for node in original_selection if cmds.objExists(node)]
            cmds.select(existing, replace=True) if existing else cmds.select(clear=True)
