# -*- coding: utf-8 -*-
"""PySide6 / PySide2 compatibility shim for AI LOD Generator UI."""
try:
    from PySide6 import QtCore, QtGui, QtWidgets
    try:
        from shiboken6 import wrapInstance
    except ImportError:
        wrapInstance = None
except ImportError:
    from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore[no-redef]
    try:
        from shiboken2 import wrapInstance  # type: ignore[no-redef]
    except ImportError:
        wrapInstance = None

__all__ = ["QtCore", "QtGui", "QtWidgets", "wrapInstance"]
