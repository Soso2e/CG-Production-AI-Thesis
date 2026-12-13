# -*- coding: utf-8 -*-
"""
SonaTools Installer  (maya/install.py)

このファイルをMayaにドラッグ&ドロップすると、maya/ディレクトリ内の
すべてのツールを一覧表示するインストーラーUIが表示されます。

各ツールにチェックを入れて Install / Uninstall を実行できます。
各ツールの表示名・カテゴリ・バージョンは tool_info.json があれば優先して参照します。
Install Options（シェルフ追加・トップメニュー追加）は
チェックしたすべてのツールに一括適用されます。

設計方針:
  - onMayaDroppedPythonFile() が D&D エントリーポイント
  - maya/ 直下のサブディレクトリを自動スキャン（scripts/__init__.py があるもの）
  - Maya 内外どちらでも起動可能（Maya 外は .mod / userSetup.py 更新のみ）
  - AssetChecker の仕組みをベースに、SonaTools共通基盤として modules/ へインストールし .mod ファイルで永続化
"""

from __future__ import annotations

import os
import re
import sys
import shutil
import traceback
import platform
import json
from pathlib import Path
from typing import Any, Optional

# Maya startup may have cached an older installed core. Use the core shipped
# beside this master installer, just like each product's D&D entrypoint.
sys.path.insert(0, str(Path(__file__).resolve().parent))
for _module_name in list(sys.modules):
    if _module_name == "_installer_core" or _module_name.startswith("_installer_core."):
        del sys.modules[_module_name]
import importlib
importlib.invalidate_caches()
from _installer_core import installer as _core_installer
from _installer_core.paths import modules_dir as _core_modules_dir

try:
    from PySide6 import QtWidgets, QtCore
except ImportError:
    from PySide2 import QtWidgets, QtCore  # type: ignore


# ===========================================================================
# 共通設定
# ===========================================================================

_MAYA_DIR  = Path(__file__).resolve().parent   # maya/ ディレクトリ
SHELF_TAB  = "SonaTools"
MENU_NAME  = "SonaTools_Menu"
MENU_LABEL = "SonaTools"

_SKIP_DIRS = {"template", "SonaTools", "__pycache__"}


# ===========================================================================
# ツールメタ情報設定
# ===========================================================================
_TOOL_INFO_FILENAME = "tool_info.json"
_MENU_DEFAULT_CATEGORY = "Utility"

_WINDOW_REF: Optional["MasterInstallerUI"] = None


# ===========================================================================
# ユーティリティ
# ===========================================================================

def _is_in_maya() -> bool:
    try:
        import maya.cmds  # noqa: F401
        return True
    except ImportError:
        return False


def _user_script_dir() -> Path:
    if _is_in_maya():
        import maya.cmds as cmds  # type: ignore
        return Path(cmds.internalVar(userScriptDir=True))
    sys_name = platform.system()
    if sys_name == "Windows":
        return Path.home() / "Documents" / "maya" / "scripts"
    if sys_name == "Darwin":
        return Path.home() / "Library" / "Preferences" / "Autodesk" / "maya" / "scripts"
    return Path.home() / "maya" / "scripts"


def _modules_dir() -> Path:
    """Maya modules ディレクトリ（バージョン非依存）を返す。"""
    return _core_modules_dir()


def _get_version(tool_dir: Path) -> str:
    init = tool_dir / "scripts" / "__init__.py"
    if not init.exists():
        return "0.0.0"
    text = init.read_text(encoding="utf-8")
    m = re.search(r'(?:__version__|version)\s*=\s*[\'"]([^\'"]+)[\'"]', text)
    return m.group(1) if m else "0.0.0"


def _find_icon(icon_dir: Path) -> str:
    if icon_dir.is_dir():
        for f in icon_dir.iterdir():
            if f.suffix.lower() == ".png":
                return str(f).replace("\\", "/")
    return "pythonFamily.png"


def _sanitize(name: str) -> str:
    return "".join(c if c not in r'\/:*?"<>| ' else "_" for c in name)


def _mel_escape(s: str) -> str:
    return s.replace("\\", "/").replace('"', '\\"')


# ===========================================================================
# メニュー名・カテゴリ名ヘルパ
# ===========================================================================
def _fallback_display_name(tool_name: str) -> str:
    """ツール名から表示名を推測する。"""
    spaced = re.sub(r"(?<!^)(?=[A-Z])", " ", tool_name.replace("_", " "))
    return " ".join(part.capitalize() for part in spaced.split())


def _load_tool_info(tool_name: str) -> dict[str, str]:
    """ツールの tool_info.json を読み込む。なければ空のdictを返す。"""
    candidates = [
        _MAYA_DIR / tool_name / _TOOL_INFO_FILENAME,
        _modules_dir() / tool_name / _TOOL_INFO_FILENAME,
    ]
    for path in candidates:
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text("utf-8"))
            if isinstance(data, dict):
                return {str(k): str(v) for k, v in data.items() if v is not None}
        except Exception as exc:
            print(f"[SonaTools] tool_info 読込失敗: {path}: {exc}")
    return {}


def _display_name(tool_name: str) -> str:
    """メニューやUIに表示するツール名を返す。"""
    info = _load_tool_info(tool_name)
    return info.get("display_name") or info.get("name") or _fallback_display_name(tool_name)


def _menu_category(tool_name: str) -> str:
    """SonaToolsメニュー内のカテゴリ名を返す。"""
    info = _load_tool_info(tool_name)
    return info.get("category") or _MENU_DEFAULT_CATEGORY


# ===========================================================================
# ツール自動検出
# ===========================================================================

def _discover_tools() -> list[dict]:
    """maya/ 直下のサブディレクトリをスキャンしてツール情報を返す。"""
    tools = []
    for d in sorted(_MAYA_DIR.iterdir()):
        if not d.is_dir():
            continue
        if d.name.startswith(".") or d.name in _SKIP_DIRS:
            continue
        if not (d / "scripts" / "__init__.py").exists():
            continue
        has_installer = any(
            f.name.startswith("drag_and_drop") and f.suffix == ".py"
            for f in d.iterdir() if f.is_file()
        )
        if not has_installer:
            continue
        name = d.name
        info = _load_tool_info(name)
        version = info.get("version") or _get_version(d)
        default_selected = info.get("default_selected", "true").strip().lower() not in {"false", "0", "no"}
        has_dependencies = bool(info.get("dependency_setup"))
        tools.append({
            "name":             name,
            "display_name":     _display_name(name),
            "category":         _menu_category(name),
            "dir":              d,
            "version":          version,
            "default_selected": default_selected,
            "has_dependencies": has_dependencies,
        })
    return tools


# ===========================================================================
# インストール / アンインストール ロジック
# ===========================================================================

def _install_files(tool_dir: Path, tool_name: str) -> tuple[bool, str]:
    try:
        return True, _core_installer.install(tool_dir, register_shelf=False)
    except Exception as e:
        return False, f"[{tool_name}] コピー失敗: {e}"


def _uninstall_files(tool_name: str) -> tuple[bool, str]:
    try:
        return True, _core_installer.uninstall(_MAYA_DIR / tool_name)
    except Exception as e:
        return False, f"[{tool_name}] 削除失敗: {e}"


def _write_mod_file(tool_name: str, version: str) -> tuple[bool, str]:
    """.mod ファイルを modules/ に作成する。"""
    modules = _modules_dir()
    install_root = modules / tool_name
    mod_path = modules / f"{tool_name}.mod"
    content = (
        f"+ {tool_name} {version} {install_root.as_posix()}\n"
        "requires maya any\n"
        "MAYA_SCRIPT_PATH +:= .\n"
        "PYTHONPATH +:= ..\n"
        "XBMLANGPATH +:= icon\n"
    )
    try:
        modules.mkdir(parents=True, exist_ok=True)
        mod_path.write_text(content, "utf-8")
        return True, f"[{tool_name}] .mod 作成: {mod_path}"
    except Exception as e:
        return False, f"[{tool_name}] .mod 作成失敗: {e}"


def _install_sonatools_base() -> tuple[bool, str]:
    """SonaTools ベースモジュールを modules/SonaTools/ にインストールする。"""
    try:
        return True, _core_installer.install(_MAYA_DIR / "SonaTools", register_shelf=False)
    except Exception as e:
        return False, f"SonaTools ベースモジュールのインストール失敗: {e}"


def _write_sonatools_mod() -> tuple[bool, str]:
    """SonaTools.mod ファイルを生成する。"""
    modules = _modules_dir()
    install_root = modules / "SonaTools"
    mod_path = modules / "SonaTools.mod"
    content = (
        f"+ SonaTools {json.loads((_MAYA_DIR / 'SonaTools' / 'tool_info.json').read_text('utf-8'))['version']} {install_root.as_posix()}\n"
        "requires maya any\n"
        "MAYA_SCRIPT_PATH +:= .\n"
        "PYTHONPATH +:= ..\n"
    )
    try:
        modules.mkdir(parents=True, exist_ok=True)
        mod_path.write_text(content, "utf-8")
        ok, msg = _write_sonatools_startup()
        if not ok:
            return False, f"SonaTools.mod 作成後の起動登録失敗: {msg}"
        return True, f"SonaTools.mod 作成: {mod_path}; {msg}"
    except Exception as e:
        return False, f"SonaTools.mod 作成失敗: {e}"


def _write_sonatools_startup() -> tuple[bool, str]:
    """ユーザー scripts/userSetup.py から SonaTools 起動処理を呼べるようにする。"""
    scripts_dir = _user_script_dir()
    modules_dir = _modules_dir()
    startup_path = scripts_dir / "SonaTools_startup.py"
    usersetup_path = scripts_dir / "userSetup.py"
    begin = "# >>> SonaTools startup >>>"
    end = "# <<< SonaTools startup <<<"
    block = (
        f"{begin}\n"
        "try:\n"
        "    import SonaTools_startup\n"
        "except Exception:\n"
        "    import traceback; traceback.print_exc()\n"
        f"{end}\n"
    )
    startup = (
        "# Auto-generated by SonaTools installer\n"
        "import sys\n"
        "from pathlib import Path\n"
        f"_modules_dir = Path(r\"{str(modules_dir)}\")\n"
        "if str(_modules_dir) not in sys.path:\n"
        "    sys.path.insert(0, str(_modules_dir))\n"
        "\n"
        "def _rebuild_sonatools_menu():\n"
        "    try:\n"
        "        from SonaTools import menu as _menu\n"
        "        _menu.ensure_menu()\n"
        "    except Exception:\n"
        "        import traceback; traceback.print_exc()\n"
        "\n"
        "try:\n"
        "    import maya.utils as _mu\n"
        "    _mu.executeDeferred(_rebuild_sonatools_menu)\n"
        "except Exception:\n"
        "    _rebuild_sonatools_menu()\n"
    )
    try:
        scripts_dir.mkdir(parents=True, exist_ok=True)
        startup_path.write_text(startup, "utf-8")
        current = _core_installer._read_startup(usersetup_path)
        pattern = re.compile(
            rf"{re.escape(begin)}.*?{re.escape(end)}\r?\n?",
            re.DOTALL,
        )
        updated = pattern.sub("", current).rstrip()
        updated = f"{updated}\n\n{block}" if updated else block
        usersetup_path.write_text(updated, "utf-8")
        return True, f"SonaTools 起動登録: {usersetup_path}"
    except Exception as e:
        return False, str(e)


def _write_tool_usersetup(tool_name: str) -> tuple[bool, str]:
    """古い構成で生成したツール個別 userSetup.py を取り除く。

    起動時のメニュー再構築は SonaTools/userSetup.py に集約する。
    """
    usersetup_path = _modules_dir() / tool_name / "userSetup.py"
    try:
        if usersetup_path.exists():
            usersetup_path.unlink()
            return True, f"[{tool_name}] 個別 userSetup.py を削除: {usersetup_path}"
        return True, f"[{tool_name}] 起動登録は SonaTools/userSetup.py に集約済み"
    except Exception as e:
        return False, f"[{tool_name}] 個別 userSetup.py 削除失敗: {e}"


def _build_shelf_cmd(tool_name: str) -> str:
    modules_dir = _modules_dir()
    m = str(modules_dir).replace("\\", "/")
    return (
        "import sys,importlib;"
        f"_p=r'{m}';"
        "sys.path.insert(0,_p) if _p not in sys.path else None;"
        f"_m=importlib.import_module('{tool_name}');"
        "importlib.reload(_m);"
        "(getattr(_m,'run')() if hasattr(_m,'run') else "
        "__import__('maya.cmds',fromlist=['cmds']).cmds.warning('[Installer] run() not found'));"
    )


def _add_shelf(tool_dir: Path, tool_name: str, version: str) -> tuple[bool, str]:
    try:
        _core_installer.shelf_manager.add(tool_name, version, _modules_dir(), tool_dir)
        return True, f"[{tool_name}] 共通シェルフ登録を実行しました"
    except Exception as exc:
        return False, f"[{tool_name}] シェルフ追加失敗: {exc}"


def _remove_shelf(tool_name: str) -> tuple[bool, str]:
    try:
        _core_installer.shelf_manager.remove(tool_name, _modules_dir())
        return True, f"[{tool_name}] 所有シェルフボタンを解除しました"
    except Exception as exc:
        return False, f"[{tool_name}] シェルフ解除失敗: {exc}"


def _add_menu_now(tool_name: str) -> tuple[bool, str]:
    if not _is_in_maya():
        return True, f"[{tool_name}] Maya外のためメニュー追加をスキップ"
    try:
        m = str(_modules_dir()).replace("\\", "/")
        if m not in sys.path:
            sys.path.insert(0, m)
        from SonaTools import menu as _menu  # type: ignore
        _menu.ensure_menu()
        return True, f"[{tool_name}] SonaTools メニューを再構築"
    except Exception as e:
        return False, f"[{tool_name}] メニュー再構築失敗: {e}"


def _remove_menu_now(tool_name: str) -> tuple[bool, str]:
    if not _is_in_maya():
        return True, f"[{tool_name}] Maya外のためメニュー削除をスキップ"
    try:
        m = str(_modules_dir()).replace("\\", "/")
        if m not in sys.path:
            sys.path.insert(0, m)
        from SonaTools import menu as _menu  # type: ignore
        _menu.ensure_menu()
        return True, f"[{tool_name}] SonaTools メニューを再構築"
    except Exception:
        import maya.cmds as cmds  # type: ignore
        if cmds.menu(MENU_NAME, exists=True):
            cmds.deleteUI(MENU_NAME)
        return True, f"[{tool_name}] SonaTools メニューを削除"


# ===========================================================================
# Maya メインウィンドウ取得
# ===========================================================================

def _maya_main_window() -> Optional[QtWidgets.QWidget]:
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


# ===========================================================================
# マスターインストーラー UI
# ===========================================================================

class MasterInstallerUI(QtWidgets.QWidget):
    """全ツール一括インストーラーウィンドウ。"""

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("SonaTools Installer")
        self.setMinimumWidth(500)
        self.setMinimumHeight(520)
        if parent is not None:
            # Qt.Tool + Maya parent keeps the installer above Maya without
            # forcing it to stay above every other application.
            self.setWindowFlag(QtCore.Qt.Tool, True)

        self._tools = _discover_tools()

        # ---- ツール一覧 ----
        tools_group  = QtWidgets.QGroupBox("Install Targets")
        tools_layout = QtWidgets.QVBoxLayout(tools_group)

        self._tool_checks: list[QtWidgets.QCheckBox] = []
        if self._tools:
            for t in self._tools:
                suffix = "   (追加パッケージ導入あり)" if t.get("has_dependencies") else ""
                cb = QtWidgets.QCheckBox(
                    f"{t['display_name']}   [{t['category']}]   v{t['version']}{suffix}"
                )
                cb.setChecked(bool(t.get("default_selected", True)))
                cb.setProperty("tool_index", len(self._tool_checks))
                self._tool_checks.append(cb)
                tools_layout.addWidget(cb)
        else:
            tools_layout.addWidget(QtWidgets.QLabel("インストール対象のツールが見つかりません"))

        # 全選択 / 全解除
        sel_row = QtWidgets.QHBoxLayout()
        btn_all   = QtWidgets.QPushButton("全て選択")
        btn_none  = QtWidgets.QPushButton("全て解除")
        btn_all.clicked.connect(lambda: [cb.setChecked(True)  for cb in self._tool_checks])
        btn_none.clicked.connect(lambda: [cb.setChecked(False) for cb in self._tool_checks])
        sel_row.addWidget(btn_all)
        sel_row.addWidget(btn_none)
        sel_row.addStretch()
        tools_layout.addLayout(sel_row)

        # ---- インストールオプション ----
        opt_group  = QtWidgets.QGroupBox("Install Options")
        opt_layout = QtWidgets.QVBoxLayout(opt_group)
        self.cb_shelf = QtWidgets.QCheckBox("Add to Shelf")
        self.cb_menu  = QtWidgets.QCheckBox("Register to SonaTools Top Menu")
        self.cb_shelf.setChecked(True)
        self.cb_menu.setChecked(True)
        opt_layout.addWidget(self.cb_shelf)
        opt_layout.addWidget(self.cb_menu)

        # ---- ボタン ----
        self.btn_install   = QtWidgets.QPushButton("Install")
        self.btn_uninstall = QtWidgets.QPushButton("Uninstall")
        self.btn_close     = QtWidgets.QPushButton("Close")
        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addWidget(self.btn_install)
        btn_row.addWidget(self.btn_uninstall)
        btn_row.addStretch()
        btn_row.addWidget(self.btn_close)

        # ---- ログ ----
        self.log = QtWidgets.QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(120)

        # ---- ルートレイアウト ----
        root = QtWidgets.QVBoxLayout(self)
        root.addWidget(tools_group)
        root.addWidget(opt_group)
        root.addLayout(btn_row)
        root.addWidget(QtWidgets.QLabel("Log:"))
        root.addWidget(self.log, 1)

        self.btn_install.clicked.connect(self._on_install)
        self.btn_uninstall.clicked.connect(self._on_uninstall)
        self.btn_close.clicked.connect(self.close)

        self._log(f"SonaTools Installer   ({len(self._tools)} tools found)")
        self._log(f"Install dir: {_modules_dir()}")
        if _is_in_maya():
            self._log("Maya 内で実行中 — インストール後に即時反映されます")
        else:
            self._log("Maya 外で実行中 — .mod / userSetup.py の更新のみ行います")

    # ------------------------------------------------------------------

    def _log(self, msg: str) -> None:
        self.log.appendPlainText(msg)

    def _log_r(self, ok: bool, msg: str) -> None:
        self.log.appendPlainText(("[OK]   " if ok else "[FAIL] ") + msg)

    def _checked_tools(self) -> list[dict]:
        checked = []
        for i, cb in enumerate(self._tool_checks):
            if cb.isChecked():
                checked.append(self._tools[i])
        return checked

    # ------------------------------------------------------------------

    def _on_install(self) -> None:
        targets = self._checked_tools()
        if not targets:
            self._log("[WARN] ツールが選択されていません")
            return

        answer = QtWidgets.QMessageBox.question(self, "インストール・更新の確認",
            "選択したツールをインストール・更新します。既存本体はバックアップします。ツールを閉じてください。",
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No)
        if answer != QtWidgets.QMessageBox.Yes:
            return
        self._log(f"\n--- Install ({len(targets)} tools) ---")

        if self.cb_menu.isChecked():
            self._log_r(*_install_sonatools_base())

        for t in targets:
            name    = t["name"]
            tool_d  = t["dir"]
            version = t["version"]

            ok, msg = _install_files(tool_d, name)
            self._log_r(ok, msg)
            if not ok:
                continue

            if self.cb_shelf.isChecked():
                self._log_r(*_add_shelf(tool_d, name, version))

            if self.cb_menu.isChecked():
                if _is_in_maya():
                    self._log_r(*_add_menu_now(name))

        self._log("インストール完了。メニュー登録を有効にした場合、次回 Maya 起動時にも SonaTools メニューへ自動登録されます。")

    def _on_uninstall(self) -> None:
        targets = self._checked_tools()
        if not targets:
            self._log("[WARN] ツールが選択されていません")
            return
        self._log(f"\n--- Uninstall ({len(targets)} tools) ---")

        for t in targets:
            name = t["name"]
            self._log_r(*_uninstall_files(name))

        self._log("アンインストール処理を終了しました。各ツールの結果を確認してください。")


# ===========================================================================
# 起動ロジック
# ===========================================================================

def _run() -> None:
    global _WINDOW_REF
    if _is_in_maya():
        if _WINDOW_REF is not None and _WINDOW_REF.isVisible():
            _WINDOW_REF.raise_()
            _WINDOW_REF.activateWindow()
            return
        w = MasterInstallerUI(parent=_maya_main_window())
        w.show()
        w.raise_()
        w.activateWindow()
        _WINDOW_REF = w
        return
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    w = MasterInstallerUI()
    w.show()
    w.raise_()
    w.activateWindow()
    (app.exec if hasattr(app, "exec") else app.exec_)()


# ===========================================================================
# D&D エントリーポイント
# ===========================================================================

def onMayaDroppedPythonFile(*args: Any, **kwargs: Any) -> None:
    """Maya にドラッグ＆ドロップされたときに呼び出されるエントリーポイント。"""
    print("[SonaTools] master installer launched via drag & drop")
    try:
        _run()
    except Exception as e:
        print(f"[SonaTools] error: {e}")
        print(traceback.format_exc())


if __name__ == "__main__":
    _run()
