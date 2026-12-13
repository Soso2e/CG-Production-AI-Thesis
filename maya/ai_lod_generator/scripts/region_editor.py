# -*- coding: utf-8 -*-
"""Optional STEP 2 region review. Scene writes are limited to selection/highlight."""
from copy import deepcopy
from .qt_compat import QtCore, QtWidgets
from .semantic import vision_regions, region_review, region_detector


def edit(window):
    import maya.cmds as cmds
    from . import source_observation, workflow_state

    source = window.workflow_map_source.currentData()
    report = window.semantic_reports.get(source)
    if not report:
        window._show_error("部位の手動調整", ValueError("先に重要度マップを計算してください。"))
        return

    observation = source_observation.observe(source)
    basis = workflow_state.fingerprint({
        "stamp": observation["stamp"],
        "intent": window.semantic_prompt_edit.toPlainText().strip(),
        "preset": window._preset_labels.get(window.semantic_preset_combo.currentText(), "custom"),
    })
    if window._workflow_maps.get(source, {}).get("basis") != basis:
        window._show_error("部位の手動調整", ValueError("メッシュや用途が変更されました。重要度を再計算してください。"))
        return

    working = deepcopy(report)
    dialog = QtWidgets.QDialog(window)
    dialog.setWindowTitle("部位ごとの重要度調整")
    dialog.resize(740, 520)
    dialog.setStyleSheet(window.styleSheet())

    layout = QtWidgets.QVBoxLayout(dialog)
    layout.setContentsMargins(12, 12, 12, 10)
    layout.setSpacing(10)

    info = QtWidgets.QLabel(
        "メッシュの部位ごとに重要度（0.0〜1.0）を調整します。Mayaで選択中のFaceを手動追加することもできます。"
    )
    info.setWordWrap(True)
    info.setObjectName("mutedLabel")
    layout.addWidget(info)

    # Top input row
    input_row = QtWidgets.QHBoxLayout()
    input_row.setSpacing(8)
    input_row.addWidget(QtWidgets.QLabel("部位名:"))
    prompt = QtWidgets.QLineEdit("face")
    prompt.setPlaceholderText("例: face, hand, weapon")
    input_row.addWidget(prompt, 1)
    input_row.addWidget(QtWidgets.QLabel("重要度:"))
    value = QtWidgets.QDoubleSpinBox()
    value.setRange(0.0, 1.0)
    value.setDecimals(2)
    value.setSingleStep(0.1)
    value.setValue(0.9)
    value.setMinimumWidth(80)
    input_row.addWidget(value)
    layout.addLayout(input_row)

    # Candidate / edited regions table
    table = QtWidgets.QTableWidget(0, 5)
    table.setHorizontalHeaderLabels(["部位", "信頼度", "Face数", "状態", "適用"])
    table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
    table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
    table.setAlternatingRowColors(True)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
    table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
    layout.addWidget(table, 1)

    # Action buttons arranged cleanly in 2 rows
    action_row1 = QtWidgets.QHBoxLayout()
    action_row1.setSpacing(8)
    action_row2 = QtWidgets.QHBoxLayout()
    action_row2.setSpacing(8)

    status = QtWidgets.QLabel("既存の部位情報は読み込み済みです。")
    status.setWordWrap(True)
    status.setObjectName("summaryBox")

    def refresh():
        regions = working.get("detected_regions", [])
        table.setRowCount(len(regions))
        for row, item in enumerate(regions):
            for col, text in enumerate((
                item["label"],
                "%.2f" % item.get("confidence", 0),
                len(item.get("face_indices", [])),
                item["status"],
                item["decision"],
            )):
                cell = QtWidgets.QTableWidgetItem(str(text))
                if col in (1, 2, 3, 4):
                    cell.setTextAlignment(QtCore.Qt.AlignCenter)
                table.setItem(row, col, cell)

    def selected():
        row = table.currentRow()
        regions = working.get("detected_regions", [])
        return regions[row] if 0 <= row < len(regions) else None

    def detect():
        nonlocal working
        try:
            status.setText("部位を自動検出しています...")
            QtWidgets.QApplication.processEvents()
            result = vision_regions.detect(source, prompt.text().strip())
            working = region_review.record(working, result)
            refresh()
            status.setText(result["status"] + ": " + result.get("reason", "検出結果を確認してください。"))
        except Exception as exc:
            status.setText("自動検出に失敗しました: " + type(exc).__name__)

    def change(decision):
        item = selected()
        if item:
            item.update(decision=decision, importance=value.value())
            refresh()

    def manual():
        nonlocal working
        faces = region_detector.selected_face_indices(source)
        if not faces:
            status.setText("Mayaで元メッシュのFaceを選択してから押してください。")
            return
        item = selected()
        if item:
            item["face_indices"] = sorted(set(item.get("face_indices", [])) | set(faces))
            item.update(status="manual", source="manual", confidence=1.0, decision="approved", importance=value.value())
        else:
            working = region_review.record(
                working,
                dict(
                    label=prompt.text().strip() or "manual",
                    status="manual",
                    source="manual",
                    confidence=1.0,
                    face_indices=faces,
                ),
            )
        refresh()

    def highlight():
        item = selected()
        if item and item.get("face_indices"):
            cmds.select(["%s.f[%d]" % (source, f) for f in item["face_indices"]], replace=True)

    btn_manual = QtWidgets.QPushButton("選択Faceを追加 / 手動Region")
    btn_manual.setProperty("variant", "primary")
    btn_manual.clicked.connect(manual)
    btn_approve = QtWidgets.QPushButton("承認・重要度適用")
    btn_approve.setProperty("variant", "success")
    btn_approve.clicked.connect(lambda: change("approved"))
    btn_exclude = QtWidgets.QPushButton("除外")
    btn_exclude.clicked.connect(lambda: change("excluded"))
    action_row1.addWidget(btn_manual, 1)
    action_row1.addWidget(btn_approve, 1)
    action_row1.addWidget(btn_exclude)
    layout.addLayout(action_row1)

    btn_highlight = QtWidgets.QPushButton("Mayaで選択表示")
    btn_highlight.clicked.connect(highlight)
    btn_detect = QtWidgets.QPushButton("自動検出（実験的）")
    btn_detect.clicked.connect(detect)
    action_row2.addWidget(btn_highlight, 1)
    action_row2.addWidget(btn_detect, 1)
    layout.addLayout(action_row2)

    # Existing detected regions list (collapsible-like compact tree)
    existing_lbl = QtWidgets.QLabel("検出済みの部位（マテリアル・スキン・セット）")
    existing_lbl.setObjectName("mutedLabel")
    layout.addWidget(existing_lbl)
    existing = QtWidgets.QTreeWidget()
    existing.setHeaderLabels(["部位", "検出元", "信頼度", "Face数"])
    existing.setAlternatingRowColors(True)
    existing.setMaximumHeight(110)
    for item in report.get("regions", []):
        semantics = (item.get("metadata") or {}).get("semantics") or {}
        existing.addTopLevelItem(
            QtWidgets.QTreeWidgetItem([
                str(item.get("label", "unknown")),
                str(item.get("source", "")),
                str(semantics.get("confidence", "—")),
                str(item.get("face_count", len(item.get("face_indices", [])))),
            ])
        )
    layout.addWidget(existing)

    skin = report.get("skin_analysis") or {}
    if skin.get("status") == "ambiguous":
        status.setText("複数SkinClusterが検出されました。必要に応じて手動補正を行ってください。")
    layout.addWidget(status)

    buttons = QtWidgets.QDialogButtonBox(
        QtWidgets.QDialogButtonBox.Save | QtWidgets.QDialogButtonBox.Cancel
    )
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)

    refresh()
    if dialog.exec() != QtWidgets.QDialog.Accepted:
        return

    # Revalidate after the modal dialog; source edits during review cannot be applied.
    if source_observation.observe(source)["stamp"] != observation["stamp"]:
        window._show_error("部位の手動調整", ValueError("メッシュが変更されたため保存を中止しました。重要度を再計算してください。"))
        return

    updated = region_review.compose(working, region_detector.topology_adjacency(source))
    window.semantic_reports[source] = updated
    window._workflow_maps[source]["report"] = deepcopy(updated)
    window._workflow_sync()
