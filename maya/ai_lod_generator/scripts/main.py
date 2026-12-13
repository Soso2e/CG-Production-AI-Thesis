# -*- coding: utf-8 -*-
"""AI LOD Generator entry point."""

from __future__ import annotations


def run():
    """Maya内でAI LOD Generator UIを表示する。"""
    try:
        import maya.cmds  # noqa: F401
    except ImportError as exc:
        raise RuntimeError("AI LOD Generator must be run inside Maya.") from exc

    try:
        from .qt_compat import QtWidgets
    except ImportError as exc:
        raise RuntimeError(
            "AI LOD Generator requires PySide6 (Maya 2025+) or PySide2 (Maya 2017-2024)."
        ) from exc

    from . import phase2_patch
    from . import phase2_runtime
    from . import phase3_patch
    from . import provider_patch
    from . import qt_ui
    from . import ux_patch

    provider_patch.install(qt_ui)
    phase2_patch.install(qt_ui)
    phase2_runtime.install(qt_ui)
    phase3_patch.install(qt_ui)
    ux_patch.install(qt_ui)

    # Module reload後も古いC++ Widgetを残さない。
    application = QtWidgets.QApplication.instance()
    if application:
        for widget in application.topLevelWidgets():
            if widget.objectName() == qt_ui.WINDOW_OBJECT_NAME:
                widget.close()
                widget.deleteLater()

    return qt_ui.show()
