# -*- coding: utf-8 -*-
"""検証タブ上部の検索・再実行・共有アクションを提供する."""

from __future__ import annotations

from collections.abc import Callable

from ui.qt_compat import QtWidgets


class AssetValidationToolbar(QtWidgets.QWidget):
    """検証項目の検索と主要アクションをまとめたツールバー."""

    def __init__(
        self,
        on_search_changed: Callable[[str], None],
        on_rerun_problems: Callable[[], None],
        on_copy_report: Callable[[], None],
        on_reset: Callable[[], None],
        parent=None,
    ) -> None:
        super().__init__(parent)

        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 4)
        layout.setSpacing(4)

        self.search_edit = QtWidgets.QLineEdit()
        self.search_edit.setPlaceholderText("項目名・タグで絞り込み...")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(on_search_changed)
        layout.addWidget(self.search_edit, 1)

        self.rerun_problems_btn = QtWidgets.QPushButton("問題だけ再チェック")
        self.rerun_problems_btn.setAutoDefault(False)
        self.rerun_problems_btn.setToolTip("要確認・失敗・実行エラーの項目だけ再実行します。")
        self.rerun_problems_btn.clicked.connect(on_rerun_problems)
        layout.addWidget(self.rerun_problems_btn)

        self.copy_report_btn = QtWidgets.QPushButton("レポートコピー")
        self.copy_report_btn.setAutoDefault(False)
        self.copy_report_btn.setToolTip("現在のタブの結果を Markdown 形式でコピーします。")
        self.copy_report_btn.clicked.connect(on_copy_report)
        layout.addWidget(self.copy_report_btn)

        self.reset_btn = QtWidgets.QPushButton("リセット")
        self.reset_btn.setAutoDefault(False)
        self.reset_btn.setToolTip("このタブのチェック結果を未実行へ戻します。")
        self.reset_btn.clicked.connect(on_reset)
        layout.addWidget(self.reset_btn)

    def search_text(self) -> str:
        """現在の検索文字列を返す."""
        return self.search_edit.text().strip()

    def set_busy(self, busy: bool) -> None:
        """実行中に競合する操作を無効化する."""
        self.rerun_problems_btn.setEnabled(not busy)
        self.copy_report_btn.setEnabled(not busy)
        self.reset_btn.setEnabled(not busy)

