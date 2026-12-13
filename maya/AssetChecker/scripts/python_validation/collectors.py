"""Versioned AI collector plans, interpreted only by trusted read-only queries.

Plans are saved inside the approved spec, not registered globally or executed as
Python. New query implementations require a host release and a contract version.
"""
from copy import deepcopy
import json
import math
import re
import time

PLAN_VERSION = "collector-plan-1"
MAX_TARGETS = 10000
MAX_KEYS = 100000
MAX_CURVES = 256
MAX_ITEMS = 20000000
MAX_BYTES = 128 * 1024 * 1024
MAX_SECONDS = 180


def _obj(**properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def _array(items, maximum):
    return {"type": "array", "items": items, "minItems": 0, "maxItems": maximum}


_text = {"type": "string", "maxLength": 2000}
_number = {"type": "number"}
_curves = _array(_obj(curve=_text, times=_array(_number, MAX_KEYS)), MAX_CURVES)
# These schemas also describe units/meaning in the AI catalog below.
OUTPUTS = {
    "mesh_face_vertex_counts": _array({"type": "integer", "minimum": 3}, MAX_ITEMS),
    "mesh_face_vertices": _array(_array({"type": "integer", "minimum": 0}, MAX_ITEMS), MAX_ITEMS),
    "mesh_points": _array(_array(_number, 3), MAX_ITEMS),
    "history_nodes": _array(_text, MAX_ITEMS),
    "parent_paths": _array(_text, MAX_ITEMS),
    "child_paths": _array(_text, MAX_ITEMS),
    "user_attributes": _array(_text, MAX_ITEMS),
    "animation_keys": _curves,
    "frames_per_second": _number,
    "attribute_number": _number,
    "attribute_text": _text,
    "attribute_bool": {"type": "boolean"},
    "attribute_exists": {"type": "boolean"},
    "incoming_nodes": _array(_text, MAX_CURVES),
    "outgoing_nodes": _array(_text, MAX_CURVES),
    "skin_weights": _obj(
        has_skin={"type": "boolean"},
        skin_clusters=_array(_text, MAX_CURVES),
        vertex_count={"type": "integer", "minimum": 0},
        influences=_array(_text, MAX_ITEMS),
        influence_counts=_array({"type": "integer", "minimum": 0}, MAX_ITEMS),
        weight_sums=_array(_number, MAX_ITEMS),
    ),
}
OUTPUTS["mesh_face_vertices"]["items"]["minItems"] = 3
OUTPUTS["mesh_points"]["items"]["minItems"] = 3
DESCRIPTIONS = {
    "mesh_face_vertex_counts": "mesh_shape only. One integer per face, in face-index order: number of vertices belonging to that face. N-gon means any count >= 5, NOT object face_count/vertex_count/triangle_count. attribute must be empty.",
    "mesh_face_vertices": "mesh_shape only. One list of vertex indices per face, in face-index order. Read-only polygon connectivity. attribute must be empty.",
    "mesh_points": "mesh_shape only. Object-space XYZ coordinates, one length-3 numeric list per vertex. attribute must be empty.",
    "history_nodes": "History node paths returned by listHistory(target), without reading files or mutating the scene. attribute must be empty.",
    "parent_paths": "Immediate parent DAG paths of target. attribute must be empty.",
    "child_paths": "Immediate child DAG paths of target. attribute must be empty.",
    "user_attributes": "Names of target's user-defined attributes. attribute must be empty.",
    "animation_keys": "Each timed animCurve attached to the target's keyframable attributes, including animation layers, as {curve, times}. times are sorted frame positions in the current Maya time unit. Empty means no curves. Unitless driven-key curves are unsupported; no shape/child traversal or active-key selection. Density may be per curve or across curves: clarify which and the time interval/boundaries.",
    "frames_per_second": "Current scene time unit expressed as units per second; use to convert frame positions to seconds. attribute must be empty.",
    "attribute_number": "Finite scalar numeric getAttr on target.attribute. Missing/compound/array/non-numeric values are errors, not defaults.",
    "attribute_text": "Scalar string getAttr on target.attribute; missing or non-string is an error.",
    "attribute_bool": "Scalar boolean getAttr on target.attribute; missing or non-boolean is an error.",
    "attribute_exists": "Whether target has this attribute, without evaluating its value.",
    "incoming_nodes": "Sorted unique directly connected source node names, no traversal. Empty attribute queries the target node; otherwise queries target.attribute.",
    "outgoing_nodes": "Sorted unique directly connected destination node names, no traversal. Empty attribute queries the target node; otherwise queries target.attribute.",
    "skin_weights": "mesh_shape only. Read-only skinCluster weight summary for the mesh: {has_skin, skin_clusters, vertex_count, influences, influence_counts, weight_sums}. influence_counts[i] is the number of non-zero (> 0) joint influences on vertex i, and weight_sums[i] is the sum of weights on vertex i. attribute must be empty.",
}
PLAN_SCHEMA = _obj(version={"type": "string", "enum": [PLAN_VERSION]}, steps={
    "type": "array", "minItems": 1, "maxItems": 16,
    "items": _obj(field={"type": "string", "maxLength": 64},
                  query={"type": "string", "enum": list(OUTPUTS)},
                  attribute={"type": "string", "maxLength": 128})})

INSTRUCTION = """不足データがある場合はcollector_queriesから読み取りqueryを選びcollector_planを作成できます。不要ならnullにします。
五角形以上/Nゴンはmesh_face_vertex_countsの要素に5以上がある条件です。オブジェクト全体の面数・頂点数・三角形数とは別です。
元の依頼で指定済みの計測単位・閾値・比較方向・Fail/Warningを保持し、取得可能な別条件への置き換えを質問しないでください。"""


def catalog():
    return {name: {"description": DESCRIPTIONS[name], "output_schema": deepcopy(schema)}
            for name, schema in OUTPUTS.items()}


def plan_checked(plan):
    from .contracts import ContractError, validate
    validate(plan, PLAN_SCHEMA, "取得プラン")
    fields = set()
    for step in plan["steps"]:
        field, query, attr = step["field"], step["query"], step["attribute"]
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", field) or field in fields:
            raise ContractError("取得項目名は重複のない英小文字の識別子にしてください。")
        fields.add(field)
        if attr and not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,127}", attr):
            raise ContractError("取得属性は単純な属性名だけに対応しています。")
        if query.startswith("attribute_") and not attr:
            raise ContractError("属性の取得には属性名が必要です。")
        if not query.startswith("attribute_") and query not in {"incoming_nodes", "outgoing_nodes"} and attr:
            raise ContractError("この取得項目に属性の指定はできません。")
    return deepcopy(plan)


def record_schema(plan):
    return _obj(**{s["field"]: deepcopy(OUTPUTS[s["query"]]) for s in plan_checked(plan)["steps"]})


def record_checked(data, plan):
    from .contracts import ContractError, validate
    validate(data, record_schema(plan), "取得結果")
    for step in plan["steps"]:
        value = data[step["field"]]
        if step["query"] == "frames_per_second" and value <= 0:
            raise ContractError("フレームレートは正の数値が必要です。")
        if step["query"] == "animation_keys":
            names = [curve["curve"] for curve in value]
            if len(set(names)) != len(names):
                raise ContractError("取得曲線が重複しています。")
            for curve in value:
                times = curve["times"]
                if any(a >= b for a, b in zip(times, times[1:])):
                    raise ContractError("キーフレーム時刻は重複のない昇順が必要です。")
    return data


class CollectorExecutor:
    """One collection budget shared by all target nodes; no getattr/exec dispatch."""
    def __init__(self, cmds, plan):
        self.cmds = cmds
        self.plan = plan_checked(plan)
        self.deadline = time.monotonic() + MAX_SECONDS
        self.items = self.size = 0
        self.layers = None

    def _budget(self, items=0):
        from .contracts import ContractError
        self.items += items
        if self.items > MAX_ITEMS:
            raise ContractError(f"データ取得の件数上限（{MAX_ITEMS}件）を超えました。選択範囲を絞ってください。")
        if time.monotonic() > self.deadline:
            raise ContractError(f"データ取得の時間上限（{MAX_SECONDS}秒）を超えました。選択範囲を絞ってください。")

    def _query(self, target, step):
        from .contracts import ContractError
        cmds, query, attr = self.cmds, step["query"], step["attribute"]
        plug = target + "." + attr if attr else target
        if query in {"mesh_face_vertex_counts", "mesh_face_vertices", "mesh_points"}:
            if cmds.nodeType(target) != "mesh":
                raise ContractError("フェース・頂点データはメッシュだけから取得できます。")
            faces = cmds.polyEvaluate(target, face=True)
            vertices = cmds.polyEvaluate(target, vertex=True)
            if type(faces) is not int or type(vertices) is not int or min(faces, vertices) < 0:
                raise ContractError("メッシュの要素数を取得できません。")
            self._budget(faces + vertices)
            if getattr(cmds, "__name__", "").startswith("maya."):
                try:
                    from maya.api import OpenMaya
                    sel = OpenMaya.MSelectionList()
                    sel.add(target)
                    mesh_fn = OpenMaya.MFnMesh(sel.getDagPath(0))
                    if query == "mesh_points":
                        pts = mesh_fn.getPoints(OpenMaya.MSpace.kObject)
                        return [[float(p.x), float(p.y), float(p.z)] for p in pts]
                    counts, indices = mesh_fn.getVertices()
                    counts_list = [int(c) for c in counts]
                    if query == "mesh_face_vertex_counts":
                        return counts_list
                    self._budget(len(indices))
                    records = []
                    offset = 0
                    for count in counts_list:
                        records.append([int(i) for i in indices[offset:offset + count]])
                        offset += count
                    return records
                except Exception:
                    pass
            if query == "mesh_points":
                points = []
                for index in range(vertices):
                    self._budget()
                    points.append(list(cmds.pointPosition(f"{target}.vtx[{index}]", local=True)))
                return points
            records = []
            for index in range(faces):
                self._budget()
                info = cmds.polyInfo(f"{target}.f[{index}]", faceToVertex=True)
                if not info or len(info) != 1 or ":" not in info[0]:
                    raise ContractError("フェースの頂点情報が欠けています。")
                indices = [int(token) for token in info[0].split(":", 1)[1].split()]
                if len(indices) < 3 or any(i < 0 or i >= vertices for i in indices):
                    raise ContractError("フェースの頂点情報が不正です。")
                self._budget(len(indices))
                records.append(len(indices) if query == "mesh_face_vertex_counts" else indices)
            return records
        if query in {"history_nodes", "parent_paths", "child_paths", "user_attributes"}:
            if query == "history_nodes":
                values = cmds.listHistory(target) or []
            elif query == "user_attributes":
                values = cmds.listAttr(target, userDefined=True) or []
            else:
                values = cmds.listRelatives(target, fullPath=True, **{
                    "parent" if query == "parent_paths" else "children": True}) or []
            self._budget(len(values))
            return sorted(set(values))
        if query == "animation_keys":
            curves = set(cmds.keyframe(target, query=True, name=True,
                                      selected=False, shape=False) or [])
            # keyframe(name=True) alone can return just the preferred layer.
            # Resolve every layer for each target plug, without changing layer
            # selection or collecting curves from unrelated scene objects.
            if self.layers is None:
                self.layers = sorted(set(cmds.ls(type="animLayer") or []))
                if len(self.layers) > MAX_CURVES:
                    raise ContractError("アニメーションレイヤー数が取得上限を超えました。")
            if self.layers:
                attrs = cmds.listAttr(target, keyable=True) or []
                if len(attrs) > MAX_CURVES:
                    raise ContractError("アニメーション属性数が取得上限を超えました。")
                for attribute in attrs:
                    for layer in self.layers:
                        self._budget(1)
                        curve = cmds.animLayer(layer, query=True, findCurveForPlug=target + "." + attribute)
                        if curve:
                            curves.update([curve] if isinstance(curve, str) else curve)
                            if len(curves) > MAX_CURVES:
                                raise ContractError("アニメーション曲線が取得上限を超えました。")
            curves = sorted(curves)
            if len(curves) > MAX_CURVES:
                raise ContractError("アニメーション曲線が取得上限を超えました。")
            records = []
            for curve in curves:
                self._budget()
                if cmds.nodeType(curve) not in {"animCurveTA", "animCurveTL", "animCurveTT", "animCurveTU"}:
                    raise ContractError("時間を入力としないドリブンキーには対応していません。")
                count = cmds.keyframe(curve, query=True, keyframeCount=True, selected=False) or 0
                if type(count) is not int or not 0 <= count <= MAX_KEYS:
                    raise ContractError("キーフレーム数が取得上限を超えました。")
                self._budget(count)
                times = cmds.keyframe(curve, query=True, timeChange=True, selected=False) or []
                if len(times) != count:
                    raise ContractError("キーフレーム取得中にデータが変わりました。")
                records.append({"curve": curve, "times": sorted(times)})
            return records
        if query == "frames_per_second":
            unit = cmds.currentUnit(query=True, time=True)
            fps = {"hour": 1/3600, "min": 1/60, "sec": 1, "millisec": 1000,
                   "game": 15, "film": 24, "pal": 25, "ntsc": 30, "show": 48,
                   "palf": 50, "ntscf": 60, "29.97df": 29.97}.get(unit)
            if fps is None and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?fps", unit):
                fps = float(unit[:-3])
            if fps is None or not math.isfinite(fps) or fps <= 0:
                raise ContractError("未対応の時間単位です。")
            return fps
        if query == "attribute_exists":
            return cmds.attributeQuery(attr, node=target, exists=True)
        if query.startswith("attribute_"):
            if not cmds.attributeQuery(attr, node=target, exists=True):
                raise ContractError("必要な取得属性がありません: " + attr)
            return cmds.getAttr(plug)
        if query == "skin_weights":
            return self._collect_skin_weights(target)
        # The only remaining operations are fixed-direction connection reads.
        connections = sorted(set(cmds.listConnections(plug, source=query == "incoming_nodes",
                                destination=query == "outgoing_nodes", skipConversionNodes=False) or []))
        if len(connections) > MAX_CURVES:
            raise ContractError("接続数が取得上限を超えました。")
        self._budget(len(connections))
        return connections

    def _collect_skin_weights(self, target):
        from .contracts import ContractError
        cmds = self.cmds
        if cmds.nodeType(target) != "mesh":
            raise ContractError("スキンウェイトはメッシュだけから取得できます。")
        vertices = cmds.polyEvaluate(target, vertex=True)
        if type(vertices) is not int or vertices < 0:
            raise ContractError("メッシュの頂点数を取得できません。")
        self._budget(vertices)
        history = cmds.listHistory(target, pruneDagObjects=True) or []
        skin_clusters = sorted({node for node in history if cmds.nodeType(node) == "skinCluster"})
        if not skin_clusters:
            return {
                "has_skin": False, "skin_clusters": [], "vertex_count": vertices,
                "influences": [], "influence_counts": [], "weight_sums": [],
            }
        sc = skin_clusters[0]
        influences = list(cmds.skinCluster(sc, query=True, influence=True) or [])
        influence_counts, weight_sums = self._read_skin_weights(target, sc, vertices, len(influences))
        return {
            "has_skin": True,
            "skin_clusters": skin_clusters,
            "vertex_count": vertices,
            "influences": influences,
            "influence_counts": influence_counts,
            "weight_sums": weight_sums,
        }

    def _read_skin_weights(self, target, skin_cluster, vertices, influence_count):
        if getattr(self.cmds, "__name__", "").startswith("maya."):
            try:
                from maya.api import OpenMaya, OpenMayaAnim
                sel = OpenMaya.MSelectionList()
                sel.add(target)
                sel.add(skin_cluster)
                dag_path = sel.getDagPath(0)
                skin_fn = OpenMayaAnim.MFnSkinCluster(sel.getDependNode(1))
                comp = OpenMaya.MFnSingleIndexedComponent().create(OpenMaya.MFn.kMeshVertComponent)
                OpenMaya.MFnSingleIndexedComponent(comp).setCompleteData(vertices)
                weights, num_inf = skin_fn.getWeights(dag_path, comp)
                influence_counts = []
                weight_sums = []
                stride = int(num_inf)
                for idx in range(vertices):
                    self._budget()
                    row = weights[idx * stride:(idx + 1) * stride]
                    influence_counts.append(sum(1 for w in row if w > 0.0))
                    weight_sums.append(float(sum(row)))
                return influence_counts, weight_sums
            except Exception:
                pass
        influence_counts = []
        weight_sums = []
        for idx in range(vertices):
            self._budget(max(1, influence_count))
            row = self.cmds.skinPercent(skin_cluster, f"{target}.vtx[{idx}]", query=True, value=True) or []
            influence_counts.append(sum(1 for w in row if w > 0.0))
            weight_sums.append(float(sum(row)))
        return influence_counts, weight_sums

    def collect(self, target):
        from .contracts import ContractError
        self._budget(1)
        try:
            result, cache = {}, {}
            for step in self.plan["steps"]:
                self._budget()
                key = (step["query"], step["attribute"])
                if key not in cache:
                    cache[key] = self._query(target, step)
                result[step["field"]] = cache[key]
            record_checked(result, self.plan)
            self.size += len(json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8"))
            if self.size > MAX_BYTES:
                raise ContractError("取得データのサイズ上限を超えました。")
            self._budget()
            return result
        except ContractError:
            raise
        except Exception as error:
            raise ContractError("取得プランの実行に失敗しました。欠損値を正常扱いせず停止します。") from error


def summary(plan):
    labels = {"mesh_face_vertex_counts": "フェースごとの頂点数", "mesh_face_vertices": "フェースの頂点構成",
              "mesh_points": "頂点の座標", "history_nodes": "履歴ノード", "parent_paths": "親の階層",
              "child_paths": "子の階層", "user_attributes": "追加された属性",
              "animation_keys": "曲線ごとのキーフレーム時刻", "frames_per_second": "フレームレート",
              "attribute_number": "数値属性", "attribute_text": "文字属性", "attribute_bool": "真偽属性",
              "attribute_exists": "属性の有無", "incoming_nodes": "入力接続", "outgoing_nodes": "出力接続",
              "skin_weights": "スキンウェイト（影響ジョイント数と合計値）"}
    return "追加で読み取る情報: " + "、".join(labels[s["query"]] + ("（" + s["attribute"] + "）" if s["attribute"] else "")
                                              for s in plan_checked(plan)["steps"])
