# -*- coding: utf-8 -*-
"""Install Semantic LOD Phase 3 experiment controls into the PySide6 UI."""
from __future__ import annotations

import json
from typing import Any, Dict

from .qt_compat import QtCore, QtWidgets

from . import phase3_export, phase3_runner
from .semantic import presets as semantic_presets

PHASE3_OPTION_VAR = "SonaTools_AI_LOD_Phase3_Settings_v1"
DEFAULTS = {
    "scenarios": [
        "third_person_character",
        "dialogue_character",
        "crowd_character",
    ],
    "max_retries": 1,
    "capture_multiview": True,
    "keep_images": True,
}


def _load(cmds_module: Any) -> Dict[str, Any]:
    values = json.loads(json.dumps(DEFAULTS))
    try:
        if cmds_module.optionVar(exists=PHASE3_OPTION_VAR):
            raw = cmds_module.optionVar(query=PHASE3_OPTION_VAR)
            parsed = json.loads(raw) if raw else {}
            if isinstance(parsed, dict):
                known = {key for key, _label in semantic_presets.preset_items() if key != "custom"}
                selected = [str(item) for item in parsed.get("scenarios", []) if str(item) in known]
                if selected:
                    values["scenarios"] = selected
                values["max_retries"] = max(0, min(2, int(parsed.get("max_retries", 1))))
                values["capture_multiview"] = bool(parsed.get("capture_multiview", True))
                values["keep_images"] = bool(parsed.get("keep_images", True))
    except (TypeError, ValueError, RuntimeError):
        pass
    return values


def _save(cmds_module: Any, values: Dict[str, Any]) -> None:
    try:
        cmds_module.optionVar(
            stringValue=(PHASE3_OPTION_VAR, json.dumps(values, ensure_ascii=False, sort_keys=True))
        )
    except RuntimeError:
        pass


def _reset(cmds_module: Any) -> None:
    try:
        if cmds_module.optionVar(exists=PHASE3_OPTION_VAR):
            cmds_module.optionVar(remove=PHASE3_OPTION_VAR)
    except RuntimeError:
        pass


def install(qt_ui: Any) -> None:
    window_class = qt_ui.AILODWindow
    if getattr(window_class, "_semantic_lod_phase3_installed", False):
        return

    qt_ui.TOOL_VERSION = "0.8.0"
    original_build_ui = window_class._build_ui
    original_connect_signals = window_class._connect_signals
    original_generation_settings = window_class._generation_settings
    original_load_settings = window_class._load_settings
    original_save_settings_silent = window_class._save_settings_silent
    original_save_settings = window_class.save_settings
    original_reset_settings = window_class.reset_settings

    def build_ui(self: Any) -> None:
        original_build_ui(self)
        self.last_phase3_report = None
        self.tabs.addTab(self._build_phase3_tab(), "Phase 3")
        self.setWindowTitle("AI LOD Generator v{0}".format(qt_ui.TOOL_VERSION))
        self.version_label.setText("v{0}".format(qt_ui.TOOL_VERSION))

    def build_phase3_tab(self: Any) -> QtWidgets.QWidget:
        page, layout = qt_ui._scroll_page()
        intro = QtWidgets.QLabel(
            "同一アセットを用途別Scenarioと同一三角形条件で比較し、数値・4視点画像・"
            "AI判断・人間評価を研究用CSV / JSONへ保存します。"
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        scenario_box, scenario_layout = qt_ui._section("Production Intent Scenarios")
        self.phase3_scenario_checks: Dict[str, QtWidgets.QCheckBox] = {}
        grid = QtWidgets.QGridLayout()
        row = 0
        for key, label in semantic_presets.preset_items():
            if key == "custom":
                continue
            check = QtWidgets.QCheckBox(label)
            check.setChecked(key in DEFAULTS["scenarios"])
            self.phase3_scenario_checks[key] = check
            grid.addWidget(check, row // 2, row % 2)
            row += 1
        scenario_layout.addLayout(grid)
        layout.addWidget(scenario_box)

        settings_box, settings_layout = qt_ui._section("Evaluation / Bounded Retry")
        form = QtWidgets.QFormLayout()
        self.phase3_retry_spin = QtWidgets.QSpinBox()
        self.phase3_retry_spin.setRange(0, 2)
        self.phase3_retry_spin.setValue(1)
        self.phase3_multiview_check = QtWidgets.QCheckBox("Current / Front / Side / Topを評価")
        self.phase3_multiview_check.setChecked(True)
        self.phase3_keep_images_check = QtWidgets.QCheckBox("比較画像をレポート用に保持")
        self.phase3_keep_images_check.setChecked(True)
        form.addRow("最大AI再試行", self.phase3_retry_spin)
        form.addRow("", self.phase3_multiview_check)
        form.addRow("", self.phase3_keep_images_check)
        settings_layout.addLayout(form)
        self.phase3_run_button = QtWidgets.QPushButton("Phase 3 実験を実行")
        self.phase3_run_button.setObjectName("primaryButton")
        self.phase3_run_button.setMinimumHeight(42)
        settings_layout.addWidget(self.phase3_run_button)
        layout.addWidget(settings_box)

        result_box, result_layout = qt_ui._section("Comparison Results")
        self.phase3_table = QtWidgets.QTableWidget(0, 7)
        self.phase3_table.setHorizontalHeaderLabels([
            "Scenario", "Method", "LOD", "Triangles", "Quality", "Chamfer", "Silhouette"
        ])
        self.phase3_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.phase3_table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.phase3_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.phase3_table.horizontalHeader().setStretchLastSection(True)
        self.phase3_table.setMinimumHeight(240)
        result_layout.addWidget(self.phase3_table)
        export_row = QtWidgets.QHBoxLayout()
        self.phase3_export_json_button = QtWidgets.QPushButton("JSONを書き出す")
        self.phase3_export_csv_button = QtWidgets.QPushButton("CSVを書き出す")
        export_row.addStretch(1)
        export_row.addWidget(self.phase3_export_json_button)
        export_row.addWidget(self.phase3_export_csv_button)
        result_layout.addLayout(export_row)
        layout.addWidget(result_box)

        human_box, human_layout = qt_ui._section("Human Evaluation")
        human_form = QtWidgets.QFormLayout()
        self.phase3_rating_spin = QtWidgets.QSpinBox()
        self.phase3_rating_spin.setRange(1, 5)
        self.phase3_rating_spin.setValue(3)
        self.phase3_notes_edit = QtWidgets.QLineEdit()
        self.phase3_notes_edit.setPlaceholderText("選択行の見た目・用途適合性について記録")
        human_form.addRow("Rating", self.phase3_rating_spin)
        human_form.addRow("Notes", self.phase3_notes_edit)
        human_layout.addLayout(human_form)
        self.phase3_record_rating_button = QtWidgets.QPushButton("選択結果へ人間評価を記録")
        human_layout.addWidget(self.phase3_record_rating_button)
        layout.addWidget(human_box)

        hint = QtWidgets.QLabel(
            "AIが使えない場合も数値評価・画像評価・CSV/JSON出力まで完了します。"
            "Rig固有のJoint操作は推測で実行しません。"
        )
        hint.setWordWrap(True)
        hint.setObjectName("hintLabel")
        layout.addWidget(hint)
        layout.addStretch(1)
        return page

    def connect_signals(self: Any) -> None:
        original_connect_signals(self)
        for check in self.phase3_scenario_checks.values():
            check.toggled.connect(self._phase3_setting_changed)
        self.phase3_retry_spin.valueChanged.connect(self._phase3_setting_changed)
        self.phase3_multiview_check.toggled.connect(self._phase3_setting_changed)
        self.phase3_keep_images_check.toggled.connect(self._phase3_setting_changed)
        self.phase3_run_button.clicked.connect(self.run_phase3_experiment)
        self.phase3_export_json_button.clicked.connect(self.export_phase3_json)
        self.phase3_export_csv_button.clicked.connect(self.export_phase3_csv)
        self.phase3_record_rating_button.clicked.connect(self.record_phase3_rating)

    def phase3_values(self: Any) -> Dict[str, Any]:
        return {
            "scenarios": [
                key for key, check in self.phase3_scenario_checks.items() if check.isChecked()
            ],
            "max_retries": self.phase3_retry_spin.value(),
            "capture_multiview": self.phase3_multiview_check.isChecked(),
            "keep_images": self.phase3_keep_images_check.isChecked(),
        }

    def generation_settings(self: Any) -> Dict[str, Any]:
        values = original_generation_settings(self)
        phase3 = self._phase3_values()
        values.update({
            "phase3_scenarios": phase3["scenarios"],
            "phase3_max_retries": phase3["max_retries"],
            "phase3_capture_multiview": phase3["capture_multiview"],
            "phase3_keep_images": phase3["keep_images"],
        })
        return values

    def load_settings(self: Any) -> None:
        original_load_settings(self)
        values = _load(qt_ui.cmds)
        self._loading_settings = True
        try:
            for key, check in self.phase3_scenario_checks.items():
                check.setChecked(key in values["scenarios"])
            self.phase3_retry_spin.setValue(values["max_retries"])
            self.phase3_multiview_check.setChecked(values["capture_multiview"])
            self.phase3_keep_images_check.setChecked(values["keep_images"])
        finally:
            self._loading_settings = False

    def save_settings_silent(self: Any) -> None:
        original_save_settings_silent(self)
        _save(qt_ui.cmds, self._phase3_values())

    def save_settings(self: Any) -> None:
        original_save_settings(self)
        _save(qt_ui.cmds, self._phase3_values())

    def reset_settings(self: Any) -> None:
        _reset(qt_ui.cmds)
        original_reset_settings(self)
        values = _load(qt_ui.cmds)
        for key, check in self.phase3_scenario_checks.items():
            check.setChecked(key in values["scenarios"])
        self.phase3_retry_spin.setValue(values["max_retries"])
        self.phase3_multiview_check.setChecked(values["capture_multiview"])
        self.phase3_keep_images_check.setChecked(values["keep_images"])

    def phase3_setting_changed(self: Any, *_args: Any) -> None:
        if not getattr(self, "_loading_settings", False):
            self._save_settings_silent()

    def populate_phase3_table(self: Any) -> None:
        self.phase3_table.setRowCount(0)
        if not self.last_phase3_report:
            return
        rows = phase3_export.comparison_table(self.last_phase3_report)
        for row_data in rows:
            row = self.phase3_table.rowCount()
            self.phase3_table.insertRow(row)
            values = (
                row_data.get("preset", ""),
                row_data.get("method", ""),
                row_data.get("lod_level", ""),
                row_data.get("candidate_triangles", ""),
                row_data.get("quality_score", ""),
                row_data.get("chamfer_distance", ""),
                row_data.get("silhouette_difference", ""),
            )
            for column, value in enumerate(values):
                item = QtWidgets.QTableWidgetItem(str(value))
                if column == 0:
                    item.setData(QtCore.Qt.UserRole, dict(row_data))
                self.phase3_table.setItem(row, column, item)
        self.phase3_table.resizeColumnsToContents()

    def run_phase3_experiment(self: Any) -> None:
        values = self._phase3_values()
        if not values["scenarios"]:
            QtWidgets.QMessageBox.warning(self, "Phase 3", "Scenarioを1つ以上選択してください。")
            return
        if not self._selected_meshes():
            QtWidgets.QMessageBox.warning(self, "Phase 3", "ポリゴンメッシュを選択してください。")
            return
        self._progress_dialog = QtWidgets.QProgressDialog("Phase 3準備中...", "", 0, 100, self)
        self._progress_dialog.setWindowTitle("Semantic LOD Phase 3")
        self._progress_dialog.setCancelButton(None)
        self._progress_dialog.setMinimumDuration(0)
        self._progress_dialog.setWindowModality(QtCore.Qt.WindowModal)
        self._progress_dialog.show()
        self._set_busy(True, "Phase 3実験中...")
        from _installer_core.feedback.ui import begin, finish
        record = begin(self, 'research_experiment', {'mode':'research'})
        try:
            settings = self._generation_settings()
            self.last_phase3_report = phase3_runner.run_experiments(
                settings,
                selection=self._selected_meshes(),
                progress=self._progress,
                tool_version=qt_ui.TOOL_VERSION,
            )
            self._progress_dialog.setValue(100)
            self._populate_phase3_table()
            self.log(
                "Phase 3完了: {0} / scenarios={1}".format(
                    self.last_phase3_report["experiment_id"],
                    len(self.last_phase3_report.get("scenarios", [])),
                )
            )
            self._set_status("Phase 3実験完了")
            from _installer_core.feedback.metrics import lod_experiment, model_tags
            values = lod_experiment(self.last_phase3_report)
            ai = settings.get('ai') or {}
            values.update(model_tags(ai.get('planner_model'), ai.get('vision_model')))
            finish(record, 'completed', values)
            QtWidgets.QMessageBox.information(self, "Phase 3", "用途別LOD実験が完了しました。")
        except Exception as exc:
            finish(record, 'error', error=exc)
            self._show_error("Phase 3実験", exc)
        finally:
            if self._progress_dialog:
                self._progress_dialog.close()
                self._progress_dialog.deleteLater()
                self._progress_dialog = None
            self._set_busy(False)

    def export_phase3_json(self: Any) -> None:
        if not self.last_phase3_report:
            QtWidgets.QMessageBox.warning(self, "Phase 3", "先に実験を実行してください。")
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Phase 3 JSON", "", "JSON Files (*.json)")
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        saved = phase3_export.save_json(self.last_phase3_report, path)
        self.log("Phase 3 JSON: {0}".format(saved))

    def export_phase3_csv(self: Any) -> None:
        if not self.last_phase3_report:
            QtWidgets.QMessageBox.warning(self, "Phase 3", "先に実験を実行してください。")
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Phase 3 CSV", "", "CSV Files (*.csv)")
        if not path:
            return
        if not path.lower().endswith(".csv"):
            path += ".csv"
        saved = phase3_export.save_csv(self.last_phase3_report, path)
        self.log("Phase 3 CSV: {0}".format(saved))

    def record_phase3_rating(self: Any) -> None:
        if not self.last_phase3_report:
            QtWidgets.QMessageBox.warning(self, "Phase 3", "先に実験を実行してください。")
            return
        row = self.phase3_table.currentRow()
        if row < 0:
            QtWidgets.QMessageBox.warning(self, "Phase 3", "比較表の行を選択してください。")
            return
        item = self.phase3_table.item(row, 0)
        data = item.data(QtCore.Qt.UserRole) if item else None
        if not isinstance(data, dict):
            return
        phase3_runner.add_human_evaluation(
            self.last_phase3_report,
            source=data.get("source", ""),
            preset=data.get("preset", ""),
            method=data.get("method", ""),
            lod_level=int(data.get("lod_level", 0)),
            rating=self.phase3_rating_spin.value(),
            notes=self.phase3_notes_edit.text(),
        )
        self.log("Human Evaluationを記録しました。")
        self._set_status("人間評価を記録しました。")

    window_class._build_ui = build_ui
    window_class._build_phase3_tab = build_phase3_tab
    window_class._connect_signals = connect_signals
    window_class._generation_settings = generation_settings
    window_class._load_settings = load_settings
    window_class._save_settings_silent = save_settings_silent
    window_class.save_settings = save_settings
    window_class.reset_settings = reset_settings
    window_class._phase3_values = phase3_values
    window_class._phase3_setting_changed = phase3_setting_changed
    window_class._populate_phase3_table = populate_phase3_table
    window_class.run_phase3_experiment = run_phase3_experiment
    window_class.export_phase3_json = export_phase3_json
    window_class.export_phase3_csv = export_phase3_csv
    window_class.record_phase3_rating = record_phase3_rating
    window_class._semantic_lod_phase3_installed = True
