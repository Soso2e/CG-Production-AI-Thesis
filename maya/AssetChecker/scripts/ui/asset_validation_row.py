# -*- coding: utf-8 -*-
"""ValidationRow: テーブル1行分の軽量 UI 要素."""

from __future__ import annotations

from ui.qt_compat import QtCore, QtWidgets

from framework.contracts import ValidationResult, ValidationState
from framework.validators import ValidationBase
from ui.theme import set_bold
from ui.validation_result_label import ValidationResultWidget


class ValidationRow:
    """バリデーション名・実行・結果・詳細を1行として管理する."""

    def __init__(
        self,
        table: QtWidgets.QTableWidget,
        row_index: int,
        validator: ValidationBase,
        run_callback,
        detail_callback,
        column_offset: int = 0,
    ) -> None:
        """ValidationRow を初期化する.

        Args:
            table: 行を追加するテーブルウィジェット。
            row_index: 対象の行インデックス。
            validator: 対象のバリデータインスタンス。
            run_callback: 実行ボタン押下時のコールバック。
            detail_callback: 詳細ボタン押下時のコールバック。
            column_offset: 列インデックスの開始オフセット。
        """
        self.result = ValidationResult(ValidationState.PENDING, "未実行")
        self.name = validator.name
        self.validator = validator
        self._column_offset = column_offset

        self._create_name_cell(table, row_index, validator)
        self._create_execute_button(table, row_index, run_callback)
        self._create_status_cell(table, row_index)
        self._create_detail_button(table, row_index, detail_callback)

    def _create_name_cell(
        self,
        table: QtWidgets.QTableWidget,
        row_index: int,
        validator: ValidationBase,
    ) -> None:
        item = QtWidgets.QTableWidgetItem(validator.name)
        item.setFlags(item.flags() & ~QtCore.Qt.ItemIsEditable)
        tooltip_parts = [validator.tooltip] if validator.tooltip else []
        tags = getattr(validator, "tags", ())
        if tags:
            tooltip_parts.append("タグ: " + ", ".join(tags))
        item.setToolTip("\n".join(tooltip_parts))
        self.name_item = item
        table.setItem(row_index, self._column_offset, item)

    def _create_execute_button(
        self,
        table: QtWidgets.QTableWidget,
        row_index: int,
        execute_callback,
    ) -> None:
        self.execute_button = QtWidgets.QPushButton("チェック")
        self.execute_button.setAutoDefault(False)
        self.execute_button.clicked.connect(lambda: execute_callback(row_index))
        table.setCellWidget(row_index, self._column_offset + 1, self.execute_button)

    def _create_status_cell(
        self,
        table: QtWidgets.QTableWidget,
        row_index: int,
    ) -> None:
        self.status_label = ValidationResultWidget()
        self.status_label._set_state(ValidationState.PENDING)
        table.setCellWidget(row_index, self._column_offset + 2, self.status_label)

    def _create_detail_button(
        self,
        table: QtWidgets.QTableWidget,
        row_index: int,
        detail_callback,
    ) -> None:
        self.detail_button = QtWidgets.QPushButton("詳細")
        self.detail_button.setAutoDefault(False)
        self.detail_button.clicked.connect(lambda: detail_callback(row_index))
        self.detail_button.setEnabled(False)
        table.setCellWidget(row_index, self._column_offset + 3, self.detail_button)

    def set_selected_detail(self, selected: bool) -> None:
        set_bold(self.detail_button, selected)

    def set_result(self, result: ValidationResult) -> None:
        """結果を行の UI に反映する."""
        self.result = result
        self.status_label._set_state(result.state)
        self.status_label.setToolTip(result.message)
        self.detail_button.setEnabled(True)

    def reset(self) -> None:
        """未実行状態へ戻す."""
        self.result = ValidationResult(ValidationState.PENDING, "未実行")
        self.status_label._set_state(ValidationState.PENDING)
        self.status_label.setToolTip("")
        self.detail_button.setEnabled(False)
        self.set_selected_detail(False)

    def set_busy(self, busy: bool) -> None:
        """実行中の行操作を切り替える."""
        self.execute_button.setEnabled(not busy)
        self.detail_button.setEnabled(not busy and self.result.state != ValidationState.PENDING)

