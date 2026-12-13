"""Japanese questions and review UI; no scene or network access."""
import json
from ui.qt_compat import QtCore, QtGui, QtWidgets
from python_validation.contracts import ContractError
from ui.check_presentation import condition_text, target_text, disclosure
from ui.theme import set_accent_button, set_banner_role, set_bold
from python_validation.collectors import summary as collector_summary


class _HighContrastCheckBox(QtWidgets.QCheckBox):
    """Maya 標準スタイルのチェックボックス（後方互換クラス名）."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)


class _HighContrastRadioButton(QtWidgets.QRadioButton):
    """Maya 標準スタイルのラジオボタン（後方互換クラス名）."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)


class _ChoiceRow(QtWidgets.QFrame):
    """ラベル領域のクリックでも選択状態を切り替えられる選択肢行."""

    def __init__(
        self,
        button: QtWidgets.QAbstractButton,
        caption: str,
        recommended: bool = False,
        parent=None,
    ) -> None:
        """選択肢行を初期化する.

        Args:
            button: 行に紐づくチェックボックスまたはラジオボタン。
            caption: 選択肢の表示テキスト。
            recommended: AI の推奨候補であれば True。
            parent: 親ウィジェット。
        """
        super().__init__(parent)
        self._button = button
        self.setFrameShape(QtWidgets.QFrame.StyledPanel)
        self.setFrameShadow(QtWidgets.QFrame.Plain)

        row_layout = QtWidgets.QHBoxLayout(self)
        row_layout.setContentsMargins(8, 5, 8, 5)
        row_layout.setSpacing(8)
        row_layout.addWidget(button, 0, QtCore.Qt.AlignVCenter)

        self.label = QtWidgets.QLabel(caption)
        self.label.setTextFormat(QtCore.Qt.PlainText)
        self.label.setWordWrap(True)
        row_layout.addWidget(self.label, 1, QtCore.Qt.AlignVCenter)

        if recommended:
            badge = QtWidgets.QLabel("[推奨]")
            badge.setTextFormat(QtCore.Qt.PlainText)
            set_bold(badge, True)
            row_layout.addWidget(badge, 0, QtCore.Qt.AlignVCenter)

        button.toggled.connect(self._sync_style)
        self._sync_style(button.isChecked())

    def _sync_style(self, checked: bool) -> None:
        if checked:
            app = QtWidgets.QApplication.instance()
            palette = QtGui.QPalette(app.palette()) if app is not None else QtGui.QPalette()
            palette.setColor(QtGui.QPalette.Window, QtGui.QColor("#2F4860"))
            self.setPalette(palette)
            self.setAutoFillBackground(True)
        else:
            self.setAutoFillBackground(False)
        set_bold(self.label, checked)

    def mouseReleaseEvent(self, event) -> None:
        """行全体クリックで紐づくボタンを選択・トグルする."""
        if (
            event.button() == QtCore.Qt.LeftButton
            and self._button.isEnabled()
            and self.rect().contains(event.position().toPoint())
        ):
            self._button.click()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class QuestionEditor(QtWidgets.QGroupBox):
    def __init__(self, question, value="", parent=None):
        super().__init__(parent)
        self.question = question
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        header = QtWidgets.QHBoxLayout()
        header.setSpacing(6)
        label = QtWidgets.QLabel(question["label"])
        label.setTextFormat(QtCore.Qt.PlainText)
        label.setWordWrap(True)
        set_bold(label, True)
        header.addWidget(label, 1)
        if question["kind"] in ("single", "multiple"):
            kind_badge = QtWidgets.QLabel(
                "（1つ選択）" if question["kind"] == "single" else "（複数選択可）"
            )
            kind_badge.setTextFormat(QtCore.Qt.PlainText)
            header.addWidget(kind_badge, 0, QtCore.Qt.AlignTop)
        layout.addLayout(header)

        self.choices = {}
        self.other = QtWidgets.QLineEdit()
        self.other.setPlaceholderText("その他の内容を入力")
        self.input = QtWidgets.QLineEdit()
        if question["kind"] in ("single", "multiple"):
            self.group = QtWidgets.QButtonGroup(self)
            self.group.setExclusive(question["kind"] == "single")
            recommended_values = set(question.get("recommended", ()))
            for option in [*question["options"], {"value": "__other__", "label": "その他"}]:
                is_recommended = option["value"] in recommended_values
                caption = option["label"]
                accessible = caption + ("（推奨）" if is_recommended else "")
                cls = (
                    _HighContrastRadioButton
                    if question["kind"] == "single"
                    else _HighContrastCheckBox
                )
                button = cls()
                button.setAccessibleName(accessible)
                self.group.addButton(button)
                self.choices[option["value"]] = button
                choice_row = _ChoiceRow(button, caption, recommended=is_recommended)
                layout.addWidget(choice_row)
            layout.addWidget(self.other)
            self.other.setEnabled(False)
            self.choices["__other__"].toggled.connect(self.other.setEnabled)
        else:
            self.input.setPlaceholderText("数値を入力" if question["kind"] == "number" else "回答を入力")
            layout.addWidget(self.input)
        if value:
            self.restore(value)

    def restore(self, value):
        if not self.choices:
            self.input.setText(value)
            return
        try:
            decoded = json.loads(value)
        except ValueError:
            decoded = value
        if isinstance(decoded, dict) and "other" in decoded:
            selected = decoded.get("choices", []) + ["__other__"]
            self.other.setText(decoded["other"])
        else:
            selected = decoded if isinstance(decoded, list) else [value]
        for key in selected:
            if key in self.choices:
                self.choices[key].setChecked(True)

    def recommend(self):
        for key in self.question["recommended"]:
            self.choices[key].setChecked(True)

    def value(self):
        if not self.choices:
            value = self.input.text().strip()
        else:
            selected = [k for k, b in self.choices.items() if b.isChecked()]
            if "__other__" in selected:
                if not self.other.text().strip():
                    raise ContractError("「その他」の内容を入力してください。")
                value = json.dumps({"choices": [k for k in selected if k != "__other__"],
                                    "other": self.other.text().strip()}, ensure_ascii=False)
            elif self.question["kind"] == "multiple":
                value = json.dumps(selected, ensure_ascii=False) if selected else ""
            else:
                value = selected[0] if selected else ""
        if not value:
            raise ContractError("すべての質問に回答してください。")
        return value


class RequirementPanel(QtWidgets.QWidget):
    answers_submitted = QtCore.Signal(dict)
    reanalyze = QtCore.Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(8)
        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(QtCore.Qt.PlainText)
        set_banner_role(self.status, "info")
        layout.addWidget(self.status)
        self.questions_widget = QtWidgets.QWidget()
        self.question_layout = QtWidgets.QVBoxLayout(self.questions_widget)
        self.question_layout.setContentsMargins(0, 0, 0, 0)
        self.question_layout.setSpacing(6)
        self.question_layout.setAlignment(QtCore.Qt.AlignTop)
        layout.addWidget(self.questions_widget)
        self.editors = {}
        buttons = QtWidgets.QHBoxLayout()
        buttons.setSpacing(8)
        self.recommend_btn = QtWidgets.QPushButton("推奨設定を入力")
        self.recommend_btn.setAutoDefault(False)
        self.submit_btn = QtWidgets.QPushButton("回答して続ける")
        self.submit_btn.setAutoDefault(False)
        set_accent_button(self.submit_btn, "primary")
        set_bold(self.submit_btn, True)
        buttons.addWidget(self.recommend_btn)
        buttons.addStretch(1)
        buttons.addWidget(self.submit_btn)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        self.summary_card = QtWidgets.QGroupBox("整理された仕様")
        summary_layout = QtWidgets.QVBoxLayout(self.summary_card)
        summary_layout.setContentsMargins(10, 8, 10, 8)
        self.summary = QtWidgets.QLabel()
        self.summary.setTextFormat(QtCore.Qt.PlainText)
        self.summary.setWordWrap(True)
        summary_layout.addWidget(self.summary)
        self.summary_card.hide()
        layout.addWidget(self.summary_card)

        self.final_edit = QtWidgets.QPlainTextEdit()
        self.final_edit.setMinimumHeight(160)
        self.final_edit.setPlaceholderText("AIへ渡す最終プロンプト。編集後は再解析が必要です。")
        self.copy_btn = QtWidgets.QPushButton("最終プロンプトをコピー")
        self.copy_btn.setAutoDefault(False)
        self.final_box = disclosure(layout, "AIへ渡す最終プロンプトを確認・編集", [self.final_edit, self.copy_btn])
        label = QtWidgets.QLabel("変更したい条件や追加の説明を入力してください。")
        label.setWordWrap(True)
        self.supplement = QtWidgets.QPlainTextEdit()
        self.supplement.setMaximumHeight(100)
        self.edit_btn = QtWidgets.QPushButton("条件を修正・再解析")
        self.edit_btn.setAutoDefault(False)
        self.correction_box = disclosure(layout, "条件を追加・修正する", [label, self.supplement, self.edit_btn])
        self.recommend_btn.clicked.connect(self.recommend)
        self.submit_btn.clicked.connect(self.submit)
        self.edit_btn.clicked.connect(self.reanalyze)
        self.copy_btn.clicked.connect(lambda: QtWidgets.QApplication.clipboard().setText(self.final_edit.toPlainText()))
        layout.addStretch(1)

    def recommend(self):
        for editor in self.editors.values():
            editor.recommend()
        set_banner_role(self.status, "info")
        self.status.setText("推奨設定を入力しました。内容を確認し「回答して続ける」で採用してください。")

    def submit(self):
        try:
            self.answers_submitted.emit({key: editor.value() for key, editor in self.editors.items()})
        except ContractError as error:
            set_banner_role(self.status, "warn")
            self.status.setText(str(error))

    def display(self, session):
        while self.question_layout.count():
            item = self.question_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.editors = {}
        answered = QtWidgets.QWidget()
        history_layout = QtWidgets.QVBoxLayout(answered)
        for key, question in session.questions.items():
            if key not in session.answers and key not in session.pending:
                continue
            editor = QuestionEditor(question, session.answers.get(key, ""))
            editor.setEnabled(session.status in {"needs_clarification", "ready", "manual"})
            self.editors[key] = editor
            (history_layout if key in session.answers else self.question_layout).addWidget(editor)
        if session.answers:
            disclosure(self.question_layout, "回答済みの質問を確認・修正", [answered])
        else:
            answered.deleteLater()
        self.questions_widget.setVisible(bool(self.editors))
        answering = session.status == "needs_clarification" and bool(session.pending)
        editing_answers = session.status in {"ready", "manual"} and bool(self.editors)
        self.submit_btn.setVisible(answering or editing_answers)
        self.submit_btn.setText("回答して続ける" if answering else "回答を変更して再解析")
        self.recommend_btn.setVisible(answering)
        self.supplement.setPlainText(session.supplement)
        self.correction_box.setChecked(session.status in {"unsupported", "manual", "error"})
        ready = session.status == "ready"
        self.final_box.setVisible(ready)
        if not ready:
            self.final_box.setChecked(False)
        self.summary_card.setVisible(ready)
        self.summary.setVisible(ready)
        if ready:
            set_banner_role(self.status, "ready")
            self.status.setText("条件がまとまりました。最終仕様を確認し「この仕様で生成」を押してください。")
            data = session.result["definition"] or session.result["spec"]
            if session.engine == "declarative":
                target = data["target"]["kind"]
                rules = condition_text(data["condition"])
                extras = "問題の扱い: " + ("要確認（Warning）" if data["severity"] == "warning" else "修正が必要（Fail）")
            else:
                target = data["target"]
                rules = "\n".join(r["condition"] + " / " + ("要確認（Warning）" if r["severity"] == "warning" else "修正が必要（Fail）") for r in data["rules"])
                extras = "除外・例外: " + data["exceptions"] + "\n前提条件: " + data["assumptions"]
                if data.get("collector_plan"):
                    extras += "\n" + collector_summary(data["collector_plan"])
                if data.get("collector_source"):
                    from python_validation.collector_source import summary as source_summary
                    extras += "\n" + source_summary(data["collector_source"])
            self.summary.setText("チェック名: " + data["name"] + "\n検査対象: " + target_text(target) +
                "\n検査範囲: " + ("シーン全体" if data["scope"] == "scene" else "選択したオブジェクト") +
                "\n問題とする条件・境界:\n" + rules + "\n" + extras + "\n検出結果: 対象と理由の一覧（ダブルクリックで選択）")
            self.final_edit.setPlainText(session.final_prompt())
        else:
            self.final_edit.clear()
            set_banner_role(
                self.status,
                "warn" if session.status in {"unsupported", "error"} else "info",
            )
            self.status.setText(session.reason or "AIからの質問に回答してください。")
            if session.status == "unsupported":
                self.status.setText("この条件はまだ作成できません。\n" + session.reason +
                    "\n回答不足ではありません。条件を変更する場合は、下の追加説明に入力して再解析してください。")
            if session.alternative:
                self.status.setText(self.status.text() + "\n代替案: " + session.alternative)

