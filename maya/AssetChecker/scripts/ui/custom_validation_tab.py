# -*- coding: utf-8 -*-
"""Management and execution UI for persistent custom validators."""

from __future__ import annotations

from ui.qt_compat import QtCore, QtGui, QtWidgets

from custom_validation.loader import load_custom_validators
from custom_validation.scene_query import SceneQuery
from custom_validation.store import CustomValidatorStore
from ui.asset_validation_tab import AssetValidationTab
from ui.check_presentation import target_text
from ui.theme import set_accent_button, set_bold

KIND_ROLE = QtCore.Qt.UserRole + 1
KIND_BASIC = "declarative"
KIND_PYTHON = "python"


class CustomValidationTab(QtWidgets.QWidget):
    edit_requested = QtCore.Signal(dict)
    python_edit_requested = QtCore.Signal(str)
    custom_changed = QtCore.Signal()

    def __init__(
        self,
        store: CustomValidatorStore,
        scene_query: SceneQuery,
        *,
        log_callback=None,
        python_store=None,
        python_exe_provider=None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.store = store
        # Saved comparison/aggregate (Python) checks share this list and result UI.
        self.python_store = python_store
        self.python_exe_provider = python_exe_provider or (lambda: "")
        self._python_paths: dict[str, str] = {}
        self.scene_query = scene_query
        self.log_callback = log_callback
        self._definitions: dict[str, dict] = {}
        self._pending_first_runs: dict[str, str] = {}
        self._validation_widget: AssetValidationTab | None = None
        self._build_ui()
        self.reload()

    def mark_pending_first_run(self, item_id: str, build_run_id: str = "") -> None:
        """Record a newly saved check so its first library execution prompts for review."""
        if item_id:
            self._pending_first_runs[str(item_id)] = str(build_run_id or "")

    def _build_ui(self) -> None:
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        toolbar = QtWidgets.QWidget()
        toolbar_layout = QtWidgets.QHBoxLayout(toolbar)
        toolbar_layout.setContentsMargins(6, 6, 6, 4)
        toolbar_layout.setSpacing(4)
        section_lbl = QtWidgets.QLabel("保存済みチェック")
        set_bold(section_lbl, True)
        toolbar_layout.addWidget(section_lbl)
        toolbar_layout.addStretch(1)
        self.reload_btn = QtWidgets.QPushButton("再読込")
        self.toggle_btn = QtWidgets.QPushButton("有効 / 無効")
        self.edit_btn = QtWidgets.QPushButton("編集")
        set_accent_button(self.edit_btn, "primary")
        self.duplicate_btn = QtWidgets.QPushButton("複製")
        self.delete_btn = QtWidgets.QPushButton("削除")
        set_accent_button(self.delete_btn, "danger")
        self.open_folder_btn = QtWidgets.QPushButton("フォルダを開く")
        for button in (
            self.edit_btn,
            self.toggle_btn,
            self.duplicate_btn,
            self.delete_btn,
            self.open_folder_btn,
            self.reload_btn,
        ):
            button.setAutoDefault(False)
            toolbar_layout.addWidget(button)
        layout.addWidget(toolbar)

        self.splitter = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(5)
        self.table = QtWidgets.QTableWidget()
        self.table.setColumnCount(9)
        self.table.setHorizontalHeaderLabels(
            ["有効", "チェック名", "種類", "問題の扱い", "範囲", "対象", "接続先", "モデル", "更新日時"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(26)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(True)
        self.table.setFrameShape(QtWidgets.QFrame.StyledPanel)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
        column_widths = {0: 48, 2: 76, 3: 84, 4: 68, 5: 100, 6: 76, 7: 110, 8: 120}
        for column, width in column_widths.items():
            header.setSectionResizeMode(column, QtWidgets.QHeaderView.Interactive)
            self.table.setColumnWidth(column, width)
        self.splitter.addWidget(self.table)

        self.validation_container = QtWidgets.QWidget()
        self.validation_layout = QtWidgets.QVBoxLayout(self.validation_container)
        self.validation_layout.setContentsMargins(0, 0, 0, 0)
        self.splitter.addWidget(self.validation_container)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([170, 440])
        layout.addWidget(self.splitter, 1)

        self.reload_btn.clicked.connect(self.reload)
        self.toggle_btn.clicked.connect(self.toggle_selected)
        self.edit_btn.clicked.connect(self.edit_selected)
        self.duplicate_btn.clicked.connect(self.duplicate_selected)
        self.delete_btn.clicked.connect(self.delete_selected)
        self.open_folder_btn.clicked.connect(self.open_folder)
        self.table.itemDoubleClicked.connect(lambda _item: self.edit_selected())

    def _selected_item(self):
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            return None
        return self.table.item(rows[0].row(), 1)

    def _selected_id(self) -> str:
        item = self._selected_item()
        return str(item.data(QtCore.Qt.UserRole) or "") if item else ""

    def _selected_kind(self) -> str:
        item = self._selected_item()
        return str(item.data(KIND_ROLE) or KIND_BASIC) if item else ""

    def select_item(self, kind: str, item_id: str) -> None:
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 1)
            if item and item.data(QtCore.Qt.UserRole) == item_id and item.data(KIND_ROLE) == kind:
                self.table.selectRow(row)
                return

    def _log(self, message: str) -> None:
        if self.log_callback:
            self.log_callback(message)

    def reload(self) -> None:
        self._log(f"[VALIDATOR RELOAD] directory={self.store.root}")
        records = self.store.scan()
        python_rows = self._python_rows()
        self._log(f"[VALIDATOR RELOAD] found_files={len(records)} python_files={len(python_rows)}")
        self._definitions.clear()
        self.table.clearContents()
        self.table.setRowCount(len(records) + len(python_rows))

        for row, record in enumerate(records):
            if record.definition is None:
                name_item = QtWidgets.QTableWidgetItem(f"定義読込エラー: {record.path.name}")
                name_item.setToolTip(str(record.error))
                name_item.setData(QtCore.Qt.UserRole, "")
                values = ["ERROR", name_item, "基本", "error", "-", "-", "-", "-", "-"]
            else:
                definition = record.definition
                validator_id = definition["id"]
                self._definitions[validator_id] = definition
                name_item = QtWidgets.QTableWidgetItem(definition["name"])
                name_item.setData(QtCore.Qt.UserRole, validator_id)
                source = definition["source"]
                values = [
                    "Yes" if definition.get("enabled", True) else "No",
                    name_item,
                    "基本",
                    definition["severity"],
                    definition["scope"],
                    definition["target"]["kind"],
                    source["provider"],
                    source["model"] or "-",
                    definition.get("updated_at", "-"),
                ]
            name_item.setData(KIND_ROLE, KIND_BASIC)
            self._fill_row(row, values)
        for offset, values in enumerate(python_rows):
            self._fill_row(len(records) + offset, values)

        if self._validation_widget is not None:
            self.validation_layout.removeWidget(self._validation_widget)
            self._validation_widget.deleteLater()
        validators = load_custom_validators(self.store, self.scene_query)
        if self.python_store is not None:
            from python_validation.saved_check import load_python_checks
            validators.extend(load_python_checks(self.python_store, self.scene_query, self.python_exe_provider))
        self._validation_widget = AssetValidationTab(
            validators=validators,
            category_name="Custom",
            parent=self.validation_container,
            log_callback=self.log_callback,
            pending_first_runs=self._pending_first_runs,
        )
        self.validation_layout.addWidget(self._validation_widget)
        self._log(f"[INFO] 保存したチェックを再読込しました: {len(records) + len(python_rows)} files")

    def _fill_row(self, row: int, values: list) -> None:
        for column, value in enumerate(values):
            item = value if isinstance(value, QtWidgets.QTableWidgetItem) else QtWidgets.QTableWidgetItem(str(value))
            if column == 0:
                item.setTextAlignment(QtCore.Qt.AlignCenter)
                text = item.text()
                if text == "Yes":
                    item.setForeground(QtGui.QColor("#6EE7B7"))
                elif text == "No":
                    item.setForeground(QtGui.QColor("#64748B"))
                else:
                    item.setForeground(QtGui.QColor("#FCA5A5"))
            elif column in (2, 3, 4):
                item.setTextAlignment(QtCore.Qt.AlignCenter)
            self.table.setItem(row, column, item)

    def _python_rows(self) -> list[list]:
        self._python_paths.clear()
        if self.python_store is None:
            return []
        import datetime
        disabled = self.python_store.disabled_ids()
        rows = []
        for path in self.python_store.items():
            try:
                value = self.python_store.load(path, self.python_exe_provider(), check_runtime=False)
            except Exception as error:
                name_item = QtWidgets.QTableWidgetItem(f"定義読込エラー: {path.name}")
                name_item.setToolTip(str(error))
                name_item.setData(QtCore.Qt.UserRole, "")
                name_item.setData(KIND_ROLE, KIND_PYTHON)
                rows.append(["ERROR", name_item, "比較・集計", "error", "-", "-", "-", "-", "-"])
                continue
            spec = value["spec"]
            item_id = value["id"]
            self._python_paths[item_id] = str(path)
            name_item = QtWidgets.QTableWidgetItem(spec["name"])
            name_item.setData(QtCore.Qt.UserRole, item_id)
            name_item.setData(KIND_ROLE, KIND_PYTHON)
            severities = sorted({rule["severity"] for rule in spec["rules"]})
            updated = datetime.datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
            rows.append([
                "No" if item_id in disabled else "Yes",
                name_item,
                "比較・集計",
                " / ".join(severities),
                spec["scope"],
                target_text(spec["target"]),
                "-",
                "-",
                updated,
            ])
        return rows

    def toggle_selected(self) -> None:
        validator_id = self._selected_id()
        if not validator_id:
            return
        if self._selected_kind() == KIND_PYTHON:
            self.python_store.set_enabled(validator_id, validator_id in self.python_store.disabled_ids())
            self.reload()
            return
        definition = self._definitions[validator_id]
        self.store.set_enabled(validator_id, not definition.get("enabled", True))
        self.reload()
        self.custom_changed.emit()

    def edit_selected(self) -> None:
        validator_id = self._selected_id()
        if validator_id and self._selected_kind() == KIND_PYTHON:
            if validator_id in self._python_paths:
                self.python_edit_requested.emit(self._python_paths[validator_id])
            return
        if validator_id and validator_id in self._definitions:
            self.edit_requested.emit(dict(self._definitions[validator_id]))

    def duplicate_selected(self) -> None:
        validator_id = self._selected_id()
        if not validator_id:
            return
        if self._selected_kind() == KIND_PYTHON:
            new_id = self.python_store.duplicate(validator_id)
            self.reload()
            self._log(f"[INFO] 比較・集計のチェックを複製しました: {new_id}")
            return
        duplicated = self.store.duplicate(validator_id)
        self.reload()
        self.custom_changed.emit()
        self._log(f"[INFO] Custom Validatorを複製しました: {duplicated['id']}")

    def delete_selected(self) -> None:
        validator_id = self._selected_id()
        if not validator_id:
            return
        answer = QtWidgets.QMessageBox.question(
            self,
            "チェックを削除",
            f"{self._selected_item().text()} を削除しますか？",
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No,
        )
        if answer != QtWidgets.QMessageBox.Yes:
            return
        if self._selected_kind() == KIND_PYTHON:
            self.python_store.delete(validator_id)
            self.reload()
            self._log(f"[INFO] 比較・集計のチェックを削除しました: {validator_id}")
            return
        self.store.delete(validator_id)
        self.reload()
        self.custom_changed.emit()
        self._log(f"[INFO] Custom Validatorを削除しました: {validator_id}")

    def open_folder(self) -> None:
        self.store.root.mkdir(parents=True, exist_ok=True)
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(self.store.root)))
