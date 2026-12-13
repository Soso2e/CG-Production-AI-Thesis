# -*- coding: utf-8 -*-
"""AssetValidationTab モジュール."""

from __future__ import annotations

from collections.abc import Iterable

from ui.qt_compat import QtCore, QtWidgets

from framework.contracts import ValidationResult, ValidationState
from framework.reporting import build_markdown_report
from framework.validators import Detail, ValidationBase
from ui.asset_validation_row import ValidationRow
from ui.asset_validation_tab_footer import AssetValidationTabFooter, FilterMode
from ui.asset_validation_toolbar import AssetValidationToolbar
from ui.detail_panel import DetailPanel


class AssetValidationTab(QtWidgets.QWidget):
    """1カテゴリ分の検証項目と結果を管理する."""

    def __init__(
        self,
        validators: list[ValidationBase] | None = None,
        category_name: str = "Validation",
        parent=None,
        log_callback=None,
        pending_first_runs: dict[str, str] | None = None,
    ) -> None:
        super().__init__(parent)
        self.validators = validators or []
        self.category_name = category_name
        self.rows: list[ValidationRow] = []
        self.log_callback = log_callback
        self._pending_first_runs = pending_first_runs
        self._busy = False
        self._selected_detail_row: int | None = None
        self._build_ui()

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
        self.left_widget.setMinimumWidth(440)
        self.detail_panel.setMinimumWidth(340)
        self.h_splitter.setSizes([560, 440])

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
        self._create_table(layout)
        self._create_footer(layout)
        self.h_splitter.addWidget(self.left_widget)

    def _create_right_panel(self) -> None:
        self.detail_panel = DetailPanel(self)
        self.h_splitter.addWidget(self.detail_panel)

    def _create_footer(self, layout: QtWidgets.QVBoxLayout) -> None:
        self.sub_footer = AssetValidationTabFooter(
            on_filter_changed=self._apply_filter,
            on_validate_all=self.run_all_validations,
        )
        layout.addWidget(self.sub_footer)
        self._update_statistics()

    def _create_table(self, layout: QtWidgets.QVBoxLayout) -> None:
        self.table = QtWidgets.QTableWidget()
        self.table.setColumnCount(4)
        self.table.setHorizontalHeaderLabels(["項目", "実行", "結果", "詳細"])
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
        header.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        header.setSectionResizeMode(1, QtWidgets.QHeaderView.Fixed)
        header.setSectionResizeMode(2, QtWidgets.QHeaderView.Fixed)
        header.setSectionResizeMode(3, QtWidgets.QHeaderView.Fixed)
        self.table.setColumnWidth(1, 78)
        self.table.setColumnWidth(2, 88)
        self.table.setColumnWidth(3, 64)

        layout.addWidget(self.table, 1)
        self._setup_rows(self.validators)

    def _on_row_clicked(self, row_index: int, _column: int) -> None:
        if 0 <= row_index < len(self.rows):
            if self.rows[row_index].result.state != ValidationState.PENDING:
                self._show_detail_panel(row_index)

    def _setup_rows(self, validators: list[ValidationBase]) -> None:
        self.table.setUpdatesEnabled(False)
        try:
            self.table.clearContents()
            self.table.setRowCount(len(validators))
            self.rows.clear()
            self._selected_detail_row = None

            for index, validator in enumerate(validators):
                self.rows.append(
                    ValidationRow(
                        self.table,
                        index,
                        validator,
                        run_callback=self._run_validation,
                        detail_callback=self._show_detail_panel,
                    )
                )
        finally:
            self.table.setUpdatesEnabled(True)

    def _run_validation(self, row_index: int) -> None:
        """指定した1項目を安全に実行する."""
        self._run_rows([row_index])

    def _execute_row(self, row_index: int) -> None:
        """1行を実行して結果を UI へ反映する."""
        row = self.rows[row_index]
        validator = self.validators[row_index]
        row.status_label._set_state(ValidationState.RUNNING)
        QtWidgets.QApplication.processEvents()

        from framework.facade import execute_validator
        result = execute_validator(validator)

        row.set_result(result)
        if self._busy:
            row.set_busy(True)
        self._update_statistics()
        self._apply_filter()

        if self.log_callback:
            self.log_callback(
                f"[{result.state.name}] {validator.name}: {result.message}"
            )

    def _run_rows(self, row_indexes: Iterable[int]) -> None:
        if self._busy:
            return

        indexes = list(row_indexes)
        if not indexes:
            if self.log_callback:
                self.log_callback("[INFO] 再チェック対象はありません。")
            return

        self._set_busy(True)
        import time
        from _installer_core.feedback import metrics as feedback_metrics
        from _installer_core.feedback.ui import begin, finish, prompt_review
        first_run_ids = []
        parent_run_id = ""
        if self._pending_first_runs:
            for row_index in indexes:
                validator = self.validators[row_index]
                vid = str(getattr(validator, "validator_id", getattr(validator, "item_id", "")) or "")
                if vid and vid in self._pending_first_runs:
                    first_run_ids.append(vid)
                    if not parent_run_id:
                        parent_run_id = str(self._pending_first_runs[vid] or "")
        record = begin(self, "check", {"check_count": len(indexes)}, parent_run_id=parent_run_id)
        measurements = []
        try:
            for row_index in indexes:
                started = time.monotonic()
                self._execute_row(row_index)
                measurements.append({"check_id": feedback_metrics.validator_id(self.validators[row_index]),
                                     "state": self.rows[row_index].result.state.name,
                                     "detail_count": len(self.rows[row_index].result.details),
                                     "duration_ms": round((time.monotonic() - started) * 1000)})
                QtWidgets.QApplication.processEvents()
        except Exception as exc:
            finish(record, "error", feedback_metrics.validation(measurements), exc)
            raise
        finally:
            finish(record, "error" if any(r["state"] == "ERROR" for r in measurements) else "completed",
                   feedback_metrics.validation(measurements))
            self._set_busy(False)
            self._apply_filter()
        if first_run_ids:
            for vid in first_run_ids:
                self._pending_first_runs.pop(vid, None)
            prompt_review(self, run_id=getattr(record, "id", None))

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.toolbar.set_busy(busy)
        self.sub_footer.validate_all_btn.setEnabled(not busy)
        for row in self.rows:
            row.set_busy(busy)

    def run_all_validations(self) -> None:
        """現在のカテゴリをすべて検証する."""
        self._run_rows(range(len(self.rows)))

    def run_problem_validations(self) -> None:
        """要確認・失敗・実行エラーだけ再検証する."""
        problem_states = {
            ValidationState.WARNING,
            ValidationState.FAIL,
            ValidationState.ERROR,
        }
        self._run_rows(
            index
            for index, row in enumerate(self.rows)
            if row.result.state in problem_states
        )

    def reset_results(self) -> None:
        """現在のカテゴリの結果を未実行へ戻す."""
        if self._busy:
            return
        for row in self.rows:
            row.reset()
        self.detail_panel.reset()
        self._update_statistics()
        self._apply_filter()
        if self.log_callback:
            self.log_callback(f"[INFO] {self.category_name} の結果をリセットしました。")

    def copy_report(self) -> None:
        """現在のカテゴリ結果を Markdown としてクリップボードへコピーする."""
        entries = [
            (validator.name, row.result)
            for validator, row in zip(self.validators, self.rows)
        ]
        report = build_markdown_report(self.category_name, entries)
        QtWidgets.QApplication.clipboard().setText(report)

        original_text = self.toolbar.copy_report_btn.text()
        self.toolbar.copy_report_btn.setText("コピーしました")
        QtCore.QTimer.singleShot(
            1500,
            lambda: self.toolbar.copy_report_btn.setText(original_text),
        )
        if self.log_callback:
            self.log_callback(f"[INFO] {self.category_name} のレポートをコピーしました。")

    def _show_detail_panel(self, row_index: int) -> None:
        result = self.rows[row_index].result
        self.detail_panel.populate(
            result.state,
            result.message,
            result.details,
            row_index,
            self,
        )
        if self._selected_detail_row is not None and 0 <= self._selected_detail_row < len(self.rows):
            self.rows[self._selected_detail_row].set_selected_detail(False)
        self.rows[row_index].set_selected_detail(True)
        self._selected_detail_row = row_index

    def _apply_filter(self, _=None) -> None:
        modes = self.sub_footer.selected_filter_modes()
        query = self.toolbar.search_text().casefold()

        for row_index, row in enumerate(self.rows):
            state = row.result.state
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

            validator = self.validators[row_index]
            searchable = " ".join(
                [
                    validator.name,
                    validator.tooltip,
                    *getattr(validator, "tags", ()),
                ]
            ).casefold()
            query_visible = not query or query in searchable
            self.table.setRowHidden(row_index, not (state_visible and query_visible))

    def _update_statistics(self) -> None:
        counts = {
            ValidationState.PENDING: 0,
            ValidationState.SUCCESS: 0,
            ValidationState.WARNING: 0,
            ValidationState.FAIL: 0,
            ValidationState.ERROR: 0,
        }
        for row in self.rows:
            state = row.result.state
            if state == ValidationState.RUNNING:
                state = ValidationState.PENDING
            counts[state] = counts.get(state, 0) + 1

        self.sub_footer.update_statistics(
            counts[ValidationState.PENDING],
            counts[ValidationState.SUCCESS],
            counts[ValidationState.WARNING],
            counts[ValidationState.FAIL],
            counts[ValidationState.ERROR],
        )
