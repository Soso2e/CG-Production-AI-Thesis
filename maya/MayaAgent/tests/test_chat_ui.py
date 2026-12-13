# -*- coding: utf-8 -*-
"""Headless Qt tests for MayaAgent UI, streaming, history sidebar, and selection bar.

Author: Sona
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from MayaAgent.scripts import auth_store
from MayaAgent.scripts.auth_store import AIConnectionConfig, PinVault
from MayaAgent.scripts.chat_history import ChatHistoryStore
from MayaAgent.scripts.qt_compat import HAS_QT, QtCore, QtWidgets

if HAS_QT:
    from MayaAgent.scripts import chat_widgets, ui as maya_ui
    from MayaAgent.scripts.auth_dialogs import AISetupDialog, PinUnlockDialog
    from MayaAgent.scripts.chat_widgets import ChatBubbleRow, ChatMessageCard, CodeBlockWidget


_EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")


@unittest.skipUnless(HAS_QT, "requires PySide6 or PySide2")
class ChatUITests(unittest.TestCase):
    """Verify AI/PIN gate, streaming chat, history sidebar, selection bar, and tool detail tab."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.vault_path = Path(self.temp.name) / "vault.json"
        self.history_db = Path(self.temp.name) / "history.db"
        self.vault = PinVault(self.vault_path)
        self.history_store = ChatHistoryStore(self.history_db)
        maya_ui._WINDOW = None
        self._install_fake_macos_keychain()

    def _install_fake_macos_keychain(self) -> None:
        """Prevent UI tests from accessing the real macOS Keychain."""
        keychain: dict[str, bytes] = {}

        def fake_set(account: str, secret: bytes) -> None:
            keychain[account] = secret

        def fake_get(account: str) -> bytes:
            if account not in keychain:
                raise OSError("missing")
            return keychain[account]

        def fake_delete(account: str) -> None:
            keychain.pop(account, None)

        for attr_name, fake_fn in (
            ("_macos_keychain_set", fake_set),
            ("_macos_keychain_get", fake_get),
            ("_macos_keychain_delete", fake_delete),
        ):
            patcher = patch.object(auth_store, attr_name, side_effect=fake_fn)
            patcher.start()
            self.addCleanup(patcher.stop)

    def tearDown(self) -> None:
        if maya_ui._WINDOW is not None:
            maya_ui._WINDOW.close()
            maya_ui._WINDOW = None

    def _drain(self, predicate, timeout: float = 5.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Qt event loop timed out")

    def _make_config(self) -> AIConnectionConfig:
        return AIConnectionConfig(
            provider_preset="lm_studio",
            base_url="http://127.0.0.1:1234/v1",
            model="qwen2.5-coder",
        )

    def test_tool_tab_registers_loose_python_and_shows_changes(self) -> None:
        source = Path(self.temp.name) / "loose_tool.py"
        source.write_text("raise RuntimeError('never import')", encoding="utf-8")
        win = maya_ui.AgentWindow(
            config=self._make_config(),
            history_store=self.history_store,
            selection_provider=lambda: [],
            attach_feedback=False,
        )
        self.addCleanup(win.close)
        with (
            patch.object(QtWidgets.QFileDialog, "getOpenFileName", return_value=(str(source), "")),
            patch.object(QtWidgets.QInputDialog, "getText", return_value=("Loose Script", True)),
            patch.object(QtWidgets.QInputDialog, "getMultiLineText", return_value=("Export", True)),
        ):
            win.register_tool.click()
            self._drain(lambda: win.tool_worker is None)
        self.assertEqual(win.tool_results.topLevelItem(0).text(0), "Loose Script")
        self.assertFalse(win.open_doc.isEnabled())

        source.write_text("# changed", encoding="utf-8")
        win.check_tools.click()
        self._drain(lambda: win.tool_worker is None)
        self.assertEqual(win.tool_results.topLevelItem(0).text(1), "変更あり")
        self.assertIn("loose_tool.py", win.tool_detail.toPlainText())

        win.tool_query.setText("Loose Script")
        with patch.object(maya_ui.ToolSearchWorker, "_index_host_tools", return_value=("2026", {})):
            win.tool_search.click()
            self._drain(lambda: win.tool_worker is None)
        self.assertEqual(win.tool_results.topLevelItem(0).text(0), "Loose Script")

    def test_show_blocks_when_startup_gate_cancelled(self) -> None:
        with patch.object(maya_ui, "authenticate_or_setup", return_value=None):
            win = maya_ui.show(vault_path=str(self.vault_path))
        self.assertIsNone(win)
        self.assertIsNone(maya_ui._WINDOW)

    def test_setup_and_pin_unlock_dialogs(self) -> None:
        setup = AISetupDialog(self.vault)
        setup.connection_form.url_edit.setText("http://127.0.0.1:1234/v1")
        setup.connection_form.model_combo.setEditText("qwen2.5-coder")
        setup.pin_edit.setText("2580")
        setup.pin_confirm.setText("2580")
        setup._save_and_accept()

        self.assertEqual(setup.result(), QtWidgets.QDialog.Accepted)
        self.assertIsNotNone(setup.unlocked_config)
        self.assertTrue(self.vault.exists())

        unlock = PinUnlockDialog(self.vault)
        unlock.pin_edit.setText("0000")
        unlock._unlock()
        self.assertEqual(unlock.result(), 0)
        self.assertIn("正しくありません", unlock.error_label.text())

        unlock.pin_edit.setText("2580")
        unlock._unlock()
        self.assertEqual(unlock.result(), QtWidgets.QDialog.Accepted)
        self.assertEqual(unlock.unlocked_config.model, "qwen2.5-coder")

    def test_preset_selection_updates_required_fields(self) -> None:
        setup = AISetupDialog(self.vault)
        form = setup.connection_form

        # Default (LM Studio): URL, API Key, and network options are hidden.
        self.assertTrue(form.url_edit.isHidden())
        self.assertTrue(form.key_container.isHidden())
        self.assertTrue(form.network_options_container.isHidden())
        self.assertEqual(form.raw_config().base_url, "http://127.0.0.1:1234/v1")

        # DeepSeek: API Key is shown, URL and network options stay hidden.
        deepseek_idx = form.preset_combo.findData("deepseek")
        self.assertGreaterEqual(deepseek_idx, 0)
        form.preset_combo.setCurrentIndex(deepseek_idx)
        self.assertTrue(form.url_edit.isHidden())
        self.assertFalse(form.key_container.isHidden())
        self.assertTrue(form.network_options_container.isHidden())
        self.assertEqual(form.raw_config().base_url, "https://api.deepseek.com/v1")
        self.assertEqual(form.raw_config().model, "deepseek-flash")
        self.assertTrue(form.raw_config().allow_remote)

        # Switching to Claude updates URL and default model.
        claude_idx = form.preset_combo.findData("claude")
        self.assertGreaterEqual(claude_idx, 0)
        form.preset_combo.setCurrentIndex(claude_idx)
        self.assertTrue(form.url_edit.isHidden())
        self.assertFalse(form.key_container.isHidden())
        self.assertEqual(form.raw_config().base_url, "https://api.anthropic.com/v1")
        self.assertEqual(form.raw_config().model, "claude-sonnet-5-5")

        # Entering a key on an API preset does not leak into local presets.
        form.key_edit.setText("sk-secret-key")
        ollama_idx = form.preset_combo.findData("ollama")
        form.preset_combo.setCurrentIndex(ollama_idx)
        self.assertTrue(form.key_container.isHidden())
        self.assertEqual(form.raw_config().base_url, "http://127.0.0.1:11434/v1")
        self.assertEqual(form.raw_config().api_key, "")

        # Custom reveals URL, API Key, and network options.
        custom_idx = form.preset_combo.findData("custom")
        form.preset_combo.setCurrentIndex(custom_idx)
        self.assertFalse(form.url_edit.isHidden())
        self.assertFalse(form.key_container.isHidden())
        self.assertFalse(form.network_options_container.isHidden())

    def test_chat_markdown_code_and_tool_detail_tab_navigation(self) -> None:
        def fake_agent_factory(*, emit, **_kwargs):
            class FakeAgent:
                def run(self, request_text: str):
                    emit("route", {"primary": "asset-validation", "domains": ["asset-validation"]})
                    emit("tool_started", {"capability": "scene.selection"})
                    emit("tool_started", {"capability": "asset.validate"})
                    emit("ai_started", {"status": "generating"})
                    claim = SimpleNamespace(
                        text="|mesh: triangles = 1200 triangles (measured)",
                        evidence_ids=("ev-1",),
                    )
                    return SimpleNamespace(
                        status="observed",
                        answer=(
                            "確認しました。\n\n"
                            "```python\n"
                            "import maya.cmds as cmds\n"
                            "print(cmds.polyEvaluate(triangle=True))\n"
                            "```"
                        ),
                        claims=(claim,),
                        unchecked=(),
                        errors=(),
                        tool_calls=2,
                        plan=None,
                        executed_actions=(),
                    )

            return FakeAgent()

        win = maya_ui.AgentWindow(
            config=self._make_config(),
            vault=self.vault,
            history_store=self.history_store,
            selection_provider=lambda: [],
            agent_factory=fake_agent_factory,
            attach_feedback=False,
        )
        win.show()
        self.assertTrue(win.welcome_panel.isVisible())

        win.submit_prompt("選択中のモデルを確認して")
        self._drain(lambda: win.worker is None)

        self.assertFalse(win.welcome_panel.isVisible())
        self.assertTrue(win.scroll_area.isVisible())

        cards = win.chat_canvas.findChildren(ChatMessageCard)
        self.assertEqual(len(cards), 2)
        assistant_card = cards[1]
        self.assertIsNotNone(assistant_card.inspect_btn)
        self.assertIn("実行ツール詳細を見る", assistant_card.inspect_btn.text())

        code_blocks = assistant_card.findChildren(CodeBlockWidget)
        self.assertEqual(len(code_blocks), 1)

        self.assertEqual(win.tool_detail_panel.count(), 1)
        self.assertIn("(1)", win.tabs.tabText(1))
        self.assertEqual(win.tabs.currentIndex(), 0)

        assistant_card.inspect_btn.click()
        self.app.processEvents()
        self.assertEqual(win.tabs.currentIndex(), 1)
        self.assertEqual(win.tool_detail_panel.events_table.rowCount(), 4)
        self.assertIn("ev-1", win.tool_detail_panel.details_text.toPlainText())

        win.clear_chat()
        self.app.processEvents()
        self.assertEqual(win.tool_detail_panel.count(), 0)
        self.assertTrue(win.welcome_panel.isVisible())
        self.assertEqual(win.tabs.tabText(1), "実行ツール詳細")

        win.close()

    def test_streaming_display_updates_live_and_finalizes(self) -> None:
        observed_stream_texts = []

        def streaming_agent_factory(*, emit, on_stream_delta, **_kwargs):
            class StreamingAgent:
                def run(self, request_text: str):
                    emit("tool_started", {"capability": "scene.selection"})
                    on_stream_delta("前半 ")
                    time.sleep(0.05)
                    on_stream_delta("後半")
                    time.sleep(0.05)
                    return SimpleNamespace(
                        status="observed",
                        answer="前半 後半",
                        claims=(),
                        unchecked=(),
                        errors=(),
                        tool_calls=1,
                        plan=None,
                        executed_actions=(),
                    )

            return StreamingAgent()

        win = maya_ui.AgentWindow(
            config=self._make_config(),
            vault=self.vault,
            history_store=self.history_store,
            selection_provider=lambda: [],
            agent_factory=streaming_agent_factory,
            attach_feedback=False,
        )
        win.show()
        orig_on_stream = win._on_stream_delta

        def spy_stream(delta: str) -> None:
            orig_on_stream(delta)
            observed_stream_texts.append(win.streaming_card.full_text())

        win.submit_prompt("ストリーミング確認")
        win.worker.stream_delta.disconnect(orig_on_stream)
        win.worker.stream_delta.connect(spy_stream)
        self._drain(lambda: win.worker is None)

        self.assertTrue(any("前半" in t for t in observed_stream_texts))
        self.assertFalse(win.streaming_card.isVisible())
        self.assertEqual(win.streaming_card.full_text(), "")
        cards = win.chat_canvas.findChildren(ChatMessageCard)
        self.assertEqual(len(cards), 2)
        win.close()

    def test_history_sidebar_switch_and_delete(self) -> None:
        def factory(*, emit, **_kwargs):
            class Agent:
                def run(self, request_text: str):
                    emit("tool_started", {"capability": "scene.inspect"})
                    return SimpleNamespace(
                        status="observed",
                        answer=f"回答: {request_text}",
                        claims=(SimpleNamespace(text=f"claim for {request_text}", evidence_ids=("ev-1",)),),
                        unchecked=(),
                        errors=(),
                        tool_calls=1,
                        plan=None,
                        executed_actions=(),
                    )

            return Agent()

        win = maya_ui.AgentWindow(
            config=self._make_config(),
            vault=self.vault,
            history_store=self.history_store,
            selection_provider=lambda: [],
            agent_factory=factory,
            attach_feedback=False,
        )
        win.show()

        win.submit_prompt("最初の会話プロンプト")
        self._drain(lambda: win.worker is None)
        first_sid = win.current_session_id
        self.assertIsNotNone(first_sid)

        win.clear_chat()
        self.app.processEvents()
        win.submit_prompt("二番目の会話プロンプト")
        self._drain(lambda: win.worker is None)
        second_sid = win.current_session_id
        self.assertNotEqual(first_sid, second_sid)
        self.assertEqual(win.history_sidebar.session_list.count(), 2)

        # Switch back to first session via sidebar
        for idx in range(win.history_sidebar.session_list.count()):
            item = win.history_sidebar.session_list.item(idx)
            if item.data(0x0100) == first_sid:  # Qt.UserRole == 0x0100
                win.history_sidebar.session_list.setCurrentRow(idx)
                break
        self.app.processEvents()

        self.assertEqual(win.current_session_id, first_sid)
        self.assertEqual(win.tool_detail_panel.count(), 1)
        self.assertIn("最初の会話プロンプト", win.tool_detail_panel.summary_label.text())

        # Delete first session
        win._delete_session(first_sid)
        self.app.processEvents()
        self.assertEqual(win.history_sidebar.session_list.count(), 1)
        win.close()

    def test_selection_context_bar_updates_chips(self) -> None:
        current = ["|grp|pCube1", "|grp|pSphere1", "|pCone1", "|pTorus1"]
        win = maya_ui.AgentWindow(
            config=self._make_config(),
            vault=self.vault,
            history_store=self.history_store,
            selection_provider=lambda: list(current),
            attach_feedback=False,
        )
        win.show()
        self.assertEqual(win.selection_bar.count_label.text(), "4件")
        chip_texts = [lbl.text() for lbl in win.selection_bar.chips_host.findChildren(QtWidgets.QLabel)]
        self.assertIn("pCube1", chip_texts)
        self.assertIn("pSphere1", chip_texts)
        self.assertIn("pCone1", chip_texts)
        self.assertIn("+1件", chip_texts)

        current.clear()
        win.refresh_selection()
        self.app.processEvents()
        self.assertEqual(win.selection_bar.count_label.text(), "0件")
        empty_texts = [lbl.text() for lbl in win.selection_bar.chips_host.findChildren(QtWidgets.QLabel)]
        self.assertTrue(any("なし" in t for t in empty_texts))
        win.close()

    def test_refresh_selection_kills_job_when_set_selection_raises(self) -> None:
        with patch.object(maya_ui, "register_selection_changed_job", return_value=42) as register, \
             patch.object(maya_ui, "kill_script_job") as kill:
            win = maya_ui.AgentWindow(
                config=self._make_config(),
                vault=self.vault,
                history_store=self.history_store,
                attach_feedback=False,
            )
            with patch.object(win.selection_bar, "set_selection", side_effect=RuntimeError):
                register.call_args.args[0]()
                self.assertIsNone(win._selection_job_id)
                win.refresh_selection()
            win.close()
            kill.assert_called_once_with(42)

    def test_refresh_selection_kills_job_after_qt_deletes_selection_bar(self) -> None:
        for is_valid in (chat_widgets.isValid, None):
            with self.subTest(using_shiboken=is_valid is not None), \
                 patch.object(chat_widgets, "isValid", is_valid), \
                 patch.object(maya_ui, "register_selection_changed_job", return_value=42), \
                 patch.object(maya_ui, "kill_script_job") as kill:
                win = maya_ui.AgentWindow(
                    config=self._make_config(),
                    vault=self.vault,
                    history_store=self.history_store,
                    attach_feedback=False,
                )
                win.selection_bar.deleteLater()
                QtCore.QCoreApplication.sendPostedEvents(win.selection_bar, QtCore.QEvent.DeferredDelete)

                win.refresh_selection()

                self.assertIsNone(win._selection_job_id)
                win.close()
                kill.assert_called_once_with(42)

    def test_show_cleans_up_existing_workspace_control_before_reopening(self) -> None:
        config = self._make_config()
        show_calls: list[dict[str, object]] = []

        def record_show(window_self, *args, **kwargs):
            show_calls.append(dict(kwargs))

        with patch.object(maya_ui, "authenticate_or_setup", return_value=config), \
             patch.object(maya_ui, "delete_workspace_control") as delete_wc, \
             patch.object(maya_ui, "register_selection_changed_job", side_effect=[42, 43]), \
             patch.object(maya_ui, "kill_script_job") as kill, \
             patch.object(maya_ui.AgentWindow, "show", new=record_show):
            first = maya_ui.show(vault_path=str(self.vault_path))
            self.assertIsNotNone(first)
            delete_wc.assert_called_once_with(maya_ui.WORKSPACE_CONTROL_NAME)
            self.assertEqual(show_calls[-1], {"dockable": True, "retain": False})

            second = maya_ui.show(vault_path=str(self.vault_path))
            self.assertIsNotNone(second)
            self.assertIsNot(first, second)
            self.assertEqual(delete_wc.call_count, 2)
            self.assertEqual(show_calls[-1], {"dockable": True, "retain": False})
            kill.assert_called_once_with(42)
            self.assertIsNone(first._selection_job_id)

            QtWidgets.QWidget.close(second)
            self.assertIsNone(second._selection_job_id)
            self.assertEqual([entry.args for entry in kill.call_args_list], [(42,), (43,)])

    def test_chat_messages_render_as_directional_speech_bubbles(self) -> None:
        win = maya_ui.AgentWindow(
            self._make_config(),
            vault=self.vault,
            history_store=self.history_store,
            selection_provider=lambda: [],
            attach_feedback=False,
        )
        win.resize(960, 700)
        win.show()
        self.app.processEvents()

        user_card = ChatMessageCard("user", "こんにちは", parent=win.chat_canvas)
        assistant_card = ChatMessageCard("assistant", "了解しました。", parent=win.chat_canvas)
        code_card = ChatMessageCard(
            "assistant",
            "以下を確認してください。\n```python\nprint('ok')\n```",
            parent=win.chat_canvas,
        )
        win._append_message_card(user_card)
        win._append_message_card(assistant_card)
        win._append_message_card(code_card)
        self.app.processEvents()

        user_row = user_card.parentWidget()
        assistant_row = assistant_card.parentWidget()
        code_row = code_card.parentWidget()
        self.assertIsInstance(user_row, ChatBubbleRow)
        self.assertIsInstance(assistant_row, ChatBubbleRow)
        self.assertIsInstance(code_row, ChatBubbleRow)

        self.assertEqual(user_row.align, "right")
        self.assertIs(user_row.layout().itemAt(1).widget(), user_card)
        self.assertEqual(assistant_row.align, "left")
        self.assertIs(assistant_row.layout().itemAt(0).widget(), assistant_card)

        self.assertLess(user_card.maximumWidth(), assistant_card.maximumWidth())
        self.assertLessEqual(assistant_card.maximumWidth(), code_card.maximumWidth())

        thinking_row = win.thinking_bubble.parentWidget()
        streaming_row = win.streaming_card.parentWidget()
        self.assertIsInstance(thinking_row, ChatBubbleRow)
        self.assertIsInstance(streaming_row, ChatBubbleRow)
        self.assertFalse(thinking_row.isVisible())
        self.assertFalse(streaming_row.isVisible())

        win.thinking_bubble.start("テスト中")
        self.app.processEvents()
        self.assertTrue(thinking_row.isVisible())
        win.thinking_bubble.stop()
        self.app.processEvents()
        self.assertFalse(thinking_row.isVisible())

        win.streaming_card.setVisible(True)
        self.app.processEvents()
        self.assertTrue(streaming_row.isVisible())
        win.streaming_card.setVisible(False)
        self.app.processEvents()
        self.assertFalse(streaming_row.isVisible())
        win.close()

    def test_no_emojis_in_scripts(self) -> None:
        scripts_dir = Path(__file__).resolve().parents[1] / "scripts"
        for py_file in scripts_dir.glob("*.py"):
            content = py_file.read_text(encoding="utf-8")
            match = _EMOJI_RE.search(content)
            self.assertIsNone(match, f"Emoji found in {py_file.name}: {match}")


if __name__ == "__main__":
    unittest.main()
