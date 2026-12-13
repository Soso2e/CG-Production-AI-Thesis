# -*- coding: utf-8 -*-
"""既存チェック統合タブとウィンドウ構成のユニットテスト."""

from __future__ import annotations

import importlib
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

from PySide6 import QtWidgets

from framework.contracts import ValidationResult, ValidationState
from framework.validators import Detail, ValidationBase


class _DummyValidator(ValidationBase):
    """テスト用のダミーバリデータ."""

    def __init__(
        self,
        name: str,
        state: ValidationState,
        message: str,
        tooltip: str = "",
        tags: tuple[str, ...] = (),
        details: list[Detail] | None = None,
    ) -> None:
        super().__init__()
        self.name = name
        self._state = state
        self._message = message
        self.tooltip = tooltip
        self.tags = tags
        self._details = details or []

    def execute(self) -> ValidationResult:
        """固定の検証結果を返す."""
        return ValidationResult(self._state, self._message, self._details)


class BuiltinValidationTabTests(unittest.TestCase):
    """BuiltinValidationTab と Window タブ統合のテスト."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def _import_window_module(self):
        maya = types.ModuleType("maya")
        maya.__path__ = []
        omui = types.ModuleType("maya.OpenMayaUI")
        maya.OpenMayaUI = omui
        with patch.dict(sys.modules, {"maya": maya, "maya.OpenMayaUI": omui}):
            return importlib.import_module("ui.window")

    def _make_requests(self, window_module):
        return [
            window_module.CreateTabRequest(
                "Scene",
                [
                    _DummyValidator(
                        "未知ノード",
                        ValidationState.SUCCESS,
                        "問題なし",
                        tooltip="不要ノードを検出",
                        tags=("scene",),
                    ),
                ],
            ),
            window_module.CreateTabRequest(
                "Topology",
                [
                    _DummyValidator(
                        "N-gon",
                        ValidationState.FAIL,
                        "5角形以上があります",
                        tooltip="多角形フェースを検出",
                        tags=("mesh", "polygon"),
                        details=[Detail(issue="pCube1.f[0]")],
                    ),
                    _DummyValidator(
                        "オープンエッジ",
                        ValidationState.WARNING,
                        "境界エッジがあります",
                        tooltip="開放エッジを確認",
                        tags=("mesh",),
                    ),
                ],
            ),
        ]

    def test_window_consolidates_existing_checks_into_single_tab(self) -> None:
        """複数カテゴリの既存チェックが1つの「既存チェック」タブに集約される."""
        window_module = self._import_window_module()
        requests = self._make_requests(window_module)

        class _EmptyScene:
            pass

        class _Settings(QtWidgets.QWidget):
            def current_runtime_settings(self):
                return {}

        from pathlib import Path
        from custom_validation.store import CustomValidatorStore

        owner = QtWidgets.QWidget()
        with tempfile.TemporaryDirectory() as tmp:
            store = CustomValidatorStore(root=Path(tmp) / "custom_validators")
            with patch.object(window_module, "MayaSceneQuery", return_value=_EmptyScene()), \
                 patch.object(window_module, "CustomValidatorStore", return_value=store), \
                 patch.object(window_module, "AISettingsTab", _Settings):
                window = window_module.Window(requests, parent=owner)

        self.assertEqual(
            [window.tab_widget.tabText(i) for i in range(window.tab_widget.count())],
            ["既存チェック", "チェック項目を作成", "保存したチェック", "AI設定"],
        )
        self.assertIs(window.tab_widget.currentWidget(), window.builtin_tab)
        window.close()
        owner.close()

    def test_category_filter_search_and_execution(self) -> None:
        """カテゴリ切替・検索・実行・詳細表示・レポート・リセットが連動する."""
        window_module = self._import_window_module()
        from ui.builtin_validation_tab import BuiltinValidationTab

        requests = self._make_requests(window_module)
        tab = BuiltinValidationTab(tab_requests=requests)

        self.assertEqual(tab.table.rowCount(), 3)
        self.assertEqual(tab.sub_footer.validate_all_btn.text(), "全チェック")

        # すべて実行
        tab.run_all_validations()
        self.assertIn("未実行 0 | 成功 1 | 要確認 1 | 失敗 1 | 実行エラー 0", tab.sub_footer.stats_label.text())
        self.assertIn("[1]", tab._category_buttons["Topology"].text())

        # Topology カテゴリへ切り替え
        tab._category_buttons["Topology"].click()
        self.assertEqual(tab.sub_footer.validate_all_btn.text(), "このカテゴリを実行")
        self.assertTrue(tab.table.isRowHidden(0))
        self.assertFalse(tab.table.isRowHidden(1))
        self.assertFalse(tab.table.isRowHidden(2))
        self.assertIn("未実行 0 | 成功 0 | 要確認 1 | 失敗 1 | 実行エラー 0", tab.sub_footer.stats_label.text())

        # 詳細パネル表示
        tab.rows[1].detail_button.click()
        self.assertEqual(tab.detail_panel.current_row_index, 1)
        self.assertIn("5角形以上があります", tab.detail_panel.header_label.text())

        # 検索フィルタ
        tab.toolbar.search_edit.setText("N-gon")
        self.assertFalse(tab.table.isRowHidden(1))
        self.assertTrue(tab.table.isRowHidden(2))
        tab.toolbar.search_edit.clear()

        # レポートコピー（選択中カテゴリのみ）
        tab.copy_report()
        clipboard_text = QtWidgets.QApplication.clipboard().text()
        self.assertIn("Topology", clipboard_text)
        self.assertNotIn("未知ノード", clipboard_text)

        # リセット（選択中カテゴリのみ）
        tab.reset_results()
        self.assertEqual(tab.rows[0].result.state, ValidationState.SUCCESS)
        self.assertEqual(tab.rows[1].result.state, ValidationState.PENDING)
        self.assertEqual(tab.rows[2].result.state, ValidationState.PENDING)

    def test_window_uses_lightweight_maya_native_style_without_qss_overhead(self) -> None:
        """ルートやテーブルセルに重い QSS や冗長なセルウィジェットを持たない."""
        window_module = self._import_window_module()
        requests = self._make_requests(window_module)

        class _EmptyScene:
            pass

        class _Settings(QtWidgets.QWidget):
            def current_runtime_settings(self):
                return {}

        from pathlib import Path
        from custom_validation.store import CustomValidatorStore

        owner = QtWidgets.QWidget()
        with tempfile.TemporaryDirectory() as tmp:
            store = CustomValidatorStore(root=Path(tmp) / "custom_validators")
            with patch.object(window_module, "MayaSceneQuery", return_value=_EmptyScene()), \
                 patch.object(window_module, "CustomValidatorStore", return_value=store), \
                 patch.object(window_module, "AISettingsTab", _Settings):
                window = window_module.Window(requests, parent=owner)

            styled = [
                w for w in [window, *window.findChildren(QtWidgets.QWidget)]
                if w.styleSheet()
            ]
            self.assertEqual(styled, [])
            # カテゴリ列・項目名列は軽量な QTableWidgetItem を使う
            self.assertIsNone(window.builtin_tab.table.cellWidget(0, 0))
            self.assertIsNone(window.builtin_tab.table.cellWidget(0, 1))
            self.assertEqual(window.builtin_tab.table.item(0, 0).text(), "Scene")
            self.assertEqual(window.builtin_tab.table.item(0, 1).text(), "未知ノード")
            window.close()
        owner.close()
