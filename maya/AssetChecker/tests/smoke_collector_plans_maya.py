"""Run with mayapy in an isolated app directory, never in the user's open Maya."""
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))


def main():
    with tempfile.TemporaryDirectory(prefix="assetchecker-collector-maya-") as directory:
        os.environ["MAYA_APP_DIR"] = directory
        os.environ["MAYA_SKIP_USERSETUP_PY"] = "1"
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        import maya.standalone
        maya.standalone.initialize(name="python")
        try:
            import maya.cmds as cmds
            from custom_validation.scene_query import MayaSceneQuery
            from python_validation.engine import collect
            from test_collector_plans import spec

            node = cmds.createNode("transform", name="collectorProbe")
            other = cmds.createNode("transform", name="excludedProbe")
            cmds.currentUnit(time="film")
            for t in (0, 12, 24):
                cmds.setKeyframe(node, attribute="translateX", time=t, value=t)
            cmds.setKeyframe(other, attribute="translateX", time=3, value=100)
            cmds.select(node, replace=True)
            cmds.selectKey(other, time=(3, 3), replace=True)
            cmds.addAttr(node, longName="weight", attributeType="double", defaultValue=0.5)

            def state():
                return {"nodes": cmds.ls(long=True), "selection": cmds.ls(selection=True, long=True),
                        "time": cmds.currentTime(query=True), "unit": cmds.currentUnit(query=True, time=True),
                        "dirty": cmds.file(query=True, modified=True), "undo": cmds.undoInfo(query=True, undoName=True),
                        "keys": cmds.keyframe(node, query=True, timeChange=True, selected=False)}

            before = state()
            query = MayaSceneQuery()
            value = collect(query, spec())
            assert len(value["nodes"]) == 1, value
            data = value["nodes"][0]["collected"]
            assert data["fps"] == 24, data
            assert len(data["curves"]) == 1 and data["curves"][0]["times"] == [0, 12, 24], data
            assert state() == before, "Collection changed the scene"

            attribute_spec = spec()
            attribute_spec["collector_plan"]["steps"] = [
                {"field": "weight", "query": "attribute_number", "attribute": "weight"},
                {"field": "inputs", "query": "incoming_nodes", "attribute": "translateX"}]
            attr = collect(query, attribute_spec)["nodes"][0]["collected"]
            assert attr["weight"] == 0.5 and data["curves"][0]["curve"] in attr["inputs"], attr
            assert state() == before, "Attribute/connection collection changed the scene"

            cmds.currentUnit(time="23.976fps")
            assert collect(query, spec())["nodes"][0]["collected"]["fps"] == 23.976
            cmds.select(other, replace=True)
            selected = collect(query, spec())
            assert selected["nodes"][0]["name"] == other
            assert len(selected["nodes"]) == 1
            cmds.select(node, replace=True)
            layer = cmds.animLayer("collectorProbeLayer", addSelectedObjects=True)
            cmds.setKeyframe(node, attribute="translateX", time=6, value=3, animLayer=layer)
            layered = collect(query, spec())["nodes"][0]["collected"]["curves"]
            assert len(layered) == 2, layered
            assert any(c["times"] == [6] for c in layered), layered
            print("COLLECTOR_SMOKE:" + json.dumps({"ok": True, "checks": [
                "real_key_times", "active_keys_ignored", "selected_targets_only", "scene_unchanged",
                "scalar_attribute", "direct_connections", "fractional_fps", "animation_layers"]}), flush=True)
        finally:
            maya.standalone.uninitialize()


if __name__ == "__main__":
    main()
