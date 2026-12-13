# -*- coding: utf-8 -*-
"""チェック結果ラベル UI モジュール."""
from __future__ import annotations

from ui.qt_compat import QtCore, QtGui, QtWidgets
from ui.validation_result import STATE_DESIGN, ValidationState


class ValidationResultWidget(QtWidgets.QWidget):
    """QSS を使わず軽量に描画するステータスバッジ."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._text = ""
        self._bg_color = QtGui.QColor("#3A3A3A")
        self._fg_color = QtGui.QColor("#CCCCCC")
        self.setMinimumWidth(72)
        self.setFixedHeight(22)
        self.state = ValidationState.PENDING
        self._set_state(self.state)

    def text(self) -> str:
        """表示中の状態テキストを返す."""
        return self._text

    def _set_state(self, new_state: ValidationState) -> None:
        self.state = new_state
        design = STATE_DESIGN[new_state]
        self._text = design.text
        self._bg_color = QtGui.QColor(design.bg_color)
        self._fg_color = QtGui.QColor(design.font_color)
        self.update()

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        painter = QtGui.QPainter(self)
        rect = self.rect().adjusted(4, 2, -4, -2)
        painter.fillRect(rect, self._bg_color)
        painter.setPen(self._fg_color)
        font = self.font()
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(rect, QtCore.Qt.AlignCenter, self._text)
        painter.end()

