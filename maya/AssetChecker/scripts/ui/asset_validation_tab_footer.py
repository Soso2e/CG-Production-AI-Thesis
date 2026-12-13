# -*- coding: utf-8 -*-
"""AssetValidationTabFooter モジュール."""

from dataclasses import dataclass
from enum import Enum, auto
from typing import Callable, Final, Set

from ui.qt_compat import QtCore, QtWidgets

from ui.theme import set_accent_button, set_bold


class FilterMode(Enum):
    """フィルタモードの列挙型."""

    SUCCESS = auto()
    WARNING = auto()
    FAIL = auto()
    ERROR = auto()
    PENDING = auto()


@dataclass(frozen=True, slots=True)
class FilterModeDesign:
    """各フィルタモードの UI 表示設定."""

    label: str


FILTER_MODE_DESIGN: Final[dict[FilterMode, FilterModeDesign]] = {
    FilterMode.SUCCESS: FilterModeDesign(label="成功"),
    FilterMode.WARNING: FilterModeDesign(label="要確認"),
    FilterMode.FAIL: FilterModeDesign(label="失敗"),
    FilterMode.ERROR: FilterModeDesign(label="実行エラー"),
    FilterMode.PENDING: FilterModeDesign(label="未実行"),
}


class AssetValidationTabFooter(QtWidgets.QWidget):
    """検証結果の統計・フィルタ・全チェックを2段で見やすく管理するフッター."""

    filter_changed = QtCore.Signal()

    def __init__(
        self,
        on_filter_changed: Callable[[int], None],
        on_validate_all: Callable[[], None],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._build_ui(on_filter_changed, on_validate_all)

    def _build_ui(
        self,
        on_filter_changed: Callable[[int], None],
        on_validate_all: Callable[[], None],
    ) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(6, 4, 6, 6)
        root.setSpacing(4)

        sep = QtWidgets.QFrame()
        sep.setFrameShape(QtWidgets.QFrame.HLine)
        sep.setFrameShadow(QtWidgets.QFrame.Sunken)
        root.addWidget(sep)

        # Row 1: status filters + quick "problems only" toggle
        filter_row = self._create_filter_section(on_filter_changed)
        filter_row.addStretch(1)
        filter_row.addWidget(self._create_problems_only_button(on_filter_changed))
        root.addLayout(filter_row)

        # Row 2: summary counts + primary validate-all button
        bottom_row = QtWidgets.QHBoxLayout()
        bottom_row.setContentsMargins(0, 0, 0, 0)
        bottom_row.setSpacing(8)
        bottom_row.addWidget(self._create_statistics_label(), 1)
        bottom_row.addWidget(self._create_validate_all_button(on_validate_all))
        root.addLayout(bottom_row)

    def _create_statistics_label(self) -> QtWidgets.QLabel:
        self.stats_label = QtWidgets.QLabel()
        self.update_statistics(0, 0, 0, 0, 0)
        return self.stats_label

    def _create_problems_only_button(
        self,
        on_filter_changed: Callable[[int], None],
    ) -> QtWidgets.QPushButton:
        """要確認・失敗・実行エラーのみに絞り込むクイック切替ボタンを作る."""
        btn = QtWidgets.QPushButton("問題のみ表示")
        btn.setCheckable(True)
        btn.setAutoDefault(False)
        btn.setToolTip("要確認・失敗・実行エラーだけを表示します。")
        btn.toggled.connect(lambda checked: self._toggle_problems_only(checked, on_filter_changed))
        self.problems_only_btn = btn
        return btn

    def _toggle_problems_only(
        self,
        checked: bool,
        on_filter_changed: Callable[[int], None],
    ) -> None:
        set_accent_button(self.problems_only_btn, "danger" if checked else None)
        set_bold(self.problems_only_btn, checked)
        problem_modes = {FilterMode.WARNING, FilterMode.FAIL, FilterMode.ERROR}
        for mode, chk in self._mode_checkboxes.items():
            chk.blockSignals(True)
            chk.setChecked((mode in problem_modes) if checked else True)
            chk.blockSignals(False)
        on_filter_changed(0)
        self.filter_changed.emit()

    def _create_filter_section(
        self,
        on_filter_changed: Callable[[int], None],
    ) -> QtWidgets.QHBoxLayout:
        layout = QtWidgets.QHBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        lbl = QtWidgets.QLabel("表示フィルタ:")
        layout.addWidget(lbl)

        self._mode_checkboxes = {}
        for mode in [
            FilterMode.PENDING,
            FilterMode.SUCCESS,
            FilterMode.WARNING,
            FilterMode.FAIL,
            FilterMode.ERROR,
        ]:
            layout.addWidget(self._create_filter_checkbox(mode, on_filter_changed))
        return layout

    def _create_filter_checkbox(
        self,
        mode: FilterMode,
        on_filter_changed: Callable[[int], None],
    ) -> QtWidgets.QCheckBox:
        chk = QtWidgets.QCheckBox(FILTER_MODE_DESIGN[mode].label)
        chk.setChecked(True)
        chk.setSizePolicy(QtWidgets.QSizePolicy.Minimum, QtWidgets.QSizePolicy.Fixed)
        chk.stateChanged.connect(lambda _: on_filter_changed(0))
        chk.stateChanged.connect(self.filter_changed)
        self._mode_checkboxes[mode] = chk
        return chk

    def _create_validate_all_button(
        self,
        on_validate_all: Callable[[], None],
    ) -> QtWidgets.QPushButton:
        btn = QtWidgets.QPushButton("全チェック実行")
        btn.setAutoDefault(False)
        set_accent_button(btn, "primary")
        set_bold(btn, True)
        btn.setMinimumWidth(120)
        btn.setMinimumHeight(28)
        btn.clicked.connect(on_validate_all)
        self.validate_all_btn = btn
        return btn

    def update_statistics(
        self,
        pending: int,
        success: int,
        warnings: int,
        failed: int,
        errors: int,
    ) -> None:
        """統計情報ラベルを更新する."""
        self.stats_label.setText(
            f"未実行 {pending} | 成功 {success} | "
            f"要確認 {warnings} | 失敗 {failed} | 実行エラー {errors}"
        )

    def selected_filter_modes(self) -> Set[FilterMode]:
        """現在選択中のフィルタモードを返す."""
        return {m for m, chk in self._mode_checkboxes.items() if chk.isChecked()}

