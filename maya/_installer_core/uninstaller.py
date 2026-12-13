"""Conservative removal of installations owned by the common installer."""
from __future__ import annotations

import json
import os
import stat
import uuid
from pathlib import Path

from .module_writer import module_text
from .paths import user_data_dir


def reject_links(root: Path, recursive: bool = True) -> None:
    """Never traverse symlinks or Windows junctions during destructive operations."""
    def linked(path: Path) -> bool:
        try:
            flags = getattr(path.lstat(), "st_file_attributes", 0)
        except FileNotFoundError:
            return False
        return path.is_symlink() or bool(flags & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))

    for path in [root, *root.parents]:
        if linked(path):
            raise ValueError("リンク先は操作できません: %s" % path)
    if recursive and root.is_dir():
        pending = [root]
        while pending:
            with os.scandir(pending.pop()) as entries:
                for entry in entries:
                    path = Path(entry.path)
                    if linked(path):
                        raise ValueError("リンクを含むインストールは操作できません: %s" % path)
                    if entry.is_dir(follow_symlinks=False):
                        pending.append(path)


def owned_install(modules: Path, tool: str) -> tuple[Path, Path]:
    target, mod = modules / tool, modules / (tool + ".mod")
    reject_links(target)
    reject_links(mod)
    if target.resolve().parent != modules.resolve():
        raise ValueError("インストール先が管理範囲外です")
    if not target.exists() and not mod.exists():
        return target, mod
    try:
        info = json.loads((target / "tool_info.json").read_text("utf-8"))
        expected = module_text(tool, info["version"], target)
        accepted = {expected}
        if tool == "SonaTools":
            accepted.add(expected.replace("XBMLANGPATH +:= icon\n", ""))
        if info["name"] != tool or mod.read_text("utf-8") not in accepted:
            raise ValueError("所有情報が一致しません")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError("共通インストーラーの生成物と確認できません。手動確認が必要です: %s" % target) from exc
    return target, mod


def backup_destination(tool: str) -> Path:
    root = user_data_dir() / "backups" / tool
    reject_links(root)
    root.mkdir(parents=True, exist_ok=True)
    return root / uuid.uuid4().hex


def remove_install(modules: Path, tool: str) -> str:
    if tool in {"SonaTools", "_installer_core"}:
        raise ValueError("共有基盤は単品アンインストールの対象外です")
    target, mod = owned_install(modules, tool)
    if not target.exists():
        return "未インストールです"
    backup = backup_destination(tool)
    # Keep the entire tree, including unknown user files and modified source.
    target.rename(backup)
    try:
        mod.unlink()
    except Exception:
        backup.rename(target)
        raise
    return "本体と.modを解除しました。設定は保持。復元用バックアップ: %s" % backup


def launch_uninstaller(entry_file: str) -> None:
    from .installer import uninstall
    from maya import cmds
    try:
        result = uninstall(Path(entry_file).resolve().parent)
        cmds.confirmDialog(title="SonaTools", message=result, button=["OK"])
    except Exception as exc:
        cmds.warning("[SonaTools] アンインストール失敗: %s" % exc)
