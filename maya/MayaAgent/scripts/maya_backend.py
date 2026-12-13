"""Maya access confined to the main thread. Imports are lazy for headless core tests."""
from __future__ import annotations

from collections import deque
from contextlib import contextmanager, redirect_stdout, redirect_stderr
import math
import re
import threading
import time
import uuid

from .protocol import SafetyError, FatalSafetyError, clean
from .tools import REGISTRY, validate_checks


def page(items, offset=0, limit=50):
    items = list(items or [])
    return {"items": items[offset:offset + limit], "total": len(items),
            "next_offset": offset + limit if offset + limit < len(items) else None}


class _Output:
    def __init__(self):
        self.value = ""

    def write(self, text):
        self.value += str(text)[:max(0, 4000 - len(self.value))]
        return len(text)

    def flush(self):
        pass


class MayaBackend:
    def __init__(self, cmds=None):
        if cmds is None:
            from maya import cmds
        self.cmds = cmds
        self.pending = {}
        self.last_chunk = None
        self.epoch = 0
        self.callbacks = []
        self.error_buffer = deque(maxlen=100)
        self.on_scene_change = None

    def main_thread(self):
        if threading.current_thread() is not threading.main_thread():
            raise SafetyError("Maya Toolはメインスレッドでのみ実行できます")

    def install_callbacks(self):
        from maya.api import OpenMaya as om
        self.main_thread()
        if self.callbacks:
            return

        def output(message, kind, *_):
            if kind in (om.MCommandMessage.kError, om.MCommandMessage.kWarning,
                        om.MCommandMessage.kStackTrace):
                self.error_buffer.append({"at": time.time(), "kind": int(kind), "message": str(message)[:2000]})

        def scene_change(*_):
            self.epoch += 1
            self.pending.clear()
            self.last_chunk = None
            if self.on_scene_change:
                self.on_scene_change()

        self.callbacks.append(om.MCommandMessage.addCommandOutputCallback(output))
        for event in (om.MSceneMessage.kBeforeOpen, om.MSceneMessage.kBeforeNew):
            self.callbacks.append(om.MSceneMessage.addCallback(event, scene_change))

    def close(self):
        self.main_thread()
        if self.callbacks:
            from maya.api import OpenMaya as om
            for callback in self.callbacks:
                om.MMessage.removeCallback(callback)
            self.callbacks.clear()

    def node(self, name):
        if not isinstance(name, str) or not name or any(c in name for c in "*?[]"):
            raise SafetyError("明示的なノード名を指定してください")
        found = self.cmds.ls(name, long=True) or []
        if len(found) != 1 or "." in found[0]:
            raise SafetyError("ノードが存在しないか、短縮名が重複しています: " + name)
        return found[0]

    def plug(self, value):
        if not isinstance(value, str) or "." not in value:
            raise SafetyError("node.attribute形式が必要です")
        node, attr = value.split(".", 1)
        if not re.fullmatch(r"[A-Za-z_][\w]*(?:\[\d+\])?(?:\.[A-Za-z_]\w*(?:\[\d+\])?)*", attr):
            raise SafetyError("不正なAttribute名です")
        result = self.node(node) + "." + attr
        if not self.cmds.objExists(result):
            raise SafetyError("Attributeがありません: " + result)
        return result

    def editable(self, node):
        node = self.node(node)
        if self.cmds.referenceQuery(node, isNodeReferenced=True):
            raise SafetyError("参照ノードは変更できません: " + node)
        if any(self.cmds.lockNode(node, q=True, lock=True) or []):
            raise SafetyError("ロックされたノードです: " + node)
        return node

    def identity(self, node):
        return (self.cmds.ls(node, uuid=True) or [None])[0]

    def track(self, check):
        check = dict(check)
        node = check.get("node") or check.get("plug", "").split(".")[0]
        if node and self.cmds.objExists(node):
            check["uuid"] = self.identity(node)
        # New expected value supersedes only the same postcondition, not other edits.
        key = (check["kind"], check.get("plug"), check.get("node"),
               check.get("source"), check.get("destination"))
        self.pending[key] = check

    @contextmanager
    def transaction(self):
        c = self.cmds
        if not c.undoInfo(q=True, state=True):
            raise SafetyError("Undoが無効です。MayaでUndoを有効にしてください")
        chunk = "MayaAgent_" + uuid.uuid4().hex
        c.undoInfo(openChunk=True, chunkName=chunk)
        try:
            yield
        except BaseException:
            c.undoInfo(closeChunk=True)
            # Empty failed chunk must never undo the user's previous operation.
            if c.undoInfo(q=True, undoName=True) == chunk:
                try:
                    c.undo()
                except Exception as exc:
                    raise FatalSafetyError("ロールバック失敗。シーンを手動確認してください") from exc
            raise
        else:
            c.undoInfo(closeChunk=True)
            if c.undoInfo(q=True, undoName=True) == chunk:
                self.last_chunk = chunk

    def undo_last(self):
        self.main_thread()
        if not self.last_chunk or self.cmds.undoInfo(q=True, undoName=True) != self.last_chunk:
            raise SafetyError("最後の操作がAgentの編集ではないためUndoを停止しました")
        self.cmds.undo()
        self.last_chunk = None
        self.pending.clear()

    def call(self, name, args):
        self.main_thread()
        REGISTRY[name].validate(args)
        return getattr(self, "tool_" + name)(**args)

    def tool_scene(self):
        c = self.cmds
        return {"scene": c.file(q=True, sceneName=True), "modified": c.file(q=True, modified=True),
                "maya": c.about(version=True), "time": c.currentTime(q=True), "epoch": self.epoch,
                "units": {"linear": c.currentUnit(q=True, linear=True), "time": c.currentUnit(q=True, time=True)}}

    def tool_selection(self, offset=0, limit=50):
        return page(self.cmds.ls(selection=True, long=True), offset, limit)

    def tool_find_nodes(self, pattern="*", node_type="", offset=0, limit=50):
        kwargs = {"long": True, "objectsOnly": True}
        if node_type:
            kwargs["type"] = node_type
        return page(sorted(self.cmds.ls(pattern, **kwargs) or []), offset, limit)

    def tool_inspect_node(self, node):
        c = self.cmds
        node = self.node(node)
        return {"node": node, "uuid": self.identity(node), "type": c.nodeType(node),
                "referenced": c.referenceQuery(node, isNodeReferenced=True),
                "locked": c.lockNode(node, q=True, lock=True),
                "parents": c.listRelatives(node, allParents=True, fullPath=True) or [],
                "children": page(c.listRelatives(node, children=True, fullPath=True)),
                "shapes": page(c.listRelatives(node, shapes=True, fullPath=True))}

    def tool_hierarchy(self, node, offset=0, limit=50):
        node = self.node(node)
        return {"parents": self.cmds.listRelatives(node, allParents=True, fullPath=True) or [],
                "children": page(self.cmds.listRelatives(node, children=True, fullPath=True), offset, limit)}

    def tool_attributes(self, node, keyable=True, offset=0, limit=50):
        kwargs = {"keyable": True} if keyable else {}
        return page(self.cmds.listAttr(self.node(node), **kwargs), offset, limit)

    def tool_get_attribute(self, plug):
        c = self.cmds
        plug = self.plug(plug)
        kind = c.getAttr(plug, type=True)
        if kind not in ("bool", "byte", "char", "short", "long", "float", "double", "doubleAngle",
                        "doubleLinear", "time", "enum", "string", "float2", "float3", "double2", "double3", "matrix"):
            raise SafetyError("大量データ型はget_attribute対象外です: " + kind)
        if c.attributeQuery(plug.split(".", 1)[1].split("[")[0].split(".")[0],
                            node=plug.split(".", 1)[0], multi=True) and "[" not in plug:
            raise SafetyError("配列Attributeは要素インデックスを指定してください")
        return {"plug": plug, "type": kind, "value": clean(c.getAttr(plug)),
                "locked": c.getAttr(plug, lock=True),
                "inputs": page(c.listConnections(plug, source=True, destination=False, plugs=True))}

    def tool_connections(self, target, direction="incoming", offset=0, limit=50):
        target = self.plug(target) if "." in target else self.node(target)
        raw = self.cmds.listConnections(target, source=direction == "incoming",
                                       destination=direction == "outgoing", plugs=True, connections=True) or []
        return page([{"local": raw[i], "other": raw[i + 1]} for i in range(0, len(raw) - 1, 2)], offset, limit)

    def tool_history(self, node, offset=0, limit=50):
        return page(self.cmds.listHistory(self.node(node), pruneDagObjects=True), offset, limit)

    def tool_animation(self, plug, start, end):
        if end < start or end - start > 10000:
            raise SafetyError("フレーム範囲は0〜10000フレーム幅で指定してください")
        plug = self.plug(plug)
        c = self.cmds
        count = c.keyframe(plug, q=True, time=(start, end), keyframeCount=True) or 0
        if count > 100:
            return {"count": count, "message": "100キー以下になるようフレーム範囲を絞ってください"}
        return {"count": count, "times": c.keyframe(plug, q=True, time=(start, end), timeChange=True) or [],
                "values": c.keyframe(plug, q=True, time=(start, end), valueChange=True) or []}

    def tool_mesh(self, node):
        c = self.cmds
        node = self.node(node)
        shapes = [node] if c.nodeType(node) == "mesh" else (c.listRelatives(node, shapes=True, fullPath=True, type="mesh", noIntermediate=True) or [])
        if not shapes:
            raise SafetyError("Meshがありません")
        return {"meshes": [{"node": shape, "vertices": c.polyEvaluate(shape, vertex=True),
                            "edges": c.polyEvaluate(shape, edge=True), "faces": c.polyEvaluate(shape, face=True),
                            "bounds": c.exactWorldBoundingBox(shape)} for shape in shapes[:20]],
                "total_shapes": len(shapes)}

    def tool_errors(self, offset=0, limit=50):
        return page(list(reversed(self.error_buffer)), offset, limit)

    def tool_select(self, nodes):
        c = self.cmds
        resolved = []
        for node in nodes:
            if not isinstance(node, str) or "*" in node or "?" in node:
                raise SafetyError("明示的な選択名が必要です")
            if "." in node:
                owner, component = node.split(".", 1)
                if not re.fullmatch(r"(?:vtx|e|f|cv)\[\d+(?::\d+)?\]", component):
                    raise SafetyError("未対応のコンポーネント表記です")
                node = self.node(owner) + "." + component
            else:
                node = self.node(node)
            if not c.objExists(node):
                raise SafetyError("選択対象がありません")
            resolved.append(node)
        with self.transaction():
            c.select(resolved, replace=True) if resolved else c.select(clear=True)
        actual = c.ls(selection=True, long=True) or []
        self.track({"kind": "selection", "value": actual})
        return {"selection": actual, "verification_required": True}

    def tool_create_primitive(self, kind, name):
        c = self.cmds
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,79}", name) or c.objExists(name):
            raise SafetyError("未使用の英数字ノード名を指定してください")
        with self.transaction():
            if kind == "group":
                node = c.group(empty=True, name=name)
            else:
                command = {"cube": c.polyCube, "sphere": c.polySphere,
                           "plane": c.polyPlane, "cylinder": c.polyCylinder}[kind]
                node = command(name=name, constructionHistory=False)[0]
            node = self.node(node)
        self.track({"kind": "exists", "node": node, "value": True})
        return {"created": node, "uuid": self.identity(node), "verification_required": True}

    def tool_set_attribute(self, plug, value, expected):
        c = self.cmds
        plug = self.plug(plug)
        self.editable(plug.split(".", 1)[0])
        info = self.tool_get_attribute(plug)
        if info["locked"] or info["inputs"]["total"]:
            raise SafetyError("ロックまたは入力接続のあるAttributeは変更できません")
        if type(info["value"]) not in (int, float, bool) or info["type"] == "enum":
            raise SafetyError("数値scalarのみ編集可能です")
        if not math.isclose(info["value"], expected, rel_tol=1e-7, abs_tol=1e-7):
            raise SafetyError("観測後に値が変わっています。再観測してください")
        if info["type"] in ("bool", "byte", "char", "short", "long") and value != int(value):
            raise SafetyError("整数Attributeには整数を指定してください")
        if info["type"] == "bool" and value not in (0, 1):
            raise SafetyError("boolには0または1を指定してください")
        with self.transaction():
            c.setAttr(plug, value)
        self.track({"kind": "attribute", "plug": plug, "value": value})
        return {"plug": plug, "before": info["value"], "requested": value, "verification_required": True}

    def _connection(self, source, destination, connect):
        c = self.cmds
        source, destination = self.plug(source), self.plug(destination)
        self.editable(destination.split(".", 1)[0])
        if c.getAttr(destination, lock=True):
            raise SafetyError("接続先Attributeがロックされています")
        if connect and c.listConnections(destination, source=True, destination=False):
            raise SafetyError("既存の接続を上書きできません")
        if not connect and not c.isConnected(source, destination):
            raise SafetyError("指定の接続がありません")
        with self.transaction():
            (c.connectAttr if connect else c.disconnectAttr)(source, destination)
        self.track({"kind": "connection", "source": source, "destination": destination, "value": connect})
        return {"source": source, "destination": destination, "verification_required": True}

    def tool_connect(self, source, destination):
        return self._connection(source, destination, True)

    def tool_disconnect(self, source, destination):
        return self._connection(source, destination, False)

    def validate_checks(self, checks):
        if not checks:
            raise SafetyError("コード実行には少なくとも1つの事後検証条件が必要です")
        validate_checks(checks)

    def _code(self, code, checks, language):
        # Deliberately no pretend AST sandbox. Permission + exact human review is the boundary.
        self.validate_checks(checks)
        out = _Output()
        from maya import mel
        try:
            with self.transaction(), redirect_stdout(out), redirect_stderr(out):
                if language == "python":
                    namespace = {"cmds": self.cmds, "mel": mel, "__name__": "__maya_agent_script__"}
                    exec(compile(code, "<MayaAgent approved script>", "exec"), namespace, namespace)
                    result = namespace.get("result")
                else:
                    result = mel.eval(code)
        except BaseException as exc:
            raise FatalSafetyError("承認コードが失敗しました。Undo対象外の副作用を手動確認してください: "
                                   + type(exc).__name__ + ": " + str(exc)) from exc
        for check in checks:
            self.track(check)
        return {"output": out.value, "result": clean(result), "verification_required": True}

    def tool_execute_python(self, code, checks):
        return self._code(code, checks, "python")

    def tool_execute_mel(self, code, checks):
        return self._code(code, checks, "mel")

    def tool_verify_changes(self):
        return self._check(list(self.pending.values()))

    def tool_check_conditions(self, checks):
        validate_checks(checks)
        return self._check(checks)

    def _check(self, checks):
        c = self.cmds
        results = []
        for check in checks:
            kind = check["kind"]
            try:
                node = check.get("node") or check.get("plug", "").split(".")[0]
                if check.get("uuid") and c.objExists(node) and self.identity(node) != check["uuid"]:
                    raise SafetyError("対象UUIDが変わりました")
                if kind == "exists":
                    actual = c.objExists(check["node"])
                elif kind == "attribute":
                    actual = c.getAttr(self.plug(check["plug"]))
                elif kind == "connection":
                    actual = c.isConnected(self.plug(check["source"]), self.plug(check["destination"]))
                else:
                    actual = c.ls(selection=True, long=True) or []
                expected = check["value"]
                ok = (math.isclose(actual, expected, rel_tol=1e-6, abs_tol=1e-6)
                      if type(actual) in (int, float) and type(expected) in (int, float)
                      else actual == expected)
                results.append({"check": check, "actual": actual, "passed": ok})
            except Exception as exc:
                results.append({"check": check, "passed": False, "error": str(exc)})
        return {"passed": bool(results) and all(r["passed"] for r in results), "checks": results}
