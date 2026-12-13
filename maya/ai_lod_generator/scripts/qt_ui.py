# -*- coding: utf-8 -*-
"""PySide6 UI for AI LOD Generator running inside Maya."""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

import maya.OpenMayaUI as omui
import maya.cmds as cmds
from .qt_compat import QtCore, QtGui, QtWidgets, wrapInstance

from . import candidate_generator, diagnostics, report, scene_analyzer, settings_store, facade
from .ai.lm_studio_client import LMStudioClient, choose_models
from .semantic import presets as semantic_presets
from .semantic import workflow as semantic_workflow


TOOL_VERSION = "0.6.0"
WINDOW_OBJECT_NAME = "SonaToolsAILODGenerator"
TAB_OPTION_VAR = "SonaTools_AI_LOD_SelectedTab_v2"
AUTO_LLM = "<Auto: Qwen text>"
AUTO_VLM = "<Auto: Qwen vision>"


def _maya_main_window() -> Optional[QtWidgets.QWidget]:
    if wrapInstance is None:
        return None
    pointer = omui.MQtUtil.mainWindow()
    if not pointer:
        return None
    return wrapInstance(int(pointer), QtWidgets.QWidget)


def _scroll_page() -> tuple[QtWidgets.QScrollArea, QtWidgets.QVBoxLayout]:
    area = QtWidgets.QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QtWidgets.QFrame.NoFrame)
    content = QtWidgets.QWidget()
    layout = QtWidgets.QVBoxLayout(content)
    layout.setContentsMargins(12, 12, 12, 12)
    layout.setSpacing(10)
    area.setWidget(content)
    return area, layout


def _section(title: str) -> tuple[QtWidgets.QGroupBox, QtWidgets.QVBoxLayout]:
    box = QtWidgets.QGroupBox(title)
    layout = QtWidgets.QVBoxLayout(box)
    layout.setContentsMargins(12, 14, 12, 12)
    layout.setSpacing(8)
    return box, layout


class AILODWindow(QtWidgets.QDialog):
    """Main PySide6 window for Semantic LOD, generation, and AI diagnostics."""

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent or _maya_main_window())
        self.setObjectName(WINDOW_OBJECT_NAME)
        self.setWindowTitle("AI LOD Generator v{0}".format(TOOL_VERSION))
        self.setWindowFlag(QtCore.Qt.WindowContextHelpButtonHint, False)
        self.setAttribute(QtCore.Qt.WA_DeleteOnClose, True)
        self.resize(900, 720)
        self.setMinimumSize(760, 600)

        self.last_report: Optional[Dict[str, Any]] = None
        self.semantic_reports: Dict[str, Dict[str, Any]] = {}
        self.semantic_overlays: Dict[str, str] = {}
        self._models: List[str] = []
        self._loading_settings = False
        self._progress_dialog: Optional[QtWidgets.QProgressDialog] = None
        self._preset_labels = {
            label: key for key, label in semantic_presets.preset_items()
        }

        self._build_ui()
        self._connect_signals()
        self._load_settings()
        self.refresh_selection()
        self._restore_tab()
        self._toggle_ai_controls()
        self._apply_style()

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 8)
        root.setSpacing(8)

        header = QtWidgets.QLabel(
            "制作意図の解析、Semantic Importance Map、LOD生成、"
            "ローカルLLM/VLM評価を一つの画面で管理します。"
        )
        header.setWordWrap(True)
        header.setObjectName("headerLabel")
        root.addWidget(header)

        self.tabs = QtWidgets.QTabWidget()
        self.tabs.setDocumentMode(True)
        root.addWidget(self.tabs, 1)

        self.tabs.addTab(self._build_mesh_tab(), "メッシュ")
        self.tabs.addTab(self._build_semantic_tab(), "Semantic")
        self.tabs.addTab(self._build_lod_tab(), "LOD生成")
        self.tabs.addTab(self._build_ai_tab(), "AI設定")
        self.tabs.addTab(self._build_log_tab(), "ログ")

        footer = QtWidgets.QHBoxLayout()
        self.footer_status = QtWidgets.QLabel("準備完了")
        self.version_label = QtWidgets.QLabel("v{0}".format(TOOL_VERSION))
        self.version_label.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        footer.addWidget(self.footer_status, 1)
        footer.addWidget(self.version_label)
        root.addLayout(footer)

    def _build_mesh_tab(self) -> QtWidgets.QWidget:
        page, layout = _scroll_page()
        intro = QtWidgets.QLabel(
            "Mayaで選択中のポリゴンメッシュを確認し、LOD生成前の統計を解析します。"
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        box, box_layout = _section("対象メッシュ")
        self.mesh_list = QtWidgets.QListWidget()
        self.mesh_list.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.mesh_list.setMinimumHeight(220)
        box_layout.addWidget(self.mesh_list)

        buttons = QtWidgets.QHBoxLayout()
        self.refresh_selection_button = QtWidgets.QPushButton("選択を更新")
        self.select_listed_button = QtWidgets.QPushButton("一覧をMayaで選択")
        self.analyze_button = QtWidgets.QPushButton("解析")
        buttons.addWidget(self.refresh_selection_button)
        buttons.addWidget(self.select_listed_button)
        buttons.addStretch(1)
        buttons.addWidget(self.analyze_button)
        box_layout.addLayout(buttons)
        layout.addWidget(box)

        note = QtWidgets.QLabel(
            "各タブの処理対象はMayaの現在選択です。"
            "別のモデルへ切り替えた後は「選択を更新」を押してください。"
        )
        note.setWordWrap(True)
        note.setObjectName("hintLabel")
        layout.addWidget(note)
        layout.addStretch(1)
        return page

    def _build_semantic_tab(self) -> QtWidgets.QWidget:
        page, layout = _scroll_page()
        intro = QtWidgets.QLabel(
            "用途と制作意図から、部位ごとのSemantic / Silhouette / "
            "Deformation / Texture / Gameplay重要度を生成します。"
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        intent_box, intent_layout = _section("Production Intent")
        form = QtWidgets.QFormLayout()
        self.semantic_preset_combo = QtWidgets.QComboBox()
        for _key, label in semantic_presets.preset_items():
            self.semantic_preset_combo.addItem(label)
        self.semantic_prompt_edit = QtWidgets.QPlainTextEdit()
        self.semantic_prompt_edit.setMinimumHeight(130)
        self.semantic_prompt_edit.setPlainText(
            semantic_presets.get_preset("third_person_character")["prompt"]
        )
        form.addRow("Use Case", self.semantic_preset_combo)
        form.addRow("制作意図", self.semantic_prompt_edit)
        intent_layout.addLayout(form)

        semantic_buttons = QtWidgets.QHBoxLayout()
        self.generate_semantic_button = QtWidgets.QPushButton("重要度マップを生成")
        self.generate_semantic_button.setObjectName("primaryButton")
        self.visualize_semantic_button = QtWidgets.QPushButton("マップを表示")
        semantic_buttons.addWidget(self.generate_semantic_button, 1)
        semantic_buttons.addWidget(self.visualize_semantic_button)
        intent_layout.addLayout(semantic_buttons)
        layout.addWidget(intent_box)

        edit_box, edit_layout = _section("表示・手動補正")
        edit_form = QtWidgets.QFormLayout()
        self.semantic_channel_combo = QtWidgets.QComboBox()
        self.semantic_channel_combo.addItems(list(semantic_presets.CHANNELS))
        self.semantic_value_spin = QtWidgets.QDoubleSpinBox()
        self.semantic_value_spin.setRange(0.0, 1.0)
        self.semantic_value_spin.setDecimals(3)
        self.semantic_value_spin.setSingleStep(0.05)
        self.semantic_value_spin.setValue(1.0)
        edit_form.addRow("Display Channel", self.semantic_channel_combo)
        edit_form.addRow("Manual Value", self.semantic_value_spin)
        edit_layout.addLayout(edit_form)
        self.apply_override_button = QtWidgets.QPushButton("選択Faceへ手動値を適用")
        edit_layout.addWidget(self.apply_override_button)
        layout.addWidget(edit_box)

        hint = QtWidgets.QLabel(
            "AIはMaya側で検出したMaterial、Selection Set、Object、"
            "Skin Influenceなどの許可済みRegion IDだけを使用します。"
        )
        hint.setWordWrap(True)
        hint.setObjectName("hintLabel")
        layout.addWidget(hint)
        layout.addStretch(1)
        return page

    def _build_lod_tab(self) -> QtWidgets.QWidget:
        page, layout = _scroll_page()
        intro = QtWidgets.QLabel(
            "残存率と保持条件を設定し、各LODで複数候補を生成・評価します。"
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        target_box, target_layout = _section("LOD残存率")
        target_form = QtWidgets.QFormLayout()
        self.lod_spins: Dict[int, QtWidgets.QDoubleSpinBox] = {}
        for level, value in ((1, 50.0), (2, 25.0), (3, 10.0)):
            spin = QtWidgets.QDoubleSpinBox()
            spin.setRange(1.0, 99.0)
            spin.setSuffix(" %")
            spin.setDecimals(1)
            spin.setValue(value)
            self.lod_spins[level] = spin
            target_form.addRow("LOD{0}".format(level), spin)
        self.spread_spin = QtWidgets.QDoubleSpinBox()
        self.spread_spin.setRange(0.0, 20.0)
        self.spread_spin.setSuffix(" %")
        self.spread_spin.setDecimals(1)
        self.spread_spin.setValue(8.0)
        target_form.addRow("候補幅", self.spread_spin)
        target_layout.addLayout(target_form)
        layout.addWidget(target_box)

        preserve_box, preserve_layout = _section("Preserve")
        preserve_grid = QtWidgets.QGridLayout()
        self.preserve_checks: Dict[str, QtWidgets.QCheckBox] = {}
        items = (
            ("border", "外周境界"),
            ("uv_border", "UV境界"),
            ("hard_edge", "ハードエッジ"),
            ("material_border", "マテリアル境界"),
            ("crease_edge", "クリース"),
            ("topology", "トポロジー維持"),
        )
        for index, (key, label) in enumerate(items):
            check = QtWidgets.QCheckBox(label)
            check.setChecked(True)
            self.preserve_checks[key] = check
            preserve_grid.addWidget(check, index // 2, index % 2)
        preserve_layout.addLayout(preserve_grid)
        layout.addWidget(preserve_box)

        actions = QtWidgets.QHBoxLayout()
        self.generate_lod_button = QtWidgets.QPushButton("LOD1〜LOD3を生成")
        self.generate_lod_button.setObjectName("primaryButton")
        self.generate_lod_button.setMinimumHeight(42)
        self.export_button = QtWidgets.QPushButton("JSONを書き出す")
        self.export_button.setMinimumHeight(42)
        actions.addWidget(self.generate_lod_button, 1)
        actions.addWidget(self.export_button)
        layout.addLayout(actions)
        layout.addStretch(1)
        return page

    def _build_ai_tab(self) -> QtWidgets.QWidget:
        page, layout = _scroll_page()
        intro = QtWidgets.QLabel(
            "LM StudioまたはOpenAI互換Endpointへの接続、モデル選択、"
            "設定保存、Maya実機診断を管理します。"
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        mode_box, mode_layout = _section("Evaluation Mode")
        mode_form = QtWidgets.QFormLayout()
        self.mode_combo = QtWidgets.QComboBox()
        self.mode_combo.addItems(["Rule-based", "AI-assisted"])
        mode_form.addRow("Mode", self.mode_combo)
        mode_layout.addLayout(mode_form)
        layout.addWidget(mode_box)

        endpoint_box, endpoint_layout = _section("Endpoint")
        endpoint_form = QtWidgets.QFormLayout()
        self.protocol_combo = QtWidgets.QComboBox()
        self.protocol_combo.addItems(["http", "https"])
        self.host_edit = QtWidgets.QLineEdit("127.0.0.1")
        self.port_spin = QtWidgets.QSpinBox()
        self.port_spin.setRange(1, 65535)
        self.port_spin.setValue(1234)
        self.path_edit = QtWidgets.QLineEdit("/v1")
        endpoint_form.addRow("Protocol", self.protocol_combo)
        endpoint_form.addRow("Host", self.host_edit)
        endpoint_form.addRow("Port", self.port_spin)
        endpoint_form.addRow("API Path", self.path_edit)
        endpoint_layout.addLayout(endpoint_form)
        layout.addWidget(endpoint_box)

        models_box, models_layout = _section("Models")
        models_form = QtWidgets.QFormLayout()
        self.planner_combo = QtWidgets.QComboBox()
        self.planner_combo.setEditable(True)
        self.vision_combo = QtWidgets.QComboBox()
        self.vision_combo.setEditable(True)
        self._set_model_items(self.planner_combo, AUTO_LLM, [], "")
        self._set_model_items(self.vision_combo, AUTO_VLM, [], "")
        models_form.addRow("Planner Model", self.planner_combo)
        models_form.addRow("Vision Model", self.vision_combo)
        models_layout.addLayout(models_form)

        self.use_vlm_check = QtWidgets.QCheckBox("Viewport画像をVLMで比較")
        self.use_vlm_check.setChecked(False)
        self.retry_spin = QtWidgets.QSpinBox()
        self.retry_spin.setRange(0, 2)
        self.retry_spin.setValue(1)
        self.remote_check = QtWidgets.QCheckBox("localhost以外への送信を許可")
        option_form = QtWidgets.QFormLayout()
        option_form.addRow("", self.use_vlm_check)
        option_form.addRow("AI再試行", self.retry_spin)
        option_form.addRow("", self.remote_check)
        models_layout.addLayout(option_form)
        layout.addWidget(models_box)
        self.ai_controls = [endpoint_box, models_box]

        button_grid = QtWidgets.QGridLayout()
        self.refresh_models_button = QtWidgets.QPushButton("接続・モデル一覧を更新")
        self.run_diagnostics_button = QtWidgets.QPushButton("Maya + LLM/VLM診断")
        self.save_settings_button = QtWidgets.QPushButton("設定を保存")
        self.reset_settings_button = QtWidgets.QPushButton("設定を初期化")
        button_grid.addWidget(self.refresh_models_button, 0, 0)
        button_grid.addWidget(self.run_diagnostics_button, 0, 1)
        button_grid.addWidget(self.save_settings_button, 1, 0)
        button_grid.addWidget(self.reset_settings_button, 1, 1)
        layout.addLayout(button_grid)

        self.connection_status = QtWidgets.QLabel("未接続")
        self.connection_status.setWordWrap(True)
        self.connection_status.setObjectName("statusPanel")
        layout.addWidget(self.connection_status)

        hint = QtWidgets.QLabel(
            "モデル欄は候補から選択でき、直接モデルIDを入力することもできます。"
            "DeepSeek等で /models が使えない場合は直接入力してください。"
        )
        hint.setWordWrap(True)
        hint.setObjectName("hintLabel")
        layout.addWidget(hint)
        layout.addStretch(1)
        return page

    def _build_log_tab(self) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        toolbar = QtWidgets.QHBoxLayout()
        toolbar.addWidget(QtWidgets.QLabel("解析・生成・AI接続・診断ログ"))
        toolbar.addStretch(1)
        self.clear_log_button = QtWidgets.QPushButton("ログをクリア")
        toolbar.addWidget(self.clear_log_button)
        layout.addLayout(toolbar)
        self.log_edit = QtWidgets.QPlainTextEdit()
        self.log_edit.setReadOnly(True)
        self.log_edit.setLineWrapMode(QtWidgets.QPlainTextEdit.NoWrap)
        self.log_edit.setFont(
            QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.FixedFont)
        )
        layout.addWidget(self.log_edit, 1)
        return page

    def _connect_signals(self) -> None:
        self.refresh_selection_button.clicked.connect(self.refresh_selection)
        self.select_listed_button.clicked.connect(self.select_listed_meshes)
        self.analyze_button.clicked.connect(self.analyze_selection)
        self.semantic_preset_combo.currentIndexChanged.connect(self._preset_changed)
        self.generate_semantic_button.clicked.connect(self.generate_semantic_map)
        self.visualize_semantic_button.clicked.connect(self.visualize_semantic_map)
        self.apply_override_button.clicked.connect(self.apply_semantic_override)
        self.generate_lod_button.clicked.connect(self.generate_lods)
        self.export_button.clicked.connect(self.export_report)
        self.mode_combo.currentIndexChanged.connect(self._ai_setting_changed)
        self.protocol_combo.currentIndexChanged.connect(self._ai_setting_changed)
        self.host_edit.editingFinished.connect(self._ai_setting_changed)
        self.port_spin.valueChanged.connect(self._ai_setting_changed)
        self.path_edit.editingFinished.connect(self._ai_setting_changed)
        self.planner_combo.currentTextChanged.connect(self._ai_setting_changed)
        self.vision_combo.currentTextChanged.connect(self._ai_setting_changed)
        self.use_vlm_check.toggled.connect(self._ai_setting_changed)
        self.retry_spin.valueChanged.connect(self._ai_setting_changed)
        self.remote_check.toggled.connect(self._ai_setting_changed)
        self.refresh_models_button.clicked.connect(self.refresh_models)
        self.run_diagnostics_button.clicked.connect(self.run_diagnostics)
        self.save_settings_button.clicked.connect(self.save_settings)
        self.reset_settings_button.clicked.connect(self.reset_settings)
        self.clear_log_button.clicked.connect(self.log_edit.clear)
        self.tabs.currentChanged.connect(self._tab_changed)

    def _apply_style(self) -> None:
        self.setStyleSheet(
            """
            QLabel#headerLabel { font-size: 14px; font-weight: 600; padding: 8px 10px;
                border: 1px solid palette(mid); border-radius: 5px; background: palette(base); }
            QLabel#hintLabel { color: palette(mid); }
            QLabel#statusPanel { padding: 10px; border: 1px solid palette(mid);
                border-radius: 5px; background: palette(base); }
            QPushButton { min-height: 28px; padding: 3px 10px; }
            QPushButton#primaryButton { font-weight: 600; min-height: 34px; }
            QGroupBox { font-weight: 600; margin-top: 8px; }
            QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 0 4px; }
            QTabBar::tab { min-width: 105px; min-height: 28px; }
            """
        )

    def _mode(self) -> str:
        return "ai_assisted" if self.mode_combo.currentText() == "AI-assisted" else "rule_based"

    @staticmethod
    def _model_value(combo: QtWidgets.QComboBox, auto_label: str) -> str:
        value = combo.currentText().strip()
        return "" if value == auto_label else value

    def _set_model_items(
        self,
        combo: QtWidgets.QComboBox,
        auto_label: str,
        models: Iterable[str],
        selected: str,
    ) -> None:
        blocker = QtCore.QSignalBlocker(combo)
        combo.clear()
        combo.addItem(auto_label)
        for model in sorted(set(str(item) for item in models if str(item).strip())):
            combo.addItem(model)
        selected = str(selected or "").strip()
        if selected:
            index = combo.findText(selected)
            if index < 0:
                combo.addItem(selected)
                index = combo.findText(selected)
            combo.setCurrentIndex(index)
        else:
            combo.setCurrentIndex(0)
        del blocker

    def _persistent_settings(self) -> Dict[str, Any]:
        return {
            "evaluation_mode": self._mode(),
            "protocol": self.protocol_combo.currentText(),
            "host": self.host_edit.text().strip(),
            "port": self.port_spin.value(),
            "api_path": self.path_edit.text().strip(),
            "planner_model": self._model_value(self.planner_combo, AUTO_LLM),
            "vision_model": self._model_value(self.vision_combo, AUTO_VLM),
            "use_vlm": self.use_vlm_check.isChecked(),
            "max_retry_rounds": self.retry_spin.value(),
            "allow_remote_endpoint": self.remote_check.isChecked(),
        }

    def _ai_settings(self) -> Dict[str, Any]:
        values = self._persistent_settings()
        values["base_url"] = settings_store.build_base_url(
            values["protocol"], values["host"], values["port"], values["api_path"]
        )
        values["timeout_seconds"] = 90.0
        values["temperature"] = 0.1
        return values

    def _generation_settings(self) -> Dict[str, Any]:
        return {
            "remaining_ratios": {
                level: spin.value() / 100.0 for level, spin in self.lod_spins.items()
            },
            "candidate_spread": self.spread_spin.value() / 100.0,
            "preserve": {
                key: check.isChecked() for key, check in self.preserve_checks.items()
            },
            "ai": self._ai_settings(),
        }

    def _load_settings(self) -> None:
        values = settings_store.normalize_persistent_settings(
            settings_store.load_settings(cmds)
        )
        self._loading_settings = True
        try:
            self.mode_combo.setCurrentText(
                "AI-assisted" if values["evaluation_mode"] == "ai_assisted" else "Rule-based"
            )
            self.protocol_combo.setCurrentText(values["protocol"])
            self.host_edit.setText(values["host"])
            self.port_spin.setValue(int(values["port"]))
            self.path_edit.setText(values["api_path"])
            self._set_model_items(self.planner_combo, AUTO_LLM, self._models, values["planner_model"])
            self._set_model_items(self.vision_combo, AUTO_VLM, self._models, values["vision_model"])
            self.use_vlm_check.setChecked(values["use_vlm"])
            self.retry_spin.setValue(values["max_retry_rounds"])
            self.remote_check.setChecked(values["allow_remote_endpoint"])
        finally:
            self._loading_settings = False

    def _ai_setting_changed(self, *_args: Any) -> None:
        self._toggle_ai_controls()
        if not self._loading_settings:
            self._save_settings_silent()

    def _toggle_ai_controls(self) -> None:
        enabled = self._mode() == "ai_assisted"
        for widget in self.ai_controls:
            widget.setEnabled(enabled)
        self.refresh_models_button.setEnabled(enabled)
        self.run_diagnostics_button.setEnabled(enabled)

    def _save_settings_silent(self) -> None:
        try:
            settings_store.save_settings(cmds, self._persistent_settings())
        except Exception:
            pass

    def save_settings(self) -> None:
        try:
            saved = settings_store.save_settings(cmds, self._persistent_settings())
            url = settings_store.build_base_url(
                saved["protocol"], saved["host"], saved["port"], saved["api_path"]
            )
            self._set_status("設定保存済み: {0}".format(url))
            self.log("AI Endpoint設定を保存しました。")
        except Exception as exc:
            self._show_error("設定保存", exc)

    def reset_settings(self) -> None:
        self._models = []
        settings_store.reset_settings(cmds)
        self._load_settings()
        self._toggle_ai_controls()
        self.connection_status.setText("未接続")
        self._set_status("設定を初期化しました。")
        self.log("AI Endpoint設定を初期値へ戻しました。")

    def _tab_changed(self, index: int) -> None:
        try:
            cmds.optionVar(intValue=(TAB_OPTION_VAR, int(index)))
        except RuntimeError:
            pass

    def _restore_tab(self) -> None:
        index = 0
        try:
            if cmds.optionVar(exists=TAB_OPTION_VAR):
                index = int(cmds.optionVar(query=TAB_OPTION_VAR))
        except (TypeError, ValueError, RuntimeError):
            index = 0
        self.tabs.setCurrentIndex(max(0, min(self.tabs.count() - 1, index)))

    def log(self, message: str) -> None:
        self.log_edit.appendPlainText(str(message).rstrip())
        scroll = self.log_edit.verticalScrollBar()
        scroll.setValue(scroll.maximum())

    def _set_status(self, message: str) -> None:
        self.footer_status.setText(str(message))

    def _show_error(self, title: str, error: Exception) -> None:
        message = str(error)
        self.log("{0} ERROR: {1}".format(title, message))
        self._set_status("{0}: 失敗".format(title))
        QtWidgets.QMessageBox.critical(self, title, message)

    def _selected_meshes(self) -> List[str]:
        return scene_analyzer.resolve_mesh_transforms()

    def _current_semantic_report(self) -> Optional[Dict[str, Any]]:
        for mesh in self._selected_meshes():
            if mesh in self.semantic_reports:
                return self.semantic_reports[mesh]
        return next(iter(self.semantic_reports.values()), None)

    def _set_busy(self, busy: bool, message: str = "") -> None:
        self.tabs.setEnabled(not busy)
        if busy:
            self._set_status(message or "処理中...")
            QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        else:
            QtWidgets.QApplication.restoreOverrideCursor()
        QtWidgets.QApplication.processEvents()

    @QtCore.Slot()
    def refresh_selection(self) -> None:
        meshes = self._selected_meshes()
        self.mesh_list.clear()
        self.mesh_list.addItems(meshes)
        self.log("選択: {0} mesh(es)".format(len(meshes)))
        self._set_status("{0}メッシュ選択中".format(len(meshes)))

    @QtCore.Slot()
    def select_listed_meshes(self) -> None:
        items = self.mesh_list.selectedItems() or [
            self.mesh_list.item(index) for index in range(self.mesh_list.count())
        ]
        meshes = [item.text() for item in items if cmds.objExists(item.text())]
        if meshes:
            cmds.select(meshes, replace=True)
            self.log("Maya選択を更新: {0}".format(", ".join(meshes)))

    @QtCore.Slot()
    def analyze_selection(self) -> None:
        try:
            for data in facade.analyze(scene_analyzer.resolve_mesh_transforms())['meshes']:
                self.log(
                    "{0}: V={1} F={2} Tri={3} UV={4} NM={5}".format(
                        data["short_name"], data["vertices"], data["faces"],
                        data["triangles"], data["uv_coordinates"],
                        data["non_manifold_vertices"] + data["non_manifold_edges"],
                    )
                )
            self.tabs.setCurrentIndex(4)
            self._set_status("解析完了")
        except Exception as exc:
            self._show_error("メッシュ解析", exc)

    @QtCore.Slot()
    def _preset_changed(self) -> None:
        key = self._preset_labels.get(self.semantic_preset_combo.currentText(), "custom")
        self.semantic_prompt_edit.setPlainText(semantic_presets.get_preset(key)["prompt"])

    @QtCore.Slot()
    def generate_semantic_map(self) -> None:
        meshes = self._selected_meshes()
        if not meshes:
            QtWidgets.QMessageBox.warning(self, "Semantic LOD", "ポリゴンメッシュを選択してください。")
            return
        preset_name = self._preset_labels.get(self.semantic_preset_combo.currentText(), "custom")
        prompt = self.semantic_prompt_edit.toPlainText()
        self._set_busy(True, "Semantic Map生成中...")
        try:
            for mesh in meshes:
                semantic = semantic_workflow.generate_semantic_map(
                    transform=mesh,
                    user_prompt=prompt,
                    preset_name=preset_name,
                    ai_settings=self._ai_settings(),
                    tool_version=TOOL_VERSION,
                )
                self.semantic_reports[mesh] = semantic
                planning = semantic["planning"]
                semantic_map = semantic["semantic_map"]
                self.log(
                    "Semantic Map: {0} / Mode={1} / Regions={2} / Unresolved={3}".format(
                        semantic["source_stats"]["short_name"], planning["mode"],
                        len(semantic["regions"]), len(semantic_map["unresolved_region_ids"]),
                    )
                )
                if planning.get("fallback_used"):
                    self.log("  fallback: {0}".format(planning.get("fallback_reason")))
                QtWidgets.QApplication.processEvents()
            self._set_status("Semantic Map生成完了")
        except Exception as exc:
            self._show_error("Semantic Map生成", exc)
        finally:
            self._set_busy(False)

    @QtCore.Slot()
    def visualize_semantic_map(self) -> None:
        semantic = self._current_semantic_report()
        if not semantic:
            QtWidgets.QMessageBox.warning(self, "Semantic LOD", "先に重要度マップを生成してください。")
            return
        source = semantic["source"]
        old = self.semantic_overlays.get(source)
        if old and cmds.objExists(old):
            cmds.delete(old)
        try:
            overlay = semantic_workflow.visualize(semantic, self.semantic_channel_combo.currentText())
            self.semantic_overlays[source] = overlay
            self.log("Semantic表示: {0}".format(overlay))
            self._set_status("Semantic Mapを表示しました。")
        except Exception as exc:
            self._show_error("Semantic表示", exc)

    @QtCore.Slot()
    def apply_semantic_override(self) -> None:
        semantic = self._current_semantic_report()
        if not semantic:
            QtWidgets.QMessageBox.warning(self, "Semantic LOD", "先に重要度マップを生成してください。")
            return
        faces = semantic_workflow.selected_faces(semantic)
        if not faces:
            QtWidgets.QMessageBox.warning(self, "Semantic LOD", "元メッシュのFaceコンポーネントを選択してください。")
            return
        channel = self.semantic_channel_combo.currentText()
        value = self.semantic_value_spin.value()
        try:
            semantic_workflow.apply_manual_override(semantic, channel, faces, value)
            self.semantic_reports[semantic["source"]] = semantic
            self.log("Manual override: {0} / {1} face(s) / value={2:.3f}".format(channel, len(faces), value))
            self.visualize_semantic_map()
        except Exception as exc:
            self._show_error("Manual Override", exc)

    @QtCore.Slot()
    def refresh_models(self) -> None:
        self._set_busy(True, "モデル一覧を取得中...")
        try:
            self._save_settings_silent()
            settings = self._ai_settings()
            models = LMStudioClient(settings["base_url"], timeout_seconds=10).list_models()
            if not models:
                raise RuntimeError("Endpointに利用可能なモデルがありません。")
            self._models = list(models)
            explicit_llm = settings["planner_model"]
            explicit_vlm = settings["vision_model"]
            self._set_model_items(self.planner_combo, AUTO_LLM, models, explicit_llm)
            self._set_model_items(self.vision_combo, AUTO_VLM, models, explicit_vlm)
            chosen = choose_models(models, explicit_llm, explicit_vlm)
            message = "接続成功: {0} models / Auto Planner={1} / Auto VLM={2}".format(
                len(models), chosen["planner_model"] or "未検出", chosen["vision_model"] or "未検出"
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
            if explicit:
                message = "モデル一覧取得失敗。直接入力モデルを使用: {0}\n{1}".format(explicit, exc)
                self.connection_status.setText(message)
                self.log("モデル一覧 WARNING: {0}".format(exc))
                self._set_status("直接入力モデルを使用")
            else:
                self.connection_status.setText("接続失敗: {0}".format(exc))
                self._show_error("Endpoint接続", exc)
        finally:
            self._set_busy(False)

    @QtCore.Slot()
    def run_diagnostics(self) -> None:
        self._set_busy(True, "Maya + LLM/VLM診断中...")
        try:
            self._save_settings_silent()
            result = diagnostics.run_maya_diagnostics(self._ai_settings())
            for line in diagnostics.format_report_lines(result):
                self.log(line)
            status = "PASS" if result.get("ok") else "FAIL"
            self.connection_status.setText("実機診断: {0}".format(status))
            self._set_status("実機診断: {0}".format(status))
            self.tabs.setCurrentIndex(4)
        except Exception as exc:
            self._show_error("実機診断", exc)
        finally:
            self._set_busy(False)

    def _progress(self, current: int, total: int, message: str) -> None:
        if not self._progress_dialog:
            return
        percent = int(float(current) / float(max(total, 1)) * 100.0)
        self._progress_dialog.setValue(max(0, min(100, percent)))
        self._progress_dialog.setLabelText(message)
        QtWidgets.QApplication.processEvents()

    @QtCore.Slot()
    def generate_lods(self) -> None:
        if not self._selected_meshes():
            QtWidgets.QMessageBox.warning(self, "LOD生成", "ポリゴンメッシュを選択してください。")
            return
        self._progress_dialog = QtWidgets.QProgressDialog("準備中...", "", 0, 100, self)
        self._progress_dialog.setWindowTitle("AI LOD Generator")
        self._progress_dialog.setCancelButton(None)
        self._progress_dialog.setMinimumDuration(0)
        self._progress_dialog.setWindowModality(QtCore.Qt.WindowModal)
        self._progress_dialog.show()
        self._set_busy(True, "LOD生成中...")
        try:
            self._save_settings_silent()
            self.last_report = candidate_generator.generate_lods(
                self._generation_settings(), progress=self._progress, tool_version=TOOL_VERSION
            )
            if self.semantic_reports:
                self.last_report["semantic_phase1"] = list(self.semantic_reports.values())
            for mesh in self.last_report["meshes"]:
                self.log("生成完了: {0}".format(mesh["output_group"]))
                for lod in mesh["lods"]:
                    selection = lod.get("selection") or {}
                    self.log(
                        "  LOD{0}: {1} Tri={2} Score={3} Mode={4}".format(
                            lod["level"], lod["selected_candidate"],
                            lod["selected_metrics"]["candidate_triangles"],
                            lod["selected_metrics"]["score"], selection.get("mode", "rule_based"),
                        )
                    )
                    if selection.get("fallback_used"):
                        self.log("    fallback: {0}".format(selection.get("fallback_reason")))
            self._progress_dialog.setValue(100)
            self._set_status("LOD1〜LOD3生成完了")
            self.tabs.setCurrentIndex(4)
            QtWidgets.QMessageBox.information(self, "AI LOD Generator", "LOD1〜LOD3を生成しました。")
        except Exception as exc:
            self._show_error("LOD生成", exc)
        finally:
            if self._progress_dialog:
                self._progress_dialog.close()
                self._progress_dialog.deleteLater()
                self._progress_dialog = None
            self._set_busy(False)

    @QtCore.Slot()
    def export_report(self) -> None:
        payload: Optional[Dict[str, Any]] = self.last_report
        if payload is None and self.semantic_reports:
            payload = {
                "tool": "AI LOD Generator",
                "version": TOOL_VERSION,
                "feature": "semantic_lod_phase1",
                "generated_at": report.timestamp(),
                "semantic_phase1": list(self.semantic_reports.values()),
            }
        elif payload is not None and self.semantic_reports and "semantic_phase1" not in payload:
            payload["semantic_phase1"] = list(self.semantic_reports.values())
        if not payload:
            QtWidgets.QMessageBox.warning(self, "JSON書き出し", "先に重要度マップまたはLODを生成してください。")
            return
        path, _selected_filter = QtWidgets.QFileDialog.getSaveFileName(
            self, "LOD評価レポートを保存", "", "JSON Files (*.json)"
        )
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        try:
            saved_path = report.save_report(payload, path)
            self.log("レポート保存: {0}".format(saved_path))
            self._set_status("JSONを書き出しました。")
        except Exception as exc:
            self._show_error("JSON書き出し", exc)

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        self._save_settings_silent()
        self._tab_changed(self.tabs.currentIndex())
        super().closeEvent(event)


_WINDOW_INSTANCE: Optional[AILODWindow] = None


def show() -> AILODWindow:
    global _WINDOW_INSTANCE
    if _WINDOW_INSTANCE is not None:
        try:
            _WINDOW_INSTANCE.close()
            _WINDOW_INSTANCE.deleteLater()
        except RuntimeError:
            pass
    _WINDOW_INSTANCE = AILODWindow()
    from _installer_core.feedback.ui import attach
    from . import __version__
    attach(_WINDOW_INSTANCE, "ai_lod_generator", __version__)
    _WINDOW_INSTANCE.show()
    _WINDOW_INSTANCE.raise_()
    _WINDOW_INSTANCE.activateWindow()
    return _WINDOW_INSTANCE
