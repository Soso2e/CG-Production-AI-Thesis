# -*- coding: utf-8 -*-
"""Asset Checker window with a guided builder and saved check library."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import sys
from typing import List, Optional

import maya.OpenMayaUI as omui
from ui.qt_compat import QtCore, QtWidgets, wrapInstance

try:
    from maya.app.general.mayaMixin import MayaQWidgetDockableMixin as _DockableMixin
    _DOCKABLE_BASES = (_DockableMixin, QtWidgets.QWidget)
except ImportError:
    _DOCKABLE_BASES = (QtWidgets.QWidget,)

from custom_validation.scene_query import MayaSceneQuery
from custom_validation.store import CustomValidatorStore
from framework.validators import ValidationBase
from ui.agent_tab import AgentTab
from ui.check_builder_tab import CheckBuilderTab
from ui.python_validator_tab import PythonValidatorTab
from ui.ai_settings_tab import AISettingsTab
from ui.builtin_validation_tab import BuiltinValidationTab
from ui.custom_validation_tab import CustomValidationTab
from ui.theme import apply_theme
from ui.window_log_footer import WindowLogFooter


@dataclass
class CreateTabRequest:
    """タブ作成のリクエスト情報."""

    object_name: str
    validation_list: List[ValidationBase] = field(default_factory=list)


class Window(*_DOCKABLE_BASES):
    """Asset Validator のメインウィンドウ."""

    TOOL_NAME = "AssetCheckerWorkspaceControl"

    @staticmethod
    def _get_maya_main_window() -> QtWidgets.QWidget:
        ptr = omui.MQtUtil.mainWindow()
        if wrapInstance is None or not ptr:
            return None
        return wrapInstance(int(ptr), QtWidgets.QWidget)

    def __init__(
        self,
        create_tab_requests: list[CreateTabRequest],
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        # MayaQWidgetDockableMixin manages its own parenting;
        # fall back to explicit Maya parent when the mixin is unavailable.
        if len(_DOCKABLE_BASES) > 1:
            super().__init__(parent=parent)
        else:
            super().__init__(parent or Window._get_maya_main_window())
        self.setWindowTitle("Asset Checker")
        self.setMinimumSize(960, 640)
        self.resize(1040, 720)
        self._configure_window_behavior()
        self._build_ui(create_tab_requests)
        apply_theme(self)
        from _installer_core.feedback.ui import attach
        try:
            import AssetChecker as _pkg
            _tool_version = getattr(_pkg, "__version__", "1.3.1")
        except Exception:
            _tool_version = "1.3.1"
        attach(self, "AssetChecker", _tool_version)

    def _configure_window_behavior(self) -> None:
        """Keep Asset Checker associated with Maya without making it globally topmost."""
        # Qt.Tool flag is only needed for the non-dockable fallback path.
        if len(_DOCKABLE_BASES) == 1:
            self.setWindowFlag(QtCore.Qt.Tool, True)

    def _build_ui(self, create_tab_requests: list[CreateTabRequest]) -> None:
        self.v_splitter = self._create_splitter()
        self.tab_widget = self._create_tab_widget()
        self.log_footer = self._create_log_footer()

        self.v_splitter.addWidget(self.tab_widget)
        self.v_splitter.addWidget(self.log_footer)
        self._configure_splitter_ratios()

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 2)
        layout.setSpacing(4)
        layout.addWidget(self.v_splitter, 1)

        if create_tab_requests:
            self.builtin_tab = BuiltinValidationTab(
                tab_requests=create_tab_requests,
                parent=self.tab_widget,
                log_callback=self.log_footer.append_log,
            )
            self.tab_widget.addTab(self.builtin_tab, "既存チェック")
        else:
            self.builtin_tab = None
        self._create_fixed_tabs(create_tab_requests or [])

        if self.tab_widget.count() > 0:
            self.tab_widget.setCurrentIndex(0)
        self._setup_splitter_handle()

    def _create_splitter(self) -> QtWidgets.QSplitter:
        splitter = QtWidgets.QSplitter(QtCore.Qt.Vertical, self)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(5)
        return splitter

    def _create_tab_widget(self) -> QtWidgets.QTabWidget:
        tab_widget = QtWidgets.QTabWidget()
        tab_widget.setTabsClosable(False)
        tab_widget.setSizePolicy(
            QtWidgets.QSizePolicy.Expanding,
            QtWidgets.QSizePolicy.Expanding,
        )
        return tab_widget

    def _create_log_footer(self) -> WindowLogFooter:
        footer = WindowLogFooter(self)
        footer.setSizePolicy(
            QtWidgets.QSizePolicy.Expanding,
            QtWidgets.QSizePolicy.Expanding,
        )
        footer.log_toggle_chk.stateChanged.connect(self._on_log_visibility_changed)
        return footer

    def _create_fixed_tabs(self, requests: list[CreateTabRequest]) -> None:
        """Reuse both engines behind one builder and a saved check library."""
        self.scene_query = MayaSceneQuery()
        self.custom_store = CustomValidatorStore(log_callback=self.log_footer.append_log)
        self.settings_tab = AISettingsTab(parent=self.tab_widget)
        self.python_tab = PythonValidatorTab(
            root=self.custom_store.root.parent / "python_validators",
            scene_query=self.scene_query,
            settings_provider=self.settings_tab.current_runtime_settings,
            log_callback=self.log_footer.append_log,
            trace_log_callback=self._append_ai_trace,
            parent=self.tab_widget,
        )
        # One saved-check list: basic and comparison/aggregate checks are listed,
        # run, and reported through the same result table and detail panel.
        self.custom_tab = CustomValidationTab(
            self.custom_store,
            self.scene_query,
            log_callback=self.log_footer.append_log,
            python_store=self.python_tab.store,
            python_exe_provider=lambda: self.python_tab.python.text().strip(),
            parent=self.tab_widget,
        )
        self.agent_tab = AgentTab(
            store=self.custom_store,
            scene_query=self.scene_query,
            existing_catalog=self._build_validator_catalog(requests),
            settings_provider=self.settings_tab.current_runtime_settings,
            log_callback=self.log_footer.append_log,
            trace_log_callback=self._append_ai_trace,
            parent=self.tab_widget,
        )

        self.builder_tab = CheckBuilderTab(self.agent_tab, self.python_tab, self.tab_widget)
        self.library_tab = self.custom_tab
        self.tab_widget.addTab(self.builder_tab, "チェック項目を作成")
        self.tab_widget.addTab(self.library_tab, "保存したチェック")
        self.tab_widget.addTab(self.settings_tab, "AI設定")
        self.builder_tab.view_saved.connect(self._show_saved_check)
        self.builder_tab.saved_check.connect(self.custom_tab.mark_pending_first_run)

        self.agent_tab.custom_changed.connect(self.custom_tab.reload)
        self.python_tab.saved_item.connect(lambda _item_id: self.custom_tab.reload())
        self.custom_tab.custom_changed.connect(self.python_tab.reload)
        self.custom_tab.edit_requested.connect(self._open_agent_editor)
        self.custom_tab.python_edit_requested.connect(self._open_python_editor)

    def _open_python_builder(self, prompt: str) -> None:
        self.builder_tab.open_python(prompt)
        self.tab_widget.setCurrentWidget(self.builder_tab)

    def _show_saved_check(self, kind, item_id):
        self.custom_tab.reload()
        self.tab_widget.setCurrentWidget(self.library_tab)
        self.custom_tab.select_item(kind, item_id)

    def _open_python_editor(self, path):
        self.python_tab.reload()
        index = self.python_tab.saved.findData(str(path))
        if index < 0:
            return
        self.python_tab.saved.setCurrentIndex(index)
        self.python_tab.load()
        self._show_python_check()

    def _show_python_check(self):
        if self.agent_tab.busy:
            self.agent_tab.cancel()
        # Updating the request display must not discard the loaded/tested package.
        try:
            spec = json.loads(self.python_tab.spec_edit.toPlainText())
            self.builder_tab.prompt.blockSignals(True)
            self.builder_tab.prompt.setPlainText(spec["name"] + "\n" + "\n".join(rule["condition"] for rule in spec["rules"]))
        except (ValueError, KeyError, TypeError):
            pass
        finally:
            self.builder_tab.prompt.blockSignals(False)
        self.builder_tab.active = self.python_tab
        self.builder_tab.saved_id = ""
        self.builder_tab.stack.setCurrentWidget(self.builder_tab.pages[self.python_tab])
        self.builder_tab.stack.show()
        self.builder_tab.sync()
        self.tab_widget.setCurrentWidget(self.builder_tab)

    def closeEvent(self, event) -> None:
        self.builder_tab.cancel()
        self.python_tab.cancel()
        self.agent_tab.cancel()
        super().closeEvent(event)

    def _append_ai_trace(self, message: str) -> None:
        """Send diagnostics to the Maya UI log, Script Editor, and local trace log file safely."""
        text = str(message)
        self.log_footer.append_log(text)
        print(text, file=sys.stderr, flush=True)
        try:
            from datetime import datetime
            log_dir = self.custom_store.root.parent / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            log_path = log_dir / "ai_trace.log"
            if log_path.exists() and log_path.stat().st_size > 2 * 1024 * 1024:
                backup = log_dir / "ai_trace.log.1"
                if backup.exists():
                    backup.unlink()
                log_path.rename(backup)
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            with log_path.open("a", encoding="utf-8") as handle:
                handle.write(f"[{timestamp}] {text}\n")
        except OSError:
            pass

    @staticmethod
    def _build_validator_catalog(requests: list[CreateTabRequest]) -> list[dict]:
        catalog: list[dict] = []
        for request in requests:
            for validator in request.validation_list:
                catalog.append(
                    {
                        "category": request.object_name,
                        "name": validator.name,
                        "tooltip": validator.tooltip,
                        "tags": tuple(getattr(validator, "tags", ())),
                    }
                )
        return catalog

    @QtCore.Slot(dict)
    def _open_agent_editor(self, definition: dict) -> None:
        self.builder_tab.open_definition(definition)
        self.tab_widget.setCurrentWidget(self.builder_tab)

    def _configure_splitter_ratios(self) -> None:
        self.v_splitter.setStretchFactor(0, 1)
        self.v_splitter.setStretchFactor(1, 0)
        self.v_splitter.setSizes([640, 34])

    def _setup_splitter_handle(self) -> None:
        handle = self.v_splitter.handle(1)
        if not handle:
            return
        handle.setEnabled(True)
        handle.setCursor(QtCore.Qt.SplitVCursor)

    def _on_log_visibility_changed(self, state: int) -> None:
        is_visible = state == QtCore.Qt.Checked
        sizes = self.v_splitter.sizes()
        total = sum(sizes) if sizes and sum(sizes) > 0 else 640
        if is_visible:
            self.v_splitter.setSizes([int(total * 0.7), int(total * 0.3)])
        else:
            self.v_splitter.setSizes([int(total * 0.95), int(total * 0.05)])
