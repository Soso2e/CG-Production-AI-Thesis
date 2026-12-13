# -*- coding: utf-8 -*-
"""Modern AI chatbot widgets, markdown renderer, and tool detail inspector.

Author: Sona
"""
from __future__ import annotations

import html
import json
import re
from typing import Any, Dict, List, Optional, Tuple

from .chat_history import TurnRecord
from .qt_compat import QtCore, QtGui, QtWidgets, Signal, isValid


MAYA_AGENT_QSS = """
QWidget#MayaAgentRoot, QDialog {
    background-color: #14171F;
    color: #E6EAF2;
    font-family: "Segoe UI", "Hiragino Sans", "Yu Gothic UI", "Meiryo", sans-serif;
    font-size: 13px;
}
QLabel {
    color: #E6EAF2;
}
QLabel[role="title"] {
    font-size: 16px;
    font-weight: 700;
    color: #FFFFFF;
}
QLabel[role="subtitle"] {
    font-size: 12px;
    color: #94A3B8;
}
QLabel[role="muted"] {
    font-size: 11px;
    color: #94A3B8;
}
QLabel[role="error"] {
    font-size: 12px;
    color: #F87171;
    font-weight: 600;
}
QLabel[role="success"] {
    font-size: 12px;
    color: #4ADE80;
    font-weight: 600;
}
QFrame#HeaderBar {
    background-color: #1B1F2A;
    border: 1px solid #2A3142;
    border-radius: 10px;
}
QFrame#StatusDot {
    background-color: #22C55E;
    border-radius: 4px;
    min-width: 8px;
    max-width: 8px;
    min-height: 8px;
    max-height: 8px;
}
QLabel#ConnectionBadge {
    background-color: #162235;
    color: #93C5FD;
    border: 1px solid #284266;
    border-radius: 11px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 600;
}
QPushButton {
    background-color: #252B3B;
    color: #E6EAF2;
    border: 1px solid #343C52;
    border-radius: 7px;
    padding: 6px 12px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #2F374C;
    border-color: #60A5FA;
}
QPushButton:pressed {
    background-color: #1E2432;
}
QPushButton:disabled {
    background-color: #1B202C;
    color: #64748B;
    border-color: #252B3B;
}
QPushButton[variant="primary"] {
    background-color: #2563EB;
    border-color: #3B82F6;
    color: #FFFFFF;
    font-weight: 600;
}
QPushButton[variant="primary"]:hover {
    background-color: #1D4ED8;
}
QPushButton[variant="danger"] {
    background-color: #991B1B;
    border-color: #EF4444;
    color: #FFFFFF;
    font-weight: 600;
}
QPushButton[variant="danger"]:hover {
    background-color: #7F1D1D;
}
QPushButton[variant="ghost"] {
    background-color: transparent;
    border: 1px solid #30384C;
    color: #CBD5E1;
}
QPushButton[variant="ghost"]:hover {
    background-color: #232938;
    border-color: #60A5FA;
    color: #FFFFFF;
}
QPushButton[variant="mode"] {
    background-color: #14171F;
    border: 1px solid #2B3244;
    color: #94A3B8;
    padding: 5px 12px;
    border-radius: 7px;
    font-weight: 600;
}
QPushButton[variant="mode"]:checked {
    background-color: #1E3A8A;
    border-color: #3B82F6;
    color: #FFFFFF;
}
QTabWidget::pane {
    border: 1px solid #2A3142;
    border-radius: 10px;
    background-color: #171B25;
}
QTabBar::tab {
    background-color: #14171F;
    color: #94A3B8;
    border: 1px solid #2A3142;
    border-bottom: none;
    padding: 7px 16px;
    margin-right: 4px;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    font-weight: 600;
}
QTabBar::tab:selected {
    background-color: #1B202C;
    color: #FFFFFF;
    border-color: #3B82F6;
}
QScrollArea {
    border: none;
    background-color: transparent;
}
QWidget#ChatCanvas {
    background-color: #171B25;
}
QFrame#UserCard {
    background-color: #21427A;
    border: 1px solid #3B6EC2;
    border-radius: 16px;
    border-bottom-right-radius: 4px;
}
QFrame#AssistantCard {
    background-color: #1F2432;
    border: 1px solid #313A50;
    border-radius: 16px;
    border-bottom-left-radius: 4px;
}
QFrame#ThinkingCard {
    background-color: #1B202C;
    border: 1px dashed #3B4661;
    border-radius: 16px;
    border-bottom-left-radius: 4px;
}
QFrame#CodeBlock {
    background-color: #0F1219;
    border: 1px solid #293142;
    border-radius: 8px;
}
QFrame#CodeBlockHeader {
    background-color: #161B26;
    border-bottom: 1px solid #293142;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
}
QPlainTextEdit#CodeContent {
    background-color: #0F1219;
    color: #E2E8F0;
    border: none;
    font-family: "Consolas", "Menlo", "Monaco", monospace;
    font-size: 12px;
}
QPushButton#InspectToolsButton {
    background-color: #162235;
    border: 1px solid #2E4B78;
    color: #93C5FD;
    border-radius: 7px;
    padding: 5px 11px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#InspectToolsButton:hover {
    background-color: #1D3150;
    border-color: #60A5FA;
    color: #FFFFFF;
}
QFrame#ComposerFrame {
    background-color: #1C212E;
    border: 1px solid #30384C;
    border-radius: 12px;
}
QPlainTextEdit#PromptInput {
    background-color: transparent;
    color: #F8FAFC;
    border: none;
    font-size: 13px;
}
QPushButton#StarterCard {
    background-color: #1C2230;
    border: 1px solid #2C3447;
    border-radius: 10px;
    text-align: left;
    padding: 10px 12px;
    color: #E2E8F0;
}
QPushButton#StarterCard:hover {
    background-color: #242C3E;
    border-color: #60A5FA;
}
QLineEdit, QComboBox, QPlainTextEdit, QTextEdit {
    background-color: #11141C;
    color: #F1F5F9;
    border: 1px solid #313A4F;
    border-radius: 6px;
    padding: 5px 8px;
    selection-background-color: #2563EB;
}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {
    border-color: #60A5FA;
}
QListWidget, QTableWidget {
    background-color: #12151D;
    color: #E2E8F0;
    border: 1px solid #2A3142;
    border-radius: 8px;
    gridline-color: #252C3C;
    selection-background-color: #1E3A8A;
}
QHeaderView::section {
    background-color: #1C212E;
    color: #CBD5E1;
    border: none;
    border-right: 1px solid #2A3142;
    border-bottom: 1px solid #2A3142;
    padding: 5px 8px;
    font-weight: 600;
}
QLabel[role="pill"] {
    background-color: #262E40;
    color: #CBD5E1;
    border: 1px solid #37425B;
    border-radius: 9px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 600;
}
QScrollBar:vertical {
    background: #14171F;
    width: 9px;
    border-radius: 4px;
}
QScrollBar::handle:vertical {
    background: #333C52;
    border-radius: 4px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover {
    background: #4B5775;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QFrame#HistorySidebar {
    background-color: #161A23;
    border: 1px solid #2A3142;
    border-radius: 10px;
}
QFrame#SelectionBar {
    background-color: #181D29;
    border: 1px solid #2B3346;
    border-radius: 8px;
}
QLabel[role="selection_chip"] {
    background-color: #1D2D49;
    color: #BFDBFE;
    border: 1px solid #325387;
    border-radius: 8px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 600;
}
QLabel[role="selection_more"] {
    background-color: #252C3D;
    color: #94A3B8;
    border: 1px solid #353F57;
    border-radius: 8px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 600;
}
"""

_FENCE_RE = re.compile(r"```([a-zA-Z0-9_+\-]*)\n([\s\S]*?)```", re.MULTILINE)


def split_markdown_segments(text: str) -> List[Tuple[str, str, str]]:
    """Split markdown text into alternating prose and fenced code block segments.

    Args:
        text: Raw assistant response text.

    Returns:
        List of tuples ``(segment_type, language, content)``.
    """
    segments: List[Tuple[str, str, str]] = []
    pos = 0
    source = text or ""
    for match in _FENCE_RE.finditer(source):
        if match.start() > pos:
            prose = source[pos : match.start()].strip()
            if prose:
                segments.append(("text", "", prose))
        lang = (match.group(1) or "text").strip()
        code = match.group(2).rstrip("\n")
        segments.append(("code", lang, code))
        pos = match.end()
    if pos < len(source):
        tail = source[pos:].strip()
        if tail:
            segments.append(("text", "", tail))
    if not segments and source.strip():
        segments.append(("text", "", source.strip()))
    return segments


def _format_inline_markdown(escaped_line: str) -> str:
    line = re.sub(
        r"`([^`]+)`",
        r"<code style='background-color:#111520;color:#93C5FD;padding:1px 4px;border-radius:3px;'>\1</code>",
        escaped_line,
    )
    line = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", line)
    return line


def render_markdown_html(text: str) -> str:
    """Safely render basic markdown prose into HTML for Qt labels.

    Args:
        text: Plain or markdown-formatted prose without fenced code blocks.

    Returns:
        Sanitized HTML string.
    """
    lines = (text or "").splitlines()
    html_parts: List[str] = []
    in_list = False

    def close_list() -> None:
        nonlocal in_list
        if in_list:
            html_parts.append("</ul>")
            in_list = False

    for raw_line in lines:
        stripped = raw_line.strip()
        if not stripped:
            close_list()
            html_parts.append("<div style='height:6px;'></div>")
            continue

        escaped = html.escape(stripped)
        if stripped.startswith("### "):
            close_list()
            html_parts.append(
                f"<div style='font-size:13px;font-weight:700;color:#FFFFFF;margin:6px 0 2px 0;'>"
                f"{_format_inline_markdown(html.escape(stripped[4:]))}</div>"
            )
        elif stripped.startswith("## "):
            close_list()
            html_parts.append(
                f"<div style='font-size:14px;font-weight:700;color:#FFFFFF;margin:8px 0 3px 0;'>"
                f"{_format_inline_markdown(html.escape(stripped[3:]))}</div>"
            )
        elif stripped.startswith("# "):
            close_list()
            html_parts.append(
                f"<div style='font-size:15px;font-weight:700;color:#FFFFFF;margin:8px 0 4px 0;'>"
                f"{_format_inline_markdown(html.escape(stripped[2:]))}</div>"
            )
        elif stripped.startswith("- ") or stripped.startswith("* ") or stripped.startswith("・"):
            if not in_list:
                html_parts.append("<ul style='margin:3px 0 3px 16px;padding:0;'>")
                in_list = True
            item_text = stripped[1:].strip() if stripped.startswith("・") else stripped[2:].strip()
            html_parts.append(
                f"<li style='margin:2px 0;'>{_format_inline_markdown(html.escape(item_text))}</li>"
            )
        else:
            close_list()
            html_parts.append(f"<div style='margin:2px 0;'>{_format_inline_markdown(escaped)}</div>")

    close_list()
    return "".join(html_parts)


class CodeBlockWidget(QtWidgets.QFrame):
    """Dark code viewer with a language header and one-click clipboard copy."""

    def __init__(self, code: str, language: str = "python", parent: Optional[Any] = None) -> None:
        """Initialize the code block widget.

        Args:
            code: Source code text to display.
            language: Language label shown in header.
            parent: Optional parent QWidget.
        """
        super().__init__(parent)
        self.setObjectName("CodeBlock")
        self._code = code

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        header = QtWidgets.QFrame()
        header.setObjectName("CodeBlockHeader")
        header_layout = QtWidgets.QHBoxLayout(header)
        header_layout.setContentsMargins(10, 4, 8, 4)

        lang_label = QtWidgets.QLabel(language or "code")
        lang_label.setProperty("role", "muted")
        header_layout.addWidget(lang_label)
        header_layout.addStretch(1)

        self.copy_btn = QtWidgets.QPushButton("コピー")
        self.copy_btn.setProperty("variant", "ghost")
        self.copy_btn.setCursor(QtCore.Qt.PointingHandCursor)
        self.copy_btn.clicked.connect(self._copy_code)
        header_layout.addWidget(self.copy_btn)
        root.addWidget(header)

        editor = QtWidgets.QPlainTextEdit()
        editor.setObjectName("CodeContent")
        editor.setReadOnly(True)
        editor.setPlainText(code)
        editor.setLineWrapMode(QtWidgets.QPlainTextEdit.NoWrap)
        line_count = max(2, min(len(code.splitlines()) + 1, 16))
        line_height = editor.fontMetrics().lineSpacing() + 3
        editor.setFixedHeight(line_count * line_height + 12)
        root.addWidget(editor)

    def _copy_code(self) -> None:
        clipboard = QtWidgets.QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self._code)
        self.copy_btn.setText("コピー完了")
        QtCore.QTimer.singleShot(1400, lambda: self.copy_btn.setText("コピー"))


class ChatMessageCard(QtWidgets.QFrame):
    """Chat bubble card for user prompts or assistant responses."""

    inspect_requested = Signal(str)

    def __init__(
        self,
        role: str,
        content: str,
        *,
        mode: str = "research",
        timestamp: str = "",
        turn_record: Optional[TurnRecord] = None,
        parent: Optional[Any] = None,
    ) -> None:
        """Build a message card in the chat conversation stream.

        Args:
            role: Either 'user' or 'assistant'.
            content: Message body text.
            mode: Execution mode ('research' or 'action').
            timestamp: Display timestamp string.
            turn_record: Optional TurnRecord for linking tool details.
            parent: Optional parent QWidget.
        """
        super().__init__(parent)
        self.role = role
        self.turn_record = turn_record
        self.inspect_btn: Optional[QtWidgets.QPushButton] = None
        self.has_code_blocks = False
        self.setObjectName("UserCard" if role == "user" else "AssistantCard")

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(6)

        header = QtWidgets.QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        sender_text = "あなた" if role == "user" else "MayaAgent"
        sender_lbl = QtWidgets.QLabel(sender_text)
        sender_lbl.setStyleSheet("font-weight: 700; font-size: 12px; color: #FFFFFF;")
        header.addWidget(sender_lbl)

        mode_text = "作業モード" if mode == "action" else "調査モード"
        mode_badge = QtWidgets.QLabel(mode_text)
        mode_badge.setProperty("role", "pill")
        header.addWidget(mode_badge)

        if role == "assistant" and turn_record is not None:
            status_badge = QtWidgets.QLabel(turn_record.status)
            status_badge.setProperty("role", "pill")
            header.addWidget(status_badge)

        header.addStretch(1)
        if timestamp:
            time_lbl = QtWidgets.QLabel(timestamp)
            time_lbl.setProperty("role", "muted")
            header.addWidget(time_lbl)
        layout.addLayout(header)

        if role == "user":
            body = QtWidgets.QLabel(content)
            body.setWordWrap(True)
            body.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
            layout.addWidget(body)
        else:
            for seg_type, lang, seg_content in split_markdown_segments(content):
                if seg_type == "code":
                    self.has_code_blocks = True
                    layout.addWidget(CodeBlockWidget(seg_content, language=lang, parent=self))
                else:
                    prose = QtWidgets.QLabel(render_markdown_html(seg_content))
                    prose.setWordWrap(True)
                    prose.setTextFormat(QtCore.Qt.RichText)
                    prose.setTextInteractionFlags(
                        QtCore.Qt.TextSelectableByMouse | QtCore.Qt.LinksAccessibleByMouse
                    )
                    prose.setOpenExternalLinks(True)
                    layout.addWidget(prose)

            if turn_record is not None and turn_record.has_tool_details:
                footer = QtWidgets.QHBoxLayout()
                footer.setContentsMargins(0, 4, 0, 0)
                self.inspect_btn = QtWidgets.QPushButton(
                    f"実行ツール詳細を見る ({turn_record.tool_detail_count}件)"
                )
                self.inspect_btn.setObjectName("InspectToolsButton")
                self.inspect_btn.setCursor(QtCore.Qt.PointingHandCursor)
                turn_id = turn_record.turn_id
                self.inspect_btn.clicked.connect(lambda _checked=False, tid=turn_id: self.inspect_requested.emit(tid))
                footer.addWidget(self.inspect_btn)
                footer.addStretch(1)
                layout.addLayout(footer)


class ThinkingBubble(QtWidgets.QFrame):
    """Animated live status indicator shown while MayaAgent is executing."""

    def __init__(self, parent: Optional[Any] = None) -> None:
        """Initialize the thinking status indicator.

        Args:
            parent: Optional parent QWidget.
        """
        super().__init__(parent)
        self.setObjectName("ThinkingCard")
        self._dots = 0
        self._detail = "思考中"

        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        self.label = QtWidgets.QLabel("MayaAgent が処理中...")
        self.label.setWordWrap(True)
        self.label.setStyleSheet("color: #93C5FD; font-weight: 600;")
        layout.addWidget(self.label)

        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(380)
        self._timer.timeout.connect(self._tick)

    def start(self, detail: str = "処理を開始しています") -> None:
        """Start the animated progress label.

        Args:
            detail: Initial status text.
        """
        self._detail = detail
        self._dots = 0
        self._refresh()
        self.setVisible(True)
        self._timer.start()

    def set_activity(self, detail: str) -> None:
        """Update the live activity text while keeping the animation running.

        Args:
            detail: Current step or tool description.
        """
        self._detail = detail.strip() or "処理中"
        self._refresh()

    def stop(self) -> None:
        """Stop the timer and hide the bubble."""
        self._timer.stop()
        self.setVisible(False)

    def _tick(self) -> None:
        self._dots = (self._dots + 1) % 4
        self._refresh()

    def _refresh(self) -> None:
        suffix = "." * max(1, self._dots)
        self.label.setText(f"MayaAgent が処理中{suffix} ({self._detail})")


class WelcomePanel(QtWidgets.QWidget):
    """Empty-state welcome screen with quick starter prompt cards."""

    prompt_selected = Signal(str, str)

    STARTER_CARDS: Tuple[Tuple[str, str, str, str], ...] = (
        (
            "選択モデルをゲーム用にチェック",
            "ポリゴン数、UV、マテリアル等の安全チェックを実行します",
            "選択中のこのキャラクターをゲーム用にチェックして",
            "research",
        ),
        (
            "選択ノードの構成を調査",
            "選択オブジェクトのノード種別や階層を安全に確認します",
            "選択中のオブジェクトのノード情報を調べて",
            "research",
        ),
        (
            "回転値をゼロにリセット",
            "選択中オブジェクトの回転値(RX/RY/RZ)を0に初期化します",
            "選択オブジェクトの回転値をリセットして",
            "action",
        ),
        (
            "Mayaコマンドの使い方を質問",
            "polyEvaluateやlsなどのMaya Pythonの使い方を質問します",
            "Mayaで選択メッシュのポリゴン数と頂点数を取得するpolyEvaluateの使い方を教えて",
            "research",
        ),
    )

    def __init__(self, parent: Optional[Any] = None) -> None:
        """Initialize the welcome screen and starter prompt buttons.

        Args:
            parent: Optional parent QWidget.
        """
        super().__init__(parent)
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(24, 28, 24, 24)
        root.setSpacing(14)
        root.addStretch(1)

        title = QtWidgets.QLabel("MayaAgent へようこそ")
        title.setProperty("role", "title")
        title.setAlignment(QtCore.Qt.AlignCenter)
        root.addWidget(title)

        subtitle = QtWidgets.QLabel(
            "調査モードではシーンを変更せず安全に確認し、作業モードでは事前承認とUndo付きで操作できます。\n"
            "AIがツールを実行したターンは、別タブ「実行ツール詳細」からいつでも内訳を確認できます。"
        )
        subtitle.setProperty("role", "subtitle")
        subtitle.setAlignment(QtCore.Qt.AlignCenter)
        subtitle.setWordWrap(True)
        root.addWidget(subtitle)

        grid = QtWidgets.QGridLayout()
        grid.setSpacing(10)
        for index, (card_title, card_desc, prompt_text, mode) in enumerate(self.STARTER_CARDS):
            mode_label = "作業" if mode == "action" else "調査"
            btn = QtWidgets.QPushButton(f"[{mode_label}] {card_title}\n{card_desc}")
            btn.setObjectName("StarterCard")
            btn.setCursor(QtCore.Qt.PointingHandCursor)
            btn.clicked.connect(
                lambda _checked=False, p=prompt_text, m=mode: self.prompt_selected.emit(p, m)
            )
            grid.addWidget(btn, index // 2, index % 2)
        root.addLayout(grid)
        root.addStretch(2)


class PromptTextEdit(QtWidgets.QPlainTextEdit):
    """Multi-line prompt editor where Enter submits and Shift+Enter inserts newline."""

    submit_requested = Signal()

    def keyPressEvent(self, event: Any) -> None:  # noqa: N802
        """Submit on Enter/Return unless Shift or Ctrl modifier is pressed.

        Args:
            event: Qt key press event.
        """
        is_return = event.key() in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter)
        if is_return and not (event.modifiers() & QtCore.Qt.ShiftModifier):
            event.accept()
            self.submit_requested.emit()
            return
        super().keyPressEvent(event)


class ComposerWidget(QtWidgets.QFrame):
    """Bottom chat input bar with mode-aware action options and Send/Stop controls."""

    send_requested = Signal(str)
    stop_requested = Signal()
    undo_requested = Signal()

    def __init__(self, parent: Optional[Any] = None) -> None:
        """Initialize the composer input area.

        Args:
            parent: Optional parent QWidget.
        """
        super().__init__(parent)
        self.setObjectName("ComposerFrame")

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        self.prompt_edit = PromptTextEdit()
        self.prompt_edit.setObjectName("PromptInput")
        self.prompt_edit.setPlaceholderText(
            "質問や調査内容を入力してください (Enterで送信 / Shift+Enterで改行)"
        )
        self.prompt_edit.setMaximumHeight(88)
        self.prompt_edit.setMinimumHeight(48)
        self.prompt_edit.submit_requested.connect(self._emit_send)
        layout.addWidget(self.prompt_edit)

        toolbar = QtWidgets.QHBoxLayout()
        toolbar.setContentsMargins(0, 0, 0, 0)
        toolbar.setSpacing(8)

        self.mode_hint_label = QtWidgets.QLabel("調査モード: 読み取り専用（安全確認）")
        self.mode_hint_label.setStyleSheet(
            "color: #93C5FD; background: #1E293B; border: 1px solid #334155; "
            "border-radius: 4px; padding: 2px 8px; font-size: 11px;"
        )
        toolbar.addWidget(self.mode_hint_label)

        self.auto_python = QtWidgets.QCheckBox("低リスクPython操作の自動実行を許可 (セッション限定)")
        self.auto_python.setChecked(False)
        self.auto_python.setVisible(False)
        toolbar.addWidget(self.auto_python)

        toolbar.addStretch(1)

        self.undo_btn = QtWidgets.QPushButton("直前の操作をUndo")
        self.undo_btn.setProperty("variant", "ghost")
        self.undo_btn.setEnabled(False)
        self.undo_btn.clicked.connect(self.undo_requested.emit)
        toolbar.addWidget(self.undo_btn)

        self.stop_btn = QtWidgets.QPushButton("停止")
        self.stop_btn.setProperty("variant", "danger")
        self.stop_btn.setVisible(False)
        self.stop_btn.clicked.connect(self.stop_requested.emit)
        toolbar.addWidget(self.stop_btn)

        self.send_btn = QtWidgets.QPushButton("送信")
        self.send_btn.setProperty("variant", "primary")
        self.send_btn.clicked.connect(self._emit_send)
        toolbar.addWidget(self.send_btn)

        layout.addLayout(toolbar)

    def _emit_send(self) -> None:
        text = self.prompt_edit.toPlainText().strip()
        if text:
            self.send_requested.emit(text)

    def set_mode(self, mode: str) -> None:
        """Update placeholder and option visibility for research or action mode.

        Args:
            mode: Either 'research' or 'action'.
        """
        is_action = mode == "action"
        self.auto_python.setVisible(is_action)
        if is_action:
            self.mode_hint_label.setText("作業モード: 事前承認＋Undo付きで操作")
            self.mode_hint_label.setStyleSheet(
                "color: #FCD34D; background: #3B2F1E; border: 1px solid #785A28; "
                "border-radius: 4px; padding: 2px 8px; font-size: 11px;"
            )
            self.send_btn.setText("操作を実行")
            self.prompt_edit.setPlaceholderText(
                "例: 選択オブジェクトの回転値をリセットして / Xに10移動して (Enterで送信)"
            )
        else:
            self.mode_hint_label.setText("調査モード: 読み取り専用（安全確認）")
            self.mode_hint_label.setStyleSheet(
                "color: #93C5FD; background: #1E293B; border: 1px solid #334155; "
                "border-radius: 4px; padding: 2px 8px; font-size: 11px;"
            )
            self.send_btn.setText("送信")
            self.prompt_edit.setPlaceholderText(
                "質問や調査内容を入力してください (Enterで送信 / Shift+Enterで改行)"
            )

    def set_busy(self, busy: bool, *, can_undo: bool = False) -> None:
        """Toggle busy state for send/stop/undo controls.

        Args:
            busy: Whether an agent worker is currently running.
            can_undo: Whether an executed Maya undo chunk is available.
        """
        self.send_btn.setVisible(not busy)
        self.send_btn.setEnabled(not busy)
        self.stop_btn.setVisible(busy)
        self.stop_btn.setEnabled(busy)
        self.auto_python.setEnabled(not busy)
        self.undo_btn.setEnabled(not busy and can_undo)


class ToolDetailPanel(QtWidgets.QWidget):
    """Dedicated tab view inspecting tools, evidence, and plans per chat turn."""

    def __init__(self, parent: Optional[Any] = None) -> None:
        """Initialize the split turn-list and detail inspector panel.

        Args:
            parent: Optional parent QWidget.
        """
        super().__init__(parent)
        self._records: Dict[str, TurnRecord] = {}
        self._ordered_ids: List[str] = []

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        self.empty_label = QtWidgets.QLabel(
            "まだツールを実行したターンがありません。\n"
            "チャットで調査や操作を実行すると、使用されたツール・観測結果・実行計画の詳細がここに表示されます。"
        )
        self.empty_label.setProperty("role", "subtitle")
        self.empty_label.setAlignment(QtCore.Qt.AlignCenter)
        self.empty_label.setWordWrap(True)
        root.addWidget(self.empty_label)

        self.splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        self.splitter.setVisible(False)
        root.addWidget(self.splitter, 1)

        left_box = QtWidgets.QWidget()
        left_layout = QtWidgets.QVBoxLayout(left_box)
        left_layout.setContentsMargins(0, 0, 6, 0)
        left_layout.setSpacing(6)
        list_title = QtWidgets.QLabel("ツール実行ターン一覧")
        list_title.setStyleSheet("font-weight: 700;")
        left_layout.addWidget(list_title)

        self.turn_list = QtWidgets.QListWidget()
        self.turn_list.currentRowChanged.connect(self._on_row_changed)
        left_layout.addWidget(self.turn_list, 1)
        self.splitter.addWidget(left_box)

        right_box = QtWidgets.QWidget()
        right_layout = QtWidgets.QVBoxLayout(right_box)
        right_layout.setContentsMargins(6, 0, 0, 0)
        right_layout.setSpacing(10)

        self.summary_label = QtWidgets.QLabel("")
        self.summary_label.setWordWrap(True)
        self.summary_label.setStyleSheet(
            "background-color: #1C212E; border: 1px solid #2D3548; border-radius: 8px; padding: 10px;"
        )
        right_layout.addWidget(self.summary_label)

        events_lbl = QtWidgets.QLabel("実行イベント / 呼び出しツール")
        events_lbl.setStyleSheet("font-weight: 700;")
        right_layout.addWidget(events_lbl)

        self.events_table = QtWidgets.QTableWidget(0, 4)
        self.events_table.setHorizontalHeaderLabels(["時刻", "種別", "ツール / 対象", "詳細"])
        self.events_table.verticalHeader().setVisible(False)
        self.events_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.events_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        header = self.events_table.horizontalHeader()
        header.setStretchLastSection(True)
        right_layout.addWidget(self.events_table, 1)

        evidence_lbl = QtWidgets.QLabel("実行計画・観測証拠・未確認項目")
        evidence_lbl.setStyleSheet("font-weight: 700;")
        right_layout.addWidget(evidence_lbl)

        self.details_text = QtWidgets.QPlainTextEdit()
        self.details_text.setReadOnly(True)
        right_layout.addWidget(self.details_text, 1)

        self.splitter.addWidget(right_box)
        self.splitter.setSizes([240, 520])

    def add_turn(self, record: TurnRecord) -> None:
        """Append a turn record that executed tools or produced observations.

        Args:
            record: Completed TurnRecord to add.
        """
        if not record.has_tool_details:
            return
        self._records[record.turn_id] = record
        self._ordered_ids.append(record.turn_id)

        mode_name = "作業" if record.mode == "action" else "調査"
        snippet = record.prompt.replace("\n", " ").strip()[:24]
        item = QtWidgets.QListWidgetItem(
            f"#{record.turn_number} [{mode_name}] {snippet} ({record.tool_detail_count}件)"
        )
        item.setData(QtCore.Qt.UserRole, record.turn_id)
        self.turn_list.addItem(item)

        self.empty_label.setVisible(False)
        self.splitter.setVisible(True)
        self.turn_list.setCurrentRow(self.turn_list.count() - 1)

    def select_turn(self, turn_id: str) -> bool:
        """Select and display the given turn ID in the detail pane.

        Args:
            turn_id: Unique identifier of the turn to show.

        Returns:
            True if the turn exists and was selected.
        """
        for idx in range(self.turn_list.count()):
            item = self.turn_list.item(idx)
            if item is not None and item.data(QtCore.Qt.UserRole) == turn_id:
                self.turn_list.setCurrentRow(idx)
                return True
        return False

    def count(self) -> int:
        """Return the number of turns tracked in the tool detail list."""
        return len(self._ordered_ids)

    def clear(self) -> None:
        """Reset all tracked tool execution records."""
        self._records.clear()
        self._ordered_ids.clear()
        self.turn_list.clear()
        self.events_table.setRowCount(0)
        self.summary_label.clear()
        self.details_text.clear()
        self.splitter.setVisible(False)
        self.empty_label.setVisible(True)

    def _on_row_changed(self, row: int) -> None:
        if row < 0 or row >= self.turn_list.count():
            return
        item = self.turn_list.item(row)
        if item is None:
            return
        turn_id = str(item.data(QtCore.Qt.UserRole))
        record = self._records.get(turn_id)
        if record is None:
            return
        self._render_record(record)

    def _render_record(self, record: TurnRecord) -> None:
        mode_name = "作業モード" if record.mode == "action" else "調査モード"
        self.summary_label.setText(
            f"ターン #{record.turn_number}  |  {mode_name}  |  時刻: {record.timestamp}  |  "
            f"状態: {record.status}  |  Tool呼び出し: {record.tool_calls}回\n"
            f"指示: {record.prompt}"
        )

        self.events_table.setRowCount(0)
        for ev in record.tool_events:
            row_idx = self.events_table.rowCount()
            self.events_table.insertRow(row_idx)
            self.events_table.setItem(row_idx, 0, QtWidgets.QTableWidgetItem(str(ev.get("time", ""))))
            self.events_table.setItem(row_idx, 1, QtWidgets.QTableWidgetItem(str(ev.get("kind", ""))))
            self.events_table.setItem(row_idx, 2, QtWidgets.QTableWidgetItem(str(ev.get("target", ""))))
            self.events_table.setItem(row_idx, 3, QtWidgets.QTableWidgetItem(str(ev.get("detail", ""))))

        lines: List[str] = []
        if record.plan_summary:
            lines.append(
                f"[実行計画] {record.plan_summary.get('goal', '')} "
                f"(Risk: {record.plan_summary.get('risk', 'UNKNOWN')})"
            )
            for action in record.plan_summary.get("actions", []):
                lines.append(f"  - {action}")
            lines.append("")

        if record.executed_actions:
            lines.append(f"[実行済みアクション ({len(record.executed_actions)}件)]")
            for act in record.executed_actions:
                lines.append("  - " + json.dumps(act, ensure_ascii=False))
            lines.append("")

        if record.claims:
            lines.append(f"[観測結果 / Evidence ({len(record.claims)}件)]")
            for claim in record.claims:
                ev_ids = ", ".join(claim.get("evidence_ids", ()))
                lines.append(f"  - {claim.get('text', '')} [{ev_ids}]")
            lines.append("")

        if record.unchecked:
            lines.append("[未確認・未対応]")
            for item in record.unchecked:
                lines.append(f"  - {item}")
            lines.append("")

        if record.errors:
            lines.append("[エラー]")
            for err in record.errors:
                lines.append(f"  - {err}")

        self.details_text.setPlainText("\n".join(lines) if lines else "追加の詳細ログはありません。")


class StreamingMessageCard(QtWidgets.QFrame):
    """Live assistant message card updated incrementally as tokens stream in."""

    def __init__(self, parent: Optional[Any] = None) -> None:
        """Initialize the streaming response card.

        Args:
            parent: Optional parent QWidget.
        """
        super().__init__(parent)
        self.setObjectName("AssistantCard")
        self._buffer = ""

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(6)

        header = QtWidgets.QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        sender_lbl = QtWidgets.QLabel("MayaAgent")
        sender_lbl.setStyleSheet("font-weight: 700; font-size: 12px; color: #FFFFFF;")
        header.addWidget(sender_lbl)

        streaming_pill = QtWidgets.QLabel("生成中")
        streaming_pill.setProperty("role", "pill")
        header.addWidget(streaming_pill)
        header.addStretch(1)
        layout.addLayout(header)

        self.body_label = QtWidgets.QLabel("")
        self.body_label.setWordWrap(True)
        self.body_label.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        layout.addWidget(self.body_label)

    def append_delta(self, delta: str) -> None:
        """Append one streamed text delta to the displayed response.

        Args:
            delta: Incremental text fragment from the AI provider.
        """
        self._buffer += delta
        self.body_label.setText(self._buffer)

    def full_text(self) -> str:
        """Return the accumulated streamed text."""
        return self._buffer

    def reset(self) -> None:
        """Clear accumulated text and label content."""
        self._buffer = ""
        self.body_label.setText("")


class HistorySidebar(QtWidgets.QFrame):
    """Left-side panel listing saved conversation threads."""

    session_selected = Signal(str)
    new_session_requested = Signal()
    delete_session_requested = Signal(str)

    def __init__(self, parent: Optional[Any] = None) -> None:
        """Initialize the conversation history sidebar.

        Args:
            parent: Optional parent QWidget.
        """
        super().__init__(parent)
        self.setObjectName("HistorySidebar")
        self.setMinimumWidth(190)
        self.setMaximumWidth(280)
        self._suppress_select = False

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        header = QtWidgets.QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        title = QtWidgets.QLabel("会話履歴")
        title.setStyleSheet("font-weight: 700; font-size: 13px;")
        header.addWidget(title)
        header.addStretch(1)

        self.new_btn = QtWidgets.QPushButton("新規")
        self.new_btn.setProperty("variant", "ghost")
        self.new_btn.clicked.connect(self.new_session_requested.emit)
        header.addWidget(self.new_btn)
        layout.addLayout(header)

        self.session_list = QtWidgets.QListWidget()
        self.session_list.currentItemChanged.connect(self._on_current_item_changed)
        layout.addWidget(self.session_list, 1)

        self.delete_btn = QtWidgets.QPushButton("選択した会話を削除")
        self.delete_btn.setProperty("variant", "ghost")
        self.delete_btn.setEnabled(False)
        self.delete_btn.clicked.connect(self._on_delete_clicked)
        layout.addWidget(self.delete_btn)

    def set_sessions(
        self,
        sessions: List[Dict[str, Any]],
        active_session_id: Optional[str] = None,
    ) -> None:
        """Populate the sidebar with saved conversation sessions.

        Args:
            sessions: List of session summary dicts from ChatHistoryStore.
            active_session_id: Currently active session ID to highlight.
        """
        self._suppress_select = True
        try:
            self.session_list.clear()
            selected_row = -1
            for idx, session in enumerate(sessions):
                sid = str(session.get("id", ""))
                title = str(session.get("title", "新しい会話"))
                count = int(session.get("turn_count", 0))
                item = QtWidgets.QListWidgetItem(f"{title}\n({count} ターン)")
                item.setData(QtCore.Qt.UserRole, sid)
                item.setToolTip(f"{title}\n更新: {session.get('updated_at', '')}")
                self.session_list.addItem(item)
                if active_session_id and sid == active_session_id:
                    selected_row = idx
            if selected_row >= 0:
                self.session_list.setCurrentRow(selected_row)
            else:
                self.session_list.clearSelection()
            self.delete_btn.setEnabled(selected_row >= 0)
        finally:
            self._suppress_select = False

    def current_session_id(self) -> Optional[str]:
        """Return the currently highlighted session ID, or None."""
        item = self.session_list.currentItem()
        if item is None:
            return None
        val = item.data(QtCore.Qt.UserRole)
        return str(val) if val else None

    def _on_current_item_changed(self, current: Any, _previous: Any) -> None:
        self.delete_btn.setEnabled(current is not None)
        if self._suppress_select or current is None:
            return
        sid = current.data(QtCore.Qt.UserRole)
        if sid:
            self.session_selected.emit(str(sid))

    def _on_delete_clicked(self) -> None:
        sid = self.current_session_id()
        if sid:
            self.delete_session_requested.emit(sid)


class SelectionContextBar(QtWidgets.QFrame):
    """Compact context strip displaying currently selected Maya scene objects."""

    refresh_requested = Signal()

    def __init__(self, parent: Optional[Any] = None) -> None:
        """Initialize the Maya selection context strip.

        Args:
            parent: Optional parent QWidget.
        """
        super().__init__(parent)
        self.setObjectName("SelectionBar")
        self.selected_nodes: List[str] = []

        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(6)

        self.prefix_label = QtWidgets.QLabel("選択中:")
        self.prefix_label.setProperty("role", "muted")
        layout.addWidget(self.prefix_label)

        self.chips_host = QtWidgets.QWidget(self)
        self.chips_layout = QtWidgets.QHBoxLayout(self.chips_host)
        self.chips_layout.setContentsMargins(0, 0, 0, 0)
        self.chips_layout.setSpacing(5)
        layout.addWidget(self.chips_host, 1)

        self.count_label = QtWidgets.QLabel("0件")
        self.count_label.setProperty("role", "muted")
        layout.addWidget(self.count_label)

        self.refresh_btn = QtWidgets.QPushButton("選択更新")
        self.refresh_btn.setProperty("variant", "ghost")
        self.refresh_btn.clicked.connect(self.refresh_requested.emit)
        layout.addWidget(self.refresh_btn)

        self.set_selection([])

    def set_selection(self, nodes: List[str]) -> None:
        """Render selection chips for the provided Maya node paths.

        Args:
            nodes: List of selected Maya node names or DAG paths.
        """
        if isValid is not None and not isValid(self.chips_layout):
            raise RuntimeError("MayaAgent selection layout has been deleted")
        self.selected_nodes = [str(n) for n in nodes if str(n).strip()]
        while self.chips_layout.count() > 0:
            item = self.chips_layout.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.deleteLater()

        if not self.selected_nodes:
            empty = QtWidgets.QLabel("なし (Mayaでオブジェクトを選択)")
            empty.setProperty("role", "muted")
            self.chips_layout.addWidget(empty)
            self.chips_layout.addStretch(1)
            self.count_label.setText("0件")
            self.setToolTip("現在Maya上で選択されているオブジェクトはありません。")
            return

        for node in self.selected_nodes[:3]:
            short_name = node.rsplit("|", 1)[-1]
            chip = QtWidgets.QLabel(short_name)
            chip.setProperty("role", "selection_chip")
            chip.setToolTip(node)
            self.chips_layout.addWidget(chip)

        overflow = len(self.selected_nodes) - 3
        if overflow > 0:
            more = QtWidgets.QLabel(f"+{overflow}件")
            more.setProperty("role", "selection_more")
            self.chips_layout.addWidget(more)

        self.chips_layout.addStretch(1)
        self.count_label.setText(f"{len(self.selected_nodes)}件")
        self.setToolTip("\n".join(self.selected_nodes[:20]))


class ChatBubbleRow(QtWidgets.QWidget):
    """Horizontal alignment wrapper that renders a chat card as a left or right speech bubble."""

    def __init__(
        self,
        bubble: QtWidgets.QWidget,
        *,
        align: str = "left",
        max_ratio: float = 0.80,
        min_width: int = 220,
        parent: Optional[Any] = None,
    ) -> None:
        """Wrap a bubble widget with directional alignment and width clamping.

        Args:
            bubble: Inner chat card, streaming card, or thinking indicator.
            align: Either 'left' (assistant) or 'right' (user).
            max_ratio: Maximum bubble width relative to the chat canvas width.
            min_width: Minimum upper bound in pixels when the canvas is narrow.
            parent: Optional parent QWidget.
        """
        super().__init__(parent)
        self.bubble = bubble
        self.align = "right" if align == "right" else "left"
        self.max_ratio = max_ratio
        self.min_width = min_width

        self.setAttribute(QtCore.Qt.WA_TranslucentBackground, True)
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        if self.align == "right":
            row.addStretch(1)
            row.addWidget(bubble)
        else:
            row.addWidget(bubble)
            row.addStretch(1)

        bubble.installEventFilter(self)
        self.setVisible(not bubble.isHidden())

    def eventFilter(self, watched: Any, event: Any) -> bool:
        """Keep the row container visibility synchronized with its inner bubble widget."""
        if watched is self.bubble and event is not None:
            etype = event.type()
            if etype in (QtCore.QEvent.Show, QtCore.QEvent.ShowToParent):
                self.setVisible(True)
            elif etype in (QtCore.QEvent.Hide, QtCore.QEvent.HideToParent):
                self.setVisible(False)
        return super().eventFilter(watched, event)

    def update_max_width(self, canvas_width: int) -> None:
        """Clamp the bubble's maximum width proportionally to the chat canvas width.

        Args:
            canvas_width: Available width of the chat canvas in pixels.
        """
        if canvas_width <= 0:
            return
        available = max(120, canvas_width - 24)
        cap = max(self.min_width, int(available * self.max_ratio))
        self.bubble.setMaximumWidth(min(available, cap))


class ChatBubbleCanvas(QtWidgets.QWidget):
    """Scroll canvas that keeps contained chat bubbles sized to the viewport width."""

    def __init__(self, parent: Optional[Any] = None) -> None:
        """Initialize the chat canvas widget.

        Args:
            parent: Optional parent QWidget.
        """
        super().__init__(parent)
        self.setObjectName("ChatCanvas")

    def resizeEvent(self, event: Any) -> None:
        """Update child bubble width caps when the chat viewport is resized."""
        super().resizeEvent(event)
        self.update_bubble_widths()

    def update_bubble_widths(self) -> None:
        """Apply current canvas width constraints to all ChatBubbleRow children."""
        width = self.width()
        if width <= 0:
            return
        for child in self.children():
            if isinstance(child, ChatBubbleRow):
                child.update_max_width(width)

