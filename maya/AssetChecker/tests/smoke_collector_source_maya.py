"""Disposable Maya + actual Windows worker acceptance for generated read-Python.

Set ASSETCHECKER_WORKER_PYTHON to external CPython; never run in an open user scene.
"""
import json
import math
import os
from contextlib import nullcontext
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))


def main():
    # Parent removes preferences after process exit; Maya keeps mayaLog open
    # even after standalone.uninitialize() on Windows.
    with nullcontext(os.environ["ASSETCHECKER_TEST_MAYA_APP_DIR"]) as directory:
        os.environ["MAYA_APP_DIR"] = directory
        os.environ["MAYA_SKIP_USERSETUP_PY"] = "1"
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        import maya.standalone
        maya.standalone.initialize(name="python")
        try:
            import maya.cmds as cmds
            from custom_validation.scene_query import MayaSceneQuery
            from python_validation.engine import collect, test_package, PythonStore
            from test_collector_source import spec, package
            from test_read_facade import source as raw_source

            for sides, offset in ((4, 0), (5, 4)):
                cmds.polyCreateFacet(name="sides%d" % sides, point=[
                    (offset + math.cos(2 * math.pi * i / sides), math.sin(2 * math.pi * i / sides), 0)
                    for i in range(sides)], constructionHistory=False)
            cmds.setAttr("sides4.translate", 3, 4, 0, type="double3")
            cmds.select("sides4", replace=True)
            query = MayaSceneQuery(strict=True)
            def state():
                return (cmds.ls(long=True), cmds.ls(selection=True, long=True), cmds.currentTime(query=True),
                        cmds.file(query=True, modified=True), cmds.undoInfo(query=True, undoName=True))
            before = state()
            snapshot = collect(query, spec())
            observed = {node["name"]: node["collected"] for node in snapshot["nodes"]}
            assert sorted(data["counts"] for data in observed.values()) == [[4], [5]], observed
            assert sorted(data["ngons"] for data in observed.values()) == [0, 1], observed
            assert state() == before, "Read-Python changed the scene"
            raw_spec = spec()
            raw_spec.update(name="移動距離", target="transform", scope="selection", collector_source=raw_source())
            raw = collect(query, raw_spec)
            assert len(raw["nodes"]) == 1 and raw["nodes"][0]["collected"] == {"squared": 25.0}, raw
            assert state() == before, "Raw API read-Python changed the scene"
            executable = os.environ.get("ASSETCHECKER_WORKER_PYTHON", "")
            assert executable, "Set ASSETCHECKER_WORKER_PYTHON to external CPython"
            result, proof = test_package(executable, spec(), package(), snapshot)
            assert len(result["issues"]) == 1, result
            problem = next(node for node in snapshot["nodes"] if node["id"] == result["issues"][0]["target_ids"][0])
            assert problem["collected"]["counts"] == [5], problem
            store = PythonStore(Path(directory) / "saved")
            item_id = store.save(spec(), package(), proof, executable)
            saved = store.load(store.path(item_id), executable)
            assert collect(query, saved["spec"]) == snapshot
            assert state() == before, "Test/save/reload changed the scene"
            print("COLLECTOR_SOURCE_SMOKE:" + json.dumps({"ok": True, "backend": "actual-Windows-AppContainer",
                "checks": ["actual_quad_pentagon", "raw_api_new_algorithm", "source_synthetic_tests", "actual_worker", "one_failing_mesh",
                           "verified_save_reload", "scene_unchanged"]}), flush=True)
        finally:
            maya.standalone.uninitialize()


if __name__ == "__main__":
    main()
