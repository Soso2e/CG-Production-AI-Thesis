"""Qt event-loop integration with a deterministic provider and actual Maya backend."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
try:
    import maya.standalone
    from maya import cmds
    from PySide6 import QtWidgets, QtCore
    from MayaAgent.scripts.legacy_ui import AgentWindow
    APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    AVAILABLE = True
except ImportError:
    AVAILABLE = False


if AVAILABLE:
    class _MainThreadBridge(QtCore.QObject):
        """Bridge worker-thread maya_dispatch calls onto the Qt main thread in standalone tests."""

        _requested = QtCore.Signal(object)

        def __init__(self, parent=None):
            super().__init__(parent)
            self._requested.connect(self._run, QtCore.Qt.QueuedConnection)

        @QtCore.Slot(object)
        def _run(self, task):
            fn, args, kwargs, box, done = task
            try:
                box["value"] = fn(*args, **kwargs)
            except BaseException as exc:
                box["error"] = exc
            finally:
                done.set()

        def invoke(self, fn, *args, **kwargs):
            if QtCore.QThread.currentThread() is self.thread():
                return fn(*args, **kwargs)
            box = {}
            done = threading.Event()
            self._requested.emit((fn, args, kwargs, box, done))
            done.wait()
            if "error" in box:
                raise box["error"]
            return box.get("value")


@unittest.skipUnless(AVAILABLE, "requires mayapy/PySide6")
class UITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            maya.standalone.initialize(name="python")
        except RuntimeError:
            pass
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        cmds.file(new=True, force=True)
        cmds.undoInfo(state=True)

    def drain(self, predicate, seconds=8):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.005)
        self.fail("Qt event-loop timed out")

    def test_ui_job_to_verified_scene_edit(self):
        decisions = iter([
            {"action": "plan", "jobs": [{"title": "create", "success": "cube exists", "kind": "edit", "checks": [{"kind": "exists", "node": "uiCube", "value": True}]}]},
            {"action": "tool", "tool": "scene", "arguments": {}, "purpose": "observe", "job_id": "1"},
            {"action": "tool", "tool": "create_primitive", "arguments": {"kind": "cube", "name": "uiCube"}, "purpose": "create", "job_id": "1"},
            {"action": "tool", "tool": "verify_changes", "arguments": {}, "purpose": "verify", "job_id": "1"},
            {"action": "update_job", "job_id": "1", "status": "completed", "finding": "exists"},
            {"action": "finish", "answer": "Cubeの作成と検証が完了しました"},
        ])
        class Provider:
            def decide(self, messages):
                self.thread = QtCore.QThread.currentThread()
                return next(decisions)
        provider = Provider()
        window = AgentWindow(data_dir=self.temp.name, provider_factory=lambda *_a, **_k: provider)
        # Test settings in the temp directory, never overwrite the user's UI settings.
        window.settings = QtCore.QSettings(str(Path(self.temp.name) / "settings.ini"), QtCore.QSettings.IniFormat)
        window.show()
        window.prompt.setPlainText("Cubeを作成して確認してください")
        window.start()
        self.drain(lambda: window.session is not None and not window.session.active and window.worker is None)
        self.assertEqual(window.session.state["status"], "completed", window.trace.toPlainText())
        self.assertTrue(cmds.objExists("uiCube"))
        self.assertIn("作成と検証が完了", window.chat.toPlainText())
        self.assertEqual(window.jobs.topLevelItemCount(), 1)
        window._undo()
        self.assertFalse(cmds.objExists("uiCube"))
        window.close()
        self.assertEqual(window.backend.callbacks, [])

    def test_stop_before_late_provider_result(self):
        class Provider:
            def decide(self, messages):
                time.sleep(0.08)
                return {"action": "plan", "jobs": [{"title": "late", "success": "unused", "kind": "inspect", "checks": []}]}
        window = AgentWindow(data_dir=self.temp.name, provider_factory=lambda *_a, **_k: Provider())
        window.settings = QtCore.QSettings(str(Path(self.temp.name) / "settings.ini"), QtCore.QSettings.IniFormat)
        window.prompt.setPlainText("test")
        window.start()
        window.stop()
        self.drain(lambda: window.worker is None)
        self.assertEqual(window.session.state["status"], "cancelled")
        self.assertEqual(window.session.state["jobs"], [])
        window.close()

    def _make_config(self):
        from MayaAgent.scripts.auth_store import AIConnectionConfig

        return AIConnectionConfig(
            provider_preset="lm_studio",
            base_url="http://127.0.0.1:1234/v1",
            model="fixture-model",
        )

    def _patch_maya_main_thread(self):
        from maya import utils

        bridge = _MainThreadBridge(self.app)
        return patch.object(utils, "executeInMainThreadWithResult", side_effect=bridge.invoke)

    def test_current_dock_previews_applies_and_undoes_the_same_plan(self):
        from maya import utils
        from MayaAgent.scripts import host, ui
        from MayaAgent.scripts.chat_history import ChatHistoryStore
        from MayaAgent.scripts.chat_widgets import ChatMessageCard

        window = ui.AgentWindow(
            config=self._make_config(),
            history_store=ChatHistoryStore(Path(self.temp.name) / "history.db"),
            attach_feedback=False,
        )
        self.addCleanup(window.close)
        node = cmds.createNode("transform", name="previewTarget")
        cmds.select(node)
        window.action_btn.click()
        window.composer.auto_python.setChecked(True)
        window.composer.prompt_edit.setPlainText("選択中の回転をリセットして")
        cmds.setAttr(node + ".rotateX", 13)
        cmds.setAttr(node + ".rotateY", 10)
        cmds.setAttr(node + ".rotateY", lock=True)

        def idle():
            utils.processIdleEvents()
            return window.worker is None

        class PlanningProvider:
            def chat(self, messages):
                if len(messages) == 2:
                    return json.dumps({"kind": "observe", "name": "scene.transform_channels",
                                       "arguments": {"targets": [node], "operation": "rotate"}})
                observed = json.loads(messages[-1]["content"].split("\n", 1)[1])
                channels = observed["result"]["nodes"][0]["channels"]
                if not channels["ry"]["blocked_by"] or channels["rx"]["value"] != 13:
                    raise AssertionError(channels)
                return json.dumps({"kind": "transform_channels", "operation": "rotate", "values": [0, 0, 0]})

        create_host = host.create_host
        with self._patch_maya_main_thread(), \
             patch.object(host, "create_host", side_effect=lambda **kw: create_host(Path(self.temp.name), **kw)), \
             patch.object(ui, "OpenAICompatibleProvider", return_value=PlanningProvider()), \
             patch("_installer_core.feedback.ui.begin", return_value=None), \
             patch.object(ui.ActionApprovalDialog, "exec", return_value=QtWidgets.QDialog.Accepted) as approve:
            window.preview_btn.click()
            self.drain(idle)
            assistant_cards = [
                c for c in window.chat_canvas.findChildren(ChatMessageCard)
                if c.role == "assistant" and c.turn_record is not None
            ]
            assistant_text = "\n".join(c.turn_record.answer for c in assistant_cards)
            self.assertIsNotNone(window.prepared, assistant_text)
            self.assertEqual(13, cmds.getAttr(node + ".rotateX"))
            self.assertIn("観測 scene.transform_channels", assistant_text)
            self.assertIn("スキップ予定", assistant_text)
            approve.assert_not_called()
            window.apply_plan.click()
            self.drain(idle)
            approve.assert_called_once()
            self.assertEqual(0, cmds.getAttr(node + ".rotateX"))
            self.assertAlmostEqual(10, cmds.getAttr(node + ".rotateY"))
            self.assertTrue(window.composer.undo_btn.isEnabled())
            window.composer.undo_btn.click()
            self.assertEqual(13, cmds.getAttr(node + ".rotateX"))

        self.assertEqual("選択中の回転をリセットして", window.last_request)

    def test_current_dock_finds_official_maya_docs(self):
        from maya import utils
        from MayaAgent.scripts import host, ui
        from MayaAgent.scripts.chat_history import ChatHistoryStore

        window = ui.AgentWindow(
            config=self._make_config(),
            history_store=ChatHistoryStore(Path(self.temp.name) / "history.db"),
            attach_feedback=False,
        )
        self.addCleanup(window.close)
        create_host = host.create_host

        def idle():
            utils.processIdleEvents()
            return window.tool_worker is None

        with self._patch_maya_main_thread(), \
             patch.object(host, "create_host", side_effect=lambda: create_host(Path(self.temp.name))):
            window.tool_query.setText("ポリゴン数")
            window.tool_search.click()
            self.drain(idle)
        self.assertIn("polyEvaluate", window.tool_detail.toPlainText())
        self.assertTrue(window.open_doc.isEnabled())
