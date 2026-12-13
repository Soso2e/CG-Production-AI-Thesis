"""Maya conversation/job UI. Only HTTP goes into QThread; tools stay on GUI thread."""
from __future__ import annotations

import os
from pathlib import Path

try:
    from PySide6 import QtCore, QtWidgets
    from shiboken6 import wrapInstance
except ImportError:
    from PySide2 import QtCore, QtWidgets
    from shiboken2 import wrapInstance

from .engine import AgentSession
from .maya_backend import MayaBackend
from .protocol import AgentError, clean, encode
from .provider import OpenAICompatibleProvider
from .store import JobStore
from .tools import Policy

_WINDOW = None


class ProviderWorker(QtCore.QThread):
    decision = QtCore.Signal(object)
    failed = QtCore.Signal(str)

    def __init__(self, provider, messages, parent=None):
        super().__init__(parent)
        self.provider = provider
        self.messages = messages

    def run(self):
        try:
            self.decision.emit(self.provider.decide(self.messages))
        except Exception as exc:
            self.failed.emit(str(exc))


class AgentWindow(QtWidgets.QDialog):
    def __init__(self, parent=None, backend=None, data_dir=None, provider_factory=None):
        super().__init__(parent)
        self.setWindowTitle("SonaTools — Maya Agent")
        self.setWindowFlags(self.windowFlags() | QtCore.Qt.Tool)
        self.resize(840, 850)
        self.setAttribute(QtCore.Qt.WA_DeleteOnClose, True)
        self.backend = backend or MayaBackend()
        self.backend.on_scene_change = self._scene_changed
        self.backend.install_callbacks()
        self.data_dir = Path(data_dir or (Path(self.backend.cmds.internalVar(userAppDir=True)) / "SonaTools" / "MayaAgent"))
        self.store = JobStore(self.data_dir / "jobs.sqlite3")
        self.provider_factory = provider_factory or OpenAICompatibleProvider
        self.session = None
        self.worker = None
        self.previous = None
        self.settings = QtCore.QSettings("SonaTools", "MayaAgent")
        layout = QtWidgets.QVBoxLayout(self)
        settings = QtWidgets.QGroupBox("LLM接続")
        form = QtWidgets.QFormLayout(settings)
        self.endpoint = QtWidgets.QLineEdit(str(self.settings.value("endpoint", "http://127.0.0.1:1234/v1")))
        self.model = QtWidgets.QLineEdit(str(self.settings.value("model", "")))
        self.model.setPlaceholderText("サーバーに表示されているモデルID")
        self.api_key = QtWidgets.QLineEdit(os.environ.get("MAYA_AGENT_API_KEY", ""))
        self.api_key.setEchoMode(QtWidgets.QLineEdit.Password)
        self.api_key.setPlaceholderText("必要な場合のみ入力。このセッション内だけ保持")
        self.remote = QtWidgets.QCheckBox("LAN・外部APIへ依頼文と取得したシーン情報を送信する")
        self.json_mode = QtWidgets.QCheckBox("JSON mode（非対応モデルではOFF）")
        self.json_mode.setChecked(self.settings.value("json_mode", True, type=bool))
        self.lan_http = QtWidgets.QCheckBox("LANのHTTPを許可（プライベートIP限定・通信は暗号化されません）")
        self.response_mode = QtWidgets.QComboBox()
        for label, value in (("自動互換", "auto"), ("JSON Schema", "json_schema"),
                             ("JSON Object（DeepSeek等）", "json_object"), ("テキスト内JSON", "text")):
            self.response_mode.addItem(label, value)
        self.response_mode.setCurrentIndex(max(0, self.response_mode.findData(self.settings.value("response_mode", "auto"))))
        self.tokens = QtWidgets.QSpinBox()
        self.tokens.setRange(256, 16000)
        self.tokens.setValue(int(self.settings.value("max_tokens", 3000)))
        self.timeout = QtWidgets.QSpinBox()
        self.timeout.setRange(1, 120)
        self.timeout.setSuffix(" 秒")
        self.timeout.setValue(int(self.settings.value("timeout", 60)))
        form.addRow("API Base URL", self.endpoint)
        form.addRow("モデルID", self.model)
        form.addRow("API Key", self.api_key)
        form.addRow(self.remote)
        form.addRow(self.json_mode)
        form.addRow(self.lan_http)
        form.addRow("応答形式", self.response_mode)
        form.addRow("最大出力トークン", self.tokens)
        form.addRow("通信タイムアウト", self.timeout)
        permissions = QtWidgets.QHBoxLayout()
        self.edits = QtWidgets.QCheckBox("安全編集を許可（OFFで読み取り専用）")
        self.edits.setChecked(True)
        self.code = QtWidgets.QCheckBox("Python/MELを許可（毎回コードを確認）")
        permissions.addWidget(self.edits)
        permissions.addWidget(self.code)
        layout.addLayout(permissions)
        self.tabs = QtWidgets.QTabWidget()
        layout.addWidget(self.tabs, 1)
        self.chat = QtWidgets.QPlainTextEdit()
        self.chat.setReadOnly(True)
        self.chat.setMaximumBlockCount(2000)
        self.tabs.addTab(self.chat, "会話・結果")
        self.jobs = QtWidgets.QTreeWidget()
        self.jobs.setHeaderLabels(["Job", "状態", "目的 / 成功条件 / 発見"])
        self.jobs.setColumnWidth(0, 50)
        self.jobs.setColumnWidth(1, 100)
        self.tabs.addTab(self.jobs, "現在のJob")
        self.trace = QtWidgets.QPlainTextEdit()
        self.trace.setReadOnly(True)
        self.trace.setMaximumBlockCount(2000)
        self.tabs.addTab(self.trace, "観測・Toolログ")
        history_page = QtWidgets.QWidget()
        history_layout = QtWidgets.QVBoxLayout(history_page)
        self.history = QtWidgets.QListWidget()
        history_layout.addWidget(self.history)
        resume = QtWidgets.QPushButton("選択した履歴の目的を入力欄へ戻す（再観測して続行）")
        resume.clicked.connect(self._resume)
        history_layout.addWidget(resume)
        self.history_detail = QtWidgets.QPlainTextEdit()
        self.history_detail.setReadOnly(True)
        self.history.currentRowChanged.connect(self._history_selected)
        history_layout.addWidget(self.history_detail)
        self.tabs.addTab(history_page, "履歴")
        self.tabs.addTab(settings, "接続設定")
        if not self.model.text():
            self.tabs.setCurrentWidget(settings)
        self.prompt = QtWidgets.QPlainTextEdit()
        self.prompt.setPlaceholderText("例：選択中のリグを調べて、動かない原因を探してください")
        self.prompt.setMaximumHeight(100)
        layout.addWidget(self.prompt)
        controls = QtWidgets.QHBoxLayout()
        self.send = QtWidgets.QPushButton("依頼する")
        self.send.clicked.connect(self.start)
        self.cancel = QtWidgets.QPushButton("停止")
        self.cancel.clicked.connect(self.stop)
        self.cancel.setEnabled(False)
        self.undo = QtWidgets.QPushButton("Agentの直前の編集をUndo")
        self.undo.clicked.connect(self._undo)
        self.new = QtWidgets.QPushButton("新しい会話")
        self.new.clicked.connect(self._new)
        for widget in (self.send, self.cancel, self.undo, self.new):
            controls.addWidget(widget)
        layout.addLayout(controls)
        self.status = QtWidgets.QLabel("待機中。Jobと発見はローカルに保存されます。")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.chat.appendPlainText("Maya Agent: 依頼ごとに調査・実行・再検証します。接続先とモデルIDを設定してください。\n"
                                  "Python/MELは任意コード実行です。ファイル操作等はUndoできず、実行中のコードは強制停止できません。")
        self._refresh_history()

    def _busy(self, value):
        for widget in (self.send, self.undo, self.new, self.endpoint, self.model,
                       self.api_key, self.remote, self.json_mode, self.edits, self.code,
                       self.lan_http, self.response_mode, self.tokens, self.timeout):
            widget.setEnabled(not value)
        self.cancel.setEnabled(value)

    @QtCore.Slot()
    def start(self):
        if self.worker or (self.session and self.session.active):
            return
        try:
            goal = self.prompt.toPlainText().strip()
            provider = self.provider_factory(self.endpoint.text(), self.model.text(), self.api_key.text(),
                                             json_mode=self.json_mode.isChecked(), allow_remote=self.remote.isChecked(),
                                             allow_lan_http=self.lan_http.isChecked(), response_mode=self.response_mode.currentData(),
                                             max_tokens=self.tokens.value(), timeout=self.timeout.value())
            self.store.secrets = (self.api_key.text(),)
            # Previous postconditions belong to the previous run; old Undo ownership stays available.
            self.backend.pending.clear()
            self.session = AgentSession(goal, self.backend, self.store,
                                        Policy(self.edits.isChecked(), self.code.isChecked()),
                                        self._approve, self._event, self.previous, (self.api_key.text(),))
            self.provider = provider
            self.settings.setValue("endpoint", self.endpoint.text())
            self.settings.setValue("model", self.model.text())
            self.settings.setValue("json_mode", self.json_mode.isChecked())
            for name, value in (("response_mode", self.response_mode.currentData()),
                                ("max_tokens", self.tokens.value()), ("timeout", self.timeout.value())):
                self.settings.setValue(name, value)
            self.tabs.setCurrentWidget(self.chat)
            self.chat.appendPlainText("\nあなた: " + str(clean(goal, (self.api_key.text(),))))
            self.prompt.clear()
            self._busy(True)
            self._refresh_jobs()
            self._next()
        except Exception as exc:
            self.chat.appendPlainText("開始できません: " + str(clean(str(exc), (self.api_key.text(),))))

    def _next(self):
        if not self.session or not self.session.guard():
            self._settled()
            return
        self.status.setText("AIが判断中… %d / %d steps" % (self.session.state["steps"], self.session.MAX_STEPS))
        try:
            messages = self.session.messages()
        except AgentError as exc:
            self.session.stop(str(exc), "paused")
            self._settled()
            return
        self.worker = ProviderWorker(self.provider, messages, self)
        self.worker.decision.connect(self._decision)
        self.worker.failed.connect(self._failed)
        self.worker.finished.connect(self._worker_finished)
        self.worker.start()

    @QtCore.Slot(object)
    def _decision(self, decision):
        if self.session and self.session.active:
            try:
                self.session.accept(decision)
                self._refresh_jobs()
            except Exception as exc:
                # Persistence errors must fail closed, even if reporting also fails.
                self.session.state.update(status="failed", answer="実行停止: " + str(clean(str(exc))))
                self.chat.appendPlainText(self.session.state["answer"])

    @QtCore.Slot(str)
    def _failed(self, message):
        if self.session and self.session.active:
            try:
                # Charge failed provider requests to the same finite budget.
                self.session.state["steps"] += 1
                self.session.error(AgentError(message))
            except Exception:
                self.session.state.update(status="failed", answer="ログ保存に失敗したため停止しました")

    @QtCore.Slot()
    def _worker_finished(self):
        old = self.worker
        self.worker = None
        if old:
            old.deleteLater()
        if self.session and self.session.active:
            QtCore.QTimer.singleShot(0, self._next)
        else:
            self._settled()

    def _settled(self):
        self._busy(False)
        if self.session:
            self.previous = clean(self.session.state, (self.api_key.text(),))
            self.status.setText(self.session.state["status"] + " — " + str(self.store.path))
            self.chat.appendPlainText("\nMaya Agent: " + self.session.state["answer"])
        self._refresh_jobs()
        self._refresh_history()

    def _approve(self, tool, args):
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle("操作確認 — " + tool.name)
        dialog.resize(760, 580)
        layout = QtWidgets.QVBoxLayout(dialog)
        label = QtWidgets.QLabel("この1回の操作のみ承認します。接続変更はリグの動作に影響します。" if tool.risk != "code" else
                                "任意コードです。Mayaと同じ権限で動きます。ファイル・通信・Undo無効化等は復元を保証できません。\n"
                                "実行中のコードは停止ボタンでは中断できません。コード全体と検証対象を確認してください。")
        label.setWordWrap(True)
        layout.addWidget(label)
        preview = QtWidgets.QPlainTextEdit()
        preview.setReadOnly(True)
        # Exact code is shown in full; no redaction/truncation changes what is approved.
        preview.setPlainText((args.get("code", "") + "\n\n検証条件:\n" + encode(args.get("checks", [])))
                             if tool.risk == "code" else encode(args))
        layout.addWidget(preview)
        buttons = QtWidgets.QDialogButtonBox()
        accept = buttons.addButton("この操作を実行", QtWidgets.QDialogButtonBox.AcceptRole)
        reject = buttons.addButton("拒否", QtWidgets.QDialogButtonBox.RejectRole)
        reject.setDefault(True)
        accept.setAutoDefault(False)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        self.status.setText("操作確認待ち")
        execute = getattr(dialog, "exec", None) or dialog.exec_
        return execute() == QtWidgets.QDialog.Accepted

    def _event(self, kind, data):
        self.trace.appendPlainText(kind + " " + encode(data))
        if kind == "tool_started":
            self.status.setText(data["tool"] + ": " + data["purpose"])
        elif kind == "job_updated":
            self.chat.appendPlainText("Job " + data["id"] + " [" + data["status"] + "]: " + data["finding"])

    def _refresh_jobs(self):
        self.jobs.clear()
        if self.session:
            for job in self.session.state["jobs"]:
                item = QtWidgets.QTreeWidgetItem([job["id"], job["status"], job["title"]])
                self.jobs.addTopLevelItem(item)
                item.addChild(QtWidgets.QTreeWidgetItem(["", "成功条件", job["success"]]))
                item.addChild(QtWidgets.QTreeWidgetItem(["", "発見", job["finding"]]))
        self.jobs.expandAll()

    def _refresh_history(self):
        self.history.clear()
        for state in self.store.recent():
            item = QtWidgets.QListWidgetItem(state["status"] + " | " + state["goal"][:100])
            item.setData(QtCore.Qt.UserRole, state)
            self.history.addItem(item)

    def _history_selected(self, row):
        item = self.history.item(row)
        self.history_detail.setPlainText(encode(item.data(QtCore.Qt.UserRole)) if item else "")

    def _resume(self):
        if self.worker or (self.session and self.session.active):
            return
        item = self.history.currentItem()
        if item:
            self.previous = item.data(QtCore.Qt.UserRole)
            self.prompt.setPlainText(self.previous["goal"] + "\n現在のシーンを再観測して、未解決部分を続けてください。")
            self.tabs.setCurrentIndex(0)

    @QtCore.Slot()
    def stop(self):
        if self.session:
            self.session.stop()
        self.status.setText("停止しました。通信中の場合は応答を破棄します（1通信最大120秒、形式互換の再試行は1回）。")
        self.cancel.setEnabled(False)

    def _scene_changed(self):
        if self.session and self.session.active:
            self.session.stop("シーン切替を検出したため停止しました", "interrupted")

    def _undo(self):
        try:
            self.backend.undo_last()
            self.previous = None  # An old success report is no longer current context.
            if self.session:
                self.session.state.update(status="interrupted", verification="undone",
                                          answer="Agentの直前の編集をUndoしました。再観測が必要です")
                self.session.checkpoint("undo", {"message": "直前のAgent編集をUndo"})
                self._refresh_history()
            self.chat.appendPlainText("Agentの直前の編集をUndoしました。")
        except Exception as exc:
            self.chat.appendPlainText(str(exc))

    def _new(self):
        self.previous = None
        self.session = None
        self.chat.clear()
        self.trace.clear()
        self.jobs.clear()

    def reject(self):
        self.close()

    def closeEvent(self, event):
        global _WINDOW
        self.stop()
        if self.worker and self.worker.isRunning():
            self.status.setText("通信の終了を待っています。終了後に閉じてください。")
            event.ignore()
            return
        self.backend.close()
        if _WINDOW is self:
            _WINDOW = None
        event.accept()


def show():
    global _WINDOW
    if _WINDOW is not None and _WINDOW.isVisible():
        _WINDOW.raise_()
        _WINDOW.activateWindow()
        return _WINDOW
    from maya import OpenMayaUI
    ptr = OpenMayaUI.MQtUtil.mainWindow()
    parent = wrapInstance(int(ptr), QtWidgets.QWidget) if ptr else None
    _WINDOW = AgentWindow(parent)
    _WINDOW.show()
    _WINDOW.raise_()
    _WINDOW.activateWindow()
    return _WINDOW
