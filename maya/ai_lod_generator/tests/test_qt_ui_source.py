# -*- coding: utf-8 -*-
"""Source-level checks for the Maya PySide6 UI without importing Maya."""

import ast
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
QT_UI = ROOT / "scripts" / "qt_ui.py"
MAIN = ROOT / "scripts" / "main.py"


class QtUISourceTests(unittest.TestCase):
    def test_qt_ui_is_valid_python(self):
        source = QT_UI.read_text(encoding="utf-8")
        ast.parse(source)

    def test_qt_ui_uses_maya_parent_and_qt_tabs(self):
        source = QT_UI.read_text(encoding="utf-8")
        self.assertIn("from .qt_compat import QtCore, QtGui, QtWidgets, wrapInstance", source)
        self.assertIn("omui.MQtUtil.mainWindow()", source)
        self.assertIn("QtWidgets.QTabWidget", source)
        self.assertNotIn("cmds.tabLayout", source)
        self.assertNotIn("cmds.window(", source)

    def test_entry_point_launches_qt_ui(self):
        source = MAIN.read_text(encoding="utf-8")
        self.assertIn("from . import qt_ui", source)
        self.assertIn("return qt_ui.show()", source)


if __name__ == "__main__":
    unittest.main()
