# -*- coding: utf-8 -*-
"""Compatibility entry point for the PySide6 tabbed UI."""

from __future__ import annotations

from .qt_ui import AILODWindow, TOOL_VERSION, show

LODGeneratorWindow = AILODWindow

__all__ = ["AILODWindow", "LODGeneratorWindow", "TOOL_VERSION", "show"]
