"""Transactional installer used by every Maya drag-and-drop entrypoint."""
from __future__ import annotations

import importlib
import json
import logging
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from . import shelf_manager
from .module_writer import write_module
from .paths import modules_dir, user_data_dir, fix_surrogate_environ, sanitize_path
from .versioning import Version
from .uninstaller import backup_destination, owned_install, reject_links, remove_install
from .dependency_setup import prepare_dependencies


_STARTUP_BEGIN = "# >>> SonaTools startup >>>"
_STARTUP_END = "# <<< SonaTools startup <<<"


def _read_startup(usersetup: Path) -> str:
    """Repair invalid menu callbacks emitted by legacy SonaTools installers."""
    if not usersetup.exists():
        return ""
    current = usersetup.read_text("utf-8")
    blocks = re.compile(
        r"(# ===== (?P<tool>\w+) BEGIN =====).*?# ===== (?P=tool) END =====",
        re.DOTALL,
    )
    callback = re.compile(
        r"command=lambda \*_: \(import importlib as _il;"
        r"_m=_il\.import_module\('(?P<module>\w+)'\);_m\.run\(\)\)"
    )
    repaired = blocks.sub(
        lambda block: callback.sub(
            lambda match: 'command="import importlib; importlib.import_module(%r).run()"'
            % match.group("module"),
            block.group(0),
        ),
        current,
    )
    if repaired != current:
        # Do not save a partial repair when another syntax error remains.
        compile(repaired, str(usersetup), "exec")
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        shutil.copy2(usersetup, usersetup.with_name(usersetup.name + ".bak-" + stamp))
    return repaired


def _logger(tool: str) -> logging.Logger:
    root = user_data_dir() / "logs"
    root.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("SonaTools.installer." + tool)
    if not logger.handlers:
        handler = logging.FileHandler(str(root / "installer.log"), encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return logger


def _warn(message: str) -> None:
    try:
        import maya.cmds as cmds  # type: ignore

        cmds.warning("[SonaTools] " + message)
    except (ImportError, AttributeError, RuntimeError):
        print("[SonaTools] " + message)


def _relative_path(value: Any, field_name: str) -> Path:
    path = Path(str(value))
    if path.is_absolute() or ".." in path.parts:
        raise ValueError("%s はツールフォルダ内の相対パスで指定してください" % field_name)
    return path


def _tool_name(info: dict[str, Any]) -> str:
    name = str(info.get("name") or "").strip()
    if not name or not name.isidentifier():
        raise ValueError("tool_info.json の name は Python モジュール名として有効な値にしてください")
    return name


def _scripts_dir(info: dict[str, Any]) -> Path:
    return _relative_path(info.get("scripts_dir") or "scripts", "scripts_dir")


def _info(source: Path) -> dict[str, Any]:
    path = source / "tool_info.json"
    if not path.exists():
        raise ValueError("tool_info.json が見つかりません")
    data = json.loads(path.read_text("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("tool_info.json の形式が不正です")
    _tool_name(data)
    Version(str(data.get("version", "")))
    scripts = source / _scripts_dir(data)
    if not (scripts / "__init__.py").is_file():
        raise ValueError("%s/__init__.py が見つかりません" % _scripts_dir(data).as_posix())
    return data


def _copy_and_validate(source: Path, staging: Path, info: dict[str, Any]) -> None:
    scripts = source / _scripts_dir(info)
    shutil.copytree(scripts, staging)

    icon_setting = info.get("icon_dir") or "icon"
    icon_dir = source / _relative_path(icon_setting, "icon_dir")
    if icon_dir.is_dir():
        shutil.copytree(icon_dir, staging / "icon")

    resource_dirs = info.get("resource_dirs") or []
    if not isinstance(resource_dirs, list):
        raise ValueError("resource_dirs は相対パスの配列で指定してください")
    for value in resource_dirs:
        relative = _relative_path(value, "resource_dirs")
        resource = source / relative
        if not resource.exists():
            raise ValueError("追加リソースが見つかりません: %s" % relative.as_posix())
        destination = staging / relative.name
        if destination.exists():
            raise ValueError("追加リソースの配置先が重複しています: %s" % relative.name)
        if resource.is_dir():
            shutil.copytree(resource, destination)
        else:
            shutil.copy2(resource, destination)

    shutil.copy2(source / "tool_info.json", staging / "tool_info.json")
    if not (staging / "__init__.py").is_file() or not (staging / "tool_info.json").is_file():
        raise ValueError("一時インストールの検証に失敗しました")
    staged_info = json.loads((staging / "tool_info.json").read_text("utf-8"))
    if _tool_name(staged_info) != _tool_name(info):
        raise ValueError("一時インストールの tool name 検証に失敗しました")
    Version(str(staged_info.get("version", "")))


def _install_core_package(modules: Path) -> None:
    """Install the core beside modules so installed SonaTools can share paths/logging."""
    source = Path(__file__).resolve().parent
    target = modules / "_installer_core"
    staging = modules / "._installer_core.installing"
    reject_links(target)
    if staging.exists() or (modules / "._installer_core.backup").exists():
        raise ValueError("共通基盤の復旧用ファイルが残っています。手動確認が必要です")
    backup = backup_destination("_installer_core")
    shutil.copytree(source, staging)
    if target.exists():
        target.rename(backup)
    try:
        staging.rename(target)
    except Exception:
        if backup.exists():
            backup.rename(target)
        raise


def _find_sonatools_source(source: Path) -> Path | None:
    for parent in source.parents:
        candidate = parent / "SonaTools"
        if (candidate / "scripts" / "__init__.py").is_file() and (candidate / "tool_info.json").is_file():
            return candidate
    return None


def _installed_version(root: Path) -> Version | None:
    try:
        return Version(str(json.loads((root / "tool_info.json").read_text("utf-8"))["version"]))
    except (OSError, ValueError, KeyError, json.JSONDecodeError):
        return None


def _maya_version_scripts_dir() -> Path | None:
    """Return the active Maya version's scripts directory when running inside Maya."""
    try:
        from maya import cmds  # type: ignore
    except ImportError:
        return None

    try:
        user_pref_dir = Path(cmds.internalVar(userPrefDir=True)).resolve()
    except Exception:
        return None
    # userPrefDir is .../<maya-version>/prefs/, while Autodesk expects
    # userSetup.py in .../<maya-version>/scripts/.
    return user_pref_dir.parent / "scripts"


def _maya_main_window(QtWidgets: Any) -> Any:
    """Return Maya's main Qt window when the installer runs inside Maya."""
    try:
        import maya.OpenMayaUI as omui  # type: ignore
        try:
            from shiboken6 import wrapInstance  # type: ignore
        except ImportError:
            from shiboken2 import wrapInstance  # type: ignore
        ptr = omui.MQtUtil.mainWindow()
        return wrapInstance(int(ptr), QtWidgets.QWidget) if ptr else None
    except Exception:
        return None


def _show_in_front(window: Any) -> None:
    """Show the window above Maya without making it globally always-on-top."""
    window.show()
    window.raise_()
    window.activateWindow()


def _register_sonatools_startup(modules: Path) -> None:
    """Persist SonaTools menu rebuild in Maya's version-specific userSetup.py."""
    scripts_dir = _maya_version_scripts_dir()
    if scripts_dir is None:
        return

    scripts_dir.mkdir(parents=True, exist_ok=True)
    usersetup = scripts_dir / "userSetup.py"
    module_path = modules.as_posix()
    block = (
        _STARTUP_BEGIN + "\n"
        "def _sonatools_rebuild_menu():\n"
        "    try:\n"
        "        import sys\n"
        "        _modules = %r\n" % module_path +
        "        if _modules not in sys.path:\n"
        "            sys.path.insert(0, _modules)\n"
        "        from SonaTools import menu as _menu\n"
        "        _menu.ensure_menu()\n"
        "    except Exception:\n"
        "        import traceback\n"
        "        traceback.print_exc()\n"
        "try:\n"
        "    import maya.utils as _sonatools_maya_utils\n"
        "    _sonatools_maya_utils.executeDeferred(_sonatools_rebuild_menu)\n"
        "except Exception:\n"
        "    pass\n"
        + _STARTUP_END + "\n"
    )

    current = _read_startup(usersetup)
    pattern = re.compile(
        re.escape(_STARTUP_BEGIN) + r".*?" + re.escape(_STARTUP_END) + r"\r?\n?",
        re.DOTALL,
    )
    cleaned = pattern.sub("", current).rstrip()
    updated = (cleaned + "\n\n" + block) if cleaned else block
    usersetup.write_text(updated, "utf-8")


def _refresh_sonatools_menu(modules: Path) -> None:
    """Refresh the top menu when running inside Maya, without failing installation."""
    modules_path = str(modules)
    if modules_path not in sys.path:
        sys.path.insert(0, modules_path)
    try:
        sonatools = importlib.import_module("SonaTools")
        importlib.reload(sonatools)
        ensure_menu = getattr(sonatools, "ensure_menu", None)
        if callable(ensure_menu):
            ensure_menu()
    except (ImportError, AttributeError, RuntimeError):
        return


def install(source: Path, register_shelf: bool = True) -> str:
    fix_surrogate_environ()
    source = sanitize_path(source)
    info = _info(source)
    tool = _tool_name(info)
    if tool == "_installer_core":
        raise ValueError("予約済みのツール名です")
    log = _logger(tool)
    modules = modules_dir()
    modules.mkdir(parents=True, exist_ok=True)
    target = modules / tool
    staging = modules / ("." + tool + ".installing")
    backup = modules / ("." + tool + ".backup")
    reject_links(source)
    reject_links(modules, recursive=False)
    if target.exists() or (modules / (tool + ".mod")).exists():
        owned_install(modules, tool)
        if tool == "SonaTools" and _installed_version(target) >= Version(str(info["version"])):
            return "既存の同版以上のSonaToolsを保持しました"
    if staging.exists() or backup.exists():
        raise ValueError("前回の作業ファイルが残っています。復旧確認が必要です")
    mod = modules / (tool + ".mod")
    previous_mod = mod.read_bytes() if mod.exists() else None
    try:
        _install_core_package(modules)
        # A single-tool ZIP may include SonaTools beside the tool. Keep a newer
        # installed framework and only install the bundled one when necessary.
        if tool != "SonaTools":
            bundled = _find_sonatools_source(source)
            installed = _installed_version(modules / "SonaTools")
            if bundled and (installed is None or installed < Version(str(_info(bundled)["version"]))):
                install(bundled, register_shelf=False)
        shutil.rmtree(staging, ignore_errors=True)
        shutil.rmtree(backup, ignore_errors=True)
        _copy_and_validate(source, staging, info)
        if info.get("dependency_setup"):
            prepare_dependencies(source, staging, info)
        if target.exists():
            target.rename(backup)
        try:
            staging.rename(target)
            write_module(modules, tool, str(info["version"]), target)
            should_register_shelf = bool(info.get("register_shelf", True))
            if register_shelf and should_register_shelf:
                shelf_manager.add(tool, str(info["version"]), modules, source)
            if tool == "SonaTools" or (modules / "SonaTools").is_dir():
                _register_sonatools_startup(modules)
            _refresh_sonatools_menu(modules)
            if backup.exists():
                backup.rename(backup_destination(tool))
        except Exception:
            if target.exists():
                shutil.rmtree(target)
            if backup.exists():
                backup.rename(target)
            if previous_mod is None:
                mod.unlink(missing_ok=True)
            else:
                mod.write_bytes(previous_mod)
            raise
        return "%s v%s をインストールしました" % (info.get("display_name", tool), info["version"])
    except Exception as exc:
        log.exception("tool=%s operation=install source=%s error=%s", tool, source, exc)
        _warn("%s のインストールに失敗しました。詳細は logs/installer.log を確認してください。" % tool)
        raise
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def uninstall(source: Path) -> str:
    fix_surrogate_environ()
    source = sanitize_path(source)
    info = _info(source)
    tool = _tool_name(info)
    modules = modules_dir()
    target, mod = owned_install(modules, tool)
    if tool in {"SonaTools", "_installer_core"}:
        raise ValueError("共有基盤は単品アンインストールの対象外です")
    if not target.exists():
        return "未インストールです"
    from maya import cmds
    answer = cmds.confirmDialog(
        title="SonaTools アンインストール確認",
        message=("次の本体と.modを解除し、生成したシェルフボタンを削除します。\n%s\n%s\n"
                 "本体内のユーザーファイルは復元用バックアップへ移動します。\n"
                 "設定・他ツール・共有基盤は保持します。ツールのウィンドウを閉じてください。") % (target, mod),
        button=["アンインストール", "キャンセル"], defaultButton="キャンセル",
        cancelButton="キャンセル", dismissString="キャンセル")
    if answer != "アンインストール":
        return "キャンセルしました"
    result = remove_install(modules, tool)
    try:
        shelf_manager.remove(tool, modules)
    except Exception as exc:
        result += "\nシェルフの解除は未完了: %s" % exc
    _refresh_sonatools_menu(modules)
    return result + "\nMayaを再起動してください。"


def _installation_state(source: Path) -> tuple[bool, str | None]:
    """Return whether the tool is installed and its readable version."""
    info = _info(source)
    root = modules_dir() / _tool_name(info)
    version = _installed_version(root)
    return root.is_dir(), version.value if version is not None else None


def launch_installer(entry_file: str) -> None:
    fix_surrogate_environ()
    source = sanitize_path(Path(entry_file).resolve().parent)
    info = _info(source)
    tool = _tool_name(info)
    try:
        from PySide6 import QtCore, QtWidgets
    except ImportError:
        from PySide2 import QtCore, QtWidgets  # type: ignore
    installed, installed_version = _installation_state(source)
    display_name = info.get("display_name", tool)
    parent = _maya_main_window(QtWidgets)
    dialog = QtWidgets.QDialog(parent)
    if parent is not None:
        dialog.setWindowFlag(QtCore.Qt.Tool, True)
    dialog.setWindowTitle("%s インストーラー" % display_name)
    dialog.setMinimumWidth(420)
    layout = QtWidgets.QVBoxLayout(dialog)

    welcome = QtWidgets.QLabel(
        "<h2>Welcome</h2><b>%s v%s</b><br>Mayaへドラッグ＆ドロップしていただき、ありがとうございます。"
        % (display_name, info["version"])
    )
    welcome.setWordWrap(True)
    layout.addWidget(welcome)
    destination = QtWidgets.QLabel("インストール先: %s" % (modules_dir() / tool))
    destination.setWordWrap(True)
    destination.setTextInteractionFlags(destination.textInteractionFlags() | QtCore.Qt.TextSelectableByMouse)
    layout.addWidget(destination)

    state = QtWidgets.QLabel()
    layout.addWidget(state)

    status = QtWidgets.QLabel("インストール中はMayaを終了しないでください。")
    status.setWordWrap(True)
    layout.addWidget(status)
    buttons = QtWidgets.QDialogButtonBox()
    install_btn = buttons.addButton("再インストール" if installed else "インストール", QtWidgets.QDialogButtonBox.AcceptRole)
    uninstall_btn = buttons.addButton("アンインストール", QtWidgets.QDialogButtonBox.DestructiveRole)
    close_btn = buttons.addButton("閉じる", QtWidgets.QDialogButtonBox.RejectRole)
    layout.addWidget(buttons)

    def refresh_state() -> None:
        current, version = _installation_state(source)
        state.setText("現在の状態: インストール済み%s" % ("（v%s）" % version if version else "") if current else "現在の状態: 未インストール")
        install_btn.setText("再インストール" if current else "インストール")
        uninstall_btn.setEnabled(current)

    def do_install() -> None:
        if _installation_state(source)[0]:
            answer = QtWidgets.QMessageBox.question(dialog, "更新・再インストール",
                "既存の本体をバックアップして置き換えます。ツールを閉じ、完了後Mayaを再起動してください。",
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No)
            if answer != QtWidgets.QMessageBox.Yes:
                return
        install_btn.setEnabled(False)
        uninstall_btn.setEnabled(False)
        status.setText("インストールしています…")
        try:
            status.setText("完了: %s。SonaToolsメニューまたはシェルフから起動できます。" % install(source))
        except Exception as exc:
            status.setText("失敗: %s" % exc)
        finally:
            refresh_state()

    def do_uninstall() -> None:
        try:
            status.setText(uninstall(source))
        except Exception as exc:
            status.setText("失敗: %s" % exc)
        finally:
            refresh_state()

    install_btn.clicked.connect(do_install)
    uninstall_btn.clicked.connect(do_uninstall)
    close_btn.clicked.connect(dialog.reject)
    refresh_state()
    _show_in_front(dialog)
    globals()["_INSTALLER_DIALOG"] = dialog
