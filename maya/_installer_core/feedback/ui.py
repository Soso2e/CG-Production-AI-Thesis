"""Shared opt-in bar and 5-star review dialog, loaded only by Maya UIs."""
from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from .client import get_client

CONSENT = (
    "改善および研究分析のため、実行ID、ツール・Maya・OSのバージョン、操作の種類、処理時間、"
    "結果、件数・品質指標、要求整理回数・比較方式・部位別数値に加えて、"
    "MayaAgentへの依頼文およびAssetCheckerのチェック作成要求文（補足説明を含む）を、"
    "このツールの開発者のGoogleフォームとシートへ自動送信します。\n\n"
    "シーン・ノード名、ファイルパス、生成コード、画像、APIキーは自動送信しません。"
    "依頼文・要求文や自由記述には機密情報を入力しないでください。\n\n"
    "同意は3ツール共通です。いつでもOFFにでき、未送信データも取り消します。"
    "送信済みの記録の削除を依頼するときは実行コードをお知らせください。"
)


class FeedbackBar(QtWidgets.QWidget):
    def __init__(self, tool, version, parent=None):
        super().__init__(parent)
        self.tool, self.version = tool, str(version)
        self.client = get_client()
        try:
            import maya.cmds as cmds
            self.client.maya_version = str(cmds.about(version=True))[:24]
        except Exception:
            pass
        self.setObjectName("SonaFeedbackBar")
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(6, 3, 6, 3)
        self.consent = QtWidgets.QCheckBox("改善用の実行記録を自動送信")
        self.consent.setToolTip(CONSENT)
        self.consent.setChecked(self.client.enabled)
        self.consent.toggled.connect(self._consent_changed)
        layout.addWidget(self.consent)
        self.status = QtWidgets.QLabel()
        self.status.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        layout.addWidget(self.status, 1)
        self.rate = QtWidgets.QPushButton("この実行を評価")
        self.rate.clicked.connect(self.show_review)
        layout.addWidget(self.rate)
        self.study_button = QtWidgets.QPushButton("研究記録")
        self.study_button.setToolTip("匿名の比較実験を記録。追加同意で研究条件もGoogleシートへ送信します。")
        self.study_button.clicked.connect(self.show_study)
        layout.addWidget(self.study_button)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(2000)
        self.refresh()
        self.client.start_sender()

    def _consent_changed(self, checked):
        if checked:
            answer = QtWidgets.QMessageBox.question(self, "実行記録の収集", CONSENT + "\n\n有効にしますか？",
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No)
            if answer != QtWidgets.QMessageBox.Yes:
                self.consent.blockSignals(True)
                self.consent.setChecked(False)
                self.consent.blockSignals(False)
                return
        self.client.set_enabled(checked)
        self.refresh()

    def refresh(self):
        enabled = self.client.enabled
        self.consent.blockSignals(True)
        self.consent.setChecked(enabled)
        self.consent.blockSignals(False)
        rows = self.client.recent(self.tool)
        complete = [r for r in rows if r["outcome"] != "running"]
        self.rate.setEnabled(enabled and bool(complete))
        count, error = self.client.pending()
        code = complete[0]["run_code"] if complete else "実行後に評価できます"
        if not enabled:
            self.status.setText("収集OFF")
        elif not self.client.configured:
            self.status.setText("接続先未設定 / " + code)
        else:
            self.status.setText(("送信待ち %d件 / " % count if count else "送信済み / ") + code)
        self.status.setToolTip("送信失敗時は自動再送します。" + ("\n直近の通信エラー: " + error if error else ""))

    def begin(self, operation, metrics=None, parent_run_id=""):
        return self.client.begin(self.tool, self.version, operation, metrics, parent_run_id=parent_run_id)

    def show_review(self, run_id=None):
        dialog = ReviewDialog(self.client, self.tool, _dialog_parent(self))
        if run_id:
            index = dialog.runs.findData(run_id)
            if index >= 0:
                dialog.runs.setCurrentIndex(index)
        self.timer.stop()
        try:
            dialog.raise_()
            dialog.activateWindow()
            dialog.exec()
        finally:
            self.timer.start(2000)
        self.refresh()

    def show_study(self):
        dialog = StudyDialog(self.client.study, _dialog_parent(self), client=self.client)
        self.timer.stop()
        try:
            dialog.raise_()
            dialog.activateWindow()
            dialog.exec()
        finally:
            self.timer.start(2000)
        self.refresh()


class ReviewDialog(QtWidgets.QDialog):
    def __init__(self, client, tool, parent=None):
        super().__init__(parent)
        self.client = client
        self.setWindowTitle("今回の実行を評価")
        self.resize(520, 350)
        layout = QtWidgets.QVBoxLayout(self)
        self.runs = QtWidgets.QComboBox()
        self.records = [r for r in client.recent(tool) if r["outcome"] != "running"]
        for run in self.records:
            self.runs.addItem("%s / %s / %s" % (run["run_code"], run["operation"], run["outcome"]), run["run_id"])
        layout.addWidget(self.runs)
        layout.addWidget(QtWidgets.QLabel("今回の実行は、どの程度役に立ちましたか？"))
        stars = QtWidgets.QHBoxLayout()
        self.star_group = QtWidgets.QButtonGroup(self)
        for value in range(1, 6):
            button = QtWidgets.QPushButton("☆")
            button.setCheckable(True)
            button.setAccessibleName("星%d" % value)
            button.setMinimumHeight(42)
            button.setStyleSheet("font-size: 25px;")
            self.star_group.addButton(button, value)
            stars.addWidget(button)
        self.star_group.idClicked.connect(self._stars)
        layout.addLayout(stars)
        layout.addWidget(QtWidgets.QLabel("1: 役に立たなかった　3: 一部役に立った　5: とても役に立った"))
        self.achieved = QtWidgets.QComboBox()
        self.achieved.addItem("目的を達成できましたか？", "")
        for text, value in (("達成", "achieved"), ("一部達成", "partial"), ("未達成", "not_achieved")):
            self.achieved.addItem(text, value)
        layout.addWidget(self.achieved)
        self.notes = QtWidgets.QPlainTextEdit()
        self.notes.setPlaceholderText("期待していたこと・実際の結果・困った点（任意、4000文字まで）\n機密情報は入力しないでください。")
        layout.addWidget(self.notes)
        self.message = QtWidgets.QLabel("評価は未選択です。送信ボタンを押すと記録します。")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        actions = QtWidgets.QHBoxLayout()
        browser = QtWidgets.QPushButton("Googleフォームで回答")
        browser.setEnabled(bool(client.connection.get("feedback_url")))
        browser.clicked.connect(self._browser)
        actions.addWidget(browser)
        actions.addStretch()
        later = QtWidgets.QPushButton("あとで")
        later.clicked.connect(self.reject)
        actions.addWidget(later)
        self.submit = QtWidgets.QPushButton("評価を送信")
        self.submit.clicked.connect(self._submit)
        actions.addWidget(self.submit)
        layout.addLayout(actions)

    def _stars(self, value):
        for button in self.star_group.buttons():
            button.setText("★" if self.star_group.id(button) <= value else "☆")
        self.message.setText("星%d / 5 を選択しました。目的の達成度を選び、送信してください。" % value)

    def _submit(self):
        if len(self.notes.toPlainText()) > 4000:
            self.message.setText("自由記述は4000文字以内にしてください。")
            return
        try:
            self.client.feedback(self.runs.currentData(), self.star_group.checkedId(),
                                 self.achieved.currentData(), self.notes.toPlainText())
        except (ValueError, OSError) as exc:
            self.message.setText(str(exc))
            return
        self.message.setText("評価を保存しました。通信でき次第送信します。")
        self.submit.setEnabled(False)

    def _browser(self):
        if self.records:
            url = self.client.form_url(self.records[self.runs.currentIndex()])
            if url:
                QtGui.QDesktopServices.openUrl(QtCore.QUrl(url))



class StudyDialog(QtWidgets.QDialog):
    """Experiment enrollment, optional cloud capture, manual baseline and rating."""

    def __init__(self, study, parent=None, *, client=None):
        super().__init__(parent)
        self.study = study
        self.client = client
        self.setWindowTitle("卒研・研究記録")
        self.resize(560, 420)
        layout = QtWidgets.QVBoxLayout(self)
        info = QtWidgets.QLabel(
            "既定では研究条件をこのPC内に保存します。追加同意した場合は以後のツール実行に匿名研究条件を付けてGoogleシートへ送信します。"
            "普段の製品改善データ送信とは別設定です。\\n"
            "個人名や機密情報ではなく匿名コードを入力してください。"
            "比較条件は手動・直接操作・AI支援から選択します。")
        info.setWordWrap(True)
        layout.addWidget(info)
        form = QtWidgets.QFormLayout()
        self.participant = QtWidgets.QLineEdit()
        self.participant.setPlaceholderText("例：P001（実名は入力しない）")
        self.task = QtWidgets.QLineEdit()
        self.task.setPlaceholderText("例：CHECK_01")
        self.condition = QtWidgets.QComboBox()
        for label, value in (("手動GUI", "manual"), ("専門ツール直接", "tool_direct"),
                             ("AI支援", "ai_assisted"), ("基準方式", "baseline")):
            self.condition.addItem(label, value)
        form.addRow("匿名参加者ID", self.participant)
        form.addRow("課題ID", self.task)
        form.addRow("比較条件", self.condition)
        layout.addLayout(form)
        self.cloud = QtWidgets.QCheckBox("匿名研究ID・課題ID・比較条件のクラウド送信に同意する")
        self.cloud.setEnabled(client is not None and client.enabled)
        self.cloud.setToolTip("製品改善の自動送信もONにしてください。過去の研究データは送信しません。")
        layout.addWidget(self.cloud)
        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        start = QtWidgets.QPushButton("この条件で記録開始")
        start.clicked.connect(self._start)
        layout.addWidget(start)
        actions = QtWidgets.QHBoxLayout()
        for label, callback in (("手動計測開始", self._manual_start),
                                ("手動計測終了", self._manual_finish),
                                ("条件を終了", self._stop)):
            button = QtWidgets.QPushButton(label)
            button.clicked.connect(callback)
            actions.addWidget(button)
        layout.addLayout(actions)
        layout.addWidget(QtWidgets.QLabel("完了した実行への評価（星1〜5）"))
        self.runs = QtWidgets.QComboBox()
        layout.addWidget(self.runs)
        stars = QtWidgets.QHBoxLayout()
        self.star_group = QtWidgets.QButtonGroup(self)
        for number in range(1, 6):
            button = QtWidgets.QRadioButton("★" * number)
            self.star_group.addButton(button, number)
            stars.addWidget(button)
        layout.addLayout(stars)
        self.achieved = QtWidgets.QComboBox()
        self.achieved.addItem("目的達成度を選択", "")
        for title, value in (("達成", "achieved"), ("一部達成", "partial"), ("未達成", "not_achieved")):
            self.achieved.addItem(title, value)
        layout.addWidget(self.achieved)
        rate = QtWidgets.QPushButton("この評価を保存")
        rate.clicked.connect(self._rate)
        layout.addWidget(rate)
        export = QtWidgets.QPushButton("研究データをCSV出力")
        export.clicked.connect(self._export)
        layout.addWidget(export)
        clear = QtWidgets.QPushButton("ローカル研究記録をすべて削除")
        clear.clicked.connect(self._delete_study)
        layout.addWidget(clear)
        self._refresh()

    def _refresh(self):
        active = self.study.active()
        self.status.setText(
            ("記録中：%s / %s / %s / %s" % (active["participant"], active["task"], active["condition"],
                "クラウド同意あり" if active.get("cloud") else "ローカルのみ"))
            if active else "現在、研究記録は停止中です。")
        self.runs.clear()
        for record in self.study.recent():
            if record["outcome"] != "running":
                self.runs.addItem("%s / %s / %s" % (
                    record["tool"], record["operation"], record["run_id"][:8]), record["run_id"])

    def _start(self):
        try:
            if self.cloud.isChecked() and (self.client is None or not self.client.enabled):
                raise ValueError("先に実行記録の自動送信に同意してください")
            self.study.start(self.participant.text().strip(), self.task.text().strip(),
                             self.condition.currentData(), cloud=self.cloud.isChecked())
            self._refresh()
        except (ValueError, OSError) as exc:
            QtWidgets.QMessageBox.warning(self, "研究記録", str(exc))

    def _stop(self):
        self.study.stop()
        self._refresh()

    def _manual_start(self):
        try:
            if self.client:
                self.client.begin_manual()
            else:
                self.study.begin_manual()
            self._refresh()
        except (ValueError, OSError) as exc:
            QtWidgets.QMessageBox.warning(self, "手動計測", str(exc))

    def _manual_finish(self):
        try:
            if self.client:
                self.client.finish_manual()
            else:
                self.study.finish_manual()
            self._refresh()
        except (ValueError, OSError) as exc:
            QtWidgets.QMessageBox.warning(self, "手動計測", str(exc))

    def _rate(self):
        try:
            if self.client:
                sent = self.client.rate_study(self.runs.currentData(), self.star_group.checkedId(),
                                              self.achieved.currentData())
            else:
                self.study.rate(self.runs.currentData(), self.star_group.checkedId(), self.achieved.currentData())
                sent = False
            QtWidgets.QMessageBox.information(self, "評価", "星評価を保存しました。通信でき次第送信します。" if sent else "星評価をローカルに保存しました。")
        except (ValueError, OSError) as exc:
            QtWidgets.QMessageBox.warning(self, "評価", str(exc))

    def _delete_study(self):
        answer = QtWidgets.QMessageBox.question(
            self, "研究記録の削除", "このPCの研究セッション・測定結果・星評価をすべて削除します。"
            "\\n製品改善のため送信済みのデータは削除されません。続行しますか？",
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No)
        if answer == QtWidgets.QMessageBox.Yes:
            self.study.delete_all()
            self._refresh()

    def _export(self):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "研究用CSVを保存", "sonatools_study.csv", "CSV (*.csv)")
        if path:
            try:
                total = self.study.export_csv(path)
                QtWidgets.QMessageBox.information(self, "CSV出力", "%d実行を出力しました。" % total)
            except OSError as exc:
                QtWidgets.QMessageBox.warning(self, "CSV出力", str(exc))


def _dialog_parent(widget):
    """Return a non-Qt.Tool ancestor window so modal popups do not flicker on macOS."""
    if widget is None:
        return None
    top = widget.window()
    while top is not None and (top.windowFlags() & QtCore.Qt.WindowType_Mask) == QtCore.Qt.Tool:
        top = top.parentWidget()
        if top is not None:
            top = top.window()
    return top


def attach(parent, tool, version):
    """Fail open: a broken/unwritable telemetry store must never break a tool."""
    try:
        bar = FeedbackBar(tool, version, parent)
        parent.layout().addWidget(bar)
        parent.feedback_bar = bar
        return bar
    except Exception:
        return None


def _find_feedback_bar(widget):
    """Locate the FeedbackBar across nested or dockable Maya container widgets."""
    current = widget
    while current is not None:
        bar = getattr(current, "feedback_bar", None)
        if bar is not None:
            return bar
        parent = getattr(current, "parentWidget", None)
        current = parent() if callable(parent) else None
    find_child = getattr(widget, "findChild", None)
    return find_child(FeedbackBar) if callable(find_child) else None


def begin(parent, operation, metrics=None, parent_run_id=""):
    try:
        bar = _find_feedback_bar(parent)
        return bar.begin(operation, metrics, parent_run_id=parent_run_id) if bar else None
    except Exception:
        return None


def prompt_review(parent, run_id=None):
    """Open the review popup for a completed run when feedback is enabled."""
    try:
        bar = _find_feedback_bar(parent)
        if bar and bar.client.enabled and bar.client.recent(bar.tool):
            bar.show_review(run_id=run_id)
            return True
    except Exception:
        pass
    return False


def finish(run, outcome="completed", metrics=None, error=None):
    if run:
        try:
            run.finish(outcome, metrics, error)
        except Exception:
            pass
