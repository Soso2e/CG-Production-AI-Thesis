# -*- coding: utf-8 -*-
"""SonaTools shared UI toolkit, settings persistence, and Maya helpers."""
from __future__ import annotations

import json
import logging
import os
import tempfile
from contextlib import ContextDecorator
from pathlib import Path
from typing import Any, Callable, Dict, Optional

LOG = logging.getLogger("SonaTools.ui_kit")

HAS_QT = False
QT_BINDING = "none"
QtWidgets: Any = None
QtCore: Any = None
QtGui: Any = None
Signal: Any = None
Slot: Any = None
wrapInstance: Optional[Callable[..., Any]] = None

try:
    from PySide6 import QtWidgets, QtCore, QtGui  # type: ignore

    Signal = QtCore.Signal
    Slot = QtCore.Slot
    QT_BINDING = "PySide6"
    HAS_QT = True
    try:
        from shiboken6 import wrapInstance  # type: ignore
    except ImportError:
        wrapInstance = None
except ImportError:
    try:
        from PySide2 import QtWidgets, QtCore, QtGui  # type: ignore

        Signal = QtCore.Signal
        Slot = QtCore.Slot
        QT_BINDING = "PySide2"
        HAS_QT = True
        try:
            from shiboken2 import wrapInstance  # type: ignore
        except ImportError:
            wrapInstance = None
    except ImportError:
        pass


SONATOOLS_DARK_QSS = """
QDialog, QWidget#SonaToolRoot {
    background-color: #252830;
    color: #E4E7EE;
    font-family: "Segoe UI", "Yu Gothic UI", "Meiryo", sans-serif;
    font-size: 12px;
}
QLabel {
    color: #E4E7EE;
}
QLabel[role="title"] {
    font-size: 15px;
    font-weight: 700;
    color: #FFFFFF;
}
QLabel[role="badge"] {
    background-color: #343A46;
    color: #93C5FD;
    border: 1px solid #475569;
    border-radius: 4px;
    padding: 2px 7px;
    font-size: 11px;
    font-weight: 600;
}
QLabel[role="muted"] {
    color: #94A3B8;
    font-size: 11px;
}
QGroupBox {
    border: 1px solid #383E4A;
    border-radius: 6px;
    margin-top: 10px;
    padding: 10px 8px 8px 8px;
    font-weight: 600;
    color: #CBD5E1;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0 4px;
    color: #93C5FD;
}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit {
    background-color: #1B1E24;
    color: #F1F5F9;
    border: 1px solid #3B4252;
    border-radius: 4px;
    padding: 4px 6px;
    selection-background-color: #3B82F6;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border: 1px solid #60A5FA;
}
QPushButton {
    background-color: #333945;
    color: #F1F5F9;
    border: 1px solid #475061;
    border-radius: 4px;
    padding: 5px 10px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #3F4756;
    border-color: #60A5FA;
}
QPushButton:pressed {
    background-color: #2A303B;
}
QPushButton:disabled {
    background-color: #262A33;
    color: #64748B;
    border-color: #333844;
}
QPushButton[variant="primary"] {
    background-color: #2563EB;
    border-color: #3B82F6;
    color: #FFFFFF;
    font-weight: 600;
}
QPushButton[variant="primary"]:hover {
    background-color: #1D4ED8;
}
QPushButton[variant="success"] {
    background-color: #15803D;
    border-color: #22C55E;
    color: #FFFFFF;
    font-weight: 600;
}
QPushButton[variant="success"]:hover {
    background-color: #166534;
}
QPushButton[variant="danger"] {
    background-color: #991B1B;
    border-color: #EF4444;
    color: #FFFFFF;
}
QPushButton[variant="danger"]:hover {
    background-color: #7F1D1D;
}
QTabWidget::pane {
    border: 1px solid #383E4A;
    border-radius: 4px;
    background-color: #252830;
}
QTabBar::tab {
    background-color: #1E2128;
    color: #94A3B8;
    border: 1px solid #383E4A;
    border-bottom: none;
    padding: 6px 14px;
    margin-right: 2px;
    border-top-left-radius: 4px;
    border-top-right-radius: 4px;
}
QTabBar::tab:selected {
    background-color: #2D323E;
    color: #FFFFFF;
    font-weight: 600;
}
QTableWidget, QListWidget {
    background-color: #1B1E24;
    color: #E2E8F0;
    border: 1px solid #383E4A;
    border-radius: 4px;
    gridline-color: #2D323E;
    selection-background-color: #2563EB;
}
QHeaderView::section {
    background-color: #2B303B;
    color: #CBD5E1;
    border: none;
    border-right: 1px solid #383E4A;
    border-bottom: 1px solid #383E4A;
    padding: 4px 6px;
    font-weight: 600;
}
QCheckBox {
    spacing: 6px;
    color: #E4E7EE;
}
QSlider::groove:horizontal {
    height: 6px;
    background: #1B1E24;
    border: 1px solid #383E4A;
    border-radius: 3px;
}
QSlider::handle:horizontal {
    background: #60A5FA;
    width: 14px;
    margin: -5px 0;
    border-radius: 7px;
}
QFrame#SonaStatusBar {
    background-color: #1B1E24;
    border: 1px solid #343A46;
    border-radius: 4px;
}
"""


def _prefs_root() -> Path:
    override = os.environ.get("SONATOOLS_PREFS_DIR")
    if override:
        return Path(override)
    maya_app = os.environ.get("MAYA_APP_DIR")
    if maya_app:
        return Path(maya_app) / "SonaTools" / "prefs"
    return Path.home() / "maya" / "SonaTools" / "prefs"


class ToolSettings:
    """Persistent JSON preference store for individual SonaTools utilities."""

    def __init__(self, tool_name: str, root_dir: Optional[Path] = None) -> None:
        safe_name = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in tool_name)
        self.tool_name = safe_name or "tool"
        self.root_dir = Path(root_dir) if root_dir is not None else _prefs_root()
        self.path = self.root_dir / f"{self.tool_name}.json"

    def load(self) -> Dict[str, Any]:
        if not self.path.is_file():
            return {}
        try:
            raw = self.path.read_text(encoding="utf-8")
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            LOG.warning("Failed to load settings from %s: %s", self.path, exc)
            return {}

    def save(self, data: Dict[str, Any]) -> Path:
        self.root_dir.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{self.tool_name}_", suffix=".tmp", dir=str(self.root_dir))
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
            os.replace(tmp_path, self.path)
        except Exception:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
            raise
        return self.path

    def get(self, key: str, default: Any = None) -> Any:
        return self.load().get(key, default)

    def set(self, key: str, value: Any) -> Path:
        data = self.load()
        data[key] = value
        return self.save(data)

    def update(self, values: Dict[str, Any]) -> Path:
        data = self.load()
        data.update(values)
        return self.save(data)


def _default_cmds() -> Any:
    import maya.cmds as cmds  # type: ignore

    return cmds


class MayaUndoChunk(ContextDecorator):
    """Group undoable commands and restore selection; does not roll back on error."""

    def __init__(self, chunk_name: str, preserve_selection: bool = True, cmds_mod: Any = None) -> None:
        self.chunk_name = chunk_name
        self.preserve_selection = preserve_selection
        self._cmds = cmds_mod
        self._selection: list[tuple[str, Optional[str], str]] = []
        self._chunk_opened = False

    def _get_cmds(self) -> Any:
        if self._cmds is None:
            self._cmds = _default_cmds()
        return self._cmds

    def __enter__(self) -> "MayaUndoChunk":
        cmds = self._get_cmds()
        if self.preserve_selection:
            self._selection = []
            for item in cmds.ls(sl=True, long=True) or []:
                node, dot, component = item.partition(".")
                ids = cmds.ls(node, uuid=True) or []
                self._selection.append((node, ids[0] if len(ids) == 1 else None, dot + component))
        cmds.undoInfo(openChunk=True, chunkName=self.chunk_name)
        self._chunk_opened = True
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        cmds = self._get_cmds()
        try:
            if self.preserve_selection:
                existing = []
                for original, uid, suffix in self._selection:
                    if uid:
                        paths = cmds.ls(uid, long=True, allPaths=True) or []
                        if original in paths:
                            node = original
                        elif len(paths) == 1:
                            node = paths[0]
                        else:
                            # Deleted node or ambiguous instance: never select a replacement.
                            continue
                    else:
                        node = original
                    item = node + suffix
                    if cmds.objExists(item):
                        existing.append(item)
                if existing:
                    cmds.select(existing, r=True)
                else:
                    cmds.select(clear=True)
        except Exception:
            LOG.exception("[%s] failed to restore selection", self.chunk_name)
        finally:
            if self._chunk_opened:
                cmds.undoInfo(closeChunk=True)
                self._chunk_opened = False
        if exc is not None:
            LOG.exception("[%s] operation failed: %s", self.chunk_name, exc)
        return False


def is_editable_node(node: str, cmds_mod: Any = None) -> bool:
    """Return True only when a DAG/DG node exists, is not referenced, and is unlocked."""
    if not node:
        return False
    cmds = cmds_mod if cmds_mod is not None else _default_cmds()
    try:
        if not cmds.objExists(node):
            return False
        if cmds.referenceQuery(node, isNodeReferenced=True):
            return False
        locked = cmds.lockNode(node, q=True, lock=True)
        if isinstance(locked, (list, tuple)):
            return not bool(locked and locked[0])
        return not bool(locked)
    except Exception:
        LOG.exception("Failed editability check for %s", node)
        return False


def get_maya_main_window() -> Optional[Any]:
    """Return Maya's main QWidget when running inside Maya with PySide/shiboken."""
    if not HAS_QT or wrapInstance is None:
        return None
    try:
        import maya.OpenMayaUI as omui  # type: ignore

        ptr = omui.MQtUtil.mainWindow()
        return wrapInstance(int(ptr), QtWidgets.QWidget) if ptr else None
    except Exception:
        return None


def close_existing_window(object_name: str) -> None:
    """Close and delete any open Qt widget or Maya window with the given object name."""
    if HAS_QT and QtWidgets is not None:
        app = QtWidgets.QApplication.instance()
        if app is not None:
            for widget in list(app.topLevelWidgets()):
                try:
                    if widget.objectName() == object_name:
                        widget.close()
                        widget.deleteLater()
                except Exception:
                    pass
    try:
        import maya.cmds as cmds  # type: ignore

        if cmds.window(object_name, exists=True):
            cmds.deleteUI(object_name)
    except Exception:
        pass


_STATUS_COLORS = {
    "info": "#94A3B8",
    "success": "#4ADE80",
    "warning": "#FBBF24",
    "error": "#F87171",
}


if HAS_QT:

    class SonaToolDialog(QtWidgets.QDialog):  # type: ignore[misc]
        """Base dialog for all SonaTools utilities with unified theme, header, status bar, and prefs."""

        def __init__(
            self,
            tool_name: str,
            display_name: str,
            version: str,
            category: str = "",
            object_name: Optional[str] = None,
            parent: Optional[Any] = None,
        ) -> None:
            if parent is None:
                parent = get_maya_main_window()
            super().__init__(parent)
            self.tool_name = tool_name
            self.display_name = display_name
            self.version = version
            self.category = category
            self.settings = ToolSettings(tool_name)

            obj_name = object_name or f"SonaTools_{tool_name}_Window"
            self.setObjectName(obj_name)
            self.setWindowTitle(f"{display_name} v{version}")
            self.setStyleSheet(SONATOOLS_DARK_QSS)
            self.setAttribute(QtCore.Qt.WA_DeleteOnClose, True)

            self._root_layout = QtWidgets.QVBoxLayout(self)
            self._root_layout.setContentsMargins(12, 10, 12, 10)
            self._root_layout.setSpacing(8)

            self._build_header()

            self.body_widget = QtWidgets.QWidget(self)
            self.body_layout = QtWidgets.QVBoxLayout(self.body_widget)
            self.body_layout.setContentsMargins(0, 0, 0, 0)
            self.body_layout.setSpacing(8)
            self._root_layout.addWidget(self.body_widget, 1)

            self._build_status_bar()
            self._restore_geometry()

        def _build_header(self) -> None:
            header = QtWidgets.QHBoxLayout()
            header.setContentsMargins(0, 0, 0, 2)
            title = QtWidgets.QLabel(self.display_name)
            title.setProperty("role", "title")
            header.addWidget(title)
            header.addStretch(1)

            if self.category:
                cat_lbl = QtWidgets.QLabel(self.category)
                cat_lbl.setProperty("role", "muted")
                header.addWidget(cat_lbl)

            ver_lbl = QtWidgets.QLabel(f"v{self.version}")
            ver_lbl.setProperty("role", "badge")
            header.addWidget(ver_lbl)
            self._root_layout.addLayout(header)

            sep = QtWidgets.QFrame()
            sep.setFrameShape(QtWidgets.QFrame.HLine)
            sep.setStyleSheet("color: #383E4A;")
            self._root_layout.addWidget(sep)

        def _build_status_bar(self) -> None:
            bar = QtWidgets.QFrame()
            bar.setObjectName("SonaStatusBar")
            bar_layout = QtWidgets.QHBoxLayout(bar)
            bar_layout.setContentsMargins(8, 5, 8, 5)
            self._status_label = QtWidgets.QLabel("Ready")
            self._status_label.setWordWrap(True)
            self._status_label.setStyleSheet(f"color: {_STATUS_COLORS['info']}; font-size: 11px;")
            bar_layout.addWidget(self._status_label)
            self._root_layout.addWidget(bar)

        def set_status(self, message: str, level: str = "info") -> None:
            color = _STATUS_COLORS.get(level, _STATUS_COLORS["info"])
            self._status_label.setStyleSheet(f"color: {color}; font-size: 11px;")
            self._status_label.setText(message)

        def _restore_geometry(self) -> None:
            geom = self.settings.get("window_geometry")
            if isinstance(geom, dict):
                w = geom.get("width")
                h = geom.get("height")
                x = geom.get("x")
                y = geom.get("y")
                if isinstance(w, int) and isinstance(h, int) and w > 120 and h > 100:
                    self.resize(w, h)
                if isinstance(x, int) and isinstance(y, int):
                    self.move(x, y)

        def save_geometry(self) -> None:
            try:
                self.settings.set(
                    "window_geometry",
                    {
                        "x": int(self.x()),
                        "y": int(self.y()),
                        "width": int(self.width()),
                        "height": int(self.height()),
                    },
                )
            except Exception:
                LOG.exception("Failed to save window geometry for %s", self.tool_name)

        def closeEvent(self, event: Any) -> None:  # noqa: N802
            self.save_geometry()
            super().closeEvent(event)

else:

    class SonaToolDialog:  # pragma: no cover - fallback stub outside Maya/Qt
        """Placeholder raised only if a Qt dialog is instantiated without PySide2/6."""

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            raise RuntimeError("PySide6 or PySide2 is required to display SonaToolDialog.")
