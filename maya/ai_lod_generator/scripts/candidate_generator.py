# -*- coding: utf-8 -*-
"""Generate, evaluate, retry, and finalize deterministic LOD candidates."""
from __future__ import annotations

import re
import time
from typing import Any, Callable, Dict, Iterable, List, Optional

from . import evaluator, lod_planner, report, scene_analyzer
from .ai import workflow as ai_workflow
from .reducers import maya_poly_reduce

ProgressCallback = Optional[Callable[[int, int, str], None]]


def _cmds():
    try:
        import maya.cmds as cmds
    except ImportError as exc:
        raise RuntimeError("candidate_generator must run inside Maya.") from exc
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


def _emit(callback: ProgressCallback, state: List[int], total: int, message: str) -> None:
    state[0] += 1
    if callback:
        callback(state[0], total, message)


def _candidate(
    source: str,
    group: str,
    base: str,
    level: int,
    label: str,
    ratio: float,
    target: float,
    preserve: Dict[str, Any],
) -> Dict[str, Any]:
    cmds = _cmds()
    node = cmds.duplicate(
        source,
        returnRootsOnly=True,
        renameChildren=True,
        upstreamNodes=False,
        name=_unique("{0}_LOD{1}_{2}_TMP".format(base, level, label)),
    )[0]
    node = cmds.parent(node, group)[0]
    item: Dict[str, Any] = {
        "label": label,
        "node": node,
        "requested_remaining_ratio": float(ratio),
        "preserve": dict(preserve),
        "status": "error",
    }
    started = time.perf_counter()
    try:
        reducer = maya_poly_reduce.reduce_mesh(node, ratio, preserve)
        stats = scene_analyzer.analyze_mesh(node)
        item.update(
            status="ok",
            reducer=reducer,
            stats=stats,
            metrics=evaluator.calculate_metrics(
                scene_analyzer.analyze_mesh(source),
                stats,
                target,
                time.perf_counter() - started,
            ),
        )
        item['metrics'] = evaluator.add_numeric_quality(source, node, item['metrics'])
    except Exception as exc:
        item["error"] = str(exc)
        if cmds.objExists(node):
            cmds.delete(node)
    return item


def _select(candidates: List[Dict[str, Any]], label: str) -> Dict[str, Any]:
    for item in candidates:
        if item.get("label") == label and item.get("status") == "ok":
            return item
    return evaluator.select_best(candidates)


def _finish(candidates: List[Dict[str, Any]], selected: Dict[str, Any], name: str) -> str:
    cmds = _cmds()
    final_node = cmds.rename(selected["node"], _unique(name))
    selected.update(node=final_node, selected=True)
    for item in candidates:
        if item is selected:
            continue
        node = item.get("node")
        if node and cmds.objExists(node):
            cmds.delete(node)
        item["selected"] = False
    return final_node


def _generate_level(
    source: str,
    source_stats: Dict[str, Any],
    group: str,
    base: str,
    level_plan: Dict[str, Any],
    plan: Dict[str, Any],
    progress: ProgressCallback,
    state: List[int],
    total: int,
) -> Dict[str, Any]:
    level = int(level_plan["level"])
    target = float(level_plan["target_remaining_ratio"])
    candidates: List[Dict[str, Any]] = []
    for spec in level_plan["candidates"]:
        candidates.append(_candidate(source, group, base, level, str(spec["label"]), float(spec["remaining_ratio"]), target, plan["preserve"]))
        _emit(progress, state, total, "{0} / LOD{1} / {2}".format(base, level, spec["label"]))

    trace: List[Dict[str, Any]] = []
    decision = ai_workflow.select_for_level(source, source_stats, level_plan, candidates, plan["ai"], trace)
    trace.append(decision)
    max_retry = int(plan["ai"].get("max_retry_rounds", 0))
    round_index = 1
    while decision.get("retry") and round_index <= max_retry:
        preserve = dict(plan["preserve"])
        preserve.update(decision.get("preserve_overrides") or {})
        made = False
        for index, ratio in enumerate(decision.get("retry_remaining_ratios") or [], 1):
            if any(round(float(c.get("requested_remaining_ratio", -1)), 4) == round(float(ratio), 4) for c in candidates):
                continue
            label = "retry_{0}_{1}".format(round_index, index)
            candidates.append(_candidate(source, group, base, level, label, float(ratio), target, preserve))
            _emit(progress, state, total, "{0} / LOD{1} / {2}".format(base, level, label))
            made = True
        if not made:
            break
        decision = ai_workflow.select_for_level(
            source,
            source_stats,
            level_plan,
            candidates,
            dict(plan["ai"], max_retry_rounds=0),
            trace,
        )
        trace.append(decision)
        round_index += 1

    selected = _select(candidates, str(decision["selected_candidate"]))
    final_node = _finish(candidates, selected, "{0}_LOD{1}".format(base, level))
    return {
        "level": level,
        "target_remaining_ratio": target,
        "selected_node": final_node,
        "selected_candidate": selected["label"],
        "selected_metrics": selected["metrics"],
        "selection": decision,
        "selection_trace": trace,
        "candidates": candidates,
    }


def _generate_mesh(source: str, plan: Dict[str, Any], progress: ProgressCallback, state: List[int], total: int) -> Dict[str, Any]:
    cmds = _cmds()
    source_stats = scene_analyzer.analyze_mesh(source)
    base = _base_name(source)
    group = cmds.group(empty=True, name=_unique("{0}_LOD_Group".format(base)))
    result: Dict[str, Any] = {"source": source, "source_stats": source_stats, "output_group": group, "warnings": [], "lods": []}
    if source_stats.get("has_skin_cluster"):
        result["warnings"].append("SkinClusterは現在姿勢の静的メッシュとして生成します。")
    if source_stats.get("has_blend_shape"):
        result["warnings"].append("BlendShapeターゲットは引き継ぎません。")
    try:
        for level_plan in plan["levels"]:
            result["lods"].append(_generate_level(source, source_stats, group, base, level_plan, plan, progress, state, total))
        return result
    except Exception:
        if cmds.objExists(group):
            cmds.delete(group)
        raise


def generate_lods(
    settings: Dict[str, Any],
    selection: Optional[Iterable[str]] = None,
    progress: ProgressCallback = None,
    tool_version: str = "0.3.0",
) -> Dict[str, Any]:
    """Generate LOD1-3 and return an auditable hybrid-evaluation report."""
    cmds = _cmds()
    sources = scene_analyzer.resolve_mesh_transforms(selection)
    if not sources:
        raise ValueError("ポリゴンメッシュを1つ以上選択してください。")
    plan = lod_planner.build_plan(settings)
    initial = sum(len(level["candidates"]) for level in plan["levels"])
    retry_budget = 3 * int(plan["ai"].get("max_retry_rounds", 0)) * len(plan["levels"])
    total = (initial + retry_budget) * len(sources)
    state = [0]
    original = cmds.ls(selection=True, long=True) or []
    created: List[str] = []
    output: Dict[str, Any] = {
        "tool": "AI LOD Generator",
        "version": tool_version,
        "phase": 2,
        "generated_at": report.timestamp(),
        "settings": lod_planner.public_plan(plan),
        "meshes": [],
        "limitations": [
            "Geometry reduction is still Maya polyReduce; AI only selects and requests constrained retries.",
            "VLM review is a single-view viewport aid, not geometric distance measurement.",
            "SkinCluster and BlendShape inheritance is not implemented.",
        ],
    }
    succeeded = False
    cmds.undoInfo(openChunk=True, chunkName="AI LOD Generator Phase 2")
    try:
        for source in sources:
            mesh_result = _generate_mesh(source, plan, progress, state, total)
            output["meshes"].append(mesh_result)
            created.append(mesh_result["output_group"])
        if created:
            cmds.select(created, replace=True)
        succeeded = True
        return output
    except Exception:
        for group in created:
            if cmds.objExists(group):
                cmds.delete(group)
        raise
    finally:
        cmds.undoInfo(closeChunk=True)
        if not succeeded:
            existing = [node for node in original if cmds.objExists(node)]
            cmds.select(existing, replace=True) if existing else cmds.select(clear=True)
