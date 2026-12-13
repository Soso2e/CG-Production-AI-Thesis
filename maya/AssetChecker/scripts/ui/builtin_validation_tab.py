# -*- coding: utf-8 -*-
"""全カテゴリの既存チェックを1つのタブにまとめて管理する UI モジュール."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
import time
from typing import TYPE_CHECKING

from ui.qt_compat import QtCore, QtGui, QtWidgets

from framework.contracts import ValidationResult, ValidationState
from framework.reporting import build_markdown_report
from framework.validators import ValidationBase
from ui.asset_validation_row import ValidationRow
from ui.asset_validation_tab_footer import AssetValidationTabFooter, FilterMode
from ui.asset_validation_toolbar import AssetValidationToolbar
from ui.detail_panel import DetailPanel

if TYPE_CHECKING:
    from ui.window import CreateTabRequest


@dataclass
class _CheckEntry:
    """1件の既存チェック項目と所属カテゴリの対応情報."""

    category: str
    validator: ValidationBase
    row: ValidationRow


class _FlowLayout(QtWidgets.QLayout):
    """ウィンドウ幅に応じて子ウィジェットを折り返し配置するレイアウト."""

    def __init__(self, parent: QtWidgets.QWidget | None = None, margin: int = 0, spacing: int = 6) -> None:
        """レイアウトを初期化する.

        Args:
            parent: 親ウィジェット。
            margin: 外側余白(px)。
            spacing: 要素間の間隔(px)。
        """
        super().__init__(parent)
        self._items: list[QtWidgets.QLayoutItem] = []
        self.setContentsMargins(margin, margin, margin, margin)
        self.setSpacing(spacing)

    def __del__(self) -> None:
        item = self.takeAt(0)
        while item is not None:
            item = self.takeAt(0)

    def addItem(self, item: QtWidgets.QLayoutItem) -> None:
        """レイアウトアイテムを追加する."""
        self._items.append(item)

    def count(self) -> int:
        """保持しているアイテム数を返す."""
        return len(self._items)

    def itemAt(self, index: int) -> QtWidgets.QLayoutItem | None:
        """指定位置のアイテムを返す."""
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int) -> QtWidgets.QLayoutItem | None:
        """指定位置のアイテムを取り出して返す."""
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self) -> QtCore.Qt.Orientations:
        """拡張方向を返す."""
        return QtCore.Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        """幅に応じた高さ計算に対応しているかを返す."""
        return True

    def heightForWidth(self, width: int) -> int:
        """指定幅での必要高さを計算する."""
        return self._do_layout(QtCore.QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QtCore.QRect) -> None:
        """レイアウト領域内のアイテム位置を更新する."""
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QtCore.QSize:
        """推奨サイズを返す."""
        return self.minimumSize()

    def minimumSize(self) -> QtCore.QSize:
        """最小サイズを返す."""
        size = QtCore.QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        size += QtCore.QSize(margins.left() + margins.right(), margins.top() + margins.bottom())
        return size

    def _do_layout(self, rect: QtCore.QRect, test_only: bool) -> int:
        margins = self.contentsMargins()
        effective = rect.adjusted(margins.left(), margins.top(), -margins.right(), -margins.bottom())
        x = effective.x()
        y = effective.y()
        line_height = 0
        spacing = self.spacing()

        for item in self._items:
            item_size = item.sizeHint()
            next_x = x + item_size.width() + spacing
            if next_x - spacing > effective.right() + 1 and line_height > 0:
                x = effective.x()
                y = y + line_height + spacing
                next_x = x + item_size.width() + spacing
                line_height = 0

            if not test_only:
                item.setGeometry(QtCore.QRect(QtCore.QPoint(x, y), item_size))

            x = next_x
            line_height = max(line_height, item_size.height())

        return y + line_height - rect.y() + margins.bottom()


class BuiltinValidationTab(QtWidgets.QWidget):
    """全カテゴリの既存チェックを1つのタブに集約した UI."""

    _ALL_CATEGORY = "__ALL__"

    def __init__(
        self,
        tab_requests: list[CreateTabRequest] | None = None,
        parent: QtWidgets.QWidget | None = None,
        log_callback=None,
    ) -> None:
        """既存チェック統合タブを初期化する.

        Args:
            tab_requests: カテゴリごとの検証リクエスト一覧。
            parent: 親ウィジェット。
            log_callback: ログ出力用コールバック。
        """
        super().__init__(parent)
        self._requests = list(tab_requests or [])
        self.log_callback = log_callback
        self._busy = False
        self._selected_category: str = self._ALL_CATEGORY
        self._entries: list[_CheckEntry] = []
        self._category_buttons: dict[str, QtWidgets.QPushButton] = {}
        self._selected_detail_row: int | None = None
        self._build_ui()

    @property
    def rows(self) -> list[ValidationRow]:
        """DetailPanel 互換のための行リストを返す."""
        return [entry.row for entry in self._entries]

    def _build_ui(self) -> None:
        self.h_splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        self.h_splitter.setChildrenCollapsible(False)
        self.h_splitter.setHandleWidth(4)

        self._create_left_panel()
        self._create_right_panel()

        main_layout = QtWidgets.QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.addWidget(self.h_splitter)
        self.h_splitter.setStretchFactor(0, 3)
        self.h_splitter.setStretchFactor(1, 2)
        self.left_widget.setMinimumWidth(460)
        self.detail_panel.setMinimumWidth(280)

    def _create_left_panel(self) -> None:
        self.left_widget = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(self.left_widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.toolbar = AssetValidationToolbar(
            on_search_changed=self._apply_filter,
            on_rerun_problems=self.run_problem_validations,
            on_copy_report=self.copy_report,
            on_reset=self.reset_results,
        )
        layout.addWidget(self.toolbar)

        self._create_category_bar(layout)
        self._create_table(layout)
        self._create_footer(layout)
        self.h_splitter.addWidget(self.left_widget)

    def _create_right_panel(self) -> None:
        self.detail_panel = DetailPanel(self)
        self.h_splitter.addWidget(self.detail_panel)

    def _create_category_bar(self, parent_layout: QtWidgets.QVBoxLayout) -> None:
        """カテゴリ切り替え用のボタンバーを構築する."""
        container = QtWidgets.QWidget()
        bar_layout = _FlowLayout(container, margin=6, spacing=4)

        self._category_group = QtWidgets.QButtonGroup(self)
        self._category_group.setExclusive(True)

        total_count = sum(len(request.validation_list) for request in self._requests)
        all_btn = self._make_category_button(self._ALL_CATEGORY, f"すべて ({total_count})")
        all_btn.setChecked(True)
        bar_layout.addWidget(all_btn)

        for request in self._requests:
            count = len(request.validation_list)
            btn = self._make_category_button(
                request.object_name,
                f"{request.object_name} ({count})",
            )
            bar_layout.addWidget(btn)

        parent_layout.addWidget(container)
        sep = QtWidgets.QFrame()
        sep.setFrameShape(QtWidgets.QFrame.HLine)
        sep.setFrameShadow(QtWidgets.QFrame.Sunken)
        parent_layout.addWidget(sep)
        self._refresh_category_badges()

    def _make_category_button(self, category_key: str, text: str) -> QtWidgets.QPushButton:
        button = QtWidgets.QPushButton(text)
        button.setCheckable(True)
        button.setAutoDefault(False)
        button.setProperty("category_key", category_key)
        button.clicked.connect(lambda _checked=False, key=category_key: self._select_category(key))
        self._category_group.addButton(button)
        self._category_buttons[category_key] = button
        return button

    def _create_table(self, parent_layout: QtWidgets.QVBoxLayout) -> None:
        self.table = QtWidgets.QTableWidget()
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels(["カテゴリ", "項目", "実行", "結果", "詳細"])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(28)
        self.table.setShowGrid(True)
        self.table.setGridStyle(QtCore.Qt.SolidLine)
        self.table.setFrameShape(QtWidgets.QFrame.StyledPanel)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.cellClicked.connect(self._on_row_clicked)

        header = self.table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QtWidgets.QHeaderView.Interactive)
        header.setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
        header.setSectionResizeMode(2, QtWidgets.QHeaderView.Fixed)
        header.setSectionResizeMode(3, QtWidgets.QHeaderView.Fixed)
        header.setSectionResizeMode(4, QtWidgets.QHeaderView.Fixed)
        self.table.setColumnWidth(0, 96)
        self.table.setColumnWidth(2, 78)
        self.table.setColumnWidth(3, 88)
        self.table.setColumnWidth(4, 64)

        parent_layout.addWidget(self.table, 1)
        self._setup_rows()

    def _on_row_clicked(self, row_index: int, _column: int) -> None:
        if 0 <= row_index < len(self._entries):
            if self._entries[row_index].row.result.state != ValidationState.PENDING:
                self._show_detail_panel(row_index)

    def _setup_rows(self) -> None:
        flat_items: list[tuple[str, ValidationBase]] = [
            (request.object_name, validator)
            for request in self._requests
            for validator in request.validation_list
        ]

        self.table.setUpdatesEnabled(False)
        try:
            self.table.clearContents()
            self.table.setRowCount(len(flat_items))
            self._entries.clear()
            self._selected_detail_row = None

            for row_index, (category, validator) in enumerate(flat_items):
                cat_item = QtWidgets.QTableWidgetItem(category)
                cat_item.setFlags(cat_item.flags() & ~QtCore.Qt.ItemIsEditable)
                cat_item.setTextAlignment(QtCore.Qt.AlignCenter)
                self.table.setItem(row_index, 0, cat_item)
                row = ValidationRow(
                    self.table,
                    row_index,
                    validator,
                    run_callback=self._run_validation,
                    detail_callback=self._show_detail_panel,
                    column_offset=1,
                )
                self._entries.append(_CheckEntry(category=category, validator=validator, row=row))
        finally:
            self.table.setUpdatesEnabled(True)

    def _create_footer(self, parent_layout: QtWidgets.QVBoxLayout) -> None:
        self.sub_footer = AssetValidationTabFooter(
            on_filter_changed=self._apply_filter,
            on_validate_all=self.run_all_validations,
        )
        self.sub_footer.validate_all_btn.setMinimumWidth(140)
        parent_layout.addWidget(self.sub_footer)
        self._update_validate_button_label()
        self._update_statistics()

    def _select_category(self, category_key: str) -> None:
        """表示するカテゴリを切り替える."""
        self._selected_category = category_key
        if category_key in self._category_buttons:
            self._category_buttons[category_key].setChecked(True)
        self._update_validate_button_label()
        self._refresh_category_badges()
        self._update_statistics()
        self._apply_filter()

    def _update_validate_button_label(self) -> None:
        if self._selected_category == self._ALL_CATEGORY:
            self.sub_footer.validate_all_btn.setText("全チェック")
            self.sub_footer.validate_all_btn.setToolTip("すべての既存チェックを実行します。")
        else:
            self.sub_footer.validate_all_btn.setText("このカテゴリを実行")
            self.sub_footer.validate_all_btn.setToolTip(
                f"「{self._selected_category}」カテゴリのチェックを実行します。"
            )

    def _scoped_indexes(self) -> list[int]:
        """現在選択中のカテゴリに属する行インデックス一覧を返す."""
        if self._selected_category == self._ALL_CATEGORY:
            return list(range(len(self._entries)))
        return [
            index
            for index, entry in enumerate(self._entries)
            if entry.category == self._selected_category
        ]

    def _run_validation(self, row_index: int) -> None:
        """指定した1項目を実行する."""
        self._run_rows([row_index])

    def _execute_row(self, row_index: int) -> None:
        """1行を実行して結果を UI へ反映する."""
        entry = self._entries[row_index]
        entry.row.status_label._set_state(ValidationState.RUNNING)
        QtWidgets.QApplication.processEvents()

        from framework.facade import execute_validator

        result = execute_validator(entry.validator)
        entry.row.set_result(result)
        if self._busy:
            entry.row.set_busy(True)

        self._refresh_category_badges()
        self._update_statistics()
        self._apply_filter()

        if self.log_callback:
            self.log_callback(
                f"[{result.state.name}] [{entry.category}] {entry.validator.name}: {result.message}"
            )

    def _run_rows(self, row_indexes: Iterable[int]) -> None:
        if self._busy:
            return

        indexes = list(row_indexes)
        if not indexes:
            if self.log_callback:
                self.log_callback("[INFO] 実行対象のチェックはありません。")
            return

        self._set_busy(True)
        from _installer_core.feedback import metrics as feedback_metrics
        from _installer_core.feedback.ui import begin, finish

        record = begin(self, "check", {"check_count": len(indexes)})
        measurements = []
        try:
            for row_index in indexes:
                started = time.monotonic()
                self._execute_row(row_index)
                measurements.append(
                    {
                        "check_id": feedback_metrics.validator_id(self._entries[row_index].validator),
                        "state": self._entries[row_index].row.result.state.name,
                        "duration_ms": round((time.monotonic() - started) * 1000),
                    }
                )
                QtWidgets.QApplication.processEvents()
        except Exception as exc:
            finish(record, "error", feedback_metrics.validation(measurements), exc)
            raise
        finally:
            finish(
                record,
                "error" if any(m["state"] == "ERROR" for m in measurements) else "completed",
                feedback_metrics.validation(measurements),
            )
            self._set_busy(False)
            self._refresh_category_badges()
            self._apply_filter()

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.toolbar.set_busy(busy)
        self.sub_footer.validate_all_btn.setEnabled(not busy)
        for button in self._category_buttons.values():
            button.setEnabled(not busy)
        for entry in self._entries:
            entry.row.set_busy(busy)

    def run_all_validations(self) -> None:
        """表示中カテゴリ（または全体）のすべてのチェックを実行する."""
        self._run_rows(self._scoped_indexes())

    def run_problem_validations(self) -> None:
        """表示中カテゴリ内の要確認・失敗・実行エラー項目だけ再検証する."""
        problem_states = {
            ValidationState.WARNING,
            ValidationState.FAIL,
            ValidationState.ERROR,
        }
        self._run_rows(
            index
            for index in self._scoped_indexes()
            if self._entries[index].row.result.state in problem_states
        )

    def reset_results(self) -> None:
        """表示中カテゴリ（または全体）の結果を未実行へ戻す."""
        if self._busy:
            return
        for index in self._scoped_indexes():
            self._entries[index].row.reset()
        self.detail_panel.reset()
        self._refresh_category_badges()
        self._update_statistics()
        self._apply_filter()
        if self.log_callback:
            scope_label = (
                "全カテゴリ"
                if self._selected_category == self._ALL_CATEGORY
                else self._selected_category
            )
            self.log_callback(f"[INFO] {scope_label} の結果をリセットしました。")

    def copy_report(self) -> None:
        """表示中カテゴリ（または全カテゴリ）の結果を Markdown としてコピーする."""
        if self._selected_category == self._ALL_CATEGORY:
            sections = []
            for request in self._requests:
                entries = [
                    (entry.validator.name, entry.row.result)
                    for entry in self._entries
                    if entry.category == request.object_name
                ]
                sections.append(build_markdown_report(request.object_name, entries))
            report = "\n\n".join(sections)
            scope_label = "既存チェック（全カテゴリ）"
        else:
            entries = [
                (entry.validator.name, entry.row.result)
                for entry in self._entries
                if entry.category == self._selected_category
            ]
            report = build_markdown_report(self._selected_category, entries)
            scope_label = self._selected_category

        QtWidgets.QApplication.clipboard().setText(report)

        original_text = self.toolbar.copy_report_btn.text()
        self.toolbar.copy_report_btn.setText("コピーしました")
        QtCore.QTimer.singleShot(
            1500,
            lambda: self.toolbar.copy_report_btn.setText(original_text),
        )
        if self.log_callback:
            self.log_callback(f"[INFO] {scope_label} のレポートをコピーしました。")

    def _show_detail_panel(self, row_index: int) -> None:
        result = self._entries[row_index].row.result
        self.detail_panel.populate(
            result.state,
            result.message,
            result.details,
            row_index,
            self,
        )
        if self._selected_detail_row is not None and 0 <= self._selected_detail_row < len(self._entries):
            self._entries[self._selected_detail_row].row.set_selected_detail(False)
        self._entries[row_index].row.set_selected_detail(True)
        self._selected_detail_row = row_index

    def _apply_filter(self, _=None) -> None:
        modes = self.sub_footer.selected_filter_modes()
        query = self.toolbar.search_text().casefold()

        for row_index, entry in enumerate(self._entries):
            category_visible = (
                self._selected_category == self._ALL_CATEGORY
                or entry.category == self._selected_category
            )
            state = entry.row.result.state
            state_visible = (
                (
                    state in {ValidationState.PENDING, ValidationState.RUNNING}
                    and FilterMode.PENDING in modes
                )
                or (state == ValidationState.SUCCESS and FilterMode.SUCCESS in modes)
                or (state == ValidationState.WARNING and FilterMode.WARNING in modes)
                or (state == ValidationState.FAIL and FilterMode.FAIL in modes)
                or (state == ValidationState.ERROR and FilterMode.ERROR in modes)
            )
            searchable = " ".join(
                [
                    entry.category,
                    entry.validator.name,
                    entry.validator.tooltip,
                    *getattr(entry.validator, "tags", ()),
                ]
            ).casefold()
            query_visible = not query or query in searchable
            self.table.setRowHidden(
                row_index,
                not (category_visible and state_visible and query_visible),
            )

    def _update_statistics(self) -> None:
        counts = self._count_states(self._scoped_indexes())
        self.sub_footer.update_statistics(
            counts[ValidationState.PENDING],
            counts[ValidationState.SUCCESS],
            counts[ValidationState.WARNING],
            counts[ValidationState.FAIL],
            counts[ValidationState.ERROR],
        )

    def _count_states(self, indexes: Iterable[int]) -> dict[ValidationState, int]:
        counts = {
            ValidationState.PENDING: 0,
            ValidationState.SUCCESS: 0,
            ValidationState.WARNING: 0,
            ValidationState.FAIL: 0,
            ValidationState.ERROR: 0,
        }
        for index in indexes:
            state = self._entries[index].row.result.state
            if state == ValidationState.RUNNING:
                state = ValidationState.PENDING
            counts[state] = counts.get(state, 0) + 1
        return counts

    def _refresh_category_badges(self) -> None:
        """各カテゴリボタンのラベル・パレット・ツールチップを軽量に更新する."""
        app = QtWidgets.QApplication.instance()
        base_palette = QtGui.QPalette(app.palette()) if app is not None else self.palette()

        for key, button in self._category_buttons.items():
            if key == self._ALL_CATEGORY:
                indexes = list(range(len(self._entries)))
                label = f"すべて ({len(indexes)})"
            else:
                indexes = [i for i, entry in enumerate(self._entries) if entry.category == key]
                label = f"{key} ({len(indexes)})"

            counts = self._count_states(indexes)
            fail_or_error = counts[ValidationState.FAIL] + counts[ValidationState.ERROR]
            warnings = counts[ValidationState.WARNING]
            success = counts[ValidationState.SUCCESS]

            if fail_or_error > 0:
                button.setText(f"{label} [{fail_or_error}]")
            elif warnings > 0:
                button.setText(f"{label} [{warnings}]")
            else:
                button.setText(label)

            button.setToolTip(
                f"未実行 {counts[ValidationState.PENDING]} / "
                f"成功 {success} / "
                f"要確認 {warnings} / "
                f"失敗 {counts[ValidationState.FAIL]} / "
                f"エラー {counts[ValidationState.ERROR]}"
            )
            self._apply_category_button_palette(
                button, base_palette, key == self._selected_category, fail_or_error, warnings, success, len(indexes)
            )

    @staticmethod
    def _apply_category_button_palette(
        button: QtWidgets.QPushButton,
        base_palette: QtGui.QPalette,
        is_selected: bool,
        fail_or_error: int,
        warnings: int,
        success: int,
        total: int,
    ) -> None:
        palette = QtGui.QPalette(base_palette)
        if is_selected:
            palette.setColor(QtGui.QPalette.Button, QtGui.QColor("#40709A"))
            palette.setColor(QtGui.QPalette.ButtonText, QtGui.QColor("#FFFFFF"))
        elif fail_or_error > 0:
            palette.setColor(QtGui.QPalette.ButtonText, QtGui.QColor("#F1948A"))
        elif warnings > 0:
            palette.setColor(QtGui.QPalette.ButtonText, QtGui.QColor("#F7DC6F"))
        elif total > 0 and success == total:
            palette.setColor(QtGui.QPalette.ButtonText, QtGui.QColor("#82E0AA"))
        button.setPalette(palette)
        font = button.font()
        if font.bold() != is_selected:
            font.setBold(is_selected)
            button.setFont(font)
