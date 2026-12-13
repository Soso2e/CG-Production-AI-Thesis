"""STEP 2 部位マップ: auto segmentation preview, AI labels, user correction, metadata.

Scene writes are limited to selection and duplicate colour overlays. Edits
change the map, which (by design) invalidates an existing plan approval.
"""
from copy import deepcopy

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:  # Maya 2017-2024
    from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore

from .semantic import contract, metadata_store, part_workflow, visualization
from .semantic import workflow as semantic_workflow

COLUMNS = ['#', 'Region', '形状', 'ラベル', 'カテゴリ', '側', '信頼度', '保護方針', 'シルエット', '意味', '最低三角形',
           'Face', '面積%', 'ラベル出所']
MODE_TEXT = {'vlm': 'VLM（画像+形状）', 'llm': 'LLM（形状のみ）', 'fallback': 'AI未使用（幾何のみ）', 'user': 'ユーザー補正'}


def _contract(window, source):
    report = window.semantic_reports.get(source) or {}
    return report, report.get('region_contract')


def open_panel(window):
    import maya.cmds as cmds
    source = window.workflow_map_source.currentData()
    report, document = _contract(window, source)
    if not document:
        reason = (report or {}).get('part_segmentation_error') or '先に「重要度マップを更新」を実行してください。'
        window._show_error('部位マップ', ValueError(reason))
        return
    working = deepcopy(document)
    dialog = QtWidgets.QDialog(window)
    dialog.setWindowTitle('部位マップ（自動分割 + AI意味付け）')
    dialog.resize(1100, 760)
    layout = QtWidgets.QVBoxLayout(dialog)
    ai = working.get('ai') or {}
    banner = QtWidgets.QLabel()
    banner.setWordWrap(True)
    text = '意味付け: %s' % MODE_TEXT.get(ai.get('mode'), ai.get('mode'))
    if ai.get('model'):
        text += ' / model: %s' % ai['model']
    if ai.get('mode') == 'fallback':
        text += '\n' + ai.get('notice', '') + '\n理由: ' + ai.get('reason', '')
        banner.setStyleSheet('color:#d08000;')
    if ai.get('asset_summary'):
        text += '\nAI所見: ' + ai['asset_summary']
    if (working.get('metadata') or {}).get('reused'):
        text += '\n保存済みメタデータを再利用（%s）' % working['metadata'].get('saved_at', '')
    for note in (ai.get('warnings') or [])[:6]:
        text += '\n⚠ ' + note
    banner.setText(text)
    layout.addWidget(banner)
    split = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
    image = QtWidgets.QLabel('プレビュー画像なし')
    image.setAlignment(QtCore.Qt.AlignCenter)
    path = (working.get('preview') or {}).get('image')
    if path:
        pixmap = QtGui.QPixmap(path)
        if not pixmap.isNull():
            image.setPixmap(pixmap.scaled(520, 520, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation))
    split.addWidget(image)
    table = QtWidgets.QTableWidget(0, len(COLUMNS))
    table.setHorizontalHeaderLabels(COLUMNS)
    table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
    split.addWidget(table)
    split.setSizes([520, 580])
    layout.addWidget(split, 1)
    results = QtWidgets.QTableWidget(0, 1)
    results.setMaximumHeight(170)
    layout.addWidget(QtWidgets.QLabel('LOD別・部位別の結果（最新生成）: スコア / 三角形残存率 / 消失'))
    layout.addWidget(results)
    status = QtWidgets.QLabel('')
    status.setWordWrap(True)
    layout.addWidget(status)
    regions = contract.partition_regions(working)

    def combo(values, current):
        widget = QtWidgets.QComboBox()
        widget.addItems(list(values))
        widget.setCurrentText(current)
        return widget

    def spin(value):
        widget = QtWidgets.QDoubleSpinBox()
        widget.setRange(0, 1)
        widget.setSingleStep(0.05)
        widget.setValue(float(value))
        return widget

    def fill():
        table.setRowCount(len(regions))
        for row, region in enumerate(regions):
            semantic = region.get('semantic') or contract.default_semantic()
            importance = semantic.get('importance') or {}
            known = contract.effective_category(semantic)
            values = [str(row), region['region_id'], region.get('role', ''), semantic.get('label', ''), None,
                      None, '%.2f%s' % (semantic.get('confidence', 0), '' if known != 'unknown' else ' (unknown扱い)'),
                      None, None, None, str(contract.policy_floor(region)), str(region.get('face_count', 0)),
                      '%.1f' % (100 * region.get('area_ratio', 0)), semantic.get('label_source', '')]
            for col, value in enumerate(values):
                if value is not None:
                    item = QtWidgets.QTableWidgetItem(value)
                    if col != 3:
                        item.setFlags(item.flags() & ~QtCore.Qt.ItemIsEditable)
                    table.setItem(row, col, item)
            table.setCellWidget(row, 4, combo(contract.CATEGORIES, semantic.get('category', 'unknown')))
            table.setCellWidget(row, 5, combo(contract.SIDES, semantic.get('side', 'unknown')))
            table.setCellWidget(row, 7, combo(contract.POLICIES, semantic.get('protection_policy', 'balanced')))
            table.setCellWidget(row, 8, spin(importance.get('silhouette_importance', 0.5)))
            table.setCellWidget(row, 9, spin(importance.get('semantic_importance', 0.5)))
        table.resizeColumnsToContents()

    def fill_results():
        last = getattr(window, 'last_report', None) or {}
        rows = [(m, l) for m in last.get('meshes', []) if m.get('source') == source for l in m.get('lods', [])
                if l.get('region_evaluation')]
        results.setColumnCount(1 + len(rows))
        results.setHorizontalHeaderLabels(['Region'] + ['LOD%s %s' % (l['level'], m.get('method', ''))
                                                        for m, l in rows])
        results.setRowCount(len(regions) + 1)
        results.setItem(0, 0, QtWidgets.QTableWidgetItem('総合（最悪部位重視）'))
        for col, (_, lod) in enumerate(rows, 1):
            evaluation = lod['region_evaluation']
            results.setItem(0, col, QtWidgets.QTableWidgetItem('%s / worst %s %s' % (
                evaluation.get('overall_score'), evaluation.get('worst_region_id'), evaluation.get('worst_region_score'))))
        for row, region in enumerate(regions, 1):
            results.setItem(row, 0, QtWidgets.QTableWidgetItem('%s %s' % (region['region_id'],
                                                                         (region.get('semantic') or {}).get('label', ''))))
            for col, (_, lod) in enumerate(rows, 1):
                value = (lod['region_evaluation'].get('regions') or {}).get(region['region_id']) or {}
                retention = value.get('triangle_retention')
                text = '%s / %s%s' % (value.get('score', '-'),
                                      '%.0f%%' % (100 * retention) if isinstance(retention, (int, float)) else '-',
                                      ' / 消失' if value.get('lost') else '')
                item = QtWidgets.QTableWidgetItem(text)
                if value.get('lost'):
                    item.setForeground(QtGui.QBrush(QtGui.QColor('#e05050')))
                results.setItem(row, col, item)
        results.resizeColumnsToContents()

    def collect():
        for row, region in enumerate(regions):
            semantic = region.get('semantic') or contract.default_semantic()
            changes = {
                'label': table.item(row, 3).text() if table.item(row, 3) else semantic.get('label', ''),
                'category': table.cellWidget(row, 4).currentText(),
                'side': table.cellWidget(row, 5).currentText(),
                'protection_policy': table.cellWidget(row, 7).currentText(),
            }
            importance = dict(semantic.get('importance') or {})
            importance['silhouette_importance'] = table.cellWidget(row, 8).value()
            importance['semantic_importance'] = table.cellWidget(row, 9).value()
            edited = (any(changes[k] != semantic.get(k) for k in changes)
                      or abs(importance['silhouette_importance'] - (semantic.get('importance') or {}).get('silhouette_importance', 0.5)) > 1e-6
                      or abs(importance['semantic_importance'] - (semantic.get('importance') or {}).get('semantic_importance', 0.5)) > 1e-6)
            if edited:
                part_workflow.relabel_region(working, region['region_id'], importance=importance, **changes)

    def selected_region():
        row = table.currentRow()
        return regions[row] if 0 <= row < len(regions) else None

    def overlay(mode):
        try:
            collect()
            node = visualization.create_region_overlay(source, working, mode=mode)
            status.setText('ビューポート表示（複製）: %s' % node)
        except Exception as exc:
            status.setText('表示失敗: %s' % exc)

    def select_faces():
        region = selected_region()
        if region and region.get('face_indices'):
            cmds.select(['%s.f[%d]' % (source, f) for f in region['face_indices']], replace=True)

    def save_metadata():
        try:
            collect()
            status.setText('保存: ' + metadata_store.save(working))
        except Exception as exc:
            status.setText('保存失敗: %s' % exc)

    def load_metadata():
        nonlocal working, regions
        path, _ = QtWidgets.QFileDialog.getOpenFileName(dialog, '部位メタデータ', str(metadata_store.store_dir()), 'JSON (*.json)')
        if not path:
            return
        try:
            loaded = metadata_store.load(path)
            stale = contract.stale_reason(loaded, len(working.get('face_region') or []),
                                          (working.get('source') or {}).get('topology_stamp', ''))
            if stale:
                raise ValueError('このメッシュには使えません: ' + stale)
            working = loaded
            regions = contract.partition_regions(working)
            fill()
            status.setText('読込: ' + path)
        except Exception as exc:
            status.setText('読込失敗: %s' % exc)

    row = QtWidgets.QHBoxLayout()
    for label, fn in [('色分け表示（部位）', lambda: overlay('region')), ('重要度表示', lambda: overlay('importance')),
                      ('信頼度表示', lambda: overlay('confidence')), ('選択部位のFaceを選択', select_faces),
                      ('メタデータ保存', save_metadata), ('メタデータ読込', load_metadata)]:
        button = QtWidgets.QPushButton(label)
        button.clicked.connect(fn)
        row.addWidget(button)
    layout.addLayout(row)
    buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Apply | QtWidgets.QDialogButtonBox.Close)
    layout.addWidget(buttons)

    def apply_changes():
        try:
            collect()
            updated = semantic_workflow.apply_region_contract(report, working)
            window.semantic_reports[source] = updated
            if source in window._workflow_maps:
                window._workflow_maps[source]['report'] = deepcopy(updated)
            window._workflow_sync()
            status.setText('マップへ反映しました。計画の再承認が必要です。')
        except Exception as exc:
            status.setText('反映失敗: %s' % exc)
    buttons.button(QtWidgets.QDialogButtonBox.Apply).setText('マップへ反映')
    buttons.button(QtWidgets.QDialogButtonBox.Apply).clicked.connect(apply_changes)
    buttons.rejected.connect(dialog.reject)
    fill()
    fill_results()
    dialog.exec()
