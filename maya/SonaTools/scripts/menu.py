# -*- coding: utf-8 -*-
"""SonaTools menu manager.

ensure_menu() scans all installed tool modules (via tool_info.json) and
rebuilds the SonaTools top-level menu from scratch.
"""
from __future__ import annotations

import re
import json
import sys
import importlib
import logging
from pathlib import Path
from typing import Any, Optional, Tuple

from . import update_checker

MENU_NAME  = "SonaTools_Menu"
MENU_LABEL = "SonaTools"

_SKIP_NAMES = {"SonaTools"}


def _modules_dir() -> Path:
    # After installation: __file__ == modules/SonaTools/menu.py
    # parent.parent == modules/
    return Path(__file__).resolve().parent.parent


def _tool_update_payload(tool_name: str, info: dict[str, Any]) -> dict[str, Any]:
    return {
        "tool_name": tool_name,
        "version": str(info.get("version") or "0.0.0"),
        "update_url": str(info.get("update_url") or ""),
        "product_url": str(info.get("product_url") or info.get("booth_url") or ""),
        "check_interval_hours": info.get("check_interval_hours"),
        "update_timeout_seconds": info.get("update_timeout_seconds"),
    }


def _sonatools_info_file() -> Path:
    base = Path(__file__).resolve().parent
    installed = base / "tool_info.json"
    if installed.exists():
        return installed
    return base.parent / "tool_info.json"


def _load_sonatools_update() -> Tuple[Optional[dict[str, Any]], Optional[dict[str, Any]]]:
    info_file = _sonatools_info_file()
    if not info_file.exists():
        return None, None
    try:
        info = json.loads(info_file.read_text("utf-8"))
    except Exception:
        return None, None

    display = str(info.get("display_name") or info.get("name") or "SonaTools")
    version = str(info.get("version") or "0.0.0")
    try:
        cached_update = update_checker.cached_update_for("SonaTools", version)
    except Exception:
        cached_update = None
    cached_item = None
    if cached_update:
        cached_item = {
            "display": display,
            "tool_name": "SonaTools",
            "current_version": version,
            "latest_version": str(cached_update.get("latest_version") or "new"),
            "url": str(cached_update.get("url") or info.get("product_url") or ""),
            "message": str(cached_update.get("message") or ""),
        }

    payload = _tool_update_payload("SonaTools", info)
    return (payload if payload["update_url"] else None), cached_item


def _open_url(url: str) -> None:
    if not url:
        return
    try:
        import maya.cmds as cmds  # type: ignore

        cmds.launch(web=url)
    except Exception:
        import webbrowser

        webbrowser.open(url)


def _rebuild_menu_deferred() -> None:
    try:
        import maya.utils as maya_utils  # type: ignore

        maya_utils.executeDeferred(lambda: ensure_menu(check_updates=False))
    except Exception:
        ensure_menu(check_updates=False)


def _check_updates_now(tools: list[dict[str, Any]]) -> None:
    update_checker.check_updates_async(
        tools,
        callback=lambda _cache: _rebuild_menu_deferred(),
        force=True,
    )


def ensure_menu(check_updates: bool = True) -> None:
    """既存の SonaTools メニューを削除し、インストール済みツールから再構築する。"""
    try:
        import maya.cmds as cmds  # type: ignore
        import maya.mel as mel    # type: ignore
    except ImportError:
        return

    if cmds.menu(MENU_NAME, exists=True):
        cmds.deleteUI(MENU_NAME)

    mw = mel.eval('$tmp = $gMainWindow')
    if not mw:
        return

    modules_dir = _modules_dir()
    modules_path = str(modules_dir)
    if modules_path not in sys.path:
        sys.path.insert(0, modules_path)

    tools_by_category: dict[str, list[dict[str, Any]]] = {}
    update_tools: list[dict[str, Any]] = []
    cached_updates: list[dict[str, Any]] = []

    sonatools_payload, sonatools_cached_update = _load_sonatools_update()
    if sonatools_payload:
        update_tools.append(sonatools_payload)
    if sonatools_cached_update:
        cached_updates.append(sonatools_cached_update)

    for tool_dir in sorted(modules_dir.iterdir()):
        if not tool_dir.is_dir() or tool_dir.name in _SKIP_NAMES:
            continue
        info_file = tool_dir / "tool_info.json"
        if not info_file.exists():
            continue
        try:
            info = json.loads(info_file.read_text("utf-8"))
            category = str(info.get("category") or "Utility")
            display  = str(info.get("display_name") or info.get("name") or tool_dir.name)
            version = str(info.get("version") or "0.0.0")
            cached_update = update_checker.cached_update_for(tool_dir.name, version)
            label = display
            if cached_update:
                latest = cached_update.get("latest_version") or "new"
                label = f"{display}  [Update: v{latest}]"
                cached_updates.append(
                    {
                        "display": display,
                        "tool_name": tool_dir.name,
                        "current_version": version,
                        "latest_version": str(latest),
                        "url": str(cached_update.get("url") or info.get("product_url") or ""),
                        "message": str(cached_update.get("message") or ""),
                    }
                )
            tools_by_category.setdefault(category, []).append(
                {
                    "display": display,
                    "label": label,
                    "tool_name": tool_dir.name,
                    "version": version,
                }
            )
            payload = _tool_update_payload(tool_dir.name, info)
            if payload["update_url"]:
                update_tools.append(payload)
        except Exception as exc:
            logging.getLogger("SonaTools.menu").exception("tool_info の読込失敗: %s (%s)", info_file, exc)
            try:
                cmds.warning("[SonaTools] %s の情報を読めません。詳細はログを確認してください。" % tool_dir.name)
            except Exception:
                print("[SonaTools] tool_info の読込失敗: %s" % tool_dir.name)

    if not tools_by_category and not update_tools and not cached_updates:
        return

    cmds.setParent(mw)
    menu_label = MENU_LABEL
    if cached_updates:
        menu_label = f"{MENU_LABEL}  ({len(cached_updates)} updates)"
    cmds.menu(MENU_NAME, label=menu_label, tearOff=True)

    def _make_cmd(tool_name: str):
        def _run(*_):
            m = importlib.import_module(tool_name)
            importlib.reload(m)
            m.run()
        return _run

    for category in sorted(tools_by_category):
        safe_cat   = re.sub(r"[^a-zA-Z0-9_]", "_", category)
        section_id = f"SonaTools_{safe_cat}_Menu"
        cmds.setParent(MENU_NAME, menu=True)
        cmds.menuItem(section_id, label=category, subMenu=True, tearOff=True)

        for tool in sorted(tools_by_category[category], key=lambda x: x["display"]):
            tool_name = tool["tool_name"]
            safe_tool = re.sub(r"[^a-zA-Z0-9_]", "_", tool_name)
            item_id   = f"SonaTools_{safe_tool}_MenuItem"
            cmds.menuItem(item_id, label=tool["label"], command=_make_cmd(tool_name))

        cmds.setParent("..", menu=True)

    cmds.setParent(MENU_NAME, menu=True)
    cmds.menuItem(divider=True)
    if cached_updates:
        cmds.menuItem("SonaTools_Updates_Menu", label="Updates Available", subMenu=True, tearOff=True)
        for item in sorted(cached_updates, key=lambda x: x["display"]):
            label = f"{item['display']}  {item['current_version']} -> {item['latest_version']}"
            cmds.menuItem(label=label, command=lambda _=None, url=item["url"]: _open_url(url))
            if item["message"]:
                cmds.menuItem(label=f"  {item['message']}", enable=False)
        cmds.setParent("..", menu=True)
    if update_tools:
        cmds.menuItem(
            "SonaTools_CheckUpdates_MenuItem",
            label="Check Updates Now",
            command=lambda *_: _check_updates_now(update_tools),
        )

    if check_updates and update_tools:
        update_checker.check_updates_async(
            update_tools,
            callback=lambda _cache: _rebuild_menu_deferred(),
        )
