# -*- coding: utf-8 -*-
"""OpenAI-compatible AI settings and safety validation."""

from __future__ import annotations

import os
from typing import Any, Dict
from urllib.parse import urlparse

DEFAULT_BASE_URL = "http://127.0.0.1:1234/v1"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


def normalize_base_url(value: str) -> str:
    """Normalize an OpenAI-compatible base URL."""
    raw = (value or DEFAULT_BASE_URL).strip().rstrip("/")
    if not raw.startswith(("http://", "https://")):
        raw = "http://" + raw
    parsed = urlparse(raw)
    if not parsed.hostname:
        raise ValueError("AI endpointが正しくありません。")
    if not parsed.path or parsed.path == "/":
        raw += "/v1"
    return raw.rstrip("/")


def is_local_endpoint(base_url: str) -> bool:
    """Return True when the endpoint points to the local machine."""
    return (urlparse(normalize_base_url(base_url)).hostname or "").lower() in LOCAL_HOSTS


def normalize_ai_settings(settings: Dict[str, Any]) -> Dict[str, Any]:
    """Validate and normalize AI settings without contacting the server."""
    mode = str(settings.get("evaluation_mode", "rule_based")).strip().lower()
    if mode not in ("rule_based", "ai_assisted"):
        raise ValueError("evaluation_modeはrule_basedまたはai_assistedです。")

    base_url = normalize_base_url(str(settings.get("base_url", DEFAULT_BASE_URL)))
    allow_remote = bool(settings.get("allow_remote_endpoint", False))
    if mode == "ai_assisted" and not allow_remote and not is_local_endpoint(base_url):
        raise ValueError(
            "アセット情報の外部送信を防ぐため、localhost以外は明示許可が必要です。"
        )

    max_retry_rounds = int(settings.get("max_retry_rounds", 1))
    if not 0 <= max_retry_rounds <= 2:
        raise ValueError("AI再試行回数は0〜2回で指定してください。")

    timeout_seconds = float(settings.get("timeout_seconds", 90.0))
    if not 1.0 <= timeout_seconds <= 600.0:
        raise ValueError("AI timeoutは1〜600秒で指定してください。")

    return {
        "evaluation_mode": mode,
        "base_url": base_url,
        "planner_model": str(settings.get("planner_model", "") or "").strip(),
        "vision_model": str(settings.get("vision_model", "") or "").strip(),
        "use_vlm": bool(settings.get("use_vlm", True)),
        "allow_remote_endpoint": allow_remote,
        "max_retry_rounds": max_retry_rounds,
        "timeout_seconds": timeout_seconds,
        "temperature": max(0.0, min(1.0, float(settings.get("temperature", 0.1)))),
        "keep_previews": bool(settings.get("keep_previews", False)),
        "api_token": str(
            settings.get("api_token")
            or os.environ.get("AI_LOD_API_TOKEN")
            or os.environ.get("DEEPSEEK_API_KEY")
            or os.environ.get("LM_STUDIO_API_TOKEN")
            or "lm-studio"
        ),
    }


def public_ai_settings(settings: Dict[str, Any]) -> Dict[str, Any]:
    """Return report-safe settings with credentials removed."""
    normalized = normalize_ai_settings(settings)
    normalized.pop("api_token", None)
    return normalized
