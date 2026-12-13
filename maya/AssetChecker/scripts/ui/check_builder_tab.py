"""One guided creation journey over the existing generation and safety engines."""
from __future__ import annotations
import threading

from ui.qt_compat import QtCore, QtGui, QtWidgets
from ai.requirements import RequirementPlanner, RequirementSession
from ai.validator_agent import AgentResult
from python_validation.runtime import is_macos
from ui.async_task import AsyncTaskController
from ui.requirement_panel import RequirementPanel
from ui.theme import set_accent_button, set_banner_role, set_bold


STEP_LABELS = (
    "① 内容を入力",
    "② 質問に回答",
    "③ 仕様を確認",
    "④ 生成",
    "⑤ テスト",
    "⑥ 保存",
)


class CheckBuilderTab(QtWidgets.QWidget):
    view_saved = QtCore.Signal(str, str)
    saved_check = QtCore.Signal(str, str)
    planning_progress = QtCore.Signal(object, str)

    def __init__(self, agent, python, parent=None):
        super().__init__(parent)
        self.agent = agent
        self.python = python
        self.active = agent
        self.saved_id = ""
        self.session = None
        self.planning = False
        self.planning_cancel = threading.Event()
        self.planning_progress.connect(self._planning_progress)
        self.tasks = AsyncTaskController(QtWidgets.QApplication.instance())

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(10)
        self._build_stepper(layout)
        self._build_prompt_card(layout)
        self._build_work_area(layout)
        self._build_footer(layout)

        for widget in (
            agent.prompt_edit, agent.generate_btn, agent.test_btn, agent.add_btn,
            agent.discard_btn, agent.cancel_btn, python.request, python.description,
            python.button_panel, python.saved_panel,
        ):
            widget.hide()

        self._connect_signals()
        self.stack.hide()
        self.sync()

    def _build_stepper(self, parent_layout: QtWidgets.QVBoxLayout) -> None:
        """Build the visual step bar and one-line step guide.

        Args:
            parent_layout: Parent vertical layout of the builder tab.
        """
        # Hidden label kept for backwards-compatible RichText contract checks.
        self.steps = QtWidgets.QLabel()
        self.steps.setObjectName("acStepBar")
        self.steps.setTextFormat(QtCore.Qt.RichText)
        self.steps.hide()

        stepper_frame = QtWidgets.QFrame()
        stepper_frame.setFrameShape(QtWidgets.QFrame.StyledPanel)
        stepper_frame.setFrameShadow(QtWidgets.QFrame.Plain)
        stepper_layout = QtWidgets.QVBoxLayout(stepper_frame)
        stepper_layout.setContentsMargins(8, 6, 8, 6)
        stepper_layout.setSpacing(4)

        pills_row = QtWidgets.QHBoxLayout()
        pills_row.setSpacing(4)
        self._step_pills: list[QtWidgets.QLabel] = []
        for index, label_text in enumerate(STEP_LABELS):
            if index > 0:
                arrow = QtWidgets.QLabel("→")
                arrow.setAlignment(QtCore.Qt.AlignCenter)
                pills_row.addWidget(arrow)
            pill = QtWidgets.QLabel(label_text)
            pill.setAlignment(QtCore.Qt.AlignCenter)
            pill.setMinimumHeight(24)
            pill.setFrameShape(QtWidgets.QFrame.StyledPanel)
            pill.setFrameShadow(QtWidgets.QFrame.Plain)
            pill.setMargin(2)
            pills_row.addWidget(pill, 1)
            self._step_pills.append(pill)
        stepper_layout.addLayout(pills_row)

        self.step_guide = QtWidgets.QLabel()
        self.step_guide.setWordWrap(True)
        stepper_layout.addWidget(self.step_guide)
        parent_layout.addWidget(stepper_frame)

    def _build_prompt_card(self, parent_layout: QtWidgets.QVBoxLayout) -> None:
        """Build the request input card that collapses once work moves into the stack.

        Args:
            parent_layout: Parent vertical layout of the builder tab.
        """
        self.prompt_card = QtWidgets.QGroupBox()
        card_layout = QtWidgets.QVBoxLayout(self.prompt_card)
        card_layout.setContentsMargins(10, 8, 10, 8)
        card_layout.setSpacing(6)

        header_row = QtWidgets.QHBoxLayout()
        self.prompt_title = QtWidgets.QLabel("どんなチェックを追加しますか？")
        title_font = self.prompt_title.font()
        title_font.setBold(True)
        if title_font.pointSize() > 0:
            title_font.setPointSize(title_font.pointSize() + 2)
        self.prompt_title.setFont(title_font)
        header_row.addWidget(self.prompt_title, 1)
        self.examples = QtWidgets.QComboBox()
        self.examples.setMinimumWidth(240)
        self.examples.addItem("テンプレートから入力...", "")
        for label, request in (
            ("五角形以上のフェースを検出", "シーン全体のメッシュで、1つでも頂点数が5以上のフェースがあれば、そのオブジェクトを失敗として扱う。"),
            ("三角形数の上限をチェック", "シーン全体のメッシュで三角形数が100000を超えたら失敗として扱う。"),
            ("キーフレームの間隔をチェック", "選択したオブジェクトの各アニメーション曲線で、隣り合うキーの間隔が1秒未満なら警告として扱う。"),
        ):
            self.examples.addItem(label, request)
        self.examples.activated.connect(self.use_example)
        header_row.addWidget(self.examples)
        card_layout.addLayout(header_row)

        self.compact_prompt_label = QtWidgets.QLabel("要望（編集すると最初からやり直します）")
        self.compact_prompt_label.hide()
        card_layout.addWidget(self.compact_prompt_label)

        self.prompt = QtWidgets.QPlainTextEdit()
        self.prompt.setPlaceholderText("例：三角形数が10万を超えるメッシュを検出したい\n例：LOD1の三角形数がLOD0の半分を超えたら問題にしたい")
        self.prompt.setMinimumHeight(100)
        self.prompt.setMaximumHeight(140)
        card_layout.addWidget(self.prompt)

        self.help_text = QtWidgets.QLabel(
            "対象と、問題とする条件を書いてください。作り方はAIが判断します。シーン情報はAIへ送信しません。"
        )
        self.help_text.setWordWrap(True)
        card_layout.addWidget(self.help_text)
        parent_layout.addWidget(self.prompt_card)

    def _build_work_area(self, parent_layout: QtWidgets.QVBoxLayout) -> None:
        """Build the central stacked work area for requirements, generation, and testing.

        Args:
            parent_layout: Parent vertical layout of the builder tab.
        """
        self.stack = QtWidgets.QStackedWidget()
        self.requirements = RequirementPanel()
        self.requirement_page = QtWidgets.QScrollArea()
        self.requirement_page.setWidgetResizable(True)
        self.requirement_page.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.requirement_page.setWidget(self.requirements)
        self.stack.addWidget(self.requirement_page)

        self.pages = {}
        for backend in (self.agent, self.python):
            page = QtWidgets.QScrollArea()
            page.setWidgetResizable(True)
            page.setFrameShape(QtWidgets.QFrame.NoFrame)
            page.setWidget(backend)
            self.pages[backend] = page
            self.stack.addWidget(page)
        parent_layout.addWidget(self.stack, 1)

        self.empty_space = QtWidgets.QWidget()
        parent_layout.addWidget(self.empty_space, 1)

    def _build_footer(self, parent_layout: QtWidgets.QVBoxLayout) -> None:
        """Build the bottom action bar so primary navigation stays in one predictable place.

        Args:
            parent_layout: Parent vertical layout of the builder tab.
        """
        footer_frame = QtWidgets.QFrame()
        footer_frame.setFrameShape(QtWidgets.QFrame.StyledPanel)
        footer_frame.setFrameShadow(QtWidgets.QFrame.Plain)
        footer_layout = QtWidgets.QHBoxLayout(footer_frame)
        footer_layout.setContentsMargins(8, 6, 8, 6)
        footer_layout.setSpacing(6)

        self.review_btn = QtWidgets.QPushButton("← 仕様・質問を確認する")
        self.review_btn.setAutoDefault(False)
        self.review_btn.clicked.connect(self.review_requirements)
        footer_layout.addWidget(self.review_btn)

        self.cancel_btn = QtWidgets.QPushButton("キャンセル")
        self.cancel_btn.setAutoDefault(False)
        set_accent_button(self.cancel_btn, "danger")
        footer_layout.addWidget(self.cancel_btn)

        footer_layout.addStretch(1)

        # macOS: no isolation is required, so a check may be saved without a passing test.
        self.save_untested_btn = QtWidgets.QPushButton("テストせずに保存（macOS）")
        self.save_untested_btn.setAutoDefault(False)
        self.save_untested_btn.setVisible(False)
        footer_layout.addWidget(self.save_untested_btn)

        self.primary = QtWidgets.QPushButton("チェック項目を作成")
        self.primary.setAutoDefault(False)
        self.primary.setMinimumHeight(32)
        set_accent_button(self.primary, "primary")
        set_bold(self.primary, True)
        footer_layout.addWidget(self.primary)

        self.after_save = QtWidgets.QWidget()
        actions = QtWidgets.QHBoxLayout(self.after_save)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(6)
        self.run_btn = QtWidgets.QPushButton("今すぐ実行")
        self.run_btn.setAutoDefault(False)
        set_accent_button(self.run_btn, "success")
        set_bold(self.run_btn, True)
        self.view_btn = QtWidgets.QPushButton("保存したチェックを見る")
        self.view_btn.setAutoDefault(False)
        self.new_btn = QtWidgets.QPushButton("新しいチェックを作る")
        self.new_btn.setAutoDefault(False)
        self.run_btn.setMinimumHeight(30)
        self.view_btn.setMinimumHeight(30)
        self.new_btn.setMinimumHeight(30)
        for button in (self.run_btn, self.view_btn, self.new_btn):
            actions.addWidget(button)
        footer_layout.addWidget(self.after_save)
        parent_layout.addWidget(footer_frame)

    def _connect_signals(self) -> None:
        """Wire builder controls and child backend signals."""
        self.primary.clicked.connect(self.advance)
        self.save_untested_btn.clicked.connect(self.save_untested)
        self.cancel_btn.clicked.connect(self.cancel)
        self.prompt.textChanged.connect(self.request_changed)
        self.agent.actions_changed.connect(self.sync)
        self.python.actions_changed.connect(self.sync)
        self.agent.saved.connect(self.on_saved)
        self.python.saved_item.connect(self.on_saved)
        self.agent.python_requested.connect(self.open_python)
        self.agent.json_edit.textChanged.connect(self.clear_saved)
        self.python.spec_edit.textChanged.connect(self.clear_saved)
        self.python.code_edit.textChanged.connect(self.clear_saved)
        self.python.python.textChanged.connect(self.clear_saved)
        self.run_btn.clicked.connect(self.run_saved)
        self.view_btn.clicked.connect(lambda: self.view_saved.emit(self.kind, self.saved_id))
        self.new_btn.clicked.connect(self.new_check)
        self.requirements.answers_submitted.connect(self.answer_requirements)
        self.requirements.reanalyze.connect(self.reanalyze)
        self.requirements.final_edit.textChanged.connect(self.sync)
        self.requirements.supplement.textChanged.connect(self.sync)

    @property
    def kind(self):
        return "python" if self.active is self.python else "declarative"

    def use_example(self, index):
        request = self.examples.itemData(index)
        if request:
            self.prompt.setPlainText(request)
            self.prompt.setFocus()
        self.examples.setCurrentIndex(0)

    def clear_saved(self):
        self.saved_id = ""
        self.sync()

    def request_changed(self):
        from _installer_core.feedback.ui import finish
        finish(getattr(self, '_feedback_builder', None), 'cancelled')
        self.planning_cancel.set()
        self.tasks.cancel_all()
        self.planning = False
        self.session = None
        self.saved_id = ""
        self.agent.cancel()
        self.agent.discard()
        self.python.reset()
        self.active = self.agent
        self.stack.setCurrentWidget(self.pages[self.agent])
        self.stack.hide()
        self.sync()

    def sync(self):
        stack_hidden = self.stack.isHidden()
        self.empty_space.setVisible(stack_hidden)
        self._update_prompt_card_layout(not stack_hidden)
        busy = self.planning or self.active.busy
        self.prompt.setEnabled(not busy)
        self.examples.setEnabled(not busy)
        self.cancel_btn.setVisible(busy)
        self.cancel_btn.setEnabled(busy)
        self.after_save.setVisible(bool(self.saved_id))
        self.run_btn.setEnabled(not busy)
        self.view_btn.setEnabled(not busy)
        self.new_btn.setEnabled(not busy)
        self.primary.setVisible(not self.saved_id)
        self.review_btn.setVisible(self.session is not None and self.stack.currentWidget() is not self.requirement_page)
        self.review_btn.setEnabled(not busy)
        self.requirements.setEnabled(not busy)
        unverified = False
        if self.active is self.agent:
            ready = bool(self.agent.json_edit.toPlainText().strip())
            tested = self.agent._validated and self.agent._tested
        else:
            ready = bool(self.python.code_edit.toPlainText().strip())
            tested = self.python.proof is not None
            unverified = not tested and ready and self.python.can_save()
        if self.stack.currentWidget() is self.requirement_page and self.session is not None:
            ready = tested = unverified = False
        self.save_untested_btn.setVisible(unverified and not self.saved_id)
        self.save_untested_btn.setEnabled(unverified and not busy)
        reviewing = self.session is not None and not ready
        step = (
            6 if tested or self.saved_id
            else 5 if ready
            else 3 if reviewing and self.session.status == "ready"
            else 2 if (
                reviewing
                and (
                    self.session.status == "needs_clarification"
                    or (self.session.status == "error" and bool(self.session.questions))
                )
            ) or busy
            else 1
        )
        if busy and not self.planning and not ready:
            step = 4
        self.steps.setText(" → ".join(f"<b style='color:#4a9ee8'>{label}</b>" if i == step else label for i, label in enumerate(STEP_LABELS, 1)))
        self._update_stepper_ui(step, busy, tested, ready, reviewing)
        answering_questions = (
            reviewing
            and not busy
            and self.stack.currentWidget() is self.requirement_page
            and self.session.status == "needs_clarification"
            and bool(self.session.pending)
        )
        set_accent_button(self.primary, None if answering_questions else "primary")
        set_bold(self.primary, not answering_questions)
        if busy:
            self.primary.setText("処理中…")
        elif tested:
            self.primary.setText("チェック項目を保存")
        elif ready:
            self.primary.setText("現在のシーンでテスト")
        elif reviewing:
            self.primary.setText("この仕様で生成" if self.session.status == "ready" else "条件を再解析")
        else:
            self.primary.setText("チェック項目を作成")
        self.primary.setEnabled(not busy and (ready or tested or bool(self.prompt.toPlainText().strip())))
        if self.active is self.python and ready and not self.python.test_btn.isEnabled() and not busy and not tested:
            self.primary.setEnabled(False)
            self.primary.setText(
                "詳細設定でmacOSローカル実行を許可（標準隔離は未対応）"
                if is_macos()
                else "Windowsでテスト（このOSでは未対応）"
            )

    def _update_prompt_card_layout(self, compact: bool) -> None:
        """Compact the request card once the user moves into later wizard steps.

        Args:
            compact: Whether the stacked work area is active.
        """
        self.prompt_title.setVisible(not compact)
        self.examples.setVisible(not compact)
        self.help_text.setVisible(not compact)
        self.compact_prompt_label.setVisible(compact)
        if compact:
            self.prompt.setMinimumHeight(46)
            self.prompt.setMaximumHeight(56)
        else:
            self.prompt.setMinimumHeight(100)
            self.prompt.setMaximumHeight(140)

    def _update_stepper_ui(
        self,
        current_step: int,
        busy: bool,
        tested: bool,
        ready: bool,
        reviewing: bool,
    ) -> None:
        """Refresh visual step pills and the contextual one-line guide.

        Args:
            current_step: Active 1-based step index (1..6).
            busy: Whether an async task is running.
            tested: Whether the generated check passed verification.
            ready: Whether a generated check exists and is ready for testing.
            reviewing: Whether the user is reviewing questions or specification.
        """
        app = QtWidgets.QApplication.instance()
        base_palette = QtGui.QPalette(app.palette()) if app is not None else self.palette()
        for index, pill in enumerate(self._step_pills, 1):
            base_label = STEP_LABELS[index - 1]
            palette = QtGui.QPalette(base_palette)
            if index < current_step or (index == 6 and bool(self.saved_id)):
                pill.setText(f"{base_label} [済]")
                palette.setColor(QtGui.QPalette.Window, QtGui.QColor("#284135"))
                palette.setColor(QtGui.QPalette.WindowText, QtGui.QColor("#CDECD9"))
                pill.setAutoFillBackground(True)
                set_bold(pill, False)
            elif index == current_step:
                pill.setText(base_label)
                palette.setColor(QtGui.QPalette.Window, QtGui.QColor("#40709A"))
                palette.setColor(QtGui.QPalette.WindowText, QtGui.QColor("#FFFFFF"))
                pill.setAutoFillBackground(True)
                set_bold(pill, True)
            else:
                pill.setText(base_label)
                pill.setAutoFillBackground(False)
                set_bold(pill, False)
            pill.setPalette(palette)

        if self.saved_id:
            guide = "ステップ 6/6：保存が完了しました。「今すぐ実行」または「保存したチェックを見る」へ進めます。"
        elif busy and current_step == 4:
            guide = "ステップ 4/6：チェック項目を生成しています。完了までお待ちください。"
        elif busy:
            guide = "AIが条件を整理しています。完了までお待ちください（キャンセル可能です）。"
        elif tested:
            guide = "ステップ 6/6：テストに合格しました。右下の「チェック項目を保存」を押して保存してください。"
        elif ready:
            guide = "ステップ 5/6：作成されたチェック内容を確認し、右下の「現在のシーンでテスト」を押してください。"
        elif reviewing and self.session is not None:
            if self.session.status == "ready":
                guide = "ステップ 3/6：整理された仕様を確認し、問題なければ右下の「この仕様で生成」を押してください。"
            elif self.session.status == "needs_clarification":
                guide = "ステップ 2/6：下の質問に回答し、「回答して続ける」を押してください。"
            else:
                guide = "条件を確認・修正し、下の「条件を修正・再解析」または右下の「条件を再解析」を押してください。"
        else:
            guide = "ステップ 1/6：チェックしたい対象と条件を入力し、右下の「チェック項目を作成」を押してください。"
        self.step_guide.setText(guide)

    def save_untested(self):
        if self.planning or self.active.busy or self.active is not self.python:
            return
        if self.python.can_save():
            self.python.save()

    def advance(self):
        if self.planning or self.active.busy:
            return
        if self.stack.currentWidget() is self.requirement_page and self.session:
            if self.session.status == "ready":
                self.generate_approved()
            else:
                self.reanalyze()
            self.sync()
            return
        self.stack.show()
        if self.active is self.agent and self.agent.json_edit.toPlainText().strip():
            if self.agent._tested and self.agent._validated:
                self.agent.save_definition()
            else:
                self.agent.test_definition()
        elif self.active is self.python and self.python.proof is not None:
            self.python.save()
        elif self.active is self.python and self.python.code_edit.toPlainText().strip():
            self.python.test()
        elif self.session and self.session.status == "ready":
            self.generate_approved()
        else:
            self.analyze()
        self.sync()

    def analyze(self):
        if self.planning or self.active.busy:
            return
        from _installer_core.feedback.ui import begin, finish
        from _installer_core.feedback.metrics import requirements as requirement_metrics, model_tags
        import time
        prompt_text = (self.session.original_request if self.session is not None else self.prompt.toPlainText()).strip()
        if not getattr(self, '_feedback_builder', None) or self._feedback_builder.finished:
            self._feedback_builder = begin(self, 'build_check', {
                'stage': 'requirements',
                'user_prompt': prompt_text,
            })
        feedback_record = self._feedback_builder
        analysis_started = time.monotonic()
        if self.session is None:
            self.session = RequirementSession(self.prompt.toPlainText().strip())
        session = self.session
        if feedback_record:
            counts = feedback_record.payload['metrics']
            update_values = {
                'stage': 'requirements',
                'requirement_analysis_count': counts.get('requirement_analysis_count', 0) + 1,
            }
            if session.original_request.strip():
                update_values['user_prompt'] = session.original_request.strip()
            if session.supplement.strip():
                update_values['requirement_supplement'] = session.supplement.strip()
            feedback_record.update(update_values)
        event = self.planning_cancel = threading.Event()
        try:
            revision, context = session.snapshot()
            runtime = self.agent.settings_provider()
            trace_log = (
                getattr(self.agent, "trace_log_callback", None)
                if runtime.get("trace_logging_enabled", False)
                else getattr(self.agent, "log_callback", None)
            )
            if feedback_record:
                feedback_record.update(model_tags(runtime.get("model")))
            planner = RequirementPlanner(
                runtime, cancel=event,
                progress=lambda message: self.planning_progress.emit(event, message),
                existing_catalog=self.agent._builtin_catalog,
                log_callback=trace_log,
            )
        except Exception as error:
            finish(feedback_record, 'error', {'stage':'requirements'}, error)
            self.requirements.status.setText("解析を開始できませんでした: " + str(error))
            self.stack.setCurrentWidget(self.requirement_page)
            self.stack.show()
            return
        self.planning = True
        self.stack.setCurrentWidget(self.requirement_page)
        self.stack.show()
        set_banner_role(self.requirements.status, "info")
        self.requirements.status.setText("条件を整理中… シーン情報はAIへ送信しません。")
        self.sync()

        def planned(response):
            try:
                if self.session is session and session.apply(response, revision):
                    if feedback_record and not feedback_record.finished:
                        values = requirement_metrics(session)
                        values['requirement_valid_count'] = feedback_record.payload['metrics'].get('requirement_valid_count', 0) + 1
                        values['requirement_analysis_seconds'] = feedback_record.payload['metrics'].get('requirement_analysis_seconds', 0) + time.monotonic() - analysis_started
                        feedback_record.update(values)
                    self.requirements.display(session)
            except Exception as error:
                failed(str(error))

        def failed(message):
            values = {'stage':'requirements', 'requirement_status':'error'}
            if feedback_record:
                values['requirement_analysis_seconds'] = feedback_record.payload['metrics'].get('requirement_analysis_seconds', 0) + time.monotonic() - analysis_started
            finish(feedback_record, 'error', values)
            if self.session is session and session.revision == revision:
                session.status = "error"
                session.result = None
                set_banner_role(self.requirements.status, "warn")
                self.requirements.status.setText("条件を整理できませんでした: " + str(message) + "\n再解析できます。")

        def finished():
            self.planning = False
            self.sync()

        self.tasks.start(lambda: planner.plan(context), on_success=planned, on_error=failed, on_finished=finished)

    def _planning_progress(self, event, message):
        if event is self.planning_cancel and self.planning and not event.is_set():
            self.requirements.status.setText(message)

    def answer_requirements(self, answers):
        if self.planning or self.active.busy or not self.session:
            return
        try:
            self.session.answer(answers)
            self.session.supplement = self.requirements.supplement.toPlainText()
            self.agent.discard()
            self.python.reset()
            self.analyze()
        except Exception as error:
            self.requirements.status.setText(str(error))

    def reanalyze(self):
        if self.planning or self.active.busy or not self.session:
            return
        final = self.requirements.final_edit.toPlainText()
        supplement = self.requirements.supplement.toPlainText()
        if self.session.status == "ready" and final != self.session.final_prompt():
            supplement += "\n編集した最終プロンプト:\n" + final
        self.session.supplement = supplement
        record = getattr(self, '_feedback_builder', None)
        if record and not record.finished:
            record.update({'correction_count': record.payload['metrics'].get('correction_count', 0) + 1})
        self.session.invalidate()
        self.agent.discard()
        self.python.reset()
        self.analyze()

    def generate_approved(self):
        record = getattr(self, '_feedback_builder', None)
        if record:
            record.payload['metrics']['stage'] = 'generate'
        if self.requirements.final_edit.toPlainText() != self.session.final_prompt() or self.requirements.supplement.toPlainText() != self.session.supplement:
            self.reanalyze()
            return
        try:
            result = self.session.approve(self.requirements.final_edit.toPlainText())
            if self.session.engine == "declarative":
                self.active = self.agent
                self.agent.prompt_edit.setPlainText(self.session.final_prompt())
                self.agent._generated(AgentResult(status="ok", definition=result["definition"]))
            else:
                self.active = self.python
                self.python._set_spec(result["spec"])
                self.python.generate()
            self.stack.setCurrentWidget(self.pages[self.active])
        except Exception as error:
            from _installer_core.feedback.ui import finish
            finish(record, 'error', {'stage':'generate'}, error)
            self.requirements.status.setText("生成できませんでした: " + str(error))

    def open_python(self, prompt):
        # Even legacy entry points must pass through requirement review.
        self.prompt.setPlainText(prompt)
        self.session = RequirementSession(prompt)
        self.analyze()

    def review_requirements(self):
        if self.session and not self.planning and not self.active.busy:
            self.requirements.display(self.session)
            self.stack.setCurrentWidget(self.requirement_page)
            self.stack.show()
            self.sync()

    def on_saved(self, item_id):
        from _installer_core.feedback.ui import finish
        record = getattr(self, '_feedback_builder', None)
        build_run_id = getattr(record, 'id', '') if record else ''
        kind = 'python' if self.active is self.python else 'declarative'
        finish(record, 'completed', {'stage': 'save', 'validator_kind': kind})
        self.saved_id = item_id
        self.saved_check.emit(str(item_id), str(build_run_id))
        self.sync()

    def run_saved(self):
        if self.active is self.python:
            self.python.run_saved(self.python.store.path(self.saved_id))
        else:
            self.agent.test_definition()
            self.agent.status_label.setText(self.agent.status_label.text().replace("テスト完了", "実行完了"))

    def new_check(self):
        self.prompt.clear()
        self.request_changed()
        self.active = self.agent
        self.stack.setCurrentWidget(self.pages[self.agent])
        self.sync()
        self.prompt.setFocus()

    def open_definition(self, definition):
        self.new_check()
        self.prompt.setPlainText(definition["source"].get("prompt", ""))
        self.agent.load_for_edit(definition)
        self.stack.show()
        self.sync()

    def cancel(self):
        from _installer_core.feedback.ui import finish
        finish(getattr(self, '_feedback_builder', None), 'cancelled')
        self.planning_cancel.set()
        self.tasks.cancel_all()
        self.planning = False
        if self.session:
            self.session.invalidate()
        self.requirements.status.setText("キャンセルしました。届いた応答は使用しません。再解析できます。")
        self.active.cancel()
        self.sync()

    def closeEvent(self, event):
        self.cancel()
        super().closeEvent(event)
