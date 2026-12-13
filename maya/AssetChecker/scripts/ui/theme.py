# -*- coding: utf-8 -*-
"""Lightweight Maya-native palette helpers for Asset Checker.

Avoids heavy root-level QSS (which wraps every child widget in
``QStyleSheetStyle`` and causes sluggish dragging/repainting inside Maya).
Instead, Asset Checker inherits Maya's native Qt style, palette, and font
directly, using only minimal palette helpers for semantic accents.
"""
from __future__ import annotations

from ui.qt_compat import QtCore, QtGui, QtWidgets


# Compact semantic colors that harmonize with Maya's native dark theme.
COLOR_ACCENT_BLUE = "#5285A6"
COLOR_STATUS_INFO_BG = "#2D3C4A"
COLOR_STATUS_READY_BG = "#284135"
COLOR_STATUS_WARN_BG = "#4A2E2E"


def apply_theme(widget: QtWidgets.QWidget) -> None:
    """Keep Maya's native style and palette intact without global QSS."""
    if widget.styleSheet():
        widget.setStyleSheet("")


def set_banner_role(label: QtWidgets.QLabel, role: str = "info") -> None:
    """Style a status banner via QPalette/QFrame without QStyleSheetStyle overhead.

    Args:
        label: Target banner label.
        role: One of ``"info"``, ``"ready"``, ``"warn"``, or ``"muted"``.
    """
    if role == "muted":
        label.setAutoFillBackground(False)
        label.setFrameShape(QtWidgets.QFrame.StyledPanel)
        label.setFrameShadow(QtWidgets.QFrame.Sunken)
        label.setMargin(8)
        palette = label.style().standardPalette() if label.style() else QtGui.QPalette()
        app = QtWidgets.QApplication.instance()
        if app is not None:
            palette = QtGui.QPalette(app.palette())
        palette.setColor(QtGui.QPalette.WindowText, palette.color(QtGui.QPalette.Disabled, QtGui.QPalette.WindowText))
        label.setPalette(palette)
        return

    bg_hex = {
        "ready": COLOR_STATUS_READY_BG,
        "warn": COLOR_STATUS_WARN_BG,
    }.get(role, COLOR_STATUS_INFO_BG)

    app = QtWidgets.QApplication.instance()
    palette = QtGui.QPalette(app.palette()) if app is not None else QtGui.QPalette()
    palette.setColor(QtGui.QPalette.Window, QtGui.QColor(bg_hex))
    palette.setColor(QtGui.QPalette.WindowText, QtGui.QColor("#EEEEEE"))
    label.setPalette(palette)
    label.setAutoFillBackground(True)
    label.setFrameShape(QtWidgets.QFrame.StyledPanel)
    label.setFrameShadow(QtWidgets.QFrame.Plain)
    label.setMargin(8)


def set_accent_button(button: QtWidgets.QPushButton, accent: str | None = None) -> None:
    """Apply a subtle Maya-native QPalette tint to a key action button.

    Args:
        button: Target push button.
        accent: ``"primary"``, ``"success"``, ``"danger"``, ``"warning"``, or ``None`` to reset.
    """
    app = QtWidgets.QApplication.instance()
    palette = QtGui.QPalette(app.palette()) if app is not None else QtGui.QPalette()
    color_map = {
        "primary": ("#40709A", "#FFFFFF"),
        "success": ("#2F6E49", "#FFFFFF"),
        "warning": ("#7A5B24", "#FFF5D6"),
        "danger": ("#7D3434", "#FFEAEA"),
    }
    if accent in color_map:
        bg, fg = color_map[accent]
        palette.setColor(QtGui.QPalette.Button, QtGui.QColor(bg))
        palette.setColor(QtGui.QPalette.ButtonText, QtGui.QColor(fg))
    button.setPalette(palette)


def set_bold(widget: QtWidgets.QWidget, bold: bool) -> None:
    """Toggle bold font weight on a widget without triggering stylesheet repolish."""
    font = widget.font()
    if font.bold() != bold:
        font.setBold(bold)
        widget.setFont(font)


def repolish(widget: QtWidgets.QWidget) -> None:
    """Kept for backwards compatibility; triggers a lightweight update."""
    widget.update()

