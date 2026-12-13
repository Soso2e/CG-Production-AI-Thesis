# -*- coding: utf-8 -*-
"""Persistent OpenAI-compatible endpoint settings for AI LOD Generator."""

from __future__ import annotations

import json
from typing import Any, Dict
from urllib.parse import urlparse

SETTINGS_OPTION_VAR = "SonaTools_AI_LOD_Settings_v1"
LEGACY_ENDPOINT_OPTION_VARS = (
    "SonaTools_AI_LOD_Endpoint",
    "aiLodGeneratorEndpoint",
)

DEFAULT_SETTINGS: Dict[str, Any] = {
    "evaluation_mode": "rule_based",
    "protocol": "http",
    "host": "127.0.0.1",
    "port": 1234,
    "api_path": "/v1",
    "planner_model": "",
    "vision_model": "",
    "use_vlm": False,
    "max_retry_rounds": 1,
    "allow_remote_endpoint": False,
}


def _normalize_path(value: str) -> str:
    path = str(value or "/v1").strip()
    if not path.startswith("/"):
        path = "/" + path
    return path.rstrip("/") or "/v1"


def split_base_url(base_url: str) -> Dict[str, Any]:
    """Split a legacy or current endpoint into editable UI fields."""
    raw = str(base_url or "").strip()
    if not raw:
        return {
            "protocol": DEFAULT_SETTINGS["protocol"],
            "host": DEFAULT_SETTINGS["host"],
            "port": DEFAULT_SETTINGS["port"],
            "api_path": DEFAULT_SETTINGS["api_path"],
        }
    if not raw.startswith(("http://", "https://")):
        raw = "http://" + raw
    parsed = urlparse(raw)
    if not parsed.hostname:
        raise ValueError("AI endpointが正しくありません。")
    protocol = parsed.scheme.lower() if parsed.scheme.lower() in ("http", "https") else "http"
    default_port = 443 if protocol == "https" else 80
    port = int(parsed.port or default_port)
    return {
        "protocol": protocol,
        "host": parsed.hostname,
        "port": port,
        "api_path": _normalize_path(parsed.path or "/v1"),
    }


def build_base_url(protocol: str, host: str, port: int, api_path: str) -> str:
    """Build an OpenAI-compatible base URL from individual UI fields."""
    scheme = str(protocol or "http").strip().lower()
    if scheme not in ("http", "https"):
        raise ValueError("Protocolはhttpまたはhttpsです。")
    hostname = str(host or "").strip()
    if not hostname:
        raise ValueError("AI Endpoint Hostを入力してください。")
    try:
        port_number = int(port)
    except (TypeError, ValueError) as exc:
        raise ValueError("Portは整数で指定してください。") from exc
    if not 1 <= port_number <= 65535:
        raise ValueError("Portは1〜65535で指定してください。")
    display_host = hostname
    if ":" in hostname and not hostname.startswith("["):
        display_host = "[{0}]".format(hostname)
    return "{0}://{1}:{2}{3}".format(
        scheme,
        display_host,
        port_number,
        _normalize_path(api_path),
    )


def normalize_persistent_settings(settings: Dict[str, Any] | None) -> Dict[str, Any]:
    """Normalize settings and migrate the old single-base-url representation."""
    source = dict(settings or {})
    result = dict(DEFAULT_SETTINGS)

    if source.get("base_url"):
        result.update(split_base_url(str(source["base_url"])))

    for key in ("protocol", "host", "api_path", "planner_model", "vision_model"):
        if key in source and source[key] is not None:
            result[key] = str(source[key]).strip()

    if "port" in source:
        try:
            result["port"] = int(source["port"])
        except (TypeError, ValueError):
            result["port"] = int(DEFAULT_SETTINGS["port"])

    mode = str(source.get("evaluation_mode", result["evaluation_mode"])).strip().lower()
    result["evaluation_mode"] = mode if mode in ("rule_based", "ai_assisted") else "rule_based"
    result["protocol"] = (
        str(result["protocol"]).lower()
        if str(result["protocol"]).lower() in ("http", "https")
        else "http"
    )
    result["api_path"] = _normalize_path(str(result["api_path"]))
    result["use_vlm"] = bool(source.get("use_vlm", result["use_vlm"]))
    result["allow_remote_endpoint"] = bool(
        source.get("allow_remote_endpoint", result["allow_remote_endpoint"])
    )
    try:
        retry = int(source.get("max_retry_rounds", result["max_retry_rounds"]))
    except (TypeError, ValueError):
        retry = int(DEFAULT_SETTINGS["max_retry_rounds"])
    result["max_retry_rounds"] = max(0, min(2, retry))

    try:
        build_base_url(
            result["protocol"],
            result["host"],
            result["port"],
            result["api_path"],
        )
    except ValueError:
        for key in ("protocol", "host", "port", "api_path"):
            result[key] = DEFAULT_SETTINGS[key]

    return result


def load_settings(cmds_module: Any) -> Dict[str, Any]:
    """Load settings from Maya optionVar, including legacy endpoint migration."""
    payload: Dict[str, Any] = {}
    try:
        if cmds_module.optionVar(exists=SETTINGS_OPTION_VAR):
            raw = cmds_module.optionVar(query=SETTINGS_OPTION_VAR)
            parsed = json.loads(raw) if raw else {}
            if isinstance(parsed, dict):
                payload = parsed
    except (TypeError, ValueError, RuntimeError):
        payload = {}

    if not payload:
        for key in LEGACY_ENDPOINT_OPTION_VARS:
            try:
                if cmds_module.optionVar(exists=key):
                    payload["base_url"] = cmds_module.optionVar(query=key)
                    break
            except RuntimeError:
                continue

    return normalize_persistent_settings(payload)


def save_settings(cmds_module: Any, settings: Dict[str, Any]) -> Dict[str, Any]:
    """Persist normalized, non-secret settings to Maya optionVar."""
    normalized = normalize_persistent_settings(settings)
    encoded = json.dumps(normalized, ensure_ascii=False, sort_keys=True)
    cmds_module.optionVar(stringValue=(SETTINGS_OPTION_VAR, encoded))
    return normalized


def reset_settings(cmds_module: Any) -> Dict[str, Any]:
    """Delete saved settings and return defaults."""
    try:
        if cmds_module.optionVar(exists=SETTINGS_OPTION_VAR):
            cmds_module.optionVar(remove=SETTINGS_OPTION_VAR)
    except RuntimeError:
        pass
    for key in LEGACY_ENDPOINT_OPTION_VARS:
        try:
            if cmds_module.optionVar(exists=key):
                cmds_module.optionVar(remove=key)
        except RuntimeError:
            pass
    return dict(DEFAULT_SETTINGS)
