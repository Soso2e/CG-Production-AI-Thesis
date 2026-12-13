# -*- coding: utf-8 -*-
"""Add Local / DeepSeek provider switching to the PySide6 AI LOD UI.

The API key is intentionally kept in memory only. For persistent use, set the
DEEPSEEK_API_KEY environment variable before launching Maya.
"""

from __future__ import annotations

import os
from typing import Any, Dict

from .qt_compat import QtCore, QtWidgets

from .ai.lm_studio_client import LMStudioClient, choose_models


PROVIDER_OPTION_VAR = "SonaTools_AI_LOD_Provider_v1"
LOCAL_PROVIDER = "local"
DEEPSEEK_PROVIDER = "deepseek"
DEEPSEEK_HOST = "api.deepseek.com"
DEEPSEEK_MODEL = "deepseek-flash"  # 画像入力に対応


def _current_provider(window: Any) -> str:
    combo = getattr(window, "provider_combo", None)
    if combo is None:
        return LOCAL_PROVIDER
    return str(combo.currentData() or LOCAL_PROVIDER)


def _save_provider(cmds_module: Any, provider: str) -> None:
    try:
        cmds_module.optionVar(
            stringValue=(PROVIDER_OPTION_VAR, str(provider or LOCAL_PROVIDER))
        )
    except RuntimeError:
        pass


def _load_provider(cmds_module: Any, host: str) -> str:
    try:
        if cmds_module.optionVar(exists=PROVIDER_OPTION_VAR):
            value = str(cmds_module.optionVar(query=PROVIDER_OPTION_VAR) or "")
            if value in (LOCAL_PROVIDER, DEEPSEEK_PROVIDER):
                return value
    except RuntimeError:
        pass
    return DEEPSEEK_PROVIDER if str(host).strip().lower() == DEEPSEEK_HOST else LOCAL_PROVIDER


def _remove_provider(cmds_module: Any) -> None:
    try:
        if cmds_module.optionVar(exists=PROVIDER_OPTION_VAR):
            cmds_module.optionVar(remove=PROVIDER_OPTION_VAR)
    except RuntimeError:
        pass


def install(qt_ui: Any) -> None:
    """Patch the current qt_ui module once and keep existing behavior intact."""
    window_class = qt_ui.AILODWindow
    if getattr(window_class, "_deepseek_provider_patch_installed", False):
        return

    qt_ui.TOOL_VERSION = "0.6.1"

    original_build_ai_tab = window_class._build_ai_tab
    original_connect_signals = window_class._connect_signals
    original_persistent_settings = window_class._persistent_settings
    original_ai_settings = window_class._ai_settings
    original_load_settings = window_class._load_settings
    original_toggle_ai_controls = window_class._toggle_ai_controls
    original_save_settings_silent = window_class._save_settings_silent
    original_save_settings = window_class.save_settings
    original_reset_settings = window_class.reset_settings

    def build_ai_tab(self: Any) -> QtWidgets.QWidget:
        page = original_build_ai_tab(self)
        content = page.widget()
        layout = content.layout()

        provider_box, provider_layout = qt_ui._section("AI Provider")
        provider_form = QtWidgets.QFormLayout()

        self.provider_combo = QtWidgets.QComboBox()
        self.provider_combo.addItem("Local (LM Studio)", LOCAL_PROVIDER)
        self.provider_combo.addItem("DeepSeek API", DEEPSEEK_PROVIDER)
        provider_form.addRow("Provider", self.provider_combo)

        self.api_key_edit = QtWidgets.QLineEdit()
        self.api_key_edit.setEchoMode(QtWidgets.QLineEdit.Password)
        self.api_key_edit.setPlaceholderText(
            "DEEPSEEK_API_KEY 環境変数、またはこのセッション用のキー"
        )
        self.api_key_visibility = QtWidgets.QCheckBox("表示")
        key_row = QtWidgets.QHBoxLayout()
        key_row.addWidget(self.api_key_edit, 1)
        key_row.addWidget(self.api_key_visibility)
        provider_form.addRow("DeepSeek API Key", key_row)

        provider_layout.addLayout(provider_form)
        self.provider_hint = QtWidgets.QLabel(
            "APIキーはMayaの設定へ保存しません。常用する場合は起動前に"
            " DEEPSEEK_API_KEY を設定してください。"
        )
        self.provider_hint.setWordWrap(True)
        self.provider_hint.setObjectName("hintLabel")
        provider_layout.addWidget(self.provider_hint)
        layout.insertWidget(1, provider_box)

        self.provider_box = provider_box
        self.api_key_visibility.toggled.connect(self._set_api_key_visible)
        return page

    def connect_signals(self: Any) -> None:
        original_connect_signals(self)
        self.provider_combo.currentIndexChanged.connect(self._provider_changed)

    def persistent_settings(self: Any) -> Dict[str, Any]:
        values = original_persistent_settings(self)
        values["provider"] = _current_provider(self)
        return values

    def ai_settings(self: Any) -> Dict[str, Any]:
        values = original_ai_settings(self)
        provider = _current_provider(self)
        values["provider"] = provider

        if provider == DEEPSEEK_PROVIDER:
            api_token = (
                self.api_key_edit.text().strip()
                or os.environ.get("DEEPSEEK_API_KEY", "").strip()
            )
            if values.get("evaluation_mode") == "ai_assisted" and not api_token:
                raise ValueError(
                    "DeepSeek API Keyを入力するか、DEEPSEEK_API_KEYを設定してください。"
                )
            values["api_token"] = api_token
            values["planner_model"] = values.get("planner_model") or DEEPSEEK_MODEL
            # deepseek-v4-pro は画像非対応なので、画像は常に対応モデルへ送る。
            values["vision_model"] = DEEPSEEK_MODEL
            values["allow_remote_endpoint"] = True
        else:
            values["api_token"] = (
                self.api_key_edit.text().strip()
                or os.environ.get("AI_LOD_API_TOKEN")
                or os.environ.get("LM_STUDIO_API_TOKEN")
                or "lm-studio"
            )
        return values

    def load_settings(self: Any) -> None:
        original_load_settings(self)
        provider = _load_provider(qt_ui.cmds, self.host_edit.text())
        blocker = QtCore.QSignalBlocker(self.provider_combo)
        index = self.provider_combo.findData(provider)
        self.provider_combo.setCurrentIndex(max(0, index))
        del blocker
        self.api_key_edit.clear()
        self._update_provider_ui()

    def toggle_ai_controls(self: Any) -> None:
        original_toggle_ai_controls(self)
        self._update_provider_ui()

    def save_settings_silent(self: Any) -> None:
        original_save_settings_silent(self)
        _save_provider(qt_ui.cmds, _current_provider(self))

    def save_settings(self: Any) -> None:
        original_save_settings(self)
        _save_provider(qt_ui.cmds, _current_provider(self))

    def reset_settings(self: Any) -> None:
        _remove_provider(qt_ui.cmds)
        original_reset_settings(self)
        self.api_key_edit.clear()
        self._update_provider_ui()

    def set_api_key_visible(self: Any, visible: bool) -> None:
        mode = QtWidgets.QLineEdit.Normal if visible else QtWidgets.QLineEdit.Password
        self.api_key_edit.setEchoMode(mode)

    def update_provider_ui(self: Any) -> None:
        provider = _current_provider(self)
        ai_enabled = self._mode() == "ai_assisted"
        deepseek = provider == DEEPSEEK_PROVIDER
        self.api_key_edit.setEnabled(deepseek)
        self.api_key_visibility.setEnabled(deepseek)
        self.use_vlm_check.setEnabled(ai_enabled)
        self.vision_combo.setEnabled(ai_enabled and not deepseek)
        if deepseek:
            self.provider_hint.setText(
                "DeepSeekは外部APIへアセットの統計・制作意図を送信します。"
                "画像確認を使う場合はプレビュー画像も送信します。"
                "APIキーはMayaの設定へ保存しません。既定モデルは {0} です。".format(
                    DEEPSEEK_MODEL
                )
            )
        else:
            self.provider_hint.setText(
                "ローカルのLM Studioへ接続します。既定は http://127.0.0.1:1234/v1 です。"
            )

    def provider_changed(self: Any) -> None:
        if getattr(self, "_loading_settings", False):
            self._update_provider_ui()
            return

        provider = _current_provider(self)
        self._loading_settings = True
        try:
            if provider == DEEPSEEK_PROVIDER:
                self.mode_combo.setCurrentText("AI-assisted")
                self.protocol_combo.setCurrentText("https")
                self.host_edit.setText(DEEPSEEK_HOST)
                self.port_spin.setValue(443)
                self.path_edit.setText("/v1")
                self._set_model_items(
                    self.planner_combo,
                    qt_ui.AUTO_LLM,
                    self._models,
                    DEEPSEEK_MODEL,
                )
                self._set_model_items(
                    self.vision_combo,
                    qt_ui.AUTO_VLM,
                    self._models,
                    "",
                )
                self.use_vlm_check.setChecked(False)
                self.remote_check.setChecked(True)
            else:
                self.protocol_combo.setCurrentText("http")
                self.host_edit.setText("127.0.0.1")
                self.port_spin.setValue(1234)
                self.path_edit.setText("/v1")
                self._set_model_items(
                    self.planner_combo,
                    qt_ui.AUTO_LLM,
                    self._models,
                    "",
                )
                self._set_model_items(
                    self.vision_combo,
                    qt_ui.AUTO_VLM,
                    self._models,
                    "",
                )
                self.use_vlm_check.setChecked(True)
                self.remote_check.setChecked(False)
        finally:
            self._loading_settings = False

        self._update_provider_ui()
        self._save_settings_silent()
        self.connection_status.setText(
            "DeepSeek APIを使用" if provider == DEEPSEEK_PROVIDER else "Local (LM Studio)を使用"
        )

    def refresh_models(self: Any) -> None:
        self._set_busy(True, "モデル一覧を取得中...")
        try:
            self._save_settings_silent()
            settings = self._ai_settings()
            client = LMStudioClient(
                settings["base_url"],
                timeout_seconds=10,
                api_token=settings["api_token"],
            )
            models = client.list_models()
            if not models:
                raise RuntimeError("Endpointに利用可能なモデルがありません。")
            self._models = list(models)
            explicit_llm = settings["planner_model"]
            explicit_vlm = settings["vision_model"]
            self._set_model_items(self.planner_combo, qt_ui.AUTO_LLM, models, explicit_llm)
            self._set_model_items(self.vision_combo, qt_ui.AUTO_VLM, models, explicit_vlm)
            chosen = choose_models(models, explicit_llm, explicit_vlm)
            message = "接続成功: {0} models / Planner={1} / VLM={2}".format(
                len(models),
                chosen["planner_model"] or "未検出",
                chosen["vision_model"] or "未検出",
            )
            self.connection_status.setText(message)
            self.log(message)
            self._save_settings_silent()
            self._set_status("Endpoint接続成功")
        except Exception as exc:
            try:
                explicit = self._ai_settings().get("planner_model")
            except Exception:
                explicit = ""
            if explicit and "API Key" not in str(exc):
                message = "モデル一覧取得失敗。直接入力モデルを使用: {0}\n{1}".format(
                    explicit, exc
                )
                self.connection_status.setText(message)
                self.log("モデル一覧 WARNING: {0}".format(exc))
                self._set_status("直接入力モデルを使用")
            else:
                self.connection_status.setText("接続失敗: {0}".format(exc))
                self._show_error("Endpoint接続", exc)
        finally:
            self._set_busy(False)

    window_class._build_ai_tab = build_ai_tab
    window_class._connect_signals = connect_signals
    window_class._persistent_settings = persistent_settings
    window_class._ai_settings = ai_settings
    window_class._load_settings = load_settings
    window_class._toggle_ai_controls = toggle_ai_controls
    window_class._save_settings_silent = save_settings_silent
    window_class.save_settings = save_settings
    window_class.reset_settings = reset_settings
    window_class._set_api_key_visible = set_api_key_visible
    window_class._update_provider_ui = update_provider_ui
    window_class._provider_changed = provider_changed
    window_class.refresh_models = refresh_models
    window_class._deepseek_provider_patch_installed = True
