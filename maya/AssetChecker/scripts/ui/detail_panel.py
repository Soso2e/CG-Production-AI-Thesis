# -*- coding: utf-8 -*-
"""検証結果の詳細・選択・安全な自動修正を提供するパネル."""

from __future__ import annotations

from typing import Optional

from ui.qt_compat import QtCore, QtGui, QtWidgets

from framework.contracts import ValidationState
from framework.validators import Detail
from ui.theme import set_accent_button, set_banner_role, set_bold


def _short_asset_name(asset: str) -> str:
    text = str(asset or "").strip()
    if not text:
        return "シーン / 一般"
    return text.rsplit("|", 1)[-1] or text


class DetailPanel(QtWidgets.QWidget):
    """選択中バリデータの詳細をカード形式で読みやすく表示する."""

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.status: Optional[ValidationState] = None
        self.details: list[Detail] = []
        self.current_row_index: Optional[int] = None
        self.parent_tab = None
        self._fix_rows: list[tuple[QtWidgets.QCheckBox, Detail]] = []
        self._build_ui()
        self.reset()

    def _build_ui(self) -> None:
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        self.header_label = QtWidgets.QLabel()
        self.header_label.setWordWrap(True)
        self.header_label.setMinimumHeight(40)
        layout.addWidget(self.header_label)

        action_layout = QtWidgets.QHBoxLayout()
        action_layout.setSpacing(6)
        self.select_all_btn = QtWidgets.QPushButton("対象をまとめて選択")
        self.select_all_btn.setAutoDefault(False)
        self.select_all_btn.clicked.connect(self._select_all_targets)
        action_layout.addWidget(self.select_all_btn)

        action_layout.addStretch()

        self.fix_selected_btn = QtWidgets.QPushButton("選択項目を自動修正")
        self.fix_selected_btn.setAutoDefault(False)
        set_accent_button(self.fix_selected_btn, "success")
        self.fix_selected_btn.clicked.connect(self._fix_selected)
        action_layout.addWidget(self.fix_selected_btn)
        layout.addLayout(action_layout)

        # Scrollable list for readable, wrapped detail entries using Maya native frames
        self.scroll_area = QtWidgets.QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QtWidgets.QFrame.StyledPanel)
        self._cards_container = QtWidgets.QWidget()
        self._cards_layout = QtWidgets.QVBoxLayout(self._cards_container)
        self._cards_layout.setContentsMargins(6, 6, 6, 6)
        self._cards_layout.setSpacing(6)
        self._cards_layout.addStretch(1)
        self.scroll_area.setWidget(self._cards_container)
        layout.addWidget(self.scroll_area, 1)

        # Kept for backwards attribute compatibility
        self.table = QtWidgets.QTableWidget()
        self.table.hide()

        self.text = QtWidgets.QTextEdit()
        self.text.setReadOnly(True)
        layout.addWidget(self.text, 1)

    def _clear_cards(self) -> None:
        while self._cards_layout.count() > 1:
            item = self._cards_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def reset(self) -> None:
        """初期状態へ戻す."""
        self.status = None
        self.details = []
        self.current_row_index = None
        self.parent_tab = None
        self._fix_rows.clear()
        self._clear_cards()

        set_banner_role(self.header_label, "muted")
        set_bold(self.header_label, False)
        self.header_label.setText("左のチェック項目を実行・選択すると、ここに詳細と修正方法が表示されます。")
        self.select_all_btn.hide()
        self.fix_selected_btn.hide()
        self.scroll_area.hide()
        self.table.hide()
        self.text.hide()

    def populate(
        self,
        status: ValidationState,
        message: str,
        details: list[Detail],
        row_index: Optional[int] = None,
        parent_tab=None,
    ) -> None:
        """状態・概要・詳細をパネルへ反映する."""
        self.status = status
        self.details = list(details)
        self.current_row_index = row_index
        self.parent_tab = parent_tab
        self._fix_rows.clear()
        self._clear_cards()

        design = status.design
        count_suffix = f"（{len(details)}件）" if details else ""
        self.header_label.setText(
            f"{design.text}{count_suffix}\n{message or 'メッセージなし'}"
        )
        app = QtWidgets.QApplication.instance()
        palette = QtGui.QPalette(app.palette()) if app is not None else QtGui.QPalette()
        palette.setColor(QtGui.QPalette.Window, QtGui.QColor(design.bg_color))
        palette.setColor(QtGui.QPalette.WindowText, QtGui.QColor(design.font_color))
        self.header_label.setPalette(palette)
        self.header_label.setAutoFillBackground(True)
        self.header_label.setFrameShape(QtWidgets.QFrame.StyledPanel)
        self.header_label.setFrameShadow(QtWidgets.QFrame.Plain)
        self.header_label.setMargin(8)
        set_bold(self.header_label, True)

        if not details:
            self.scroll_area.hide()
            self.select_all_btn.hide()
            self.fix_selected_btn.hide()
            self.text.show()
            self.text.setPlainText(message or "詳細はありません。")
            return

        self.text.hide()
        self.scroll_area.show()
        self._populate_cards(details)

        has_selectable = any(detail.has_selection for detail in details)
        has_fixable = any(detail.can_fix for detail in details)
        self.select_all_btn.setVisible(has_selectable)
        self.fix_selected_btn.setVisible(has_fixable)
        self.fix_selected_btn.setEnabled(has_fixable)

    def _populate_cards(self, details: list[Detail]) -> None:
        self._cards_container.setUpdatesEnabled(False)
        try:
            for detail in details:
                card = self._create_detail_card(detail)
                self._cards_layout.insertWidget(self._cards_layout.count() - 1, card)
        finally:
            self._cards_container.setUpdatesEnabled(True)

    def _create_detail_card(self, detail: Detail) -> QtWidgets.QFrame:
        card = QtWidgets.QFrame()
        card.setFrameShape(QtWidgets.QFrame.StyledPanel)
        card.setFrameShadow(QtWidgets.QFrame.Plain)
        card_layout = QtWidgets.QVBoxLayout(card)
        card_layout.setContentsMargins(8, 6, 8, 6)
        card_layout.setSpacing(4)

        # Top row: asset name + component count + Select / Fix controls
        top_row = QtWidgets.QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(6)

        asset_lbl = QtWidgets.QLabel(_short_asset_name(detail.asset))
        set_bold(asset_lbl, True)
        asset_lbl.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        if detail.asset:
            asset_lbl.setToolTip(detail.asset)
        top_row.addWidget(asset_lbl)

        if detail.components:
            comp_badge = QtWidgets.QLabel(f"({len(detail.components)} 箇所)")
            top_row.addWidget(comp_badge)

        top_row.addStretch(1)

        if detail.has_selection:
            select_btn = QtWidgets.QPushButton("選択")
            select_btn.setAutoDefault(False)
            select_btn.setMinimumWidth(52)
            if detail.components:
                select_btn.setToolTip(f"{detail.asset}\n{len(detail.components)} components")
            else:
                select_btn.setToolTip(detail.asset)
            select_btn.clicked.connect(lambda *_, item=detail: item.select())
            top_row.addWidget(select_btn)

        if detail.can_fix:
            checkbox = QtWidgets.QCheckBox("自動修正")
            checkbox.setChecked(True)
            checkbox.setToolTip("この項目を自動修正の対象に含めます。")
            top_row.addWidget(checkbox)
            self._fix_rows.append((checkbox, detail))
        else:
            manual_lbl = QtWidgets.QLabel("手動対応")
            manual_lbl.setEnabled(False)
            manual_lbl.setToolTip("安全な自動修正は用意されていません。")
            top_row.addWidget(manual_lbl)

        card_layout.addLayout(top_row)

        # Issue description (full word wrap, never clipped)
        issue_lbl = QtWidgets.QLabel(detail.issue)
        issue_lbl.setWordWrap(True)
        issue_lbl.setSizePolicy(
            QtWidgets.QSizePolicy.Expanding,
            QtWidgets.QSizePolicy.Minimum,
        )
        issue_lbl.setTextFormat(QtCore.Qt.PlainText)
        issue_lbl.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        card_layout.addWidget(issue_lbl)

        # Hint line (if available)
        if detail.hint:
            hint_lbl = QtWidgets.QLabel(f"対応: {detail.hint}")
            hint_lbl.setWordWrap(True)
            hint_lbl.setSizePolicy(
                QtWidgets.QSizePolicy.Expanding,
                QtWidgets.QSizePolicy.Minimum,
            )
            hint_lbl.setTextFormat(QtCore.Qt.PlainText)
            hint_lbl.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
            hint_lbl.setFrameShape(QtWidgets.QFrame.StyledPanel)
            hint_lbl.setFrameShadow(QtWidgets.QFrame.Sunken)
            hint_lbl.setMargin(4)
            card_layout.addWidget(hint_lbl)

        return card

    def _select_all_targets(self) -> None:
        import maya.cmds as cmds

        targets: list[str] = []
        for detail in self.details:
            for target in detail.selection_targets:
                matches = cmds.ls(target, long=True, flatten=True) or []
                if not matches and cmds.objExists(target):
                    matches = [target]
                targets.extend(matches)

        unique_targets = list(dict.fromkeys(targets))
        if not unique_targets:
            QtWidgets.QMessageBox.information(
                self,
                "対象を選択",
                "選択できる対象が見つかりませんでした。",
            )
            return

        cmds.select(unique_targets, replace=True)
        try:
            cmds.viewFit(all=False)
        except Exception:
            pass

    def _fix_selected(self) -> None:
        selected = [
            detail
            for checkbox, detail in self._fix_rows
            if checkbox.isChecked()
        ]
        if not selected:
            QtWidgets.QMessageBox.information(
                self,
                "自動修正",
                "自動修正する項目が選択されていません。",
            )
            return

        reply = QtWidgets.QMessageBox.question(
            self,
            "自動修正の確認",
            f"{len(selected)}件を自動修正しますか？\n実行前の保存を推奨します。",
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No,
        )
        if reply != QtWidgets.QMessageBox.Yes:
            return

        failures: list[tuple[Detail, Exception]] = []
        for detail in selected:
            try:
                detail.fix()
            except Exception as error:
                failures.append((detail, error))

        if failures:
            message = "\n\n".join(
                f"{detail.issue}\n{type(error).__name__}: {error}"
                for detail, error in failures
            )
            QtWidgets.QMessageBox.warning(self, "自動修正エラー", message)

        self._rerun_current_validator()

    def _rerun_current_validator(self) -> None:
        if self.parent_tab is None or self.current_row_index is None:
            return
        self.parent_tab._run_validation(self.current_row_index)
        result = self.parent_tab.rows[self.current_row_index].result
        self.populate(
            result.state,
            result.message,
            result.details,
            self.current_row_index,
            self.parent_tab,
        )
