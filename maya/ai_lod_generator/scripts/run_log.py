# -*- coding: utf-8 -*-
"""Automatic, local, per-run JSON reports (``ai_lod.run_report`` v1).

Every LOD generation writes one JSON file with: settings (no secrets), the
production intent, the full region contract per source (segmentation, AI
requests/responses, labels, constraints), per-LOD numeric results, per-region
evaluation and the full text of every warning. Reports stay on this machine;
only the run id / run code and whitelisted numbers go to feedback telemetry,
which is how a feedback.sqlite3 row and its report are linked.
"""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, Iterable, Mapping, Optional

SCHEMA = "ai_lod.run_report"
VERSION = 1
KEEP_REPORTS = 60


def data_dir() -> Path:
    override = os.environ.get("AI_LOD_REPORT_DIR")
    if override:
        root = Path(override).expanduser()
    else:
        try:
            from _installer_core.paths import sonatools_data_dir
            root = Path(sonatools_data_dir()) / "ai_lod"
        except Exception:
            root = Path.home() / ".sonatools" / "ai_lod"
    return root


def reports_dir() -> Path:
    path = data_dir() / "reports"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _safe(text: str) -> str:
    return re.sub(r"[^0-9A-Za-z_.-]+", "_", str(text).rsplit("|", 1)[-1])[:60] or "mesh"


def evidence_dir(report: Mapping[str, Any], folder=None) -> Path:
    root = Path(folder) if folder else reports_dir()
    return root / "evidence" / ("%s_%s" % (_safe(report["run_id"]), uuid.uuid4().hex[:8]))


def save_map_image(png: bytes, source: str) -> str:
    """Store a region colour sheet next to the reports; returns its path."""
    folder = data_dir() / "maps"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / ("%s_%s_%s.png" % (time.strftime("%Y%m%d-%H%M%S"), _safe(source), uuid.uuid4().hex[:6]))
    path.write_bytes(png)
    _prune(folder, "*.png", KEEP_REPORTS * 4)
    return str(path)


def _prune(folder: Path, pattern: str, keep: int) -> None:
    files = sorted(folder.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in files[keep:]:
        try:
            old.unlink()
        except OSError:
            pass


def redact(value: Any, secrets: Iterable[str]) -> Any:
    secrets = [s for s in secrets if s and len(s) >= 6 and s != "lm-studio"]
    if not secrets:
        return value
    text = json.dumps(value, ensure_ascii=False)
    for secret in secrets:
        text = text.replace(secret, "[redacted]")
    return json.loads(text)


def _public_settings(settings: Mapping[str, Any]) -> Dict[str, Any]:
    output = {k: deepcopy(v) for k, v in dict(settings or {}).items()
              if k not in ("semantic_reports",) and not k.startswith("_")}
    ai = dict(output.get("ai") or {})
    ai.pop("api_token", None)
    output["ai"] = ai
    return output


def _maya_version() -> str:
    try:
        import maya.cmds as cmds
        return str(cmds.about(version=True))
    except Exception:
        return "unknown"


def build(output: Mapping[str, Any], settings: Mapping[str, Any], semantic_reports: Mapping[str, Any],
          run_id: str = "", run_code: str = "", tool_version: str = "", intent: str = "", preset: str = "",
          baseline_label: str = "") -> Dict[str, Any]:
    """Assemble the run report from the generation output and semantic reports."""
    sources = []
    for source, semantic in (semantic_reports or {}).items():
        semantic = semantic or {}
        sources.append({
            "source": source,
            "region_contract": semantic.get("region_contract"),
            "planning": semantic.get("planning"),
            "part_segmentation_error": semantic.get("part_segmentation_error", ""),
            "limitations": semantic.get("limitations", []),
            "channel_summaries": (semantic.get("semantic_map") or {}).get("channel_summaries"),
        })
    lods = []
    for mesh in output.get("meshes", []) or []:
        for lod in mesh.get("lods", []) or []:
            metrics = lod.get("selected_metrics") or {}
            reducer = lod.get("reducer") or {}
            lods.append({
                "source": mesh.get("source"),
                "method": mesh.get("method"),
                "level": lod.get("level"),
                "node": lod.get("selected_node"),
                "target_remaining_ratio": lod.get("target_remaining_ratio"),
                "reducer": {k: v for k, v in reducer.items() if k not in (
                    "input_vertex_weights", "input_geometry", "weight_plan", "stage2_reducer",
                )},
                "metrics": {k: v for k, v in metrics.items() if k not in ("candidates",)},
                "quality_warnings": list(lod.get("quality_warnings") or []),
                "region_evaluation": lod.get("region_evaluation"),
                "vlm_review": lod.get("vlm_review"),
                "numeric_status": lod.get("numeric_status"),
                "human_adopted": bool(lod.get("human_adopted")),
            })
    # Contract copies carry the per-LOD evaluations (lods[*].evaluation_by_method)
    # so the budget side can read one document per source.
    for entry in sources:
        document = entry.get("region_contract")
        if not document:
            continue
        document = deepcopy(document)
        try:
            from .semantic import contract as region_contract
        except (ImportError, ValueError):
            from semantic import contract as region_contract  # type: ignore
        for lod in lods:
            if lod.get("source") == entry["source"] and lod.get("region_evaluation"):
                slot = region_contract.lod_entry(document, int(lod["level"]))
                slot.setdefault("evaluation_by_method", {})[str(lod.get("method"))] = lod["region_evaluation"]
                slot["evaluation"] = lod["region_evaluation"]
        entry["region_contract"] = document
    report = {
        "schema": SCHEMA,
        "version": VERSION,
        "run_id": run_id or uuid.uuid4().hex,
        "run_code": run_code,
        "baseline_label": baseline_label,
        "tool_version": tool_version,
        "maya_version": _maya_version(),
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "production_intent": intent,
        "preset": preset,
        "settings": _public_settings(settings),
        "sources": sources,
        "lods": lods,
        "summary": summarize(lods, sources),
        "measurement_conditions": output.get("measurement_conditions"),
    }
    secret = str(((settings or {}).get("ai") or {}).get("api_token") or "")
    return redact(report, [secret, os.environ.get("AI_LOD_API_TOKEN", ""), os.environ.get("DEEPSEEK_API_KEY", "")])


def summarize(lods, sources) -> Dict[str, Any]:
    worst = None
    lost = 0
    for lod in lods:
        evaluation = lod.get("region_evaluation") or {}
        score = evaluation.get("worst_region_score")
        if isinstance(score, (int, float)):
            worst = score if worst is None else min(worst, score)
        lost += int(evaluation.get("lost_region_count", 0) or 0)
    modes = sorted({((s.get("region_contract") or {}).get("ai") or {}).get("mode", "none") for s in sources})
    regions = sum(len([r for r in (s.get("region_contract") or {}).get("regions", []) if r.get("partition")])
                  for s in sources)
    return {
        "region_count": regions,
        "labelling_modes": modes,
        "worst_region_score": worst,
        "lost_region_count": lost,
        "warning_count": sum(len(l.get("quality_warnings") or []) for l in lods),
    }


def save(report: Mapping[str, Any], folder: Optional[Path] = None) -> str:
    folder = folder or reports_dir()
    name = "%s_%s.json" % (time.strftime("%Y%m%d-%H%M%S"), report.get("run_code") or report["run_id"][:12])
    path = Path(folder) / re.sub(r"[^0-9A-Za-z_.-]+", "_", name)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    os.replace(str(tmp), str(path))
    _prune(Path(folder), "*.json", KEEP_REPORTS)
    return str(path)


def telemetry_metrics(report: Mapping[str, Any]) -> Dict[str, Any]:
    """Whitelisted numbers only (see _installer_core.feedback.client.safe_metrics)."""
    summary = report.get("summary") or {}
    modes = summary.get("labelling_modes") or []
    mode = modes[0] if len(modes) == 1 and modes[0] in ("vlm", "llm", "fallback", "user") else "mixed"
    metrics = {
        "region_count": int(summary.get("region_count") or 0),
        "lost_region_count": int(summary.get("lost_region_count") or 0),
        "report_saved": 1,
        "labelling_mode": mode,
    }
    if isinstance(summary.get("worst_region_score"), (int, float)):
        metrics["worst_region_score"] = float(summary["worst_region_score"])
    return metrics
