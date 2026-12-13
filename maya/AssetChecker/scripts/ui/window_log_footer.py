# -*- coding: utf-8 -*-
"""ウィンドウ全体のログ表示フッター."""

from datetime import datetime
from typing import Optional
from ui.qt_compat import QtCore, QtGui, QtWidgets


class WindowLogFooter(QtWidgets.QWidget):
    """全タブ共通のスリムなログ表示フッター."""

    append_requested = QtCore.Signal(str, bool)

    def __init__(
        self,
        parent: Optional[QtWidgets.QWidget] = None,
        log_max_lines: int = 1000,
        log_height: int = 120,
    ) -> None:
        super().__init__(parent)
        self._log_max_lines = log_max_lines
        self._log_height = log_height
        self._build_ui()
        self.append_requested.connect(self._append_log_ui, QtCore.Qt.QueuedConnection)

    def _build_ui(self) -> None:
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Preferred)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(8, 2, 8, 4)
        layout.setSpacing(6)

        self.toggle_widget = self._create_toggle_widget()
        self.log_edit = self._create_log_edit()
        self.button_widget, self.export_btn, self.clear_btn = self._create_button_widget()

        layout.addWidget(self.toggle_widget)
        layout.addWidget(self.log_edit, 1)
        layout.addWidget(self.button_widget)

        self.set_log_visible(False)

    def _create_toggle_widget(self) -> QtWidgets.QWidget:
        widget = QtWidgets.QWidget()
        widget.setFixedHeight(28)

        layout = QtWidgets.QHBoxLayout(widget)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(10)

        self.log_toggle_chk = QtWidgets.QCheckBox("実行ログを表示")
        self.log_toggle_chk.setChecked(False)
        self.log_toggle_chk.stateChanged.connect(
            lambda _: self.set_log_visible(self.log_toggle_chk.isChecked())
        )
        layout.addWidget(self.log_toggle_chk)
        layout.addStretch()
        return widget

    def _create_log_edit(self) -> QtWidgets.QPlainTextEdit:
        edit = QtWidgets.QPlainTextEdit()
        edit.setReadOnly(True)
        edit.setLineWrapMode(QtWidgets.QPlainTextEdit.NoWrap)
        edit.setMinimumHeight(80)
        edit.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)

        fixed_font = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.FixedFont)
        fixed_font.setPointSizeF(self.font().pointSizeF())
        edit.setFont(fixed_font)
        edit.document().setMaximumBlockCount(max(0, int(self._log_max_lines)))
        return edit

    def _create_button_widget(self) -> tuple[QtWidgets.QWidget, QtWidgets.QPushButton, QtWidgets.QPushButton]:
        widget = QtWidgets.QWidget()
        widget.setFixedHeight(32)

        layout = QtWidgets.QHBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addStretch()

        export_btn = QtWidgets.QPushButton("TXT出力")
        export_btn.setMinimumWidth(88)
        export_btn.clicked.connect(self._export_log)
        layout.addWidget(export_btn)

        clear_btn = QtWidgets.QPushButton("クリア")
        clear_btn.setMinimumWidth(78)
        clear_btn.clicked.connect(self.clear_log)
        layout.addWidget(clear_btn)

        return widget, export_btn, clear_btn

    def append_log(self, text: str, *, newline: bool = True) -> None:
        if not text:
            return
        self.append_requested.emit(str(text), bool(newline))

    @QtCore.Slot(str, bool)
    def _append_log_ui(self, text: str, newline: bool) -> None:
        cursor = self.log_edit.textCursor()
        cursor.movePosition(QtGui.QTextCursor.End)
        cursor.insertText(text + ("\n" if newline else ""))
        self.log_edit.moveCursor(QtGui.QTextCursor.End)

    def clear_log(self) -> None:
        self.log_edit.clear()

    def set_log_visible(self, visible: bool) -> None:
        self.log_edit.setVisible(visible)
        self.button_widget.setVisible(visible)
        self.export_btn.setVisible(visible)
        self.clear_btn.setVisible(visible)
        self.toggle_widget.setVisible(True)
        self.setMaximumHeight(16777215 if visible else 34)

    def _export_log(self) -> None:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M")
        default_filename = f"AssetValidationLog_{timestamp}.txt"

        file_path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "ログを保存",
            default_filename,
            "Text Files (*.txt);;All Files (*)",
        )
        if file_path:
            try:
                with open(file_path, "w", encoding="utf-8") as f:
                    f.write(self.log_edit.toPlainText())
            except Exception as e:
                QtWidgets.QMessageBox.critical(
                    self,
                    "保存エラー",
                    f"ログの保存に失敗しました:\n{str(e)}",
                )
