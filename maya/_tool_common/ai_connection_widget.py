# -*- coding: utf-8 -*-
"""Unified PySide6 AI connection and 4-digit passcode widget for SonaTools.

Provides the same preset-driven connection form and 4-digit PIN vault flow as
MayaAgent so all SonaTools AI plugins share a consistent settings UI.

Author: Sona
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional
from urllib import error, request

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:
    from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore

from .ai_connection_vault import (
    AIConnectionConfig,
    ConfigValidationError,
    PROVIDER_PRESETS,
    PinError,
    PinVault,
    validate_endpoint_url,
    validate_pin,
)


def _request_headers(api_key: str) -> Dict[str, str]:
    """Build standard OpenAI-compatible HTTP request headers.

    Args:
        api_key: Optional Bearer token.

    Returns:
        Dictionary of HTTP headers.
    """
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    token = (api_key or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


class ModelListWorker(QtCore.QThread):
    """Fetch available model IDs from an OpenAI-compatible /models endpoint."""

    completed = QtCore.Signal(list)
    failed = QtCore.Signal(str)

    def __init__(self, config: AIConnectionConfig, parent: Optional[Any] = None) -> None:
        """Initialize the model discovery worker.

        Args:
            config: Candidate connection configuration.
            parent: Optional parent QObject.
        """
        super().__init__(parent)
        self.config = config

    def run(self) -> None:
        """Execute the /models HTTP request on a background thread."""
        try:
            base_url = validate_endpoint_url(
                self.config.base_url,
                allow_remote=self.config.allow_remote,
                allow_lan_http=self.config.allow_lan_http,
            )
            req = request.Request(
                base_url + "/models",
                headers=_request_headers(self.config.api_key),
            )
            with request.urlopen(req, timeout=10) as response:
                data = json.loads(response.read(200_000).decode("utf-8", errors="replace"))
            models = data.get("data", []) if isinstance(data, dict) else []
            ids: List[str] = [
                item["id"]
                for item in models
                if isinstance(item, dict) and isinstance(item.get("id"), str)
            ]
            self.completed.emit(sorted(set(ids))[:100])
        except error.HTTPError as exc:
            self.failed.emit(
                f"モデル一覧を取得できませんでした (HTTP {exc.code})。URL・API Key・送信許可を確認してください。"
            )
        except Exception as exc:
            self.failed.emit(
                f"モデル一覧を取得できませんでした ({type(exc).__name__}): {exc}"
            )


class ConnectionTestWorker(QtCore.QThread):
    """Verify live AI endpoint connectivity with a minimal chat request."""

    completed = QtCore.Signal(str)
    failed = QtCore.Signal(str)

    def __init__(self, config: AIConnectionConfig, parent: Optional[Any] = None) -> None:
        """Initialize the connectivity test worker.

        Args:
            config: Validated AIConnectionConfig to probe.
            parent: Optional parent QObject.
        """
        super().__init__(parent)
        self.config = config

    def run(self) -> None:
        """Send a short chat completion probe off Maya's main thread."""
        try:
            validated = self.config.validate(require_model=True)
            payload = json.dumps(
                {
                    "model": validated.model,
                    "messages": [{"role": "user", "content": "Reply with OK."}],
                    "max_tokens": 32,
                    "temperature": 0.0,
                }
            ).encode("utf-8")
            req = request.Request(
                validated.base_url + "/chat/completions",
                data=payload,
                headers=_request_headers(validated.api_key),
                method="POST",
            )
            with request.urlopen(req, timeout=15) as response:
                body = json.loads(response.read(200_000).decode("utf-8", errors="replace"))
            choices = body.get("choices") if isinstance(body, dict) else None
            content = ""
            if isinstance(choices, list) and choices:
                message = choices[0].get("message") if isinstance(choices[0], dict) else {}
                if isinstance(message, dict):
                    content = str(message.get("content") or "")
            self.completed.emit(f"接続成功: 応答を確認しました ({len(content)}文字)")
        except error.HTTPError as exc:
            self.failed.emit(f"接続テスト失敗 (HTTP {exc.code})")
        except Exception as exc:
            self.failed.emit(f"接続テスト失敗: {exc}")


class PinInputWidget(QtWidgets.QLineEdit):
    """Single-line masked input restricted to 4 ASCII digits."""

    def __init__(self, placeholder: str = "4桁数字", parent: Optional[Any] = None) -> None:
        """Initialize the 4-digit passcode input.

        Args:
            placeholder: Placeholder text displayed when empty.
            parent: Optional parent QWidget.
        """
        super().__init__(parent)
        self.setMaxLength(4)
        self.setEchoMode(QtWidgets.QLineEdit.Password)
        self.setPlaceholderText(placeholder)
        regex = QtCore.QRegularExpression(r"^[0-9]{0,4}$")
        self.setValidator(QtGui.QRegularExpressionValidator(regex, self))
        self.setAlignment(QtCore.Qt.AlignCenter)
        self.setMaximumWidth(110)


class UnifiedAIConnectionWidget(QtWidgets.QWidget):
    """Shared preset-based AI connection form with 4-digit passcode vault support."""

    config_changed = QtCore.Signal(object)

    def __init__(
        self,
        vault: Optional[PinVault] = None,
        initial: Optional[AIConnectionConfig] = None,
        parent: Optional[Any] = None,
    ) -> None:
        """Initialize the unified AI connection widget.

        Args:
            vault: Optional PinVault instance (defaults to the shared SonaTools vault).
            initial: Optional initial AIConnectionConfig to display.
            parent: Optional parent QWidget.
        """
        super().__init__(parent)
        self.vault = vault or PinVault()
        self._model_worker: Optional[ModelListWorker] = None
        self._test_worker: Optional[ConnectionTestWorker] = None
        self._syncing = False

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        form = QtWidgets.QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(6)
        self.form = form

        self.preset_combo = QtWidgets.QComboBox()
        for key, meta in PROVIDER_PRESETS.items():
            self.preset_combo.addItem(str(meta["label"]), key)
        form.addRow("接続先プリセット", self.preset_combo)

        self.url_edit = QtWidgets.QLineEdit()
        self.url_edit.setPlaceholderText("http://127.0.0.1:1234/v1")
        form.addRow("API Base URL", self.url_edit)

        model_row = QtWidgets.QHBoxLayout()
        model_row.setSpacing(6)
        self.model_combo = QtWidgets.QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.setInsertPolicy(QtWidgets.QComboBox.NoInsert)
        if self.model_combo.lineEdit() is not None:
            self.model_combo.lineEdit().setPlaceholderText("例: deepseek-v4-flash / qwen2.5-coder")
        self.refresh_btn = QtWidgets.QPushButton("モデル取得")
        self.refresh_btn.clicked.connect(self._fetch_models)
        model_row.addWidget(self.model_combo, 1)
        model_row.addWidget(self.refresh_btn)
        form.addRow("モデルID", model_row)

        self.key_container = QtWidgets.QWidget(self)
        key_row = QtWidgets.QHBoxLayout(self.key_container)
        key_row.setContentsMargins(0, 0, 0, 0)
        key_row.setSpacing(6)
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
        network_layout.setSpacing(4)
        self.remote_check = QtWidgets.QCheckBox("外部API・LANサーバーへの送信を許可する")
        self.lan_http_check = QtWidgets.QCheckBox("LAN上の非暗号化HTTP通信を許可する")
        network_layout.addWidget(self.remote_check)
        network_layout.addWidget(self.lan_http_check)
        form.addRow("", self.network_options_container)

        pin_row = QtWidgets.QHBoxLayout()
        pin_row.setSpacing(6)
        self.pin_edit = PinInputWidget("4桁数字", self)
        self.pin_edit.returnPressed.connect(self.unlock_with_pin)
        self.unlock_btn = QtWidgets.QPushButton("Passで解除")
        self.unlock_btn.clicked.connect(self.unlock_with_pin)
        self.save_pin_btn = QtWidgets.QPushButton("Passで保存")
        self.save_pin_btn.clicked.connect(self.save_with_pin)
        self.lock_btn = QtWidgets.QPushButton("ロック")
        self.lock_btn.clicked.connect(self.lock_session)
        pin_row.addWidget(self.pin_edit)
        pin_row.addWidget(self.unlock_btn)
        pin_row.addWidget(self.save_pin_btn)
        pin_row.addWidget(self.lock_btn)
        pin_row.addStretch(1)
        form.addRow("4桁パスコード", pin_row)

        layout.addLayout(form)

        self.vault_summary_label = QtWidgets.QLabel("")
        self.vault_summary_label.setObjectName("mutedLabel")
        self.vault_summary_label.setWordWrap(True)
        layout.addWidget(self.vault_summary_label)

        test_row = QtWidgets.QHBoxLayout()
        test_row.setSpacing(8)
        self.test_btn = QtWidgets.QPushButton("接続テスト")
        self.test_btn.clicked.connect(self._run_connection_test)
        self.status_label = QtWidgets.QLabel("未接続")
        self.status_label.setObjectName("mutedLabel")
        self.status_label.setWordWrap(True)
        test_row.addWidget(self.test_btn)
        test_row.addWidget(self.status_label, 1)
        layout.addLayout(test_row)

        self.preset_combo.currentIndexChanged.connect(self._on_preset_changed)
        self.url_edit.textChanged.connect(self._emit_changed)
        self.model_combo.currentTextChanged.connect(self._emit_changed)
        self.key_edit.textChanged.connect(self._emit_changed)
        self.remote_check.toggled.connect(self._emit_changed)
        self.lan_http_check.toggled.connect(self._emit_changed)

        if initial is not None:
            self.set_config(initial, emit_signal=False)
        else:
            self._apply_preset(preserve_model=False)
            env_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
            if env_key and self.preset_combo.currentData() == "deepseek":
                self.key_edit.setText(env_key)
        self.refresh_vault_state()

    def _toggle_key_visibility(self, checked: bool) -> None:
        """Toggle plaintext visibility for the API key input."""
        mode = QtWidgets.QLineEdit.Normal if checked else QtWidgets.QLineEdit.Password
        self.key_edit.setEchoMode(mode)
        self.show_key_btn.setText("隠す" if checked else "表示")

    def _set_row_visible(self, field_widget: Any, visible: bool) -> None:
        """Show or hide a QFormLayout field along with its label.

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
        if self._syncing:
            return
        self._apply_preset(preserve_model=False)
        self._emit_changed()

    def _apply_preset(self, *, preserve_model: bool) -> None:
        """Update field defaults and visibility to match the selected preset.

        Args:
            preserve_model: When True, keep the current model text unchanged.
        """
        self._syncing = True
        try:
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
        finally:
            self._syncing = False

    def set_config(self, config: AIConnectionConfig, *, emit_signal: bool = True) -> None:
        """Populate form fields from an AIConnectionConfig instance.

        Args:
            config: Configuration values to apply.
            emit_signal: Whether to emit config_changed after updating.
        """
        self._syncing = True
        try:
            idx = self.preset_combo.findData(config.provider_preset)
            self.preset_combo.setCurrentIndex(max(0, idx))
        finally:
            self._syncing = False
        self._apply_preset(preserve_model=True)
        self._syncing = True
        try:
            if config.base_url:
                self.url_edit.setText(config.base_url)
            self.model_combo.setEditText(config.model)
            self.key_edit.setText(config.api_key)
            self.remote_check.setChecked(config.allow_remote)
            self.lan_http_check.setChecked(config.allow_lan_http)
        finally:
            self._syncing = False
        if emit_signal:
            self._emit_changed()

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

    def refresh_vault_state(self) -> None:
        """Update vault status text and button enabled state."""
        has_vault = self.vault.exists()
        self.unlock_btn.setEnabled(has_vault)
        if has_vault:
            summary = self.vault.summary()
            preset_label = summary.get("preset_label") or "保存済みAI接続"
            model = summary.get("model") or ""
            host = summary.get("host") or ""
            parts = [f"保存済み接続: {preset_label}"]
            if model:
                parts.append(model)
            detail = " / ".join(parts)
            if host:
                detail += f" ({host})"
            self.vault_summary_label.setText(
                detail + " — 4桁パスコード入力で全AIツール共通の設定を解除できます。"
            )
        else:
            self.vault_summary_label.setText(
                "4桁パスコードで保存すると、MayaAgent等の他AIツールと接続設定・API Keyを共有できます。"
            )

    def save_with_pin(self) -> bool:
        """Encrypt and save current connection settings with the entered 4-digit PIN.

        Returns:
            True when saved successfully, False otherwise.
        """
        try:
            pin = validate_pin(self.pin_edit.text().strip())
            config = self.raw_config().validate(require_model=False)
            self.vault.save(config, pin)
            self.pin_edit.clear()
            self.refresh_vault_state()
            self.status_label.setText("4桁パスコードで接続設定を保存しました。")
            self._emit_changed()
            return True
        except (PinError, ConfigValidationError, OSError) as exc:
            self.status_label.setText(f"保存失敗: {exc}")
            return False

    def unlock_with_pin(self) -> Optional[AIConnectionConfig]:
        """Unlock saved connection settings using the entered 4-digit PIN.

        Returns:
            Unlocked AIConnectionConfig on success, or None on failure.
        """
        try:
            config = self.vault.unlock(self.pin_edit.text().strip())
            self.pin_edit.clear()
            self.set_config(config, emit_signal=True)
            self.status_label.setText(f"ロック解除しました: {config.display_label}")
            return config
        except (PinError, ConfigValidationError) as exc:
            self.status_label.setText(f"解除失敗: {exc}")
            return None

    def lock_session(self) -> None:
        """Clear the API key and PIN from memory for the current session."""
        self.key_edit.clear()
        self.pin_edit.clear()
        self.status_label.setText("API Keyをロックしました。")
        self._emit_changed()

    def _emit_changed(self, *_args: Any) -> None:
        """Emit config_changed unless currently performing an internal sync."""
        if not self._syncing:
            self.config_changed.emit(self.raw_config())

    def _fetch_models(self) -> None:
        """Fetch models from /models on a background thread."""
        if self._model_worker is not None and self._model_worker.isRunning():
            return
        raw = self.raw_config()
        try:
            validate_endpoint_url(
                raw.base_url,
                allow_remote=raw.allow_remote,
                allow_lan_http=raw.allow_lan_http,
            )
        except ConfigValidationError as exc:
            self.status_label.setText(str(exc))
            return

        self.refresh_btn.setEnabled(False)
        self.status_label.setText("モデル一覧を取得中...")
        self._model_worker = ModelListWorker(raw, self)
        self._model_worker.completed.connect(self._on_models_loaded)
        self._model_worker.failed.connect(lambda msg: self.status_label.setText(msg))
        self._model_worker.finished.connect(lambda: self.refresh_btn.setEnabled(True))
        self._model_worker.start()

    def _on_models_loaded(self, names: List[str]) -> None:
        """Populate model combo items after /models completes."""
        current = self.model_combo.currentText().strip()
        self._syncing = True
        try:
            self.model_combo.clear()
            self.model_combo.addItems(names)
            self.model_combo.setEditText(current or (names[0] if names else ""))
        finally:
            self._syncing = False
        self.status_label.setText(f"モデルを取得しました ({len(names)}件)")
        self._emit_changed()

    def _run_connection_test(self) -> None:
        """Run a background connection probe against /chat/completions."""
        if self._test_worker is not None and self._test_worker.isRunning():
            return
        try:
            config = self.raw_config().validate(require_model=True)
        except ConfigValidationError as exc:
            self.status_label.setText(str(exc))
            return

        self.test_btn.setEnabled(False)
        self.status_label.setText("接続テストを実行中...")
        self._test_worker = ConnectionTestWorker(config, self)
        self._test_worker.completed.connect(lambda msg: self.status_label.setText(msg))
        self._test_worker.failed.connect(lambda msg: self.status_label.setText(msg))
        self._test_worker.finished.connect(lambda: self.test_btn.setEnabled(True))
        self._test_worker.start()
