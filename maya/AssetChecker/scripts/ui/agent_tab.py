# -*- coding: utf-8 -*-
"""Structured AI workflow for creating and testing custom validators."""

from __future__ import annotations

import json
from typing import Callable

from ui.qt_compat import QtCore, QtWidgets

from ai.validator_agent import AgentResult, ValidatorAgent
from custom_validation.definition import validate_definition
from custom_validation.scene_query import SceneQuery
from custom_validation.schema_validator import SchemaValidator
from custom_validation.store import CustomValidatorStore
from framework.contracts import ValidationState
from ui.async_task import AsyncTaskController
from ui.check_presentation import disclosure, condition_text, target_text, result_text
from ui.theme import set_banner_role


class AgentTab(QtWidgets.QWidget):
    custom_changed = QtCore.Signal()
    python_requested = QtCore.Signal(str)
    actions_changed = QtCore.Signal()
    saved = QtCore.Signal(str)

    def __init__(
        self,
        *,
        store: CustomValidatorStore,
        scene_query: SceneQuery,
        existing_catalog: list[dict],
        settings_provider: Callable[[], dict],
        log_callback=None,
        trace_log_callback=None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.store = store
        self.scene_query = scene_query
        self.settings_provider = settings_provider
        self.log_callback = log_callback
        self.trace_log_callback = trace_log_callback
        self._builtin_catalog = list(existing_catalog)
        self.agent = ValidatorAgent(self._builtin_catalog)
        self.tasks = AsyncTaskController(QtWidgets.QApplication.instance())
        self._definition: dict | None = None
        self._validated = False
        self._tested = False
        self._editing_id = ""
        self.busy = False
        self._build_ui()
        self._update_actions()

    def _build_ui(self) -> None:
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        self.prompt_edit = QtWidgets.QPlainTextEdit()
        self.prompt_edit.setPlaceholderText("例：三角形数が10万を超えるメッシュを問題として検出したい")
        layout.addWidget(self.prompt_edit)
        self.provider_label = QtWidgets.QLabel()
        self.python_btn = QtWidgets.QPushButton("高度なチェックとして作成")
        self.python_btn.clicked.connect(lambda: self.python_requested.emit(self.prompt_edit.toPlainText()))
        self.generate_btn = QtWidgets.QPushButton("チェック項目を作成")
        self.validate_btn = QtWidgets.QPushButton("編集内容を検証")
        self.test_btn = QtWidgets.QPushButton("現在のシーンでテスト")
        self.add_btn = QtWidgets.QPushButton("チェック項目を保存")
        self.discard_btn = QtWidgets.QPushButton("新しいチェックを作る")
        self.cancel_btn = QtWidgets.QPushButton("キャンセル")
        buttons = QtWidgets.QHBoxLayout()
        for button in (self.generate_btn, self.test_btn, self.add_btn, self.discard_btn, self.cancel_btn):
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self.summary_group = QtWidgets.QGroupBox("作成するチェック")
        form = QtWidgets.QFormLayout(self.summary_group)
        form.setContentsMargins(10, 8, 10, 8)
        form.setVerticalSpacing(6)
        self.name_value = QtWidgets.QLabel("-")
        self.category_value = QtWidgets.QLabel("追加したチェック")
        self.description_value = QtWidgets.QLabel("-")
        self.severity_value = QtWidgets.QLabel("-")
        self.scope_value = QtWidgets.QLabel("-")
        self.target_value = QtWidgets.QLabel("-")
        self.condition_value = QtWidgets.QLabel("-")
        self.duplicate_value = QtWidgets.QLabel("-")
        for label, widget in (("チェック名", self.name_value), ("何を調べるか", self.description_value),
                              ("対象", self.target_value), ("範囲", self.scope_value),
                              ("どんな時に問題になるか", self.condition_value),
                              ("問題の扱い", self.severity_value), ("似ているチェック", self.duplicate_value)):
            widget.setTextFormat(QtCore.Qt.PlainText)
            widget.setWordWrap(True)
            form.addRow(label, widget)
        layout.addWidget(self.summary_group)
        self.json_edit = QtWidgets.QPlainTextEdit()
        self.json_edit.textChanged.connect(self._json_changed)
        self.details_box = disclosure(layout, "生成内容の詳細", [self.json_edit, self.validate_btn, self.python_btn, self.provider_label])
        self.results = QtWidgets.QTableWidget(0, 3)
        self.results.setHorizontalHeaderLabels(["対象オブジェクト", "理由", "対処のヒント"])
        self.results.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.results.setAlternatingRowColors(True)
        self.results.verticalHeader().setDefaultSectionSize(26)
        self.results.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        layout.addWidget(self.results, 1)
        self.status_label = QtWidgets.QLabel("作りたいチェックを入力してください。")
        self.status_label.setTextFormat(QtCore.Qt.PlainText)
        self.status_label.setWordWrap(True)
        set_banner_role(self.status_label, "info")
        layout.addWidget(self.status_label)
        self.generate_btn.clicked.connect(self.generate)
        self.validate_btn.clicked.connect(self.validate_json)
        self.test_btn.clicked.connect(self.test_definition)
        self.add_btn.clicked.connect(self.save_definition)
        self.discard_btn.clicked.connect(self.discard)
        self.cancel_btn.clicked.connect(self.cancel)

    def _log(self, message: str) -> None:
        if self.log_callback:
            self.log_callback(message)

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        self.prompt_edit.setEnabled(not busy)
        self.json_edit.setEnabled(not busy)
        self.python_btn.setEnabled(not busy)
        self.generate_btn.setEnabled(not busy)
        self.cancel_btn.setEnabled(busy)
        self.validate_btn.setEnabled(not busy and bool(self.json_edit.toPlainText().strip()))
        self.discard_btn.setEnabled(not busy)
        if busy:
            self.test_btn.setEnabled(False)
            self.add_btn.setEnabled(False)
        self._update_actions()

    def _update_actions(self) -> None:
        has_json = bool(self.json_edit.toPlainText().strip())
        self.validate_btn.setEnabled(not self.busy and has_json)
        self.test_btn.setEnabled(not self.busy and has_json)
        self.add_btn.setEnabled(not self.busy and self._validated and self._tested)
        self.add_btn.setText("チェック項目を更新" if self._editing_id else "チェック項目を保存")
        self.actions_changed.emit()

    def _json_changed(self) -> None:
        self._validated = False
        self._tested = False
        self.results.setRowCount(0)
        try:
            self._populate_summary(validate_definition(json.loads(self.json_edit.toPlainText())))
            self.status_label.setText("内容を編集しました。保存前にもう一度テストしてください。")
        except Exception:
            self._populate_summary({})
            self.status_label.setText("編集内容を確認してください。テスト時に内容を検証します。")
        self._update_actions()

    def generate(self) -> None:
        prompt = self.prompt_edit.toPlainText().strip()
        self.discard()
        custom_catalog = [
            {
                "category": "Custom",
                "name": record.definition["name"],
                "tooltip": record.definition["tooltip"],
                "tags": tuple(record.definition.get("tags", ())),
            }
            for record in self.store.scan()
            if record.definition is not None
        ]
        self.agent.existing_catalog = [*self._builtin_catalog, *custom_catalog]
        try:
            runtime = self.settings_provider()
        except Exception as error:
            self.status_label.setText(f"AI設定を確認してください: {error}")
            return
        self.agent.log_callback = (
            self.trace_log_callback if runtime.get("trace_logging_enabled", False) else None
        )
        self.provider_label.setText(
            f"Provider: {runtime['provider']} / Model: {runtime.get('model') or '未指定'}"
        )
        self._set_busy(True)
        self.status_label.setText("AIがチェック項目を作成中… シーン情報はAIへ送信しません。")
        self.tasks.start(
            lambda: self.agent.generate(prompt, runtime),
            on_success=self._generated,
            on_error=self._generation_error,
            on_finished=lambda: self._set_busy(False),
        )

    def _generation_error(self, message: str) -> None:
        self._log(f"[AI ERROR] {message}")
        self.status_label.setText(f"生成失敗: {message}")

    def _generated(self, value: object) -> None:
        result = value
        if not isinstance(result, AgentResult):
            self.status_label.setText("Agent応答形式が不正です。")
            return
        if result.status == "unsupported":
            self.discard()
            self.status_label.setText(f"条件を見直してください: {result.reason}")
            self.python_requested.emit(self.prompt_edit.toPlainText())
            return
        self._editing_id = ""
        self._definition = validate_definition(result.definition)
        self.json_edit.blockSignals(True)
        self.json_edit.setPlainText(
            json.dumps(self._definition, ensure_ascii=False, indent=2, sort_keys=True)
        )
        self.json_edit.blockSignals(False)
        self._validated = True
        self._tested = False
        self._populate_summary(self._definition, result.duplicate_candidates)
        definition = result.definition or {}
        validator_id = str(definition.get("id", ""))
        self._log(f"[AI VALIDATOR] final definition ready id={validator_id or '-'}")
        self.status_label.setText("チェック項目を作成しました。内容を確認し、現在のシーンでテストしてください。")
        self._update_actions()

    def _populate_summary(self, definition: dict, duplicates=()) -> None:
        condition = definition.get("condition", {})
        self.name_value.setText(str(definition.get("name", "-")))
        self.description_value.setText(str(definition.get("tooltip", "-")))
        self.severity_value.setText({"warning": "Warning（要確認）", "fail": "Fail（修正が必要）"}.get(definition.get("severity"), "-"))
        self.scope_value.setText("選択したオブジェクト" if definition.get("scope") == "selection" else "シーン全体")
        self.target_value.setText(target_text(definition.get("target", {}).get("kind", "-")))
        self.condition_value.setText(condition_text(condition))
        self.duplicate_value.setText(", ".join(duplicates) if duplicates else "なし")

    def validate_json(self) -> bool:
        try:
            payload = json.loads(self.json_edit.toPlainText())
            definition = validate_definition(payload)
            if self._editing_id and definition["id"] != self._editing_id:
                raise ValueError("編集中のValidator IDは変更できません。複製を使用してください。")
        except Exception as error:
            self._definition = None
            self._validated = False
            self._tested = False
            self.status_label.setText(f"定義エラー: {error}")
            self._update_actions()
            return False
        self._definition = definition
        self._validated = True
        self._tested = False
        self._populate_summary(definition)
        self.status_label.setText("定義検証に成功しました。次に現在のシーンでテストしてください。")
        self._update_actions()
        return True

    def test_definition(self) -> None:
        self._tested = False
        self.results.setRowCount(0)
        if not self._validated and not self.validate_json():
            return
        from _installer_core.feedback.ui import begin, finish
        record = begin(self, 'test_check', {'stage':'test','validator_kind':'declarative'})
        try:
            result = SchemaValidator(self._definition or {}, self.scene_query).execute()
        except Exception as error:
            finish(record, 'error', error=error)
            self._tested = False
            self.status_label.setText(f"テスト実行エラー: {type(error).__name__}: {error}")
            self._update_actions()
            return
        self._tested = result.state != ValidationState.ERROR
        finish(record, 'error' if result.state == ValidationState.ERROR else 'completed',
               {'error_count':int(result.state == ValidationState.ERROR), 'finding_count':len(result.details)})
        self.results.setRowCount(len(result.details))
        for row, detail in enumerate(result.details):
            for col, value in enumerate((detail.asset, detail.issue, detail.hint)):
                self.results.setItem(row, col, QtWidgets.QTableWidgetItem(value))
        self.status_label.setText(result_text(result))
        self._log(f"[CUSTOM TEST] {self.name_value.text()}: {result.state.name} {result.message}")
        self._update_actions()

    def save_definition(self) -> None:
        if not (self._validated and self._tested and self._definition):
            return
        try:
            self.store.save(self._definition, overwrite=bool(self._editing_id))
        except Exception as error:
            self.status_label.setText(f"保存失敗: {error}")
            return
        validator_id = self._definition["id"]
        self.status_label.setText("チェック項目を保存しました")
        self._log(f"[INFO] Custom Validatorを保存しました: {validator_id}")
        self.custom_changed.emit()
        self._editing_id = validator_id
        self.saved.emit(validator_id)
        self._update_actions()

    @QtCore.Slot(dict)
    def load_for_edit(self, definition: dict) -> None:
        self._definition = validate_definition(definition)
        self._editing_id = self._definition["id"]
        self.prompt_edit.setPlainText(self._definition["source"].get("prompt", ""))
        self.json_edit.blockSignals(True)
        self.json_edit.setPlainText(
            json.dumps(self._definition, ensure_ascii=False, indent=2, sort_keys=True)
        )
        self.json_edit.blockSignals(False)
        self._validated = True
        self._tested = False
        self._populate_summary(self._definition)
        self.status_label.setText("保存したチェックを読み込みました。内容を確認し、再テスト後に更新できます。")
        self._update_actions()

    def discard(self) -> None:
        self._definition = None
        self._validated = False
        self._tested = False
        self._editing_id = ""
        self.json_edit.clear()
        self.results.setRowCount(0)
        self._populate_summary({})
        self.status_label.setText("作りたいチェックを入力してください。")
        self._update_actions()

    def cancel(self) -> None:
        self.tasks.cancel_all()
        self._set_busy(False)
        self.status_label.setText("通信結果を無視します。")

    def closeEvent(self, event) -> None:
        self.tasks.cancel_all()
        super().closeEvent(event)
