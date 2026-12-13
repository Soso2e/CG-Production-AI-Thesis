# -*- coding: utf-8 -*-
"""Install Semantic LOD Phase 2 controls into the PySide6 UI."""
from __future__ import annotations

import json
from typing import Any, Dict

from .qt_compat import QtCore, QtWidgets

from . import phase2_generator

PHASE2_OPTION_VAR = "SonaTools_AI_LOD_Phase2_Settings_v1"
SEMANTIC_REDUCER_MODES = (
    "semantic_qem",
    "semantic_quad_poly_reduce",
    "semantic_edge_loop_quad",
    "quality_retriangulation",
    "compare_all",
)
VALID_REDUCER_MODES = (
    "maya_poly_reduce",
    "standard_qem",
    "semantic_qem",
    "semantic_quad_poly_reduce",
    "semantic_edge_loop_quad",
    "quality_retriangulation",
    "compare_all",
)
DEFAULTS = {
    "reducer_mode": "semantic_qem",
    "capture_compare_previews": True,
    "optimization_policy": "balanced",
    "max_feedback_retries": 2,
    "importance_strength": 1.0,
    "semantic_channel_weights": {
        "semantic_importance": 1.0,
        "silhouette_importance": 1.0,
        "deformation_importance": 1.0,
        "texture_importance": 0.6,
        "gameplay_importance": 1.0,
    },
}
VALID_OPTIMIZATION_POLICIES = ("strict", "balanced", "quality_first")


def _load(cmds_module: Any) -> Dict[str, Any]:
    values = json.loads(json.dumps(DEFAULTS))
    try:
        if cmds_module.optionVar(exists=PHASE2_OPTION_VAR):
            raw = cmds_module.optionVar(query=PHASE2_OPTION_VAR)
            parsed = json.loads(raw) if raw else {}
            if isinstance(parsed, dict):
                if parsed.get("reducer_mode") in VALID_REDUCER_MODES:
                    values["reducer_mode"] = parsed["reducer_mode"]
                if parsed.get("optimization_policy") in VALID_OPTIMIZATION_POLICIES:
                    values["optimization_policy"] = parsed["optimization_policy"]
                if "max_feedback_retries" in parsed:
                    values["max_feedback_retries"] = max(
                        0, min(4, int(parsed["max_feedback_retries"]))
                    )
                values["capture_compare_previews"] = bool(
                    parsed.get("capture_compare_previews", True)
                )
                values["importance_strength"] = max(0.0, min(5.0, float(parsed.get("importance_strength", 1.0))))
                weights = parsed.get("semantic_channel_weights") or {}
                for channel in values["semantic_channel_weights"]:
                    if channel in weights:
                        values["semantic_channel_weights"][channel] = max(
                            0.0,
                            min(5.0, float(weights[channel])),
                        )
    except (TypeError, ValueError, RuntimeError):
        pass
    return values


def _save(cmds_module: Any, values: Dict[str, Any]) -> None:
    try:
        cmds_module.optionVar(
            stringValue=(PHASE2_OPTION_VAR, json.dumps(values, sort_keys=True))
        )
    except RuntimeError:
        pass


def _reset(cmds_module: Any) -> None:
    try:
        if cmds_module.optionVar(exists=PHASE2_OPTION_VAR):
            cmds_module.optionVar(remove=PHASE2_OPTION_VAR)
    except RuntimeError:
        pass


def install(qt_ui: Any) -> None:
    """Patch qt_ui and candidate generation once."""
    window_class = qt_ui.AILODWindow
    if getattr(window_class, "_semantic_qem_phase2_installed", False):
        return

    qt_ui.TOOL_VERSION = "0.7.0"
    original_build_lod_tab = window_class._build_lod_tab
    original_connect_signals = window_class._connect_signals
    original_generation_settings = window_class._generation_settings
    original_load_settings = window_class._load_settings
    original_save_settings_silent = window_class._save_settings_silent
    original_save_settings = window_class.save_settings
    original_reset_settings = window_class.reset_settings
    original_candidate_generate = qt_ui.candidate_generator.generate_lods

    def build_lod_tab(self: Any) -> QtWidgets.QWidget:
        page = original_build_lod_tab(self)
        content = page.widget()
        layout = content.layout()
        box, box_layout = qt_ui._section("Reducer / Semantic QEM Phase 2")
        form = QtWidgets.QFormLayout()
        self.reducer_combo = QtWidgets.QComboBox()
        self.reducer_combo.addItem("Maya polyReduce（従来方式）", "maya_poly_reduce")
        self.reducer_combo.addItem("Standard QEM", "standard_qem")
        self.reducer_combo.addItem("Semantic QEM", "semantic_qem")
        self.reducer_combo.addItem(
            "Semantic Quad polyReduce（4角形維持・頂点Weight）",
            "semantic_quad_poly_reduce",
        )
        self.reducer_combo.addItem(
            "Semantic Edge-Loop + Quad（4角形・トポロジー維持ハイブリッド）",
            "semantic_edge_loop_quad",
        )
        self.reducer_combo.addItem(
            "Quality Retriangulation（Experimental / Static）",
            "quality_retriangulation",
        )
        self.reducer_combo.addItem("3方式を同条件で比較", "compare_all")
        form.addRow("Reducer Mode", self.reducer_combo)

        self.policy_combo = QtWidgets.QComboBox()
        self.policy_combo.addItem("Balanced（目標と形状品質の両立）", "balanced")
        self.policy_combo.addItem("Strict（目標三角形数を厳守）", "strict")
        self.policy_combo.addItem("Quality First（部位形状・下限優先）", "quality_first")
        form.addRow("Optimization Policy", self.policy_combo)

        self.feedback_retries_spin = QtWidgets.QSpinBox()
        self.feedback_retries_spin.setRange(0, 4)
        self.feedback_retries_spin.setValue(int(DEFAULTS["max_feedback_retries"]))
        form.addRow("Max Quality Retries", self.feedback_retries_spin)

        self.importance_strength_spin = QtWidgets.QDoubleSpinBox()
        self.importance_strength_spin.setRange(0.0, 5.0)
        self.importance_strength_spin.setSingleStep(0.1)
        self.importance_strength_spin.setValue(DEFAULTS["importance_strength"])
        form.addRow("重要度の影響強度", self.importance_strength_spin)

        self.semantic_weight_spins: Dict[str, QtWidgets.QDoubleSpinBox] = {}
        labels = (
            ("semantic_importance", "Semantic"),
            ("silhouette_importance", "Silhouette"),
            ("deformation_importance", "Deformation"),
            ("texture_importance", "Texture / UV"),
            ("gameplay_importance", "Gameplay"),
        )
        for channel, label in labels:
            spin = QtWidgets.QDoubleSpinBox()
            spin.setRange(0.0, 5.0)
            spin.setDecimals(2)
            spin.setSingleStep(0.1)
            spin.setValue(float(DEFAULTS["semantic_channel_weights"][channel]))
            self.semantic_weight_spins[channel] = spin
            form.addRow(label + " Weight", spin)

        self.capture_compare_previews_check = QtWidgets.QCheckBox(
            "比較時にViewport画像を生成"
        )
        self.capture_compare_previews_check.setChecked(True)
        form.addRow("", self.capture_compare_previews_check)
        box_layout.addLayout(form)

        self.phase2_hint = QtWidgets.QLabel(
            "Phase 1の5チャンネルImportanceをEdge Collapseコストへ直接加算し、"
            "LOD1〜LOD3を一つのProgressive Collapse履歴から生成します。"
        )
        self.phase2_hint.setWordWrap(True)
        self.phase2_hint.setObjectName("hintLabel")
        box_layout.addWidget(self.phase2_hint)
        layout.insertWidget(1, box)
        self.phase2_box = box
        self.generate_lod_button.setText("Phase 2 LOD1〜LOD3を生成")
        return page

    def connect_signals(self: Any) -> None:
        original_connect_signals(self)
        self.reducer_combo.currentIndexChanged.connect(self._phase2_setting_changed)
        self.policy_combo.currentIndexChanged.connect(self._phase2_setting_changed)
        self.feedback_retries_spin.valueChanged.connect(self._phase2_setting_changed)
        self.importance_strength_spin.valueChanged.connect(self._phase2_setting_changed)
        self.capture_compare_previews_check.toggled.connect(self._phase2_setting_changed)
        for spin in self.semantic_weight_spins.values():
            spin.valueChanged.connect(self._phase2_setting_changed)

    def phase2_values(self: Any) -> Dict[str, Any]:
        return {
            "reducer_mode": str(self.reducer_combo.currentData() or "semantic_qem"),
            "optimization_policy": str(self.policy_combo.currentData() or "balanced"),
            "max_feedback_retries": int(self.feedback_retries_spin.value()),
            "importance_strength": self.importance_strength_spin.value(),
            "capture_compare_previews": self.capture_compare_previews_check.isChecked(),
            "semantic_channel_weights": {
                channel: spin.value()
                for channel, spin in self.semantic_weight_spins.items()
            },
        }

    def generation_settings(self: Any) -> Dict[str, Any]:
        values = original_generation_settings(self)
        values.update(self._phase2_values())
        values["semantic_reports"] = dict(self.semantic_reports)
        return values

    def load_settings(self: Any) -> None:
        original_load_settings(self)
        values = _load(qt_ui.cmds)
        blocker = QtCore.QSignalBlocker(self.reducer_combo)
        index = self.reducer_combo.findData(values["reducer_mode"])
        self.reducer_combo.setCurrentIndex(max(0, index))
        del blocker
        p_blocker = QtCore.QSignalBlocker(self.policy_combo)
        p_index = self.policy_combo.findData(values["optimization_policy"])
        self.policy_combo.setCurrentIndex(max(0, p_index))
        del p_blocker
        r_blocker = QtCore.QSignalBlocker(self.feedback_retries_spin)
        self.feedback_retries_spin.setValue(int(values["max_feedback_retries"]))
        del r_blocker
        self.capture_compare_previews_check.setChecked(
            values["capture_compare_previews"]
        )
        self.importance_strength_spin.setValue(values["importance_strength"])
        for channel, spin in self.semantic_weight_spins.items():
            spin.setValue(values["semantic_channel_weights"][channel])
        self._update_phase2_controls()

    def save_settings_silent(self: Any) -> None:
        original_save_settings_silent(self)
        _save(qt_ui.cmds, self._phase2_values())

    def save_settings(self: Any) -> None:
        original_save_settings(self)
        _save(qt_ui.cmds, self._phase2_values())

    def reset_settings(self: Any) -> None:
        _reset(qt_ui.cmds)
        original_reset_settings(self)
        values = _load(qt_ui.cmds)
        index = self.reducer_combo.findData(values["reducer_mode"])
        self.reducer_combo.setCurrentIndex(max(0, index))
        p_index = self.policy_combo.findData(values["optimization_policy"])
        self.policy_combo.setCurrentIndex(max(0, p_index))
        self.feedback_retries_spin.setValue(int(values["max_feedback_retries"]))
        self.capture_compare_previews_check.setChecked(True)
        self.importance_strength_spin.setValue(values["importance_strength"])
        for channel, spin in self.semantic_weight_spins.items():
            spin.setValue(values["semantic_channel_weights"][channel])
        self._update_phase2_controls()

    def phase2_setting_changed(self: Any, *_args: Any) -> None:
        self._update_phase2_controls()
        if not getattr(self, "_loading_settings", False):
            self._save_settings_silent()

    def update_phase2_controls(self: Any) -> None:
        mode = str(self.reducer_combo.currentData() or "semantic_qem")
        semantic_enabled = mode in SEMANTIC_REDUCER_MODES
        self.importance_strength_spin.setEnabled(semantic_enabled)
        for spin in self.semantic_weight_spins.values():
            spin.setEnabled(semantic_enabled)
        self.capture_compare_previews_check.setEnabled(mode == "compare_all")
        if mode == "maya_poly_reduce":
            self.phase2_hint.setText(
                "従来の候補生成 + Rule/LLM/VLM選択を使用します。Semantic Mapは削減コストへ入りません。"
            )
        elif mode == "standard_qem":
            self.phase2_hint.setText(
                "通常QEMをProgressive Collapseで実行します。Semantic Importanceは使用しません。"
            )
        elif mode == "semantic_quad_poly_reduce":
            self.phase2_hint.setText(
                "Phase 1の重要度マップをMaya polyReduceのvertexWeightsへ注入し、"
                "keepQuadsWeight=1.0で元の4角形構造とUVを保ちながら削減します。"
            )
        elif mode == "semantic_edge_loop_quad":
            self.phase2_hint.setText(
                "Stage 1で重要度と曲率誤差の低い4角形エッジループを丸ごと間引いて100%4角形・エッジフローを維持し、"
                "深い削減時のみStage 2のSemantic Quad polyReduceで目標数へ仕上げます。"
            )
        elif mode == "quality_retriangulation":
            self.phase2_hint.setText(
                "Static専用。Semantic QEM後に平面部の対角線を再配置。Skin/BlendShape非対応。UV等は再投影、自己交差未測定。"
            )
        elif mode == "compare_all":
            self.phase2_hint.setText(
                "Maya polyReduce / Standard QEM / Semantic QEMを同じ目標三角形数で生成し、"
                "数値・Viewport画像・Collapse履歴を比較レポートへ保存します。"
            )
        else:
            self.phase2_hint.setText(
                "Phase 1の5チャンネルImportanceを重み付きQEMへ統合し、"
                "LOD1〜LOD3を一つのProgressive Collapse履歴から生成します。"
            )

    def routed_generate_lods(
        settings: Dict[str, Any],
        selection=None,
        progress=None,
        tool_version: str = "0.7.0",
    ):
        from .facade import generate_lods
        return generate_lods(settings, selection=selection, progress=progress, tool_version=tool_version)

    window_class._build_lod_tab = build_lod_tab
    window_class._connect_signals = connect_signals
    window_class._generation_settings = generation_settings
    window_class._load_settings = load_settings
    window_class._save_settings_silent = save_settings_silent
    window_class.save_settings = save_settings
    window_class.reset_settings = reset_settings
    window_class._phase2_values = phase2_values
    window_class._phase2_setting_changed = phase2_setting_changed
    window_class._update_phase2_controls = update_phase2_controls
    qt_ui.candidate_generator.generate_lods = routed_generate_lods
    window_class._semantic_qem_phase2_installed = True
