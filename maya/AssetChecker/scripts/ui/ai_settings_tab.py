# -*- coding: utf-8 -*-
"""Provider settings UI for Local OpenAI-compatible endpoints and DeepSeek."""

from __future__ import annotations

from ui.qt_compat import QtCore, QtWidgets

from ai.client import OpenAICompatibleClient
from ai.settings_store import (
    COLLECTOR_MODE_EXTENDED,
    COLLECTOR_MODE_STRICT,
    configure_keychain_credential,
    DEEPSEEK_PROVIDER,
    LOCAL_PROVIDER,
    load_settings,
    reset_settings,
    runtime_settings,
    save_settings,
    unlock_keychain_credential,
)
from ui.async_task import AsyncTaskController
from ui.theme import set_accent_button, set_banner_role, set_bold


class AISettingsTab(QtWidgets.QWidget):
    settings_changed = QtCore.Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        import maya.cmds as cmds

        self.cmds = cmds
        self._settings = load_settings(self.cmds)
        self._session_api_key = ""
        self._auto_lock_timer = QtCore.QTimer(self)
        self._auto_lock_timer.setSingleShot(True)
        self._auto_lock_timer.setInterval(15 * 60 * 1000)
        self._auto_lock_timer.timeout.connect(self._lock_keychain)
        self.tasks = AsyncTaskController(QtWidgets.QApplication.instance())
        self._build_ui()
        self._load_into_ui()

    def _build_ui(self) -> None:
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        outer.setSpacing(8)

        # Group 1: Connection provider & endpoint
        conn_card = QtWidgets.QGroupBox("接続先設定")
        conn_layout = QtWidgets.QVBoxLayout(conn_card)
        conn_layout.setContentsMargins(10, 8, 10, 8)
        conn_layout.setSpacing(8)

        provider_form = QtWidgets.QFormLayout()
        provider_form.setHorizontalSpacing(12)
        self.provider_combo = QtWidgets.QComboBox()
        self.provider_combo.addItem("ローカル（OpenAI互換）", LOCAL_PROVIDER)
        self.provider_combo.addItem("DeepSeek API", DEEPSEEK_PROVIDER)
        self.provider_combo.currentIndexChanged.connect(self._provider_changed)
        provider_form.addRow("接続先", self.provider_combo)
        conn_layout.addLayout(provider_form)

        self.stack = QtWidgets.QStackedWidget()
        self.local_page = self._build_local_page()
        self.deepseek_page = self._build_deepseek_page()
        self.stack.addWidget(self.local_page)
        self.stack.addWidget(self.deepseek_page)
        conn_layout.addWidget(self.stack)
        outer.addWidget(conn_card)

        # Group 2: Runtime options
        opt_card = QtWidgets.QGroupBox("動作・診断オプション")
        opt_layout = QtWidgets.QVBoxLayout(opt_card)
        opt_layout.setContentsMargins(10, 8, 10, 8)
        opt_layout.setSpacing(8)

        timeout_form = QtWidgets.QFormLayout()
        timeout_form.setHorizontalSpacing(12)
        self.timeout_spin = QtWidgets.QDoubleSpinBox()
        self.timeout_spin.setRange(1.0, 600.0)
        self.timeout_spin.setSuffix(" 秒")
        self.timeout_spin.setDecimals(0)
        self.timeout_spin.setMaximumWidth(120)
        timeout_form.addRow("待ち時間の上限", self.timeout_spin)
        self.trace_logging_check = QtWidgets.QCheckBox(
            "通信の診断ログを有効にする（MayaログとScript Editorへ出力）"
        )
        self.trace_logging_check.setToolTip(
            "通信の段階、終了理由、トークン数、応答本文の安全なプレビューを記録します。"
        )
        timeout_form.addRow("診断ログ", self.trace_logging_check)
        self.collector_mode_combo = QtWidgets.QComboBox()
        self.collector_mode_combo.addItem("制限あり（許可されたAPIだけ使う）", COLLECTOR_MODE_STRICT)
        self.collector_mode_combo.addItem("制限なし（危ない処理以外は全部やる）", COLLECTOR_MODE_EXTENDED)
        self.collector_mode_combo.setToolTip(
            "制限あり: あらかじめ許可された読み取りAPIだけを使います。\n"
            "制限なし: シーン変更・削除・保存など危ない処理だけを禁止し、\n"
            "Mayaの読み取りやファイル存在確認・画像サイズ取得などを自由に行います。"
        )
        timeout_form.addRow("AIの実行モード", self.collector_mode_combo)
        opt_layout.addLayout(timeout_form)
        outer.addWidget(opt_card)

        # Action bar
        buttons = QtWidgets.QHBoxLayout()
        buttons.setSpacing(6)
        self.refresh_btn = QtWidgets.QPushButton("モデル一覧更新")
        self.refresh_btn.setAutoDefault(False)
        self.test_btn = QtWidgets.QPushButton("接続テスト")
        self.test_btn.setAutoDefault(False)
        self.save_btn = QtWidgets.QPushButton("設定を保存")
        self.save_btn.setAutoDefault(False)
        set_accent_button(self.save_btn, "primary")
        set_bold(self.save_btn, True)
        self.save_btn.setMinimumWidth(110)
        self.reset_btn = QtWidgets.QPushButton("設定初期化")
        self.reset_btn.setAutoDefault(False)
        self.cancel_btn = QtWidgets.QPushButton("通信を無視")
        self.cancel_btn.setAutoDefault(False)
        set_accent_button(self.cancel_btn, "danger")
        self.cancel_btn.setEnabled(False)
        buttons.addWidget(self.save_btn)
        buttons.addWidget(self.test_btn)
        buttons.addWidget(self.refresh_btn)
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.reset_btn)
        outer.addLayout(buttons)

        self.status_label = QtWidgets.QLabel("未接続")
        self.status_label.setWordWrap(True)
        set_banner_role(self.status_label, "info")
        outer.addWidget(self.status_label)
        outer.addStretch(1)

        self.refresh_btn.clicked.connect(self.refresh_models)
        self.test_btn.clicked.connect(self.test_connection)
        self.save_btn.clicked.connect(self.save)
        self.reset_btn.clicked.connect(self.reset)
        self.cancel_btn.clicked.connect(self._cancel)
        self.save_key_btn.clicked.connect(self._save_keychain)
        self.unlock_key_btn.clicked.connect(self._unlock_keychain)
        self.lock_key_btn.clicked.connect(self._lock_keychain)

    def _build_local_page(self) -> QtWidgets.QWidget:
        page = QtWidgets.QGroupBox("ローカル接続")
        form = QtWidgets.QFormLayout(page)
        self.local_base_edit = QtWidgets.QLineEdit()
        self.local_base_edit.setPlaceholderText("http://127.0.0.1:1234/v1")
        self.local_model_combo = QtWidgets.QComboBox()
        self.local_model_combo.setEditable(True)
        self.local_model_combo.setMinimumWidth(480)
        self.local_model_combo.setSizePolicy(
            QtWidgets.QSizePolicy.Expanding,
            QtWidgets.QSizePolicy.Fixed,
        )
        form.addRow("接続先URL", self.local_base_edit)
        form.addRow("モデルID", self.local_model_combo)
        self.reasoning_combo = QtWidgets.QComboBox()
        for label, value in (("モデルの標準", "auto"), ("無効", "off"), ("有効", "on"),
                             ("少なめ", "low"), ("標準", "medium"), ("多め", "high")):
            self.reasoning_combo.addItem(label, value)
        self.reasoning_combo.setToolTip("標準以外は接続先がモデルの対応を公開している場合のみ使用します。未対応なら説明を表示します。")
        form.addRow("回答前の検討", self.reasoning_combo)
        hint = QtWidgets.QLabel(
            "LM Studioを標準想定とします。OpenAI互換の /models と /chat/completions を使用します。"
        )
        hint.setWordWrap(True)
        form.addRow(hint)
        return page

    def _build_deepseek_page(self) -> QtWidgets.QWidget:
        page = QtWidgets.QGroupBox("DeepSeek API")
        form = QtWidgets.QFormLayout(page)
        self.deepseek_key_edit = QtWidgets.QLineEdit()
        self.deepseek_key_edit.setEchoMode(QtWidgets.QLineEdit.Password)
        self.deepseek_key_edit.setPlaceholderText(
            "このMayaセッションのみ。未入力時は DEEPSEEK_API_KEY を使用"
        )
        self.key_visible_check = QtWidgets.QCheckBox("表示")
        key_row = QtWidgets.QHBoxLayout()
        key_row.addWidget(self.deepseek_key_edit, 1)
        key_row.addWidget(self.key_visible_check)
        self.deepseek_model_combo = QtWidgets.QComboBox()
        self.deepseek_model_combo.setEditable(True)
        self.deepseek_model_combo.setMinimumWidth(480)
        self.deepseek_model_combo.setSizePolicy(
            QtWidgets.QSizePolicy.Expanding,
            QtWidgets.QSizePolicy.Fixed,
        )
        self.deepseek_pin_edit = QtWidgets.QLineEdit()
        self.deepseek_pin_edit.setEchoMode(QtWidgets.QLineEdit.Password)
        self.deepseek_pin_edit.setMaxLength(4)
        self.deepseek_pin_edit.setPlaceholderText("4桁数字。保存済みキーの解除用")
        self.save_key_btn = QtWidgets.QPushButton("Keychainへ保存")
        self.unlock_key_btn = QtWidgets.QPushButton("Passで解除")
        self.lock_key_btn = QtWidgets.QPushButton("ロック")
        self.lock_key_btn.setEnabled(False)
        keychain_row = QtWidgets.QHBoxLayout()
        keychain_row.addWidget(self.deepseek_pin_edit, 1)
        keychain_row.addWidget(self.save_key_btn)
        keychain_row.addWidget(self.unlock_key_btn)
        keychain_row.addWidget(self.lock_key_btn)
        self.remote_ack_check = QtWidgets.QCheckBox(
            "依頼文とValidator定義用コンテキストが外部APIへ送信されることを理解しました"
        )
        form.addRow("APIキー", key_row)
        form.addRow("保存・解除Pass", keychain_row)
        form.addRow("モデルID", self.deepseek_model_combo)
        form.addRow(self.remote_ack_check)
        privacy = QtWidgets.QLabel(
            "Mayaシーン、ノード名、メッシュ、ファイル、画像は送信しません。"
            "API KeyはmacOS Keychainへ保存できます。Passは解除用で、キー本体はoptionVar・JSON・ログへ保存しません。"
        )
        privacy.setWordWrap(True)
        form.addRow(privacy)
        self.key_visible_check.toggled.connect(
            lambda visible: self.deepseek_key_edit.setEchoMode(
                QtWidgets.QLineEdit.Normal if visible else QtWidgets.QLineEdit.Password
            )
        )
        return page

    def _load_into_ui(self) -> None:
        index = self.provider_combo.findData(self._settings["provider"])
        self.provider_combo.setCurrentIndex(max(index, 0))
        self.local_base_edit.setText(self._settings["local_base_url"])
        self.local_model_combo.setCurrentText(self._settings["local_model"])
        self.reasoning_combo.setCurrentIndex(max(0, self.reasoning_combo.findData(self._settings["local_reasoning"])))
        self.deepseek_model_combo.setCurrentText(self._settings["deepseek_model"])
        self.timeout_spin.setValue(self._settings["timeout_seconds"])
        self.remote_ack_check.setChecked(self._settings["remote_acknowledged"])
        self.trace_logging_check.setChecked(self._settings["trace_logging_enabled"])
        mode_index = self.collector_mode_combo.findData(self._settings.get("collector_access_mode", COLLECTOR_MODE_STRICT))
        self.collector_mode_combo.setCurrentIndex(max(mode_index, 0))
        self.deepseek_key_edit.clear()
        self.deepseek_pin_edit.clear()
        self._session_api_key = ""
        self.lock_key_btn.setEnabled(False)
        self._auto_lock_timer.stop()
        self._provider_changed()

    def _persistent_values(self) -> dict:
        return {
            "provider": self.provider_combo.currentData(),
            "local_base_url": self.local_base_edit.text().strip(),
            "local_model": self.local_model_combo.currentText().strip(),
            "local_reasoning": self.reasoning_combo.currentData(),
            "deepseek_base_url": self._settings.get("deepseek_base_url", "https://api.deepseek.com/v1"),
            "deepseek_model": self.deepseek_model_combo.currentText().strip(),
            "timeout_seconds": self.timeout_spin.value(),
            "remote_acknowledged": self.remote_ack_check.isChecked(),
            "trace_logging_enabled": self.trace_logging_check.isChecked(),
            "collector_access_mode": self.collector_mode_combo.currentData(),
            "deepseek_keychain_enabled": self._settings.get("deepseek_keychain_enabled", False),
            "deepseek_pin_salt": self._settings.get("deepseek_pin_salt", ""),
            "deepseek_pin_hash": self._settings.get("deepseek_pin_hash", ""),
        }

    def current_runtime_settings(self) -> dict:
        return runtime_settings(
            self._persistent_values(),
            session_api_key=self._session_api_key or self.deepseek_key_edit.text(),
        )

    def save(self) -> None:
        try:
            self._settings = save_settings(self.cmds, self._persistent_values())
            key = self.deepseek_key_edit.text().strip()
            pin = self.deepseek_pin_edit.text().strip()
            if key and pin:
                self._settings = configure_keychain_credential(self.cmds, key, pin)
                self._session_api_key = key
                self.deepseek_key_edit.clear()
                self.deepseek_pin_edit.clear()
                self.lock_key_btn.setEnabled(True)
                self._auto_lock_timer.start()
                self.status_label.setText("設定とAPI KeyをKeychainへ保存し、解除しました。")
            elif key:
                self._session_api_key = key
                self.status_label.setText("非秘密設定を保存しました。API KeyはこのMayaセッションのみです。")
            else:
                self.status_label.setText("非秘密設定を保存しました。")
            self.settings_changed.emit()
        except Exception as error:
            self.status_label.setText(f"保存失敗: {error}")

    def reset(self) -> None:
        self._settings = reset_settings(self.cmds)
        self._load_into_ui()
        self.status_label.setText("設定を初期化しました。")
        self.settings_changed.emit()

    def _provider_changed(self) -> None:
        provider = self.provider_combo.currentData()
        self.stack.setCurrentWidget(self.deepseek_page if provider == DEEPSEEK_PROVIDER else self.local_page)

    def _save_keychain(self) -> None:
        try:
            self._settings = configure_keychain_credential(
                self.cmds, self.deepseek_key_edit.text(), self.deepseek_pin_edit.text()
            )
            self._session_api_key = self.deepseek_key_edit.text().strip()
            self.deepseek_key_edit.clear()
            self.deepseek_pin_edit.clear()
            self.lock_key_btn.setEnabled(True)
            self._auto_lock_timer.start()
            self.status_label.setText("API KeyをKeychainへ保存し、解除しました。")
            self.settings_changed.emit()
        except Exception as error:
            self.status_label.setText(f"Keychain保存失敗: {error}")

    def _unlock_keychain(self) -> None:
        try:
            self._session_api_key = unlock_keychain_credential(
                self._settings, self.deepseek_pin_edit.text()
            )
            self.deepseek_pin_edit.clear()
            self.lock_key_btn.setEnabled(True)
            self._auto_lock_timer.start()
            self.status_label.setText("保存済みAPI Keyを解除しました。")
        except Exception as error:
            self.status_label.setText(f"解除失敗: {error}")

    def _lock_keychain(self) -> None:
        self._session_api_key = ""
        self.deepseek_key_edit.clear()
        self.deepseek_pin_edit.clear()
        self.lock_key_btn.setEnabled(False)
        self._auto_lock_timer.stop()
        self.status_label.setText("API Keyをロックしました。")

    def _set_busy(self, busy: bool) -> None:
        for widget in (self.refresh_btn, self.test_btn, self.save_btn, self.reset_btn, self.provider_combo):
            widget.setEnabled(not busy)
        self.cancel_btn.setEnabled(busy)

    def _cancel(self) -> None:
        self.tasks.cancel_all()
        self._set_busy(False)
        self.status_label.setText("通信結果を無視します。")

    def _client(self) -> OpenAICompatibleClient:
        runtime = self.current_runtime_settings()
        return OpenAICompatibleClient(
            runtime["base_url"],
            timeout_seconds=runtime["timeout_seconds"],
            api_key=runtime["api_key"],
        )

    def refresh_models(self) -> None:
        try:
            client = self._client()
        except Exception as error:
            self.status_label.setText(str(error))
            return
        self._set_busy(True)
        self.status_label.setText("モデル一覧を取得中…")

        def success(value: object) -> None:
            models = list(value or [])
            combo = self.deepseek_model_combo if self.provider_combo.currentData() == DEEPSEEK_PROVIDER else self.local_model_combo
            current = combo.currentText()
            combo.clear()
            combo.addItems(models)
            combo.setCurrentText(current or (models[0] if models else ""))
            self.status_label.setText(f"モデル一覧を取得しました: {len(models)}件")

        self.tasks.start(
            client.list_models,
            on_success=success,
            on_error=lambda message: self.status_label.setText(f"取得失敗: {message}"),
            on_finished=lambda: self._set_busy(False),
        )

    def test_connection(self) -> None:
        try:
            client = self._client()
        except Exception as error:
            self.status_label.setText(str(error))
            return
        self._set_busy(True)
        self.status_label.setText("接続を確認中…")
        self.tasks.start(
            client.list_models,
            on_success=lambda models: self.status_label.setText(f"接続成功: {len(list(models or []))} models"),
            on_error=lambda message: self.status_label.setText(f"接続失敗: {message}"),
            on_finished=lambda: self._set_busy(False),
        )

    def closeEvent(self, event) -> None:
        self.tasks.cancel_all()
        super().closeEvent(event)
