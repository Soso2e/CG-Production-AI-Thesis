# -*- coding: utf-8 -*-
"""Connection, structured-output, VLM, and Maya geometry diagnostics."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from .ai.config import normalize_ai_settings
from .ai.lm_studio_client import LMStudioClient, choose_models, image_data_url

DIAGNOSTIC_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "ok": {"type": "boolean"},
        "message": {"type": "string"},
    },
    "required": ["ok", "message"],
}


def _stage(name: str, status: str, message: str, **details: Any) -> Dict[str, Any]:
    result = {"name": name, "status": status, "message": message}
    if details:
        result["details"] = details
    return result


def diagnose_lm_studio(
    ai_settings: Dict[str, Any],
    image_path: Optional[str] = None,
    client_factory: Callable[..., Any] = LMStudioClient,
) -> Dict[str, Any]:
    """Run endpoint, model discovery, LLM, and optional VLM diagnostics."""
    settings = dict(ai_settings or {})
    settings["evaluation_mode"] = "ai_assisted"
    normalized = normalize_ai_settings(settings)
    stages: List[Dict[str, Any]] = []
    client = client_factory(
        normalized["base_url"],
        timeout_seconds=normalized["timeout_seconds"],
        api_token=normalized["api_token"],
    )

    explicit_models = [
        item
        for item in (
            normalized.get("planner_model", ""),
            normalized.get("vision_model", ""),
        )
        if item
    ]
    try:
        models = client.list_models()
        if not models:
            raise RuntimeError("Endpointに利用可能なモデルがありません。")
        stages.append(
            _stage("connection", "pass", "{0} model(s)を取得".format(len(models)))
        )
    except Exception as exc:
        if explicit_models:
            models = list(dict.fromkeys(explicit_models))
            stages.append(
                _stage(
                    "connection",
                    "pass",
                    "/models取得失敗。明示モデルで診断を継続: {0}".format(exc),
                )
            )
        else:
            stages.append(_stage("connection", "fail", str(exc)))
            return {
                "ok": False,
                "base_url": normalized["base_url"],
                "models": [],
                "chosen_models": {},
                "stages": stages,
            }

    chosen = choose_models(
        models,
        normalized.get("planner_model", ""),
        normalized.get("vision_model", ""),
    )
    planner_model = chosen.get("planner_model", "")
    vision_model = chosen.get("vision_model", "")

    if not planner_model:
        stages.append(_stage("llm", "fail", "Plannerモデルを選択できません。"))
    else:
        try:
            response = client.chat_json(
                model=planner_model,
                messages=[
                    {"role": "system", "content": "Return the requested JSON only."},
                    {
                        "role": "user",
                        "content": (
                            "This is an AI LOD diagnostic. Set ok=true and briefly "
                            "confirm structured output."
                        ),
                    },
                ],
                schema_name="ai_lod_diagnostic",
                schema=DIAGNOSTIC_SCHEMA,
                temperature=0.0,
                max_tokens=120,
            )
            if response.get("ok") is not True:
                raise RuntimeError("LLMは構造化応答を返しましたがok=trueではありません。")
            stages.append(
                _stage(
                    "llm",
                    "pass",
                    str(response.get("message") or "Structured output OK"),
                    model=planner_model,
                )
            )
        except Exception as exc:
            stages.append(_stage("llm", "fail", str(exc), model=planner_model))

    if not bool(normalized.get("use_vlm", False)):
        stages.append(_stage("vlm", "skipped", "VLM診断は設定で無効です。"))
    elif not vision_model:
        stages.append(_stage("vlm", "fail", "Visionモデルを選択できません。"))
    elif not image_path:
        stages.append(_stage("vlm", "skipped", "診断画像がないためVLM入力を省略しました。"))
    else:
        try:
            response = client.chat_json(
                model=vision_model,
                messages=[
                    {
                        "role": "system",
                        "content": "You are validating image input. Return the requested JSON only.",
                    },
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "text",
                                "text": (
                                    "This is an AI LOD diagnostic viewport image. "
                                    "Set ok=true when the image is readable."
                                ),
                            },
                            {
                                "type": "image_url",
                                "image_url": {"url": image_data_url(image_path)},
                            },
                        ],
                    },
                ],
                schema_name="ai_lod_vision_diagnostic",
                schema=DIAGNOSTIC_SCHEMA,
                temperature=0.0,
                max_tokens=120,
            )
            if response.get("ok") is not True:
                raise RuntimeError("VLMは応答しましたがok=trueではありません。")
            stages.append(
                _stage(
                    "vlm",
                    "pass",
                    str(response.get("message") or "Vision input OK"),
                    model=vision_model,
                )
            )
        except Exception as exc:
            stages.append(_stage("vlm", "fail", str(exc), model=vision_model))

    return {
        "ok": all(item["status"] in ("pass", "skipped") for item in stages),
        "base_url": normalized["base_url"],
        "models": models,
        "chosen_models": chosen,
        "stages": stages,
    }


def run_maya_diagnostics(ai_settings: Dict[str, Any]) -> Dict[str, Any]:
    """Run a temporary Maya reduce/capture plus endpoint diagnostics."""
    try:
        import maya.cmds as cmds
    except ImportError as exc:
        raise RuntimeError("Maya実機診断はMaya内で実行してください。") from exc

    from . import viewport_capture
    from .reducers import maya_poly_reduce

    original_selection = cmds.ls(selection=True, long=True) or []
    created: List[str] = []
    preview_paths: Dict[str, str] = {}
    stages: List[Dict[str, Any]] = []
    image_path: Optional[str] = None
    preserve = {
        "border": True,
        "uv_border": True,
        "hard_edge": True,
        "material_border": True,
        "crease_edge": True,
        "topology": True,
    }

    try:
        source = cmds.polySphere(
            name="Sona_AI_LOD_Diagnostic_Source",
            subdivisionsX=24,
            subdivisionsY=16,
        )[0]
        candidate = cmds.duplicate(
            source,
            name="Sona_AI_LOD_Diagnostic_Candidate",
            upstreamNodes=False,
        )[0]
        created.extend([source, candidate])
        maya_poly_reduce.reduce_mesh(candidate, 0.5, preserve)
        source_triangles = int(cmds.polyEvaluate(source, triangle=True) or 0)
        candidate_triangles = int(cmds.polyEvaluate(candidate, triangle=True) or 0)
        if source_triangles <= 0 or not 0 < candidate_triangles < source_triangles:
            raise RuntimeError("診断メッシュのpolyReduce結果が正しくありません。")
        stages.append(
            _stage(
                "maya_geometry",
                "pass",
                "polyReduce {0} → {1} triangles".format(
                    source_triangles, candidate_triangles
                ),
            )
        )

        if bool(ai_settings.get("use_vlm", False)):
            try:
                preview_paths = viewport_capture.capture_previews(
                    source,
                    [{"label": "candidate", "node": candidate}],
                    size=256,
                )
                image_path = preview_paths.get("candidate") or preview_paths.get("source")
                stages.append(
                    _stage("maya_viewport", "pass", "Viewport画像を生成しました。")
                )
            except Exception as exc:
                stages.append(_stage("maya_viewport", "fail", str(exc)))
        else:
            stages.append(_stage("maya_viewport", "skipped", "VLMが無効です。"))

        remote = diagnose_lm_studio(ai_settings, image_path=image_path)
        stages.extend(remote["stages"])
        return {
            "ok": all(item["status"] in ("pass", "skipped") for item in stages),
            "base_url": remote.get("base_url"),
            "models": remote.get("models", []),
            "chosen_models": remote.get("chosen_models", {}),
            "stages": stages,
        }
    except Exception as exc:
        if not any(item.get("name") == "maya_geometry" for item in stages):
            stages.append(_stage("maya_geometry", "fail", str(exc)))
        return {
            "ok": False,
            "base_url": "",
            "models": [],
            "chosen_models": {},
            "stages": stages,
        }
    finally:
        if preview_paths:
            viewport_capture.cleanup_previews(preview_paths)
        for node in reversed(created):
            if cmds.objExists(node):
                try:
                    cmds.delete(node)
                except RuntimeError:
                    pass
        existing = [node for node in original_selection if cmds.objExists(node)]
        if existing:
            cmds.select(existing, replace=True)
        else:
            cmds.select(clear=True)


def format_report_lines(report: Dict[str, Any]) -> List[str]:
    """Format a diagnostic report for the Maya UI log."""
    lines = ["診断結果: {0}".format("PASS" if report.get("ok") else "FAIL")]
    for item in report.get("stages", []):
        lines.append(
            "[{0}] {1}: {2}".format(
                str(item.get("status", "")).upper(),
                item.get("name", "unknown"),
                item.get("message", ""),
            )
        )
    chosen = report.get("chosen_models") or {}
    if chosen:
        lines.append(
            "LLM={0} / VLM={1}".format(
                chosen.get("planner_model") or "未選択",
                chosen.get("vision_model") or "未選択",
            )
        )
    return lines
