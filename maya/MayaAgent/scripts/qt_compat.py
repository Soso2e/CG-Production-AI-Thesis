# -*- coding: utf-8 -*-
"""PySide6 / PySide2 and Maya dockable widget compatibility layer.

Author: Sona
"""
from __future__ import annotations

from typing import Any, Callable, Optional

QT_BINDING = "none"
HAS_QT = False
QtCore: Any = None
QtGui: Any = None
QtWidgets: Any = None
Signal: Any = None
Slot: Any = None
wrapInstance: Optional[Callable[..., Any]] = None
isValid: Optional[Callable[[Any], bool]] = None

try:
    from PySide6 import QtCore, QtGui, QtWidgets  # type: ignore

    Signal = QtCore.Signal
    Slot = QtCore.Slot
    QT_BINDING = "PySide6"
    HAS_QT = True
    try:
        import shiboken6  # type: ignore
    except ImportError:
        pass
    else:
        wrapInstance = getattr(shiboken6, "wrapInstance", None)
        isValid = getattr(shiboken6, "isValid", None)
except ImportError:
    try:
        from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore

        Signal = QtCore.Signal
        Slot = QtCore.Slot
        QT_BINDING = "PySide2"
        HAS_QT = True
        try:
            import shiboken2  # type: ignore
        except ImportError:
            pass
        else:
            wrapInstance = getattr(shiboken2, "wrapInstance", None)
            isValid = getattr(shiboken2, "isValid", None)
    except ImportError:
        pass

try:
    from maya.app.general.mayaMixin import MayaQWidgetDockableMixin as MayaDockableMixin  # type: ignore
except ImportError:

    class MayaDockableMixin:  # type: ignore[no-redef]
        """Fallback mixin when running outside Autodesk Maya."""

        def show(self, *args: Any, dockable: bool = False, **kwargs: Any) -> Any:
            """Show widget without Maya dockable arguments outside Maya.

            Args:
                *args: Positional arguments forwarded to QWidget.show.
                dockable: Ignored outside Maya.
                **kwargs: Keyword arguments ignored outside Maya.

            Returns:
                Result of super().show().
            """
            del dockable, kwargs
            return super().show(*args)


def exec_dialog(dialog: Any) -> int:
    """Execute a QDialog modally across PySide6 and PySide2.

    Args:
        dialog: QDialog instance to execute.

    Returns:
        Dialog execution result code.
    """
    exec_fn = getattr(dialog, "exec", None) or getattr(dialog, "exec_")
    return int(exec_fn())


def make_four_digit_validator(parent: Optional[Any] = None) -> Any:
    """Create a validator accepting up to 4 ASCII digits.

    Args:
        parent: Optional QObject parent.

    Returns:
        QRegularExpressionValidator or QRegExpValidator instance.
    """
    if hasattr(QtCore, "QRegularExpression") and hasattr(QtGui, "QRegularExpressionValidator"):
        regex = QtCore.QRegularExpression(r"^[0-9]{0,4}$")
        return QtGui.QRegularExpressionValidator(regex, parent)
    regex = QtCore.QRegExp(r"^[0-9]{0,4}$")
    return QtGui.QRegExpValidator(regex, parent)


def get_maya_main_window() -> Optional[Any]:
    """Return Maya's main QWidget when running inside Maya.

    Returns:
        Maya main QWidget or None if unavailable.
    """
    if not HAS_QT or wrapInstance is None:
        return None
    try:
        import maya.OpenMayaUI as omui  # type: ignore

        ptr = omui.MQtUtil.mainWindow()
        return wrapInstance(int(ptr), QtWidgets.QWidget) if ptr else None
    except Exception:
        return None


def get_maya_selection() -> list[str]:
    """Query currently selected DAG/DG nodes from Maya if available.

    Returns:
        List of selected Maya node names, or empty list outside Maya.
    """
    try:
        from maya import cmds  # type: ignore

        return list(cmds.ls(selection=True, long=True) or [])
    except Exception:
        return []


def register_selection_changed_job(callback: Callable[[], None]) -> Optional[int]:
    """Register a protected Maya SelectionChanged scriptJob when running in Maya.

    Args:
        callback: Callable invoked when Maya's active selection changes.

    Returns:
        scriptJob ID when registered, or None outside Maya.
    """
    try:
        from maya import cmds  # type: ignore

        return int(cmds.scriptJob(event=["SelectionChanged", callback], protected=True))
    except Exception:
        return None


def kill_script_job(job_id: Optional[int]) -> None:
    """Terminate a previously registered Maya scriptJob safely.

    Args:
        job_id: scriptJob ID to terminate, or None.
    """
    if job_id is None:
        return
    try:
        from maya import cmds  # type: ignore

        cmds.scriptJob(kill=job_id, force=True)
    except Exception:
        pass


def delete_workspace_control(control_name: str) -> bool:
    """Delete an existing Maya workspaceControl if present.

    Args:
        control_name: Name of the Maya workspaceControl to remove.

    Returns:
        True if an existing workspaceControl was deleted, False otherwise.
    """
    if not control_name:
        return False
    try:
        from maya import cmds  # type: ignore

        if cmds.workspaceControl(control_name, query=True, exists=True):
            cmds.deleteUI(control_name, control=True)
            return True
    except Exception:
        pass
    return False
