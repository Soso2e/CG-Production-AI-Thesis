# -*- coding: utf-8 -*-
"""Startup AI connection gate, 4-digit passcode unlock, and settings dialogs.

Author: Sona
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional
from urllib import error, request

from .auth_store import (
    AIConnectionConfig,
    ConfigValidationError,
    PROVIDER_PRESETS,
    PinError,
    PinVault,
    validate_pin,
)
from .chat_widgets import MAYA_AGENT_QSS
from .protocol import AgentError
from .provider import OpenAICompatibleProvider
from .qt_compat import QtCore, QtWidgets, Signal, exec_dialog, make_four_digit_validator


class ModelListWorker(QtCore.QThread):
    """Fetch available model IDs from an OpenAI-compatible /models endpoint."""

    completed = Signal(list)
    failed = Signal(str)

    def __init__(self, config: AIConnectionConfig, parent: Optional[Any] = None) -> None:
        """Initialize worker with a connection config.

        Args:
            config: Candidate connection configuration.
            parent: Optional parent QObject.
        """
        super().__init__(parent)
        self.config = config

    def run(self) -> None:
        """Execute /models HTTP request on a background thread."""
        try:
            provider = OpenAICompatibleProvider(
                self.config.base_url,
                "model-discovery",
                self.config.api_key,
                json_mode=False,
                timeout=10,
                allow_remote=self.config.allow_remote,
                allow_lan_http=self.config.allow_lan_http,
            )
            req = request.Request(provider.base_url + "/models", headers=provider._headers())
            with provider.opener.open(req, timeout=10) as response:
                data = json.loads(response.read(100_001))
            models = data.get("data", []) if isinstance(data, dict) else []
            ids: List[str] = [
                item["id"]
                for item in models
                if isinstance(item, dict) and isinstance(item.get("id"), str)
            ]
            self.completed.emit(sorted(set(ids))[:100])
        except error.HTTPError as exc:
            self.failed.emit(
                f"モデル一覧を取得できませんでした (HTTP {exc.code})。URL・モデル・API Key・送信許可を確認してください。"
            )
        except Exception as exc:
            self.failed.emit(
                f"モデル一覧を取得できませんでした ({type(exc).__name__})。URL・起動状態・送信許可を確認してください。"
            )


class ConnectionTestWorker(QtCore.QThread):
    """Verify live AI endpoint connectivity with a short test chat request."""

    completed = Signal(str)
    failed = Signal(str)

    def __init__(self, config: AIConnectionConfig, parent: Optional[Any] = None) -> None:
        """Initialize connection test worker.

        Args:
            config: Validated AIConnectionConfig to test.
            parent: Optional parent QObject.
        """
        super().__init__(parent)
        self.config = config

    def run(self) -> None:
        """Send a minimal chat probe off Maya's main thread."""
        try:
            provider = OpenAICompatibleProvider(
                self.config.base_url,
                self.config.model,
                self.config.api_key,
                json_mode=False,
                timeout=15,
                allow_remote=self.config.allow_remote,
                allow_lan_http=self.config.allow_lan_http,
                max_tokens=1024,
            )
            reply = provider.chat([{"role": "user", "content": "Reply with OK."}])
            self.completed.emit(f"接続成功: 応答を確認しました ({len(reply)}文字)")
        except Exception as exc:
            self.failed.emit(f"接続テスト失敗: {exc}")


class PinInputWidget(QtWidgets.QLineEdit):
    """Single-line masked input restricted to 4 ASCII digits."""

    def __init__(self, placeholder: str = "4桁の数字", parent: Optional[Any] = None) -> None:
        """Initialize 4-digit PIN line edit.

        Args:
            placeholder: Placeholder text.
            parent: Optional parent QWidget.
        """
        super().__init__(parent)
        self.setMaxLength(4)
        self.setEchoMode(QtWidgets.QLineEdit.Password)
        self.setPlaceholderText(placeholder)
        self.setValidator(make_four_digit_validator(self))
        self.setAlignment(QtCore.Qt.AlignCenter)
        self.setMinimumWidth(140)


class ConnectionFormWidget(QtWidgets.QWidget):
    """Reusable form for configuring Local AI or External API connections."""

    def __init__(
        self,
        initial: Optional[AIConnectionConfig] = None,
        parent: Optional[Any] = None,
    ) -> None:
        """Initialize connection form fields.

        Args:
            initial: Optional existing AIConnectionConfig to prefill.
            parent: Optional parent QWidget.
        """
        super().__init__(parent)
        self._model_worker: Optional[ModelListWorker] = None
        self._test_worker: Optional[ConnectionTestWorker] = None

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        form = QtWidgets.QFormLayout()
        form.setSpacing(8)
        self.form = form

        self.preset_combo = QtWidgets.QComboBox()
        for key, meta in PROVIDER_PRESETS.items():
            self.preset_combo.addItem(str(meta["label"]), key)
        form.addRow("接続先プリセット", self.preset_combo)

        self.url_edit = QtWidgets.QLineEdit()
        self.url_edit.setPlaceholderText("http://127.0.0.1:1234/v1")
        form.addRow("API Base URL", self.url_edit)

        model_row = QtWidgets.QHBoxLayout()
        self.model_combo = QtWidgets.QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.setInsertPolicy(QtWidgets.QComboBox.NoInsert)
        if self.model_combo.lineEdit() is not None:
            self.model_combo.lineEdit().setPlaceholderText("例: qwen2.5-coder / gpt-4o-mini")
        self.refresh_btn = QtWidgets.QPushButton("モデル取得")
        self.refresh_btn.clicked.connect(self._fetch_models)
        model_row.addWidget(self.model_combo, 1)
        model_row.addWidget(self.refresh_btn)
        form.addRow("モデルID", model_row)

        self.key_container = QtWidgets.QWidget(self)
        key_row = QtWidgets.QHBoxLayout(self.key_container)
        key_row.setContentsMargins(0, 0, 0, 0)
        self.key_edit = QtWidgets.QLineEdit()
        self.key_edit.setEchoMode(QtWidgets.QLineEdit.Password)
        self.key_edit.setPlaceholderText("ローカルAIの場合は空欄可")
        self.show_key_btn = QtWidgets.QPushButton("表示")
        self.show_key_btn.setCheckable(True)
        self.show_key_btn.toggled.connect(self._toggle_key_visibility)
        key_row.addWidget(self.key_edit, 1)
        key_row.addWidget(self.show_key_btn)
        form.addRow("API Key", self.key_container)

        self.network_options_container = QtWidgets.QWidget(self)
        network_layout = QtWidgets.QVBoxLayout(self.network_options_container)
        network_layout.setContentsMargins(0, 0, 0, 0)
        network_layout.setSpacing(6)
        self.remote_check = QtWidgets.QCheckBox("外部API・LANサーバーへの送信を許可する")
        self.lan_http_check = QtWidgets.QCheckBox("LAN上の非暗号化HTTP通信を許可する")
        network_layout.addWidget(self.remote_check)
        network_layout.addWidget(self.lan_http_check)
        form.addRow("", self.network_options_container)
        layout.addLayout(form)

        test_row = QtWidgets.QHBoxLayout()
        self.test_btn = QtWidgets.QPushButton("接続テスト")
        self.test_btn.clicked.connect(self._run_connection_test)
        self.status_label = QtWidgets.QLabel("")
        self.status_label.setWordWrap(True)
        self.status_label.setProperty("role", "muted")
        test_row.addWidget(self.test_btn)
        test_row.addWidget(self.status_label, 1)
        layout.addLayout(test_row)

        self.preset_combo.currentIndexChanged.connect(self._on_preset_changed)

        if initial is not None:
            idx = self.preset_combo.findData(initial.provider_preset)
            self.preset_combo.setCurrentIndex(max(0, idx))
            self._apply_preset(preserve_model=True)
            self.url_edit.setText(initial.base_url)
            self.model_combo.setEditText(initial.model)
            self.key_edit.setText(initial.api_key)
            self.remote_check.setChecked(initial.allow_remote)
            self.lan_http_check.setChecked(initial.allow_lan_http)
        else:
            self._apply_preset(preserve_model=False)
            env_key = os.environ.get("MAYA_AGENT_API_KEY", "")
            if env_key:
                self.key_edit.setText(env_key)

    def _toggle_key_visibility(self, checked: bool) -> None:
        mode = QtWidgets.QLineEdit.Normal if checked else QtWidgets.QLineEdit.Password
        self.key_edit.setEchoMode(mode)
        self.show_key_btn.setText("隠す" if checked else "表示")

    def _set_row_visible(self, field_widget: Any, visible: bool) -> None:
        """Show or hide a QFormLayout field along with its associated label.

        Args:
            field_widget: Form field widget registered in self.form.
            visible: Whether the row should be visible.
        """
        field_widget.setVisible(visible)
        label = self.form.labelForField(field_widget)
        if label is not None:
            label.setVisible(visible)

    def _on_preset_changed(self) -> None:
        """Handle preset combo selection changes."""
        self._apply_preset(preserve_model=False)

    def _apply_preset(self, *, preserve_model: bool) -> None:
        """Update field defaults and visibility to match the selected preset.

        Args:
            preserve_model: When True, keep the current model text unchanged.
        """
        preset_key = str(self.preset_combo.currentData() or "custom")
        preset = PROVIDER_PRESETS.get(preset_key, PROVIDER_PRESETS["custom"])
        if preset["base_url"]:
            self.url_edit.setText(str(preset["base_url"]))
        self.remote_check.setChecked(bool(preset["allow_remote"]))
        self.lan_http_check.setChecked(bool(preset["allow_lan_http"]))

        self._set_row_visible(self.url_edit, bool(preset.get("url_visible", True)))
        self._set_row_visible(self.key_container, bool(preset.get("key_visible", True)))
        self._set_row_visible(
            self.network_options_container,
            bool(preset.get("network_options_visible", True)),
        )

        if self.model_combo.lineEdit() is not None:
            self.model_combo.lineEdit().setPlaceholderText(
                str(preset.get("model_placeholder", ""))
            )
        self.key_edit.setPlaceholderText(str(preset.get("key_placeholder", "")))

        default_models = [str(name) for name in preset.get("default_models", ())]
        known_defaults = {
            str(name)
            for meta in PROVIDER_PRESETS.values()
            for name in meta.get("default_models", ())
        }
        current_model = self.model_combo.currentText().strip()
        self.model_combo.clear()
        if default_models:
            self.model_combo.addItems(default_models)
        if preserve_model:
            self.model_combo.setEditText(current_model)
        elif not current_model or current_model in known_defaults:
            self.model_combo.setEditText(default_models[0] if default_models else "")
        else:
            self.model_combo.setEditText(current_model)

    def raw_config(self) -> AIConnectionConfig:
        """Build an unvalidated AIConnectionConfig from current inputs.

        Returns:
            Raw AIConnectionConfig reflecting form fields.
        """
        preset_key = str(self.preset_combo.currentData() or "custom")
        preset = PROVIDER_PRESETS.get(preset_key, PROVIDER_PRESETS["custom"])
        api_key = self.key_edit.text() if preset.get("key_visible", True) else ""
        return AIConnectionConfig(
            provider_preset=preset_key,
            base_url=self.url_edit.text().strip(),
            model=self.model_combo.currentText().strip(),
            api_key=api_key.strip(),
            allow_remote=self.remote_check.isChecked(),
            allow_lan_http=self.lan_http_check.isChecked(),
        )

    def build_config(self) -> AIConnectionConfig:
        """Build and validate the configured AIConnectionConfig.

        Returns:
            Validated AIConnectionConfig.

        Raises:
            ConfigValidationError: When inputs are invalid.
        """
        return self.raw_config().validate()

    def _fetch_models(self) -> None:
        if self._model_worker is not None and self._model_worker.isRunning():
            return
        raw = self.raw_config()
        try:
            OpenAICompatibleProvider(
                raw.base_url,
                "model-discovery",
                raw.api_key,
                json_mode=False,
                allow_remote=raw.allow_remote,
                allow_lan_http=raw.allow_lan_http,
            )
        except AgentError as exc:
            self._set_status(str(exc), is_error=True)
            return

        self.refresh_btn.setEnabled(False)
        self._set_status("モデル一覧を取得中...")
        self._model_worker = ModelListWorker(raw, self)
        self._model_worker.completed.connect(self._on_models_loaded)
        self._model_worker.failed.connect(lambda msg: self._set_status(msg, is_error=True))
        self._model_worker.finished.connect(lambda: self.refresh_btn.setEnabled(True))
        self._model_worker.start()

    def _on_models_loaded(self, names: List[str]) -> None:
        current = self.model_combo.currentText().strip()
        self.model_combo.clear()
        self.model_combo.addItems(names)
        self.model_combo.setEditText(current or (names[0] if names else ""))
        self._set_status(f"モデルを取得しました ({len(names)}件)", is_success=True)

    def _run_connection_test(self) -> None:
        if self._test_worker is not None and self._test_worker.isRunning():
            return
        try:
            config = self.build_config()
        except ConfigValidationError as exc:
            self._set_status(str(exc), is_error=True)
            return

        self.test_btn.setEnabled(False)
        self._set_status("接続テストを実行中...")
        self._test_worker = ConnectionTestWorker(config, self)
        self._test_worker.completed.connect(lambda msg: self._set_status(msg, is_success=True))
        self._test_worker.failed.connect(lambda msg: self._set_status(msg, is_error=True))
        self._test_worker.finished.connect(lambda: self.test_btn.setEnabled(True))
        self._test_worker.start()

    def _set_status(self, message: str, *, is_error: bool = False, is_success: bool = False) -> None:
        role = "error" if is_error else ("success" if is_success else "muted")
        self.status_label.setProperty("role", role)
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)
        self.status_label.setText(message)


class AISetupDialog(QtWidgets.QDialog):
    """Startup gate requiring AI setup and 4-digit passcode creation before MayaAgent opens."""

    def __init__(
        self,
        vault: PinVault,
        initial: Optional[AIConnectionConfig] = None,
        parent: Optional[Any] = None,
    ) -> None:
        """Initialize the first-time AI setup dialog.

        Args:
            vault: PinVault used to save the encrypted configuration.
            initial: Optional existing configuration to edit.
            parent: Optional parent QWidget.
        """
        super().__init__(parent)
        self.vault = vault
        self.unlocked_config: Optional[AIConnectionConfig] = None
        self.setWindowTitle("MayaAgent 初期設定 — AI接続と4桁パスコード")
        self.setStyleSheet(MAYA_AGENT_QSS)
        self.resize(520, 480)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        title = QtWidgets.QLabel("MayaAgent を起動するには AI 接続設定が必要です")
        title.setProperty("role", "title")
        root.addWidget(title)

        desc = QtWidgets.QLabel(
            "API またはローカルAI (LM Studio / Ollama) を設定し、次回から素早くロック解除するための"
            "4桁パスコードを登録してください。キャンセルするとMayaAgentは開きません。"
        )
        desc.setProperty("role", "subtitle")
        desc.setWordWrap(True)
        root.addWidget(desc)

        self.connection_form = ConnectionFormWidget(initial=initial, parent=self)
        root.addWidget(self.connection_form)

        pin_group = QtWidgets.QGroupBox("次回起動用の4桁パスコード設定")
        pin_form = QtWidgets.QFormLayout(pin_group)
        self.pin_edit = PinInputWidget("4桁の数字", self)
        self.pin_confirm = PinInputWidget("確認用 (4桁)", self)
        pin_form.addRow("4桁パスコード", self.pin_edit)
        pin_form.addRow("パスコード (確認)", self.pin_confirm)
        root.addWidget(pin_group)

        self.error_label = QtWidgets.QLabel("")
        self.error_label.setProperty("role", "error")
        self.error_label.setWordWrap(True)
        root.addWidget(self.error_label)

        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch(1)
        self.cancel_btn = QtWidgets.QPushButton("キャンセル")
        self.cancel_btn.clicked.connect(self.reject)
        self.save_btn = QtWidgets.QPushButton("設定を保存して開始")
        self.save_btn.setProperty("variant", "primary")
        self.save_btn.setDefault(True)
        self.save_btn.clicked.connect(self._save_and_accept)
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.save_btn)
        root.addLayout(buttons)

    def _save_and_accept(self) -> None:
        self.error_label.setText("")
        pin = self.pin_edit.text().strip()
        confirm = self.pin_confirm.text().strip()
        if pin != confirm:
            self.error_label.setText("2つの4桁パスコードが一致していません。")
            return
        try:
            validate_pin(pin)
            config = self.connection_form.build_config()
            self.vault.save(config, pin)
        except (PinError, ConfigValidationError, OSError) as exc:
            self.error_label.setText(str(exc))
            return

        self.unlocked_config = config
        self.accept()


class PinUnlockDialog(QtWidgets.QDialog):
    """Startup gate prompting for the 4-digit passcode to unlock saved AI settings."""

    def __init__(self, vault: PinVault, parent: Optional[Any] = None) -> None:
        """Initialize the 4-digit passcode unlock dialog.

        Args:
            vault: PinVault holding the encrypted AI connection settings.
            parent: Optional parent QWidget.
        """
        super().__init__(parent)
        self.vault = vault
        self.unlocked_config: Optional[AIConnectionConfig] = None
        self.setWindowTitle("MayaAgent ロック解除")
        self.setStyleSheet(MAYA_AGENT_QSS)
        self.resize(420, 260)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        title = QtWidgets.QLabel("MayaAgent ロック解除")
        title.setProperty("role", "title")
        root.addWidget(title)

        summary = vault.summary()
        preset_label = summary.get("preset_label", "保存済みAI接続")
        model = summary.get("model", "")
        host = summary.get("host", "")
        detail_text = f"保存済み接続: {preset_label}"
        if model:
            detail_text += f" / {model}"
        if host:
            detail_text += f" ({host})"
        info_lbl = QtWidgets.QLabel(detail_text)
        info_lbl.setProperty("role", "subtitle")
        info_lbl.setWordWrap(True)
        root.addWidget(info_lbl)

        pin_row = QtWidgets.QHBoxLayout()
        pin_row.addWidget(QtWidgets.QLabel("4桁パスコード:"))
        self.pin_edit = PinInputWidget("4桁の数字", self)
        self.pin_edit.returnPressed.connect(self._unlock)
        pin_row.addWidget(self.pin_edit, 1)
        root.addLayout(pin_row)

        self.error_label = QtWidgets.QLabel("")
        self.error_label.setProperty("role", "error")
        self.error_label.setWordWrap(True)
        root.addWidget(self.error_label)

        buttons = QtWidgets.QHBoxLayout()
        self.reconfigure_btn = QtWidgets.QPushButton("接続設定をやり直す")
        self.reconfigure_btn.setProperty("variant", "ghost")
        self.reconfigure_btn.clicked.connect(self._open_reconfigure)
        buttons.addWidget(self.reconfigure_btn)
        buttons.addStretch(1)

        self.cancel_btn = QtWidgets.QPushButton("キャンセル")
        self.cancel_btn.clicked.connect(self.reject)
        self.unlock_btn = QtWidgets.QPushButton("ロック解除")
        self.unlock_btn.setProperty("variant", "primary")
        self.unlock_btn.setDefault(True)
        self.unlock_btn.clicked.connect(self._unlock)
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.unlock_btn)
        root.addLayout(buttons)

        self.pin_edit.setFocus()

    def _unlock(self) -> None:
        self.error_label.setText("")
        try:
            config = self.vault.unlock(self.pin_edit.text().strip())
        except PinError as exc:
            self.error_label.setText(str(exc))
            self.pin_edit.selectAll()
            self.pin_edit.setFocus()
            return
        self.unlocked_config = config
        self.accept()

    def _open_reconfigure(self) -> None:
        setup = AISetupDialog(self.vault, parent=self)
        if exec_dialog(setup) == QtWidgets.QDialog.Accepted and setup.unlocked_config is not None:
            self.unlocked_config = setup.unlocked_config
            self.accept()


class SettingsDialog(QtWidgets.QDialog):
    """In-app dialog for updating AI connection settings, changing PIN, or resetting vault."""

    def __init__(
        self,
        config: AIConnectionConfig,
        vault: Optional[PinVault] = None,
        parent: Optional[Any] = None,
    ) -> None:
        """Initialize the connection and security settings dialog.

        Args:
            config: Currently active AIConnectionConfig.
            vault: Optional PinVault to persist updates.
            parent: Optional parent QWidget.
        """
        super().__init__(parent)
        self.vault = vault
        self.updated_config: Optional[AIConnectionConfig] = None
        self.vault_reset = False

        self.setWindowTitle("MayaAgent 接続・パスコード設定")
        self.setStyleSheet(MAYA_AGENT_QSS)
        self.resize(520, 480)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        self.connection_form = ConnectionFormWidget(initial=config, parent=self)
        root.addWidget(self.connection_form)

        pin_group = QtWidgets.QGroupBox("保存用4桁パスコード")
        pin_form = QtWidgets.QFormLayout(pin_group)
        self.pin_edit = PinInputWidget("保存に使う4桁数字", self)
        self.pin_confirm = PinInputWidget("確認用 (4桁)", self)
        pin_form.addRow("4桁パスコード", self.pin_edit)
        pin_form.addRow("パスコード (確認)", self.pin_confirm)
        root.addWidget(pin_group)

        self.error_label = QtWidgets.QLabel("")
        self.error_label.setProperty("role", "error")
        self.error_label.setWordWrap(True)
        root.addWidget(self.error_label)

        buttons = QtWidgets.QHBoxLayout()
        if self.vault is not None:
            self.reset_btn = QtWidgets.QPushButton("保存済み設定を削除")
            self.reset_btn.setProperty("variant", "danger")
            self.reset_btn.clicked.connect(self._reset_vault)
            buttons.addWidget(self.reset_btn)
        buttons.addStretch(1)

        cancel_btn = QtWidgets.QPushButton("閉じる")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QtWidgets.QPushButton("設定を保存して反映")
        save_btn.setProperty("variant", "primary")
        save_btn.clicked.connect(self._save)
        buttons.addWidget(cancel_btn)
        buttons.addWidget(save_btn)
        root.addLayout(buttons)

    def _save(self) -> None:
        self.error_label.setText("")
        try:
            config = self.connection_form.build_config()
            if self.vault is not None:
                pin = self.pin_edit.text().strip()
                confirm = self.pin_confirm.text().strip()
                if pin or confirm:
                    if pin != confirm:
                        self.error_label.setText("4桁パスコードが一致していません。")
                        return
                    self.vault.save(config, pin)
                elif not self.vault.exists():
                    self.error_label.setText("設定を保存するには4桁パスコードを入力してください。")
                    return
        except (PinError, ConfigValidationError, OSError) as exc:
            self.error_label.setText(str(exc))
            return

        self.updated_config = config
        self.accept()

    def _reset_vault(self) -> None:
        if self.vault is not None:
            self.vault.reset()
            self.vault_reset = True
            self.accept()


def authenticate_or_setup(vault: PinVault, parent: Optional[Any] = None) -> Optional[AIConnectionConfig]:
    """Prompt the user to unlock saved AI settings or complete first-time setup.

    Args:
        vault: PinVault instance managing persisted settings.
        parent: Optional parent QWidget.

    Returns:
        Unlocked AIConnectionConfig if authenticated, or None if cancelled.
    """
    if vault.exists():
        dialog = PinUnlockDialog(vault, parent=parent)
        if exec_dialog(dialog) == QtWidgets.QDialog.Accepted:
            return dialog.unlocked_config
        return None

    setup = AISetupDialog(vault, parent=parent)
    if exec_dialog(setup) == QtWidgets.QDialog.Accepted:
        return setup.unlocked_config
    return None
