# -*- coding: utf-8 -*-
"""MayaAgent modern AI chat dock with streaming, history sidebar, selection context, and tool search.

Author: Sona
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
import threading
from typing import Any, Callable, Dict, List, Optional
import uuid

from .action_executor import ActionExecutor
from .action_types import ActionPlan
from .auth_dialogs import SettingsDialog, authenticate_or_setup
from .auth_store import AIConnectionConfig, PinVault
from .chat_history import ChatHistoryStore, TurnRecord
from .chat_widgets import (
    MAYA_AGENT_QSS,
    ChatBubbleCanvas,
    ChatBubbleRow,
    ChatMessageCard,
    ComposerWidget,
    HistorySidebar,
    SelectionContextBar,
    StreamingMessageCard,
    ThinkingBubble,
    ToolDetailPanel,
    WelcomePanel,
)
from .discovery_index import DiscoveryRecord, LocalDiscoveryIndex, index_runtime_definitions, seed_maya_2026
from .protocol import clean, encode
from .provider import OpenAICompatibleProvider
from .tool_cards import RegisteredTool, ToolCardCatalog
from .qt_compat import (
    MayaDockableMixin,
    QtCore,
    QtGui,
    QtWidgets,
    Signal,
    delete_workspace_control,
    exec_dialog,
    get_maya_main_window,
    get_maya_selection,
    kill_script_job,
    register_selection_changed_job,
)

WINDOW_OBJECT_NAME = "MayaAgentRoot"
WORKSPACE_CONTROL_NAME = f"{WINDOW_OBJECT_NAME}WorkspaceControl"
_WINDOW: Optional["AgentWindow"] = None


def default_maya_selection() -> List[str]:
    """Query currently selected DAG/DG nodes from Maya if available.

    Returns:
        List of selected Maya node names, or empty list outside Maya.
    """
    return get_maya_selection()


class ActionApprovalDialog(QtWidgets.QDialog):
    """Modal pre-execution approval dialog for Maya scene modifications."""

    def __init__(self, plan: ActionPlan, info: Dict[str, Any], parent: Optional[Any] = None) -> None:
        """Initialize the approval dialog with plan summary and action details.

        Args:
            plan: Planned Maya ActionPlan.
            info: Summary metadata dictionary from ActionExecutor.
            parent: Optional parent QWidget.
        """
        super().__init__(parent)
        self.setWindowTitle(f"操作確認 — Risk: {info.get('risk', 'UNKNOWN')}")
        self.setStyleSheet(MAYA_AGENT_QSS)
        self.resize(680, 500)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        risk = str(info.get("risk", "MEDIUM"))
        color = "#F87171" if risk == "HIGH" else ("#FBBF24" if risk == "MEDIUM" else "#60A5FA")
        header = QtWidgets.QLabel(
            f"<h3 style='color: {color}; margin: 0;'>[Risk: {risk}] 操作の事前承認</h3>"
            f"<p>以下のMayaシーン操作を実行します。内容を確認してください。<br>"
            f"承認はこの1回の操作のみに適用され、後続操作へ使い回されません。</p>"
        )
        header.setWordWrap(True)
        layout.addWidget(header)

        form = QtWidgets.QFormLayout()
        targets = info.get("target_nodes", [])
        target_summary = ", ".join(targets[:8]) or "なし"
        if len(targets) > 8:
            target_summary += f" ほか {len(targets) - 8} 件"
        for title, value in (
            ("目的 / 依頼", str(info.get("goal", ""))),
            ("対象ノード", target_summary),
        ):
            label = QtWidgets.QLabel(value)
            label.setTextFormat(QtCore.Qt.PlainText)
            label.setWordWrap(True)
            form.addRow(title, label)
        form.addRow("変更件数:", QtWidgets.QLabel(f"{info.get('actions_count', 0)} アクション"))
        form.addRow("Undo対応:", QtWidgets.QLabel("可能 (Undo chunk管理)" if info.get("undoable") else "不可"))

        side_effects = info.get("side_effects", [])
        if side_effects:
            se_label = QtWidgets.QLabel("\n".join(f"- {se}" for se in side_effects))
            se_label.setTextFormat(QtCore.Qt.PlainText)
            se_label.setWordWrap(True)
            se_label.setStyleSheet("color: #F87171;")
            form.addRow("予想される副作用:", se_label)
        layout.addLayout(form)

        layout.addWidget(QtWidgets.QLabel("<b>実行予定のアクション詳細:</b>"))
        skipped = info.get("skipped_axes", {})
        if skipped:
            layout.addWidget(QtWidgets.QLabel(f"スキップ予定の軸 · {len(skipped)} 件（理由は下の詳細）"))
        preview = QtWidgets.QPlainTextEdit()
        preview.setReadOnly(True)
        if skipped:
            preview.setPlainText(encode({"スキップ予定の軸": skipped, "操作": info.get("actions", [])}))
        else:
            preview.setPlainText(encode(info.get("actions", [])))
        layout.addWidget(preview, 1)

        buttons = QtWidgets.QDialogButtonBox()
        self.accept_btn = buttons.addButton("この操作を承認して実行", QtWidgets.QDialogButtonBox.AcceptRole)
        self.reject_btn = buttons.addButton("キャンセル", QtWidgets.QDialogButtonBox.RejectRole)
        self.reject_btn.setDefault(True)
        self.accept_btn.setAutoDefault(False)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class AgentWorker(QtCore.QThread):
    """Background worker executing MayaAIAgent requests off Maya's main thread."""

    completed = Signal(object, list)
    failed = Signal(str)
    activity = Signal(str)
    stream_delta = Signal(str)
    approval_requested = Signal(object, object, object, object)

    def __init__(
        self,
        prompt: str,
        config: AIConnectionConfig,
        *,
        history: tuple = (),
        mode: str = "research",
        allow_auto_python: bool = False,
        executor: Optional[ActionExecutor] = None,
        preview: bool = False,
        prepared: Any = None,
        agent_factory: Optional[Callable[..., Any]] = None,
        parent: Optional[Any] = None,
    ) -> None:
        """Initialize the agent execution thread.

        Args:
            prompt: User prompt text.
            config: Unlocked AIConnectionConfig for AI provider construction.
            history: Recent conversation turns.
            mode: Execution mode ('research' or 'action').
            allow_auto_python: Whether low-risk Python operations auto-run in action mode.
            executor: Shared ActionExecutor instance for undo tracking.
            preview: When True, build and preview an ActionPlan without executing it.
            prepared: Previously previewed PreparedAction to apply directly.
            agent_factory: Optional callable returning an agent-like object for testing.
            parent: Optional parent QObject.
        """
        super().__init__(parent)
        self.prompt = prompt
        self.config = config
        self.history = tuple(history)[-4:]
        self.mode = mode
        self.allow_auto_python = allow_auto_python
        self.executor = executor
        self.preview = preview
        self.prepared = prepared
        self.agent_factory = agent_factory
        self.cancel_event = threading.Event()

    def _approve_bridge(self, plan: ActionPlan, info: Dict[str, Any]) -> bool:
        """Forward approval requests from the worker thread to the GUI main thread."""
        result_box = {"approved": False}
        done_event = threading.Event()
        self.approval_requested.emit(plan, info, result_box, done_event)
        while not done_event.wait(0.1):
            if self.cancel_event.is_set():
                return False
        return bool(result_box["approved"])

    def run(self) -> None:
        """Run MayaAIAgent and emit structured results plus captured tool events."""
        tool_events: List[Dict[str, Any]] = []

        def on_emit(kind: str, data: Dict[str, Any]) -> None:
            now = datetime.now().strftime("%H:%M:%S")
            target = str(
                data.get(
                    "capability",
                    data.get("primary", data.get("risk", data.get("status", ""))),
                )
            )
            detail = encode(clean(data)) if isinstance(data, dict) else str(data)
            tool_events.append(
                {
                    "time": now,
                    "kind": kind,
                    "target": target,
                    "detail": detail,
                }
            )
            label = target or kind
            self.activity.emit(f"{kind}: {label}")

        try:
            if self.agent_factory is not None:
                agent = self.agent_factory(
                    config=self.config,
                    mode=self.mode,
                    allow_auto_python=self.allow_auto_python,
                    approve=self._approve_bridge,
                    history=self.history,
                    cancelled=self.cancel_event.is_set,
                    emit=on_emit,
                    on_stream_delta=self.stream_delta.emit,
                )
            else:
                from .agent import MayaAIAgent
                from .host import action_selection, create_host

                capabilities = create_host(cancelled=self.cancel_event.is_set)
                ai_provider = None
                if self.prepared is None:
                    ai_provider = OpenAICompatibleProvider(
                        self.config.base_url,
                        self.config.model,
                        self.config.api_key,
                        json_mode=False,
                        timeout=45,
                        allow_remote=self.config.allow_remote,
                        allow_lan_http=self.config.allow_lan_http,
                    )
                agent = MayaAIAgent(
                    capabilities,
                    ai_provider=ai_provider,
                    mode=self.mode,
                    allow_auto_python=self.allow_auto_python,
                    approve=self._approve_bridge,
                    action_executor=self.executor or ActionExecutor(),
                    action_targets=action_selection,
                    history=self.history,
                    cancelled=self.cancel_event.is_set,
                    timeout_seconds=120 if ai_provider else 30,
                    emit=on_emit,
                    on_stream_delta=self.stream_delta.emit,
                )

            if self.preview or self.prepared is not None:
                result = agent.run(self.prompt, preview=self.preview, prepared=self.prepared)
            else:
                result = agent.run(self.prompt)
            self.completed.emit(result, tool_events)
        except ImportError as error:
            self.failed.emit(
                "必要な部品を読み込めませんでした。再インストールしてMayaを再起動してください。\n"
                f"詳細: {error}"
            )
        except Exception as error:
            self.failed.emit(f"実行できませんでした: {type(error).__name__}: {error}")


class ToolSearchWorker(QtCore.QThread):
    """Read, register, and search local tool metadata off the UI thread."""

    completed = Signal(list)
    failed = Signal(str)
    status = Signal(str)

    def __init__(self, query, catalog, parent=None, *, registration=None, verify_contents=False) -> None:
        super().__init__(parent)
        self.query = query
        self.catalog = catalog
        self.registration = registration
        self.verify_contents = verify_contents

    def run(self) -> None:
        index = None
        try:
            new_tool = None
            if self.registration is not None:
                source, name, description = self.registration
                new_tool = self.catalog.register(source, name=name, description=description)
            registered, errors = self.catalog.check(verify_contents=self.verify_contents)
            message = f"{new_tool.card.name} を登録しました。" if new_tool else f"登録済み {len(registered)} 件"
            if errors:
                message += f" · 読み込めないカード {len(errors)} 件\n" + "\n".join(errors[:3])
            self.status.emit(message)
            if not self.query:
                if new_tool:
                    registered.sort(key=lambda item: item.key != new_tool.key)
                self.completed.emit(registered)
                return

            index = LocalDiscoveryIndex()
            for item in registered:
                card = item.card
                index.upsert(DiscoveryRecord(
                    kind="external_tool", stable_id=item.key, name=card.name,
                    description=card.description,
                    aliases=" ".join((card.id, card.kind, card.category, card.vendor, card.selection, *card.aliases)),
                    version=card.version,
                ))
            version, snapshot = self._index_host_tools(index)
            by_key = {item.key: item for item in registered}
            hits = index.search(self.query, runtime_snapshot=snapshot, maya_version=version, limit=12)
            self.completed.emit([by_key[hit.stable_id] if hit.kind == "external_tool" else hit for hit in hits])
        except Exception as exc:
            self.failed.emit("ツールカードを処理できませんでした: " + str(exc))
        finally:
            if index is not None:
                index.close()

    def _index_host_tools(self, index):
        version = "2026"
        snapshot = {}
        seed_maya_2026(index, include_features=True)
        try:
            from maya import cmds
            from .host import create_host, maya_dispatch

            version = maya_dispatch(lambda: cmds.about(version=True)).split()[0]
            host = create_host()
            snapshot = index_runtime_definitions(
                index,
                host.registry.list_for_context(None),
                cards=host.catalog(),
            )
        except Exception as exc:
            self.status.emit("登録ツールと資料を表示します。Maya の実行機能を読み込めませんでした: " + str(exc))
        return version, snapshot


class AgentWindow(MayaDockableMixin, QtWidgets.QWidget):
    """Main MayaAgent chatbot window with streaming, history sidebar, selection context, and tool search."""

    def __init__(
        self,
        config: AIConnectionConfig,
        *,
        vault: Optional[PinVault] = None,
        history_store: Optional[ChatHistoryStore] = None,
        selection_provider: Optional[Callable[[], List[str]]] = None,
        agent_factory: Optional[Callable[..., Any]] = None,
        attach_feedback: bool = True,
    ) -> None:
        """Initialize the MayaAgent UI after AI authentication has succeeded.

        Args:
            config: Unlocked AIConnectionConfig required for AI chat operation.
            vault: Optional PinVault for updating persisted connection or PIN.
            history_store: Optional ChatHistoryStore for conversation persistence.
            selection_provider: Optional callback returning selected Maya node names.
            agent_factory: Optional factory override for unit/UI tests.
            attach_feedback: Whether to attach SonaTools feedback instrumentation.

        Raises:
            ValueError: If config is None.
        """
        if config is None:
            raise ValueError("MayaAgent requires a configured AIConnectionConfig.")
        super().__init__()
        self.setObjectName(WINDOW_OBJECT_NAME)
        self.setWindowTitle("MayaAgent")
        self.setStyleSheet(MAYA_AGENT_QSS)
        self.resize(980, 700)

        self.config = config
        self.vault = vault
        self.history_store = history_store if history_store is not None else ChatHistoryStore()
        self.tool_catalog = ToolCardCatalog(self.history_store.path.parent / "maya_agent_tool_cards")
        self._custom_selection_provider = selection_provider is not None
        self.selection_provider = selection_provider or default_maya_selection
        self.agent_factory = agent_factory
        self.history: List[tuple[str, str]] = []
        self.current_session_id: Optional[str] = None
        self.turn_counter = 0
        self.worker: Optional[AgentWorker] = None
        self.tool_worker: Optional[ToolSearchWorker] = None
        self.prepared: Any = None
        self.last_request = ""
        self.executor = ActionExecutor()
        self._feedback_run: Any = None
        self._feedback_approvals = {"approved_count": 0, "rejected_count": 0}
        self._mode = "research"
        self._selection_job_id: Optional[int] = None

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 12)
        root.setSpacing(10)

        self._build_header(root)
        self._build_body(root)
        self._apply_mode("research")
        self._refresh_history_sidebar()
        self.refresh_selection()
        self._register_maya_selection_job()

        if attach_feedback:
            self._attach_feedback()

    def _build_header(self, root_layout: QtWidgets.QVBoxLayout) -> None:
        header_bar = QtWidgets.QFrame()
        header_bar.setObjectName("HeaderBar")
        row = QtWidgets.QHBoxLayout(header_bar)
        row.setContentsMargins(12, 8, 12, 8)
        row.setSpacing(10)

        self.sidebar_toggle_btn = QtWidgets.QPushButton("履歴")
        self.sidebar_toggle_btn.setProperty("variant", "ghost")
        self.sidebar_toggle_btn.setCheckable(True)
        self.sidebar_toggle_btn.setChecked(True)
        self.sidebar_toggle_btn.toggled.connect(self._toggle_sidebar)
        row.addWidget(self.sidebar_toggle_btn)

        title = QtWidgets.QLabel("MayaAgent")
        title.setProperty("role", "title")
        row.addWidget(title)

        dot = QtWidgets.QFrame()
        dot.setObjectName("StatusDot")
        row.addWidget(dot)

        self.connection_badge = QtWidgets.QLabel(self.config.display_label)
        self.connection_badge.setObjectName("ConnectionBadge")
        row.addWidget(self.connection_badge)

        row.addStretch(1)

        self.research_btn = QtWidgets.QPushButton("調査モード")
        self.research_btn.setProperty("variant", "mode")
        self.research_btn.setCheckable(True)
        self.research_btn.clicked.connect(lambda: self._apply_mode("research"))
        row.addWidget(self.research_btn)

        self.action_btn = QtWidgets.QPushButton("作業モード")
        self.action_btn.setProperty("variant", "mode")
        self.action_btn.setCheckable(True)
        self.action_btn.clicked.connect(lambda: self._apply_mode("action"))
        row.addWidget(self.action_btn)

        self.preview_btn = QtWidgets.QPushButton("計画を作る")
        self.preview_btn.setProperty("variant", "ghost")
        self.preview_btn.setVisible(False)
        self.preview_btn.clicked.connect(lambda: self.submit_prompt(preview=True))
        row.addWidget(self.preview_btn)

        self.new_chat_btn = QtWidgets.QPushButton("新しい会話")
        self.new_chat_btn.setProperty("variant", "ghost")
        self.new_chat_btn.clicked.connect(self.clear_chat)
        row.addWidget(self.new_chat_btn)

        self.settings_btn = QtWidgets.QPushButton("設定")
        self.settings_btn.setProperty("variant", "ghost")
        self.settings_btn.clicked.connect(self.open_settings)
        row.addWidget(self.settings_btn)

        root_layout.addWidget(header_bar)

    def _build_body(self, root_layout: QtWidgets.QVBoxLayout) -> None:
        self.main_splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)

        self.history_sidebar = HistorySidebar(self)
        self.history_sidebar.session_selected.connect(self._load_session)
        self.history_sidebar.new_session_requested.connect(self.clear_chat)
        self.history_sidebar.delete_session_requested.connect(self._delete_session)
        self.main_splitter.addWidget(self.history_sidebar)

        self.tabs = QtWidgets.QTabWidget()
        self.main_splitter.addWidget(self.tabs)

        chat_page = QtWidgets.QWidget()
        chat_layout = QtWidgets.QVBoxLayout(chat_page)
        chat_layout.setContentsMargins(10, 10, 10, 10)
        chat_layout.setSpacing(8)

        self.welcome_panel = WelcomePanel(self)
        self.welcome_panel.prompt_selected.connect(self._on_starter_selected)
        chat_layout.addWidget(self.welcome_panel, 1)

        self.scroll_area = QtWidgets.QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setVisible(False)
        self.chat_canvas = ChatBubbleCanvas()
        self.messages_layout = QtWidgets.QVBoxLayout(self.chat_canvas)
        self.messages_layout.setContentsMargins(10, 10, 10, 10)
        self.messages_layout.setSpacing(12)
        self.messages_layout.addStretch(1)

        self.thinking_bubble = ThinkingBubble(self.chat_canvas)
        self.thinking_bubble.setVisible(False)
        self.messages_layout.addWidget(
            ChatBubbleRow(self.thinking_bubble, align="left", max_ratio=0.76, parent=self.chat_canvas)
        )

        self.streaming_card = StreamingMessageCard(self.chat_canvas)
        self.streaming_card.setVisible(False)
        self.messages_layout.addWidget(
            ChatBubbleRow(self.streaming_card, align="left", max_ratio=0.80, parent=self.chat_canvas)
        )

        self.scroll_area.setWidget(self.chat_canvas)
        chat_layout.addWidget(self.scroll_area, 1)

        self.plan_bar = QtWidgets.QFrame(self)
        plan_layout = QtWidgets.QHBoxLayout(self.plan_bar)
        plan_layout.setContentsMargins(4, 4, 4, 4)
        plan_layout.setSpacing(8)
        self.apply_plan = QtWidgets.QPushButton("この計画を確認して実行")
        self.apply_plan.clicked.connect(lambda: self.submit_prompt(apply=True))
        self.discard_plan = QtWidgets.QPushButton("計画を破棄")
        self.discard_plan.setProperty("variant", "ghost")
        self.discard_plan.clicked.connect(self._invalidate_plan)
        plan_layout.addWidget(self.apply_plan)
        plan_layout.addWidget(self.discard_plan)
        plan_layout.addStretch(1)
        self.plan_bar.setVisible(False)
        chat_layout.addWidget(self.plan_bar)

        self.selection_bar = SelectionContextBar(self)
        self.selection_bar.refresh_requested.connect(self.refresh_selection)
        chat_layout.addWidget(self.selection_bar)

        self.composer = ComposerWidget(self)
        self.composer.send_requested.connect(self.submit_prompt)
        self.composer.stop_requested.connect(self.cancel)
        self.composer.undo_requested.connect(self.undo_action)
        self.composer.prompt_edit.textChanged.connect(self._invalidate_plan)
        chat_layout.addWidget(self.composer)

        self.tabs.addTab(chat_page, "チャット")

        self.tool_detail_panel = ToolDetailPanel(self)
        self.tabs.addTab(self.tool_detail_panel, "実行ツール詳細")

        self._add_tool_search()

        self.main_splitter.setSizes([220, 740])
        root_layout.addWidget(self.main_splitter, 1)

    def _add_tool_search(self) -> None:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        row = QtWidgets.QHBoxLayout()
        self.tool_query = QtWidgets.QLineEdit()
        self.tool_query.setMaxLength(500)
        self.tool_query.setPlaceholderText("機能名や用途（例: ポリゴン、アセット検査、LOD）")
        self.tool_search = QtWidgets.QPushButton("検索")
        self.tool_search.clicked.connect(self._search_tools)
        self.tool_query.returnPressed.connect(self._search_tools)
        row.addWidget(self.tool_query, 1)
        row.addWidget(self.tool_search)
        layout.addLayout(row)
        actions = QtWidgets.QHBoxLayout()
        self.register_tool = QtWidgets.QPushButton("カードを登録")
        self.register_tool.clicked.connect(self._register_tool_card)
        self.check_tools = QtWidgets.QPushButton("登録済みの差分を確認")
        self.check_tools.clicked.connect(self._check_tool_cards)
        actions.addWidget(self.register_tool)
        actions.addWidget(self.check_tools)
        actions.addStretch()
        layout.addLayout(actions)
        self.tool_status = QtWidgets.QLabel()
        self.tool_status.setTextFormat(QtCore.Qt.PlainText)
        self.tool_status.setWordWrap(True)
        layout.addWidget(self.tool_status)
        self.tool_results = QtWidgets.QTreeWidget()
        self.tool_results.setHeaderLabels(["機能", "利用範囲"])
        self.tool_results.setRootIsDecorated(False)
        self.tool_results.setColumnWidth(0, 185)
        self.tool_results.currentItemChanged.connect(self._show_tool)
        layout.addWidget(self.tool_results, 1)
        self.tool_detail = QtWidgets.QPlainTextEdit()
        self.tool_detail.setReadOnly(True)
        self.tool_detail.setMaximumHeight(120)
        layout.addWidget(self.tool_detail)
        self.open_doc = QtWidgets.QPushButton("Autodesk公式資料を開く")
        self.open_doc.setEnabled(False)
        self.open_doc.clicked.connect(self._open_tool_doc)
        layout.addWidget(self.open_doc)
        self.tabs.addTab(page, "ツール検索")

    def _search_tools(self) -> None:
        self._start_tool_search(self.tool_query.text().strip())

    def _check_tool_cards(self) -> None:
        self.tool_query.clear()
        self._start_tool_search("", verify_contents=True)

    def _register_tool_card(self) -> None:
        filename, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "登録するツールカードまたはスクリプト", "",
            "ツールカードとスクリプト (*.json *.mel *.py);;すべてのファイル (*)",
        )
        if not filename:
            return
        source = Path(filename)
        name = description = ""
        if source.suffix.lower() != ".json":
            name, accepted = QtWidgets.QInputDialog.getText(
                self, "ツールカード", "表示名", text=source.stem,
            )
            if not accepted:
                return
            description, accepted = QtWidgets.QInputDialog.getMultiLineText(
                self, "ツールカード", "用途（任意）",
            )
            if not accepted:
                return
        self.tool_query.clear()
        self._start_tool_search("", registration=(source, name, description))

    def _start_tool_search(self, query, *, registration=None, verify_contents=False) -> None:
        if self.tool_worker is not None:
            return
        self.tool_results.clear()
        self.tool_status.setText("ローカルのツールカードを読み込んでいます…")
        for widget in (self.tool_search, self.tool_query, self.register_tool, self.check_tools):
            widget.setEnabled(False)
        self.tool_worker = ToolSearchWorker(
            query, self.tool_catalog, self, registration=registration, verify_contents=verify_contents,
        )
        self.tool_worker.completed.connect(self._tools_ready)
        self.tool_worker.failed.connect(self.tool_status.setText)
        self.tool_worker.status.connect(self.tool_status.setText)
        self.tool_worker.finished.connect(self._tool_search_finished)
        self.tool_worker.start()

    def _tools_ready(self, hits: list) -> None:
        for hit in hits:
            if isinstance(hit, RegisteredTool):
                name, access = hit.card.name, hit.status
            else:
                name = hit.name
                access = {"maya_command_doc": "使い方の資料"}.get(
                    hit.kind, "読み取り対応" if hit.executable else "実行不可"
                )
            item = QtWidgets.QTreeWidgetItem([name, access])
            item.setData(0, QtCore.Qt.UserRole, hit)
            self.tool_results.addTopLevelItem(item)
        if hits:
            self.tool_results.setCurrentItem(self.tool_results.topLevelItem(0))
        elif self.tool_query.text().strip():
            self.tool_detail.setPlainText("一致する機能はありません。機能名や別の用語で検索してください。")

    def _tool_search_finished(self) -> None:
        if self.tool_worker is not None:
            self.tool_worker.deleteLater()
            self.tool_worker = None
        for widget in (self.tool_search, self.tool_query, self.register_tool, self.check_tools):
            widget.setEnabled(True)

    def _show_tool(self, item: Any, _previous: Any) -> None:
        hit = item.data(0, QtCore.Qt.UserRole) if item else None
        if isinstance(hit, RegisteredTool):
            self.open_doc.setEnabled(False)
            card = hit.card
            lines = [card.description, f"登録時の版: {card.version or '記載なし'}", str(hit.source)]
            if hit.observed_version is not None and hit.observed_version != card.version:
                lines.append(f"現在の版: {hit.observed_version or '記載なし'}")
            if card.selection:
                lines.append(f"対象: {card.selection}")
            if card.source_url:
                lines.append(f"出典: {card.source_url}")
            lines.extend(f"{state}: {path}" for path, state in hit.changes)
            self.tool_detail.setPlainText("\n".join(lines))
            return
        self.open_doc.setEnabled(bool(hit and hit.kind == "maya_command_doc" and hit.source_url))
        self.tool_detail.setPlainText(
            f"{hit.stable_id}\n{hit.description}\n{hit.source_revision}" if hit else ""
        )

    def _open_tool_doc(self) -> None:
        item = self.tool_results.currentItem()
        hit = item.data(0, QtCore.Qt.UserRole) if item else None
        if hit and not isinstance(hit, RegisteredTool) and hit.kind == "maya_command_doc":
            QtGui.QDesktopServices.openUrl(QtCore.QUrl(hit.source_url))

    def _invalidate_plan(self) -> None:
        self.prepared = None
        self.plan_bar.setVisible(False)

    def _toggle_sidebar(self, visible: bool) -> None:
        self._sidebar_user_override = True
        self.history_sidebar.setVisible(visible)

    def resizeEvent(self, event: Any) -> None:
        """Maya の狭いドック幅では会話履歴サイドバーを自動収納してチャット領域を確保する."""
        super().resizeEvent(event)
        if not getattr(self, "_sidebar_user_override", False) and hasattr(self, "history_sidebar"):
            compact = self.width() < 760
            if self.history_sidebar.isVisible() == compact:
                self.history_sidebar.setVisible(not compact)
                if hasattr(self, "sidebar_toggle_btn"):
                    self.sidebar_toggle_btn.blockSignals(True)
                    self.sidebar_toggle_btn.setChecked(not compact)
                    self.sidebar_toggle_btn.blockSignals(False)

    def _attach_feedback(self) -> None:
        try:
            from _installer_core.feedback.ui import attach
            from . import __version__

            attach(self, "MayaAgent", __version__)
        except Exception:
            pass

    def _register_maya_selection_job(self) -> None:
        if self._custom_selection_provider:
            return
        self._selection_job_id = register_selection_changed_job(self.refresh_selection)

    def _kill_maya_selection_job(self) -> None:
        job_id = self._selection_job_id
        self._selection_job_id = None
        if job_id is not None:
            kill_script_job(job_id)

    def refresh_selection(self) -> None:
        """Query selected Maya objects and update the selection context bar."""
        try:
            nodes = self.selection_provider() or []
        except Exception:
            nodes = []
        selected_nodes = list(nodes)
        try:
            self.selection_bar.set_selection(selected_nodes)
        except RuntimeError:
            # Maya can delete the dock's Qt widgets without calling closeEvent.
            self._kill_maya_selection_job()

    def _refresh_history_sidebar(self) -> None:
        sessions = self.history_store.list_sessions()
        self.history_sidebar.set_sessions(sessions, active_session_id=self.current_session_id)

    def _apply_mode(self, mode: str) -> None:
        self._mode = "action" if mode == "action" else "research"
        self.research_btn.setChecked(self._mode == "research")
        self.action_btn.setChecked(self._mode == "action")
        self.preview_btn.setVisible(self._mode == "action")
        if self._mode != "action":
            self._invalidate_plan()
        self.composer.set_mode(self._mode)

    def _on_starter_selected(self, prompt_text: str, mode: str) -> None:
        self._apply_mode(mode)
        self.composer.prompt_edit.setPlainText(prompt_text)
        self.composer.prompt_edit.setFocus()

    def _append_message_card(self, card: ChatMessageCard) -> None:
        self.welcome_panel.setVisible(False)
        self.scroll_area.setVisible(True)
        align = "right" if card.role == "user" else "left"
        max_ratio = 0.72 if card.role == "user" else (0.86 if card.has_code_blocks else 0.80)
        row = ChatBubbleRow(card, align=align, max_ratio=max_ratio, parent=self.chat_canvas)
        insert_index = max(0, self.messages_layout.count() - 3)
        self.messages_layout.insertWidget(insert_index, row)
        self.chat_canvas.update_bubble_widths()
        QtCore.QTimer.singleShot(0, self._scroll_to_bottom)

    def _clear_message_cards(self) -> None:
        while self.messages_layout.count() > 3:
            item = self.messages_layout.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.deleteLater()

    def _scroll_to_bottom(self) -> None:
        bar = self.scroll_area.verticalScrollBar()
        if bar is not None:
            bar.setValue(bar.maximum())

    def _set_busy(self, busy: bool) -> None:
        self.composer.set_busy(busy, can_undo=bool(self.executor.last_chunk))
        self.research_btn.setEnabled(not busy)
        self.action_btn.setEnabled(not busy)
        self.preview_btn.setEnabled(not busy)
        self.apply_plan.setEnabled(not busy)
        self.discard_plan.setEnabled(not busy)
        self.new_chat_btn.setEnabled(not busy)
        self.settings_btn.setEnabled(not busy)
        self.history_sidebar.setEnabled(not busy)

    def submit_prompt(
        self,
        text: Optional[str] = None,
        *,
        preview: bool = False,
        apply: bool = False,
    ) -> None:
        """Submit user prompt from the composer and start AgentWorker.

        Args:
            text: Optional prompt override; reads from composer if omitted.
            preview: When True, generate an action preview without mutating the scene.
            apply: When True, execute the previously previewed PreparedAction.
        """
        if self.worker is not None and self.worker.isRunning():
            return
        prepared = self.prepared if apply else None
        if apply and (prepared is None or self._mode != "action"):
            return
        raw_text = self.last_request if prepared is not None else (
            text if text is not None else self.composer.prompt_edit.toPlainText()
        )
        question = raw_text.strip()
        if not question:
            return

        self.refresh_selection()
        now_label = datetime.now().strftime("%H:%M")
        mode = self._mode

        try:
            from _installer_core.feedback.ui import begin

            from _installer_core.feedback.metrics import model_tags
            parent_run_id = self._feedback_run.id if apply and self._feedback_run else ""
            self._feedback_run = begin(self, "request", {"mode": mode, "ai_enabled": 1,
                "preview_count": int(bool(preview)), "apply_count": int(bool(apply)),
                "user_prompt": question,
                **model_tags(getattr(self.config, "model", None))},
                parent_run_id=parent_run_id)
        except Exception:
            self._feedback_run = None
        self._feedback_approvals = {"approved_count": 0, "rejected_count": 0}

        self.last_request = question
        self._invalidate_plan()
        user_card = ChatMessageCard("user", question, mode=mode, timestamp=now_label, parent=self.chat_canvas)
        self._append_message_card(user_card)
        self.composer.prompt_edit.clear()

        self._set_busy(True)
        self.streaming_card.reset()
        self.streaming_card.setVisible(False)
        self.thinking_bubble.start("エージェントを準備しています")
        self.tabs.setCurrentIndex(0)
        QtCore.QTimer.singleShot(0, self._scroll_to_bottom)

        self.worker = AgentWorker(
            question,
            self.config,
            history=tuple(self.history),
            mode=mode,
            allow_auto_python=self.composer.auto_python.isChecked(),
            executor=self.executor,
            preview=preview,
            prepared=prepared,
            agent_factory=self.agent_factory,
            parent=self,
        )
        self.worker.activity.connect(self.thinking_bubble.set_activity)
        self.worker.stream_delta.connect(self._on_stream_delta)
        self.worker.approval_requested.connect(self._handle_approval)
        self.worker.completed.connect(
            lambda result, events, q=question, m=mode: self._on_completed(q, m, result, events)
        )
        self.worker.failed.connect(self._on_failed)
        self.worker.finished.connect(self._on_finished)
        self.worker.start()

    def _on_stream_delta(self, delta: str) -> None:
        if not delta:
            return
        self.welcome_panel.setVisible(False)
        self.scroll_area.setVisible(True)
        self.thinking_bubble.stop()
        self.streaming_card.setVisible(True)
        self.streaming_card.append_delta(delta)
        QtCore.QTimer.singleShot(0, self._scroll_to_bottom)

    def _handle_approval(
        self,
        plan: ActionPlan,
        info: Dict[str, Any],
        container: Dict[str, Any],
        done_event: threading.Event,
    ) -> None:
        """Display the approval dialog on the GUI main thread and return decision."""
        try:
            if self.worker is None or self.worker.cancel_event.is_set():
                return
            dialog = ActionApprovalDialog(plan, info, parent=self)
            container["approved"] = exec_dialog(dialog) == QtWidgets.QDialog.Accepted
            key = "approved_count" if container["approved"] else "rejected_count"
            self._feedback_approvals[key] += 1
        finally:
            done_event.set()

    def _on_completed(
        self,
        question: str,
        mode: str,
        result: Any,
        tool_events: List[Dict[str, Any]],
    ) -> None:
        self.thinking_bubble.stop()
        self.streaming_card.setVisible(False)
        self.streaming_card.reset()

        try:
            from _installer_core.feedback.metrics import agent as feedback_metrics, agent_call_metrics
            from _installer_core.feedback.ui import finish

            status, values = feedback_metrics(result)
            values.update(self._feedback_approvals)
            values.update(agent_call_metrics(tool_events))
            finish(self._feedback_run, status, values)
        except Exception:
            pass

        result_status = str(getattr(result, "status", "completed"))
        answer_text = str(getattr(result, "answer", ""))
        if result_status not in ("planned", "cancelled", "timeout", "failed"):
            self.history.append((question, answer_text[:700]))
            self.history = self.history[-4:]

        self.turn_counter += 1
        claims_data = [
            {"text": str(c.text), "evidence_ids": tuple(getattr(c, "evidence_ids", ()))}
            for c in getattr(result, "claims", ())
        ]
        plan_obj = getattr(result, "plan", None)
        plan_summary = None
        if plan_obj is not None:
            risk_obj = getattr(plan_obj, "risk", None)
            risk_val = risk_obj.value if hasattr(risk_obj, "value") else str(risk_obj or "")
            plan_summary = {
                "goal": str(getattr(plan_obj, "goal", "")),
                "risk": risk_val,
                "actions": [str(getattr(a, "description", a)) for a in getattr(plan_obj, "actions", ())],
            }
        executed_actions = [
            {"description": str(getattr(act, "description", act))}
            for act in getattr(result, "executed_actions", ())
        ]

        record = TurnRecord(
            turn_id=uuid.uuid4().hex[:12],
            turn_number=self.turn_counter,
            timestamp=datetime.now().strftime("%H:%M:%S"),
            mode=mode,
            prompt=question,
            answer=answer_text,
            status=result_status,
            tool_calls=int(getattr(result, "tool_calls", 0)),
            tool_events=list(tool_events),
            claims=claims_data,
            unchecked=[str(u) for u in getattr(result, "unchecked", ())],
            errors=[str(e) for e in getattr(result, "errors", ())],
            plan_summary=plan_summary,
            executed_actions=executed_actions,
        )

        assistant_card = ChatMessageCard(
            "assistant",
            answer_text,
            mode=mode,
            timestamp=record.timestamp,
            turn_record=record,
            parent=self.chat_canvas,
        )
        assistant_card.inspect_requested.connect(self.open_tool_details_for_turn)
        self._append_message_card(assistant_card)

        if record.has_tool_details:
            self.tool_detail_panel.add_turn(record)
            self._update_tool_tab_title()

        prepared_obj = getattr(result, "prepared", None)
        if prepared_obj is not None and not self.composer.prompt_edit.toPlainText():
            self.prepared = prepared_obj
            self.plan_bar.setVisible(True)

        if self.current_session_id is None:
            self.current_session_id = self.history_store.create_session()
        self.history_store.save_turn(self.current_session_id, record)
        self._refresh_history_sidebar()
        self.refresh_selection()

    def _on_failed(self, message: str) -> None:
        self.thinking_bubble.stop()
        self.streaming_card.setVisible(False)
        self.streaming_card.reset()
        try:
            from _installer_core.feedback.ui import finish

            finish(self._feedback_run, "error", {"error_count": 1})
        except Exception:
            pass
        card = ChatMessageCard(
            "assistant",
            message,
            mode=self._mode,
            timestamp=datetime.now().strftime("%H:%M:%S"),
            parent=self.chat_canvas,
        )
        self._append_message_card(card)

    def _on_finished(self) -> None:
        self.thinking_bubble.stop()
        self.streaming_card.setVisible(False)
        self.streaming_card.reset()
        self._set_busy(False)
        if self.worker is not None:
            self.worker.deleteLater()
            self.worker = None

    def _update_tool_tab_title(self) -> None:
        count = self.tool_detail_panel.count()
        title = f"実行ツール詳細 ({count})" if count > 0 else "実行ツール詳細"
        self.tabs.setTabText(1, title)

    def open_tool_details_for_turn(self, turn_id: str) -> None:
        """Switch to the Tool Detail tab and highlight the selected chat turn.

        Args:
            turn_id: Unique TurnRecord identifier.
        """
        self.tabs.setCurrentIndex(1)
        self.tool_detail_panel.select_turn(turn_id)

    def _load_session(self, session_id: str) -> None:
        if self.worker is not None and self.worker.isRunning():
            return
        self._invalidate_plan()
        turns = self.history_store.load_turns(session_id)
        self.current_session_id = session_id
        self._clear_message_cards()
        self.tool_detail_panel.clear()
        self.history = []
        self.turn_counter = 0

        if not turns:
            self.scroll_area.setVisible(False)
            self.welcome_panel.setVisible(True)
            self._update_tool_tab_title()
            return

        for record in turns:
            self.turn_counter = max(self.turn_counter, record.turn_number)
            user_card = ChatMessageCard(
                "user",
                record.prompt,
                mode=record.mode,
                timestamp=record.timestamp,
                parent=self.chat_canvas,
            )
            self._append_message_card(user_card)

            assistant_card = ChatMessageCard(
                "assistant",
                record.answer,
                mode=record.mode,
                timestamp=record.timestamp,
                turn_record=record,
                parent=self.chat_canvas,
            )
            assistant_card.inspect_requested.connect(self.open_tool_details_for_turn)
            self._append_message_card(assistant_card)

            if record.has_tool_details:
                self.tool_detail_panel.add_turn(record)

            self.history.append((record.prompt, record.answer[:700]))

        self.history = self.history[-4:]
        self._update_tool_tab_title()
        self.tabs.setCurrentIndex(0)

    def _delete_session(self, session_id: str) -> None:
        if self.worker is not None and self.worker.isRunning():
            return
        self.history_store.delete_session(session_id)
        if self.current_session_id == session_id:
            self.clear_chat()
        else:
            self._refresh_history_sidebar()

    def cancel(self) -> None:
        """Request cancellation of the currently running AgentWorker."""
        if self.worker is not None:
            self.worker.cancel_event.set()
            self.thinking_bubble.set_activity("停止を要求しています")

    def undo_action(self) -> None:
        """Undo the last executed Maya action chunk."""
        try:
            self.executor.undo_last()
            if self._feedback_run:
                self._feedback_run.update({"undo_count": self._feedback_run.payload["metrics"].get("undo_count", 0) + 1})
            msg = "直前の操作をUndoしました。"
        except Exception as exc:
            msg = f"Undoエラー: {exc}"
        card = ChatMessageCard(
            "assistant",
            msg,
            mode=self._mode,
            timestamp=datetime.now().strftime("%H:%M:%S"),
            parent=self.chat_canvas,
        )
        self._append_message_card(card)
        self.composer.undo_btn.setEnabled(bool(self.executor.last_chunk))

    def clear_chat(self) -> None:
        """Start a fresh conversation while keeping saved sessions in the sidebar."""
        self._invalidate_plan()
        self.last_request = ""
        self.current_session_id = None
        self.history = []
        self.turn_counter = 0
        self._clear_message_cards()
        self.tool_detail_panel.clear()
        self._update_tool_tab_title()
        self.scroll_area.setVisible(False)
        self.welcome_panel.setVisible(True)
        self.tabs.setCurrentIndex(0)
        self._refresh_history_sidebar()

    def open_settings(self) -> None:
        """Open connection and 4-digit passcode settings dialog."""
        global _WINDOW
        dialog = SettingsDialog(self.config, vault=self.vault, parent=self)
        if exec_dialog(dialog) != QtWidgets.QDialog.Accepted:
            return
        if dialog.vault_reset:
            if _WINDOW is self:
                _WINDOW = None
            self.close()
            delete_workspace_control(WORKSPACE_CONTROL_NAME)
            return
        if dialog.updated_config is not None:
            self.config = dialog.updated_config
            self.connection_badge.setText(self.config.display_label)

    def closeEvent(self, event: Any) -> None:  # noqa: N802
        """Cancel active worker and remove Maya scriptJob before closing window.

        Args:
            event: Qt close event.
        """
        if self.worker is not None and self.worker.isRunning():
            self.cancel()
            event.ignore()
            return
        if self.tool_worker is not None and self.tool_worker.isRunning():
            event.ignore()
            return
        self._kill_maya_selection_job()
        super().closeEvent(event)


def _cleanup_existing_window() -> None:
    """Dispose any lingering AgentWindow instance and Maya workspaceControl."""
    global _WINDOW
    if _WINDOW is not None:
        try:
            _WINDOW._kill_maya_selection_job()
            _WINDOW.close()
            _WINDOW.deleteLater()
        except RuntimeError:
            pass
        _WINDOW = None
    delete_workspace_control(WORKSPACE_CONTROL_NAME)


def show(vault_path: Optional[str] = None) -> Optional[AgentWindow]:
    """Authenticate via 4-digit PIN or initial AI setup, then show MayaAgent.

    If the user cancels authentication or setup, MayaAgent does not open and
    this function returns None.

    Args:
        vault_path: Optional path override for the encrypted PinVault file.

    Returns:
        Shown AgentWindow instance, or None if startup gate was cancelled.
    """
    global _WINDOW
    if _WINDOW is not None:
        try:
            if _WINDOW.isVisible():
                _WINDOW.raise_()
                _WINDOW.activateWindow()
                return _WINDOW
        except RuntimeError:
            _WINDOW = None

    vault = PinVault(vault_path)
    config = authenticate_or_setup(vault, parent=get_maya_main_window())
    if config is None:
        return None

    _cleanup_existing_window()
    _WINDOW = AgentWindow(config=config, vault=vault)
    _WINDOW.show(dockable=True, retain=False)
    return _WINDOW
