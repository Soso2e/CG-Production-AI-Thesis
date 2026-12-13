"""Review, generate, test and retain snapshot-based Python check items."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import threading
import time
from types import SimpleNamespace

from ui.qt_compat import QtCore, QtWidgets

from ai.python_agent import PythonAgent
from framework.contracts import ValidationState
from python_validation.contracts import ContractError, generated_checked, spec_checked
from python_validation.engine import (PythonStore, as_result, collect, execute, test_package,
                                      SyntheticTestError, ValidatorExecutionError)
from python_validation.runtime import (
    MACOS_DIRECT_HELP,
    MACOS_HELP,
    allow_unverified_save,
    WINDOWS_HELP,
    disabled_reason,
    find_python,
    is_macos,
    macos_local_opt_in_enabled,
    platform_supported,
    require_backend,
    set_macos_local_opt_in,
)
from ui.async_task import AsyncTaskController
from ui.check_presentation import disclosure, target_text, result_text
from ui.theme import set_banner_role


TEMPLATE = """【何を確認したいか】
【対象と範囲】シーン全体 / 選択した物体（子孫の再帰取得なし）
【問題とする条件】閾値と境界値を含むかも記入
【除外・例外】なし
【表示】失敗 / 要確認
【具体例】正常例と問題例（架空の名前）
"""


class PythonValidatorTab(QtWidgets.QWidget):
    actions_changed = QtCore.Signal()
    saved_item = QtCore.Signal(str)
    generation_progress = QtCore.Signal(object, str)

    def __init__(self, *, root, scene_query, settings_provider, log_callback=None, trace_log_callback=None, parent=None):
        super().__init__(parent)
        self.store = PythonStore(root)
        self.query = scene_query
        self.settings_provider = settings_provider
        self.log_callback = log_callback
        self.trace_log_callback = trace_log_callback
        # Keep workers alive if the user closes the window during HTTP cancellation.
        self.tasks = AsyncTaskController(QtWidgets.QApplication.instance())
        self.cancel_event = threading.Event()
        self.generation_progress.connect(self._generation_progress)
        self.proof = None
        self.item_id = None
        self.result_context = None
        self._active_feedback = None
        self._active_feedback_metrics = {}
        self.busy = False
        self._build()
        self.reload()

    def _build(self):
        layout = QtWidgets.QVBoxLayout(self)
        self.description = description = QtWidgets.QLabel(
            "条件を確認してテストし、保存してください。シーン情報はAIへ送信しません。"
        )
        description.setWordWrap(True)
        layout.addWidget(description)
        runtime_row = QtWidgets.QHBoxLayout()
        runtime_row.addWidget(QtWidgets.QLabel("実行に使うPython（通常は自動設定）"))
        self.python = QtWidgets.QLineEdit(find_python())
        runtime_row.addWidget(self.python, 1)
        runtime_panel = QtWidgets.QWidget()
        runtime_panel.setLayout(runtime_row)
        self.macos_opt_in = QtWidgets.QCheckBox("外部Pythonの軽量隔離で実行する（任意・未設定ならMaya内で直接実行）")
        self.macos_opt_in.setChecked(macos_local_opt_in_enabled())
        self.macos_opt_in.setVisible(is_macos())
        self.macos_opt_in.toggled.connect(self._on_macos_opt_in_changed)
        self.runtime_box = disclosure(layout, "詳細設定", [runtime_panel, self.macos_opt_in])
        self.runtime_help = QtWidgets.QLabel()
        self.runtime_help.setWordWrap(True)
        self._refresh_runtime_ui()
        layout.addWidget(self.runtime_help)
        self.request = QtWidgets.QPlainTextEdit()
        self.request.setPlaceholderText(
            "例：同じ親階層内のモデル_LOD0とモデル_LOD1を比較。LOD1の三角形数がLOD0の50%を超えたら失敗。"
            "同名LODの重複やLOD0なし・0三角形は要確認。namespaceはグループ名に含める。対象はシーン全体。"
        )
        self.request.setMaximumHeight(100)
        layout.addWidget(self.request)
        buttons = QtWidgets.QHBoxLayout()
        self.template_btn = QtWidgets.QPushButton("テンプレート")
        self.plan_btn = QtWidgets.QPushButton("条件を整理する")
        self.generate_btn = QtWidgets.QPushButton("この条件で作成")
        self.test_btn = QtWidgets.QPushButton("現在のシーンでテスト")
        self.save_btn = QtWidgets.QPushButton("チェック項目を保存")
        self.cancel_btn = QtWidgets.QPushButton("キャンセル")
        for button in (self.template_btn, self.plan_btn, self.generate_btn, self.test_btn, self.save_btn, self.cancel_btn):
            buttons.addWidget(button)
        self.button_panel = QtWidgets.QWidget()
        self.button_panel.setLayout(buttons)
        layout.addWidget(self.button_panel)
        self.review = QtWidgets.QTabWidget()
        spec_page = QtWidgets.QWidget()
        spec_layout = QtWidgets.QVBoxLayout(spec_page)
        spec_layout.setContentsMargins(8, 8, 8, 8)
        spec_layout.setSpacing(8)
        self.spec_summary = QtWidgets.QLabel("作成するチェックの内容がここに表示されます。")
        self.spec_summary.setTextFormat(QtCore.Qt.PlainText)
        self.spec_summary.setWordWrap(True)
        self.spec_summary.setFrameShape(QtWidgets.QFrame.StyledPanel)
        self.spec_summary.setFrameShadow(QtWidgets.QFrame.Sunken)
        self.spec_summary.setMargin(8)
        spec_layout.addWidget(self.spec_summary)
        self.spec_edit = QtWidgets.QPlainTextEdit()
        self.detail_box = disclosure(spec_layout, "生成内容の詳細", [self.spec_edit])
        spec_layout.addStretch(1)
        self.review.addTab(spec_page, "チェック内容")
        self.code_edit = QtWidgets.QPlainTextEdit()
        self.code_edit.setPlaceholderText("生成コードと合成試験。編集したら再試験が必要です。")
        code_panel = QtWidgets.QWidget()
        code_layout = QtWidgets.QVBoxLayout(code_panel)
        self.code_box = disclosure(code_layout, "生成内容の詳細", [self.code_edit])
        self.review.addTab(code_panel, "作成内容の詳細")
        self.results = QtWidgets.QTableWidget(0, 3)
        self.results.setHorizontalHeaderLabels(["対象オブジェクト", "理由", "問題の扱い"])
        self.results.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.results.setAlternatingRowColors(True)
        self.results.verticalHeader().setDefaultSectionSize(26)
        self.results.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        self.results.itemDoubleClicked.connect(self.select_result)
        self.review.addTab(self.results, "結果（ダブルクリックで選択）")
        layout.addWidget(self.review, 1)
        saved_row = QtWidgets.QHBoxLayout()
        saved_row.addWidget(QtWidgets.QLabel("保存したチェック"))
        self.saved = QtWidgets.QComboBox()
        saved_row.addWidget(self.saved, 1)
        self.reload_btn = QtWidgets.QPushButton("再読込")
        self.load_btn = QtWidgets.QPushButton("編集・再試験")
        self.run_btn = QtWidgets.QPushButton("選択したチェックを実行")
        for button in (self.reload_btn, self.load_btn, self.run_btn):
            saved_row.addWidget(button)
        self.saved_panel = QtWidgets.QWidget()
        self.saved_panel.setLayout(saved_row)
        layout.addWidget(self.saved_panel)
        self.status = QtWidgets.QLabel("作りたいチェックを入力してください。")
        self.status.setTextFormat(QtCore.Qt.PlainText)
        self.status.setWordWrap(True)
        set_banner_role(self.status, "info")
        layout.addWidget(self.status)
        self.template_btn.clicked.connect(lambda: self.request.setPlainText(TEMPLATE))
        self.plan_btn.clicked.connect(self.plan)
        self.generate_btn.clicked.connect(self.generate)
        self.test_btn.clicked.connect(self.test)
        self.save_btn.clicked.connect(self.save)
        self.cancel_btn.clicked.connect(self.cancel)
        self.reload_btn.clicked.connect(self.reload)
        self.load_btn.clicked.connect(self.load)
        self.run_btn.clicked.connect(lambda: self.run_saved())
        self.spec_edit.textChanged.connect(self.spec_changed)
        self.code_edit.textChanged.connect(self.invalidate)
        self.python.textChanged.connect(self.invalidate)
        self._actions()

    def _runtime_help_message(self, supported: bool) -> str:
        """Return runtime help text matching the current platform and opt-in state.

        Args:
            supported: Whether Python validator execution is currently enabled.

        Returns:
            Localized guidance text.
        """
        if not supported:
            return disabled_reason()
        if is_macos():
            return MACOS_DIRECT_HELP if allow_unverified_save() and not macos_local_opt_in_enabled() else MACOS_HELP
        return WINDOWS_HELP

    def _refresh_runtime_ui(self) -> None:
        """Sync Python path editability and guidance text with backend availability."""
        supported = platform_supported()
        self.python.setReadOnly(not supported)
        self.runtime_help.setText(self._runtime_help_message(supported))

    def _on_macos_opt_in_changed(self, checked: bool) -> None:
        """Persist macOS lightweight worker opt-in state and refresh UI controls.

        Args:
            checked: New checkbox state.
        """
        set_macos_local_opt_in(bool(checked))
        if checked:
            current = self.python.text().strip()
            if not current or "maya.app" in current.lower():
                detected = find_python()
                if detected:
                    self.python.setText(detected)
        self._refresh_runtime_ui()
        self.invalidate()

    def _actions(self):
        for widget in (self.template_btn, self.plan_btn, self.reload_btn, self.load_btn, self.run_btn,
                       self.request, self.spec_edit, self.code_edit, self.python, self.saved, self.macos_opt_in):
            widget.setEnabled(not self.busy)
        self.generate_btn.setEnabled(not self.busy and bool(self.spec_edit.toPlainText()))
        self.test_btn.setEnabled(not self.busy and platform_supported() and bool(self.code_edit.toPlainText()))
        self.save_btn.setEnabled(not self.busy and self.can_save())
        self.load_btn.setEnabled(not self.busy and bool(self.saved.currentData()))
        self.run_btn.setEnabled(not self.busy and platform_supported() and bool(self.saved.currentData()))
        self.cancel_btn.setEnabled(self.busy)
        self.actions_changed.emit()

    def can_save(self):
        """Verified on Windows; on macOS any generated package may be saved untested."""
        if self.proof is not None:
            return platform_supported()
        return allow_unverified_save() and bool(self.code_edit.toPlainText().strip())

    def invalidate(self):
        self.proof = None
        self.result_context = None
        self.results.setRowCount(0)
        self._actions()

    def spec_changed(self):
        self.code_edit.clear()
        try:
            self._populate_spec_summary(spec_checked(json.loads(self.spec_edit.toPlainText())))
        except Exception:
            self.spec_summary.setText("編集内容を確認してください。作成時に内容を検証します。")
        self.invalidate()

    def _begin_feedback(self, operation, metrics):
        from _installer_core.feedback.ui import begin

        self._active_feedback_metrics = dict(metrics or {})
        self._active_feedback = begin(self, operation, self._active_feedback_metrics)
        return self._active_feedback

    def _finish_feedback(self, outcome="completed", metrics=None, error=None):
        record = self._active_feedback
        if record is None:
            return
        self._active_feedback = None
        from _installer_core.feedback.ui import finish

        payload_metrics = dict(self._active_feedback_metrics)
        if metrics:
            payload_metrics.update(metrics)
        finish(record, outcome, payload_metrics, error)

    def _error(self, message):
        self._finish_feedback("error")
        self.invalidate()
        text = "処理を完了できませんでした: " + str(message)
        if allow_unverified_save() and self.code_edit.toPlainText().strip():
            text += "\nmacOSではテストなしでも「チェック項目を保存」で保存・使用できます。"
        self.status.setText(text)
        if platform_supported() and not self.python.text().strip():
            self.runtime_box.setChecked(True)
        self._actions()

    def _generation_progress(self, event, message):
        if event is self.cancel_event and not event.is_set() and self.busy:
            self.status.setText(message)

    def _new_agent(self, event):
        runtime = self.settings_provider()
        trace_log = self.trace_log_callback if runtime.get("trace_logging_enabled", False) else self.log_callback
        return PythonAgent(runtime, cancel=event,
                           progress=lambda message: self.generation_progress.emit(event, message),
                           log_callback=trace_log)

    def _start(self, function, success, message, *, scene=False):
        self.busy = True
        self.status.setText(message)
        self._actions()

        def complete(value):
            try:
                success(value)
            except Exception as error:
                self._error(str(error))

        def finished():
            self.busy = False
            self._actions()

        if scene:
            # Maya execution belongs on the UI/main thread, never a QThread.
            try:
                complete(function())
            except Exception as error:
                self._error(str(error))
            finally:
                finished()
        else:
            self.tasks.start(function, on_success=complete, on_error=self._error, on_finished=finished)

    def create(self):
        """Run the existing plan and generation contracts in one background task."""
        self.proof = None
        self.item_id = None
        self.spec_edit.clear()
        self.code_edit.clear()
        event = self.cancel_event = threading.Event()
        try:
            agent = self._new_agent(event)
            request = self.request.toPlainText().strip()
            if not request:
                raise ValueError("作りたいチェックを入力してください。")
        except Exception as error:
            self._error(str(error))
            return

        def build():
            response = agent.plan(request)
            if response["status"] != "ready":
                return response, None
            spec = spec_checked(response["spec"])
            if event.is_set():
                raise ContractError("キャンセルしました。")
            return response, agent.generate(spec)

        def built(value):
            response, package = value
            if package is None:
                self.status.setText("条件を追記してもう一度作成してください。\n" + response["reason"] + "\n" + "\n".join(response["questions"]))
                return
            self._set_spec(response["spec"])
            self.code_edit.setPlainText(json.dumps(package, ensure_ascii=False, indent=2))
            self.review.setCurrentIndex(0)
            self.status.setText("チェック項目を作成しました。内容を確認し、現在のシーンでテストしてください。")

        self._start(build, built, "AIがチェック項目を作成中… シーン情報はAIへ送信しません。")

    def reset(self):
        self.cancel()
        self.item_id = None
        self.spec_edit.clear()
        self.code_edit.clear()
        self.request.clear()
        self.spec_summary.setText("作成するチェックの内容がここに表示されます。")
        self.review.setCurrentIndex(0)

    def plan(self):
        self.proof = None
        self.item_id = None
        self.spec_edit.clear()
        self.code_edit.clear()
        event = self.cancel_event = threading.Event()
        try:
            agent = self._new_agent(event)
            request = self.request.toPlainText()
        except Exception as error:
            self._error(str(error))
            return

        def planned(response):
            if response["status"] != "ready":
                self.status.setText(response["reason"] or "次の点を依頼文に追記して、仕様案を再作成してください:\n" + "\n".join(response["questions"]))
                return
            self._set_spec(response["spec"])
            self.status.setText("条件と例外を確認し、「この仕様でPython生成」を押してください。")
            self.review.setCurrentIndex(0)

        self._start(lambda: agent.plan(request), planned, "仕様案を作成中…")

    def _set_spec(self, spec):
        self.spec_edit.setPlainText(json.dumps(spec, ensure_ascii=False, indent=2))
        self._populate_spec_summary(spec)

    def _populate_spec_summary(self, spec):
        from python_validation.collectors import summary as collector_summary
        collector_text = "\n" + collector_summary(spec["collector_plan"]) if spec.get("collector_plan") else ""
        if spec.get("collector_source"):
            from python_validation.collector_source import summary as source_summary
            collector_text = "\n" + source_summary(spec["collector_source"])
        self.spec_summary.setText(
            "チェック名: " + spec["name"] + "\n何を調べるか: " + spec["name"] +
            "\n対象: " + target_text(spec["target"]) + " / " + ("シーン全体" if spec["scope"] == "scene" else "選択したオブジェクト") + "\nどんな時に問題になるか:\n" +
            "\n".join(("Warning（要確認）" if r["severity"] == "warning" else "Fail（修正が必要）") + ": " + r["condition"] for r in spec["rules"]) +
            "\n例外: " + spec["exceptions"] + "\n前提: " + spec["assumptions"] + collector_text
        )

    def generate(self):
        event = self.cancel_event = threading.Event()
        try:
            spec = spec_checked(json.loads(self.spec_edit.toPlainText()))
            agent = self._new_agent(event)
        except Exception as error:
            self._error(str(error))
            return
        self.code_edit.clear()

        def generated(package):
            self.code_edit.setPlainText(json.dumps(package, ensure_ascii=False, indent=2))
            self.status.setText("チェック項目を作成しました。内容を確認し、現在のシーンでテストしてください。")
            self.review.setCurrentIndex(0)

        self._start(lambda: agent.generate(spec), generated, "AIがチェック項目を作成中…")

    def _inputs(self):
        spec = spec_checked(json.loads(self.spec_edit.toPlainText()))
        package = generated_checked(json.loads(self.code_edit.toPlainText()), spec)
        return spec, package, collect(self.query, spec), self.python.text().strip()

    def test(self):
        self.invalidate()
        self.status.setText("現在のシーンから必要な情報を読み取っています…")
        self._begin_feedback("test_check", {"stage": "test", "validator_kind": "python"})
        try:
            require_backend(python_exe=self.python.text().strip())
            spec, package, snapshot, executable = self._inputs()
        except Exception as error:
            self._finish_feedback("error", error=error)
            self._error(str(error))
            return
        event = self.cancel_event = threading.Event()
        self._test_attempt(spec, package, snapshot, executable, event, 0)

    def _test_attempt(self, spec, package, snapshot, executable, event, repairs):
        if event.is_set() or event is not self.cancel_event:
            return
        try:
            # Only the host UI thread may collect Maya data. The code itself runs
            # exclusively in the existing AppContainer/Job Object isolated Worker.
            if collect(self.query, spec) != snapshot:
                raise ContractError("シーンまたは選択が変わりました。現在のシーンでテストし直してください。")
        except Exception as error:
            self._finish_feedback("error", error=error)
            self._error(str(error))
            return

        def run_worker():
            try:
                return ("ok", test_package(executable, spec, package, snapshot, event))
            except (SyntheticTestError, ValidatorExecutionError) as error:
                # Only controlled error codes/test indices are eligible for AI repair.
                return ("repairable", (error.feedback, str(error)))

        def tested(outcome):
            if event.is_set() or event is not self.cancel_event:
                return
            if outcome[0] == "repairable":
                feedback, detail = outcome[1]
                if repairs < 3 and "logic" not in spec:
                    self._repair_test(spec, package, snapshot, executable, event, repairs, feedback)
                else:
                    self._finish_feedback("error", {"error_count": 1})
                    self._error(detail + "\n生成内容と条件を保持しています。再テストから再試行できます。")
                return
            result, proof = outcome[1]
            # _show_result performs the second scene/selection drift check.
            converted = self._show_result(result, snapshot, spec)
            self.proof = proof
            self.status.setText(self.status.text() + " / チェックの動作も確認できました。保存できます。")
            self._finish_feedback(
                "error" if converted.state == ValidationState.ERROR else "completed",
                {"error_count": int(converted.state == ValidationState.ERROR),
                 "finding_count": len(converted.details)},
            )

        self._start(
            run_worker, tested,
            f"隔離Workerでチェックを検証中… 自動修正 {repairs}/3",
        )

    def _repair_test(self, spec, package, snapshot, executable, event, repairs, feedback):
        if event.is_set() or event is not self.cancel_event:
            return
        try:
            agent = self._new_agent(event)
        except Exception as error:
            self._error(str(error))
            return

        def repaired(value):
            if event.is_set() or event is not self.cancel_event:
                return
            try:
                if spec_checked(json.loads(self.spec_edit.toPlainText())) != spec:
                    raise ContractError("条件が変更されました。再生成してください。")
                if generated_checked(json.loads(self.code_edit.toPlainText()), spec) != package:
                    raise ContractError("作成内容が変更されました。再テストしてください。")
                value = generated_checked(value, spec)
                if value["tests"] != package["tests"]:
                    raise ContractError("合成試験の入力・期待結果は変更できません。")
                self.code_edit.setPlainText(json.dumps(value, ensure_ascii=False, indent=2))
                # Schedule the next test after the current AI task finishes. The
                # cancellation token is shared across all bounded repair rounds.
                QtCore.QTimer.singleShot(
                    0,
                    lambda: self._test_attempt(
                        spec, value, snapshot, executable, event, repairs + 1
                    ),
                )
            except Exception as error:
                self._error(str(error))

        # Never send real scene snapshot, UUID, path, exception text, or Worker
        # diagnostics to the model. Only host-created categorical feedback.
        self._start(
            lambda: agent.generate(spec, previous=package, failure=feedback),
            repaired, f"失敗したコードを自動修正中… {repairs + 1}/3",
        )

    def _show_result(self, result, snapshot, spec, prefix="テスト完了"):
        if collect(self.query, spec) != snapshot:
            raise ContractError("実行中にシーンまたは選択が変わりました。再実行してください。")
        converted = as_result(result, snapshot)
        self.result_context = (deepcopy(spec), deepcopy(snapshot), converted.details)
        self.results.setRowCount(len(converted.details))
        severities = {rule["id"]: rule["severity"] for rule in spec["rules"]}
        for row, detail in enumerate(converted.details):
            severity = "Warning（要確認）" if severities[detail.hint] == "warning" else "Fail（修正が必要）"
            for col, value in enumerate((detail.asset, detail.issue, severity)):
                self.results.setItem(row, col, QtWidgets.QTableWidgetItem(value))
        self.review.setCurrentIndex(2)
        self.status.setText(result_text(converted, prefix, len(result["issues"])))
        return converted

    def save(self):
        try:
            spec = spec_checked(json.loads(self.spec_edit.toPlainText()))
            package = generated_checked(json.loads(self.code_edit.toPlainText()), spec)
            self.item_id = self.store.save(spec, package, self.proof, self.python.text().strip(), self.item_id)
            self.reload()
            self.saved.setCurrentIndex(self.saved.findData(str(self.store.root / (self.item_id + ".python.json"))))
            self.status.setText("チェック項目を保存しました" if self.proof is not None or not allow_unverified_save()
                                else "チェック項目を保存しました（未テスト）")
            self.saved_item.emit(self.item_id)
        except Exception as error:
            self._error(str(error))

    def reload(self):
        self.saved.clear()
        for path in sorted(self.store.root.glob("*.python.json")):
            try:
                value = self.store.load(path, self.python.text().strip(), check_runtime=False)
                self.saved.addItem(value["spec"]["name"], str(path))
            except Exception as error:
                self.saved.addItem("読込エラー: " + path.name, str(path))
                self.saved.setItemData(self.saved.count() - 1, str(error), QtCore.Qt.ToolTipRole)
        self._actions()

    def load(self):
        try:
            if not self.saved.currentData():
                return
            value = self.store.load(self.saved.currentData(), self.python.text().strip(), check_runtime=False)
            self._set_spec(value["spec"])
            self.code_edit.setPlainText(json.dumps(value["generated"], ensure_ascii=False, indent=2))
            self.item_id = value["id"]
            self.status.setText("編集用に読み込みました。更新するには再試験してください。")
        except Exception as error:
            self._error(str(error))

    def run_saved(self, path=None):
        self.invalidate()
        self._begin_feedback("check", {"check_count": 1, "stage": "check", "validator_kind": "python"})
        started = time.monotonic()
        try:
            require_backend(python_exe=self.python.text().strip())
            path = path or self.saved.currentData()
            if not path:
                self._finish_feedback("cancelled")
                return
            executable = self.python.text().strip()
            value = self.store.load(path, executable)
            spec = value["spec"]
            # Running from the library must display and retain that item's content.
            # Loading it here is not a user edit and must not clear post-save actions.
            self.spec_edit.blockSignals(True)
            self.code_edit.blockSignals(True)
            try:
                self._set_spec(spec)
                self.code_edit.setPlainText(json.dumps(value["generated"], ensure_ascii=False, indent=2))
            finally:
                self.spec_edit.blockSignals(False)
                self.code_edit.blockSignals(False)
            self.item_id = value["id"]
            snapshot = collect(self.query, spec)
        except Exception as error:
            self._finish_feedback("error", error=error)
            self._error(str(error))
            return
        event = self.cancel_event = threading.Event()

        def completed(result):
            converted = self._show_result(result, snapshot, spec, "実行完了")
            from _installer_core.feedback import metrics as feedback_metrics

            check_id = feedback_metrics.validator_id(SimpleNamespace(validator_id=self.item_id or "python_check"))
            summary = feedback_metrics.validation([{
                "check_id": check_id,
                "state": converted.state.name,
                "detail_count": len(converted.details),
                "duration_ms": round((time.monotonic() - started) * 1000),
            }])
            self._finish_feedback(
                "error" if converted.state == ValidationState.ERROR else "completed",
                summary,
            )

        self._start(lambda: execute(executable, value["generated"]["code"], [snapshot], spec, event)[0],
                    completed, "保存したチェックを隔離実行中…")

    def select_result(self, item):
        if not self.result_context or self.busy:
            return
        try:
            spec, snapshot, details = self.result_context
            if collect(self.query, spec) != snapshot:
                raise ContractError("結果取得後にシーンまたは選択が変わりました。再実行してください。")
            details[item.row()].select()
        except Exception as error:
            self._error(str(error))

    def cancel(self):
        self._finish_feedback("cancelled")
        self.cancel_event.set()
        self.tasks.cancel_all()
        self.busy = False
        self.proof = None
        self.status.setText("キャンセルしました。進行中の生成・修正・隔離Workerを停止します。")
        self._actions()

    def closeEvent(self, event):
        self.cancel()
        super().closeEvent(event)
