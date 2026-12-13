# -*- coding: utf-8 -*-
"""Update checks for installed SonaTools modules.

Each tool can opt in by adding ``update_url`` to its tool_info.json.
The URL should return JSON with at least:

    {"version": "1.2.3", "url": "https://...", "message": "..."}

Network checks are cached so Maya startup is not blocked every time.
"""
from __future__ import annotations

import json
import logging
import platform
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.error import URLError
from urllib.request import Request, urlopen

DEFAULT_CHECK_INTERVAL_HOURS = 24
DEFAULT_TIMEOUT_SECONDS = 2
CACHE_FILENAME = "update_cache.json"
FAILED_RETRY_SECONDS = 15 * 60
_CHECK_LOCK = threading.Lock()
_CHECK_RUNNING = False


def _is_placeholder_url(url: str) -> bool:
    return "YOUR-NETLIFY-SITE" in url.upper()


def cache_file() -> Path:
    """Return a user-writable cache path."""
    try:
        from _installer_core.paths import user_data_dir
        root = user_data_dir()
        root.mkdir(parents=True, exist_ok=True)
        return root / CACHE_FILENAME
    except (ImportError, OSError):
        # Old SonaTools installations can update before the core is installed.
        pass
    sys_name = platform.system()
    if sys_name == "Windows":
        root = Path.home() / "Documents" / "maya" / "SonaTools"
    elif sys_name == "Darwin":
        root = Path.home() / "Library" / "Preferences" / "Autodesk" / "maya" / "SonaTools"
    else:
        root = Path.home() / "maya" / "SonaTools"
    root.mkdir(parents=True, exist_ok=True)
    return root / CACHE_FILENAME


def _log_failure(tool_name: str, operation: str, exc: BaseException) -> None:
    path = cache_file().parent / "logs" / "update_checker.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("SonaTools.update_checker")
    if not logger.handlers:
        handler = logging.FileHandler(str(path), encoding="utf-8")
        logger.addHandler(handler)
    logger.exception("tool=%s operation=%s exception=%s message=%s", tool_name, operation, type(exc).__name__, exc)


def load_cache() -> dict[str, Any]:
    path = cache_file()
    if not path.exists():
        return {"tools": {}}
    try:
        data = json.loads(path.read_text("utf-8"))
        return data if isinstance(data, dict) else {"tools": {}}
    except Exception:
        return {"tools": {}}


def save_cache(cache: dict[str, Any]) -> None:
    path = cache_file()
    path.write_text(json.dumps(cache, ensure_ascii=False, indent=2), "utf-8")


def cached_update_for(tool_name: str, current_version: str) -> Optional[dict[str, Any]]:
    """Return cached update data if it still applies to the installed version."""
    tools = load_cache().get("tools", {})
    item = tools.get(tool_name) if isinstance(tools, dict) else None
    if not isinstance(item, dict):
        return None
    if item.get("current_version") != current_version:
        return None
    return item if item.get("has_update") else None


def is_newer_version(latest: str, current: str) -> bool:
    """Compare strict Semantic Versions using the shared installer implementation."""
    try:
        from _installer_core.versioning import is_newer
    except ImportError as exc:
        # Keep old SonaTools installations importable even before the shared
        # installer core has been installed. The check is recorded as an error
        # by _check_one instead of preventing Maya startup.
        raise ValueError("共通Semantic Version実装を読み込めません") from exc
    return is_newer(latest, current)


def _fetch_json(url: str, timeout: int) -> dict[str, Any]:
    req = Request(url, headers={"User-Agent": "SonaTools-UpdateChecker/1.0"})
    with urlopen(req, timeout=timeout) as res:  # noqa: S310 - user-provided update URL
        raw = res.read(1024 * 128)
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("update manifest must be a JSON object")
    return data


def _check_one(tool: dict[str, Any]) -> dict[str, Any]:
    now = int(time.time())
    current_version = str(tool.get("version") or "0.0.0")
    tool_name = str(tool.get("tool_name") or "")
    update_url = str(tool.get("update_url") or "")
    timeout = int(tool.get("update_timeout_seconds") or DEFAULT_TIMEOUT_SECONDS)

    result: dict[str, Any] = {
        "checked_at": now,
        "current_version": current_version,
        "has_update": False,
    }
    if not tool_name or not update_url:
        return result
    if _is_placeholder_url(update_url):
        result["error"] = "update_url に YOUR-NETLIFY-SITE プレースホルダーが残っています"
        return result

    try:
        remote = _fetch_json(update_url, timeout)
        latest = str(remote.get("version") or remote.get("latest_version") or "")
        url = str(remote.get("url") or remote.get("release_url") or remote.get("product_url") or "")
        message = str(remote.get("message") or remote.get("notes") or "")
        result.update(
            {
                "latest_version": latest,
                "url": url or str(tool.get("product_url") or ""),
                "message": message,
                "has_update": bool(latest and is_newer_version(latest, current_version)),
                "error": "",
            }
        )
    except (OSError, URLError, ValueError, json.JSONDecodeError) as exc:
        result["error"] = str(exc)
        result["retry_after"] = now + FAILED_RETRY_SECONDS
        _log_failure(tool_name, "update_check", exc)
    return result


def check_updates(tools: list[dict[str, Any]], force: bool = False) -> dict[str, Any]:
    """Check update manifests for tools and update the cache."""
    cache = load_cache()
    cache_tools = cache.setdefault("tools", {})
    now = int(time.time())

    for tool in tools:
        tool_name = str(tool.get("tool_name") or "")
        update_url = str(tool.get("update_url") or "")
        if not tool_name or not update_url:
            continue
        if _is_placeholder_url(update_url):
            previous = cache_tools.get(tool_name, {})
            if not isinstance(previous, dict) or previous.get("error") != "update_url に YOUR-NETLIFY-SITE プレースホルダーが残っています":
                print("[SonaTools] %s: update_url のプレースホルダーを無効として扱いました" % tool_name)
            cache_tools[tool_name] = _check_one(tool)
            continue
        interval_hours = int(tool.get("check_interval_hours") or DEFAULT_CHECK_INTERVAL_HOURS)
        previous = cache_tools.get(tool_name, {})
        checked_at = int(previous.get("checked_at") or 0) if isinstance(previous, dict) else 0
        retry_after = int(previous.get("retry_after") or 0) if isinstance(previous, dict) else 0
        if not force and now < retry_after:
            continue
        if not force and now - checked_at < interval_hours * 3600:
            continue
        cache_tools[tool_name] = _check_one(tool)

    save_cache(cache)
    return cache


def check_updates_async(
    tools: list[dict[str, Any]],
    callback: Optional[Callable[[dict[str, Any]], None]] = None,
    force: bool = False,
) -> None:
    """Run update checks on a background thread."""

    global _CHECK_RUNNING
    with _CHECK_LOCK:
        if _CHECK_RUNNING:
            return
        _CHECK_RUNNING = True

    def _worker() -> None:
        global _CHECK_RUNNING
        try:
            cache = check_updates(tools, force=force)
            if callback is not None:
                callback(cache)
        finally:
            with _CHECK_LOCK:
                _CHECK_RUNNING = False

    thread = threading.Thread(target=_worker, name="SonaToolsUpdateChecker")
    thread.daemon = True
    thread.start()
