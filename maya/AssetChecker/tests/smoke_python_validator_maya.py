"""Run only in an isolated mayapy process; never changes the user's open scene."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import traceback
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["MAYA_APP_DIR"] = os.environ["ASSETCHECKER_TEST_MAYA_APP_DIR"]
os.environ["MAYA_SKIP_USERSETUP_PY"] = "1"

# Standalone otherwise creates a QCoreApplication, which cannot own widgets.
from PySide6 import QtCore, QtGui, QtWidgets
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
if os.name == "nt":
    QtGui.QFontDatabase.addApplicationFont(str(Path(os.environ["SystemRoot"]) / "Fonts/meiryo.ttc"))
    app.setFont(QtGui.QFont("Meiryo", 9))

import maya.standalone
print("SMOKE: initializing standalone", flush=True)
maya.standalone.initialize(name="python")
print("SMOKE: standalone initialized", flush=True)
sys.excepthook = lambda kind, value, tb: traceback.print_exception(kind, value, tb, file=sys.__stdout__)
import maya.cmds as cmds
from custom_validation.scene_query import MayaSceneQuery
from python_validation.engine import collect
from python_validation.runtime import disabled_reason, find_python, platform_supported
from test_python_validator import example
from ui.python_validator_tab import PythonValidatorTab

if not platform_supported():
    reason = disabled_reason()
    print(
        "PYTHON_VALIDATOR_SMOKE_SKIPPED:" + json.dumps(
            {"platform": sys.platform, "reason": reason},
            ensure_ascii=False,
        ),
        flush=True,
    )
    maya.standalone.uninitialize()
    sys.exit(0)

spec, package, _ = example()
cmds.polyPlane(name="item_LOD0", subdivisionsX=10, subdivisionsY=10, constructionHistory=False)
cmds.polyPlane(name="item_LOD1", subdivisionsX=8, subdivisionsY=8, constructionHistory=False)
cmds.select(clear=True)
print("SMOKE: scene created", flush=True)
query = MayaSceneQuery()
before = collect(query, spec)
print("SMOKE: snapshot collected", flush=True)
dirty = cmds.file(query=True, modified=True)
heartbeats = []
timer = QtCore.QTimer()
timer.timeout.connect(lambda: heartbeats.append(1))
timer.start(20)


def wait(tab):
    end = time.monotonic() + 30
    while tab.busy or tab.tasks._tasks:
        app.processEvents()
        time.sleep(.01)
        if time.monotonic() > end:
            raise AssertionError("UI task timeout: " + tab.status.text())


class FakeAgent:
    def __init__(self, runtime, *, cancel=None, progress=None):
        pass
    def plan(self, request):
        return {"status": "ready", "spec": spec, "questions": [], "reason": ""}
    def generate(self, agreed_spec, *, previous=None, failure=None):
        assert agreed_spec == spec
        return package


with tempfile.TemporaryDirectory(prefix="assetchecker-maya-smoke-") as directory:
    print("SMOKE: constructing tab", flush=True)
    tab = PythonValidatorTab(root=directory, scene_query=query, settings_provider=lambda: {})
    print("SMOKE: tab constructed", flush=True)
    tab.python.setText(os.environ.get("ASSETCHECKER_WORKER_PYTHON") or find_python())
    tab.resize(1100, 700)
    tab.show()
    with mock.patch("ui.python_validator_tab.PythonAgent", FakeAgent):
        tab.request.setPlainText("LODを比較")
        tab.plan()
        wait(tab)
        assert tab.generate_btn.isEnabled(), tab.status.text()
        tab.generate()
        wait(tab)
    tab.test()
    wait(tab)
    assert tab.proof is not None, tab.status.text()
    assert tab.results.rowCount() == 1, tab.status.text()
    assert "item_LOD1" in tab.results.item(0, 0).text()
    tab.save()
    assert tab.saved.count() == 1, tab.status.text()
    tab.run_saved()
    wait(tab)
    assert tab.results.rowCount() == 1, tab.status.text()
    assert before == collect(query, spec)
    assert dirty == cmds.file(query=True, modified=True)
    # JSON-only Worker work is asynchronous; Maya collection/callbacks stay on UI.
    app.processEvents()
    tab.select_result(tab.results.item(0, 0))
    assert "item_LOD1Shape" in cmds.ls(selection=True, long=True)[0]
    cmds.select(clear=True)
    screenshot = os.environ.get("ASSETCHECKER_SMOKE_IMAGE")
    if screenshot:
        tab.grab().save(screenshot)
    tab.code_edit.appendPlainText(" ")
    assert not tab.save_btn.isEnabled()
    tab.load()
    assert tab.item_id and not tab.save_btn.isEnabled()
    cmds.delete("item_LOD1")
    cmds.polyPlane(name="item_LOD1", subdivisionsX=8, subdivisionsY=8, constructionHistory=False)
    cmds.select(clear=True)
    assert before != collect(query, spec), "Recreated node must have a different identity"
    tab.close()
    app.processEvents()
    assert heartbeats, "UI timer did not advance while the Worker was running"
    print("PYTHON_VALIDATOR_SMOKE:" + json.dumps({
        "maya": cmds.about(version=True), "targets": len(before["nodes"]),
        "detected": "item_LOD1", "saved_reload_run": True,
        "scene_snapshot_unchanged": True, "selection_verified": True,
        "recreated_node_identity_detected": True, "ui_heartbeats": len(heartbeats),
        "worker_isolation": "AppContainer/Job Object", "main_thread_generated_exec": False,
        "ai": "fake response; real endpoint not tested", "ui": "offscreen, not open Maya desktop",
    }))
timer.stop()
maya.standalone.uninitialize()
