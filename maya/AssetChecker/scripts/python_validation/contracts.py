"""Versioned, locally enforced JSON and restricted-Python contracts."""
from __future__ import annotations

import ast
from copy import deepcopy
import hashlib
import json
import math
import re
from .collectors import PLAN_SCHEMA
from .collector_source import SCHEMA as SOURCE_SCHEMA

VERSION = "snapshot-python-2"
MAX_PACKAGE = 1024 * 1024
CAPABILITIES = {
    "nodes": "nodes: id (n0...), uuid, name, path, type. Only target nodes are records. type is the Maya nodeType: 'mesh' for mesh_shape targets, 'transform' or 'joint' otherwise. It is never the target name 'mesh_shape', so do not compare type with it. Shapes are not records when target is transform.",
    "hierarchy": "Each node also has parent_path, parent_name and immediate child_paths.",
    "mesh_summary": "mesh_shape target only. Integer vertex_count, face_count and triangle_count.",
    "materials": "mesh_shape target only. Per-node materials: [{shading_engine, material_node, material_type, signature}]. signature is a deterministic read-only summary of the connected surface shader's user-visible scalar/string/color attributes, excluding names and unsupported/connected values. Use signature to detect equivalent-looking material definitions backed by different Material Nodes.",
    "collector": "AI-designed collector_plan OR collector_source (restricted collect(read) Python with typed output and synthetic tests). Source can use collector_queries AND raw read commands in collector_python_api, allowing new extraction algorithms without a dedicated query. Per-target data in node.collected. Supported on transform/joint/mesh_shape targets. Maya objects are never exposed to generated code.",
}


class ContractError(ValueError):
    pass


def obj(**properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def text(limit=2000):
    return {"type": "string", "maxLength": limit}


def enum(*values):
    return {"type": "string", "enum": list(values)}


def array(item, minimum=0, maximum=100):
    return {"type": "array", "items": item, "minItems": minimum, "maxItems": maximum}


RULE = obj(id=text(32), condition=text(), severity=enum("warning", "fail"))
SPEC = obj(name=text(100), scope=enum("scene", "selection"),
           target=enum("mesh_shape", "transform", "joint"),
           requirements=array(enum(*CAPABILITIES), 1, len(CAPABILITIES)),
           rules=array(RULE, 1, 20), exceptions=text(), assumptions=text())
SPEC["properties"]["name"]["minLength"] = 1
SPEC["properties"]["requirements"]["contains"] = enum("nodes")
EXTREMA = obj(operation=enum("maximum", "minimum"), metric=enum("triangle_count", "face_count", "vertex_count"),
              ties=enum("all", "first"), exclude_names=array(text(512), maximum=30))
SPEC["properties"]["logic"] = EXTREMA  # Optional; legacy specs and fingerprints are unchanged.
SPEC["properties"]["collector_plan"] = dict(deepcopy(PLAN_SCHEMA), type=["object", "null"])
SPEC["properties"]["collector_source"] = dict(deepcopy(SOURCE_SCHEMA), type=["object", "null"])
PLAN = obj(status=enum("ready", "needs_clarification", "unsupported"),
           spec=SPEC, questions=array(text(), maximum=3), reason=text())
# Preserve the legacy planner shape; typed operations use RequirementPlanner.
PLAN["properties"]["spec"] = deepcopy(SPEC)
PLAN["properties"]["spec"]["properties"].pop("logic")
NODE = obj(id=text(64), uuid=text(100), name=text(512), path=text(2000), type=text(100))
NODE["properties"].update(parent_path=text(), parent_name=text(512), child_paths=array(text(), maximum=10000),
                          vertex_count={"type": "integer", "minimum": 0},
                          face_count={"type": "integer", "minimum": 0},
                          triangle_count={"type": "integer", "minimum": 0},
                          materials=array(obj(shading_engine=text(512), material_node=text(512),
                                              material_type=text(100), signature=text(8192)), maximum=128))
SNAPSHOT = obj(version=enum(VERSION), nodes=array(NODE, maximum=10000))
ISSUE = obj(target_ids=array(text(64), 1, 1000), rule_id=text(32), severity=enum("warning", "fail"), message=text())
RESULT = obj(issues=array(ISSUE, maximum=10000))
TEST = obj(name=text(100), snapshot=SNAPSHOT, expected=array(obj(target_ids=array(text(64), 1, 1000),
           rule_id=text(32), severity=enum("warning", "fail")), maximum=10000))
GENERATED = obj(code=text(65536), tests=array(TEST, 0, 8))


def validate(value, schema, label="JSON"):
    kind = schema["type"]
    if isinstance(kind, list):
        # Preserve the field-level reason inside nullable objects instead of
        # replacing a useful contract violation with a generic type error.
        if "object" in kind and type(value) is dict:
            return validate(value, dict(schema, type="object"), label)
        for candidate in kind:
            try:
                validate(value, dict(schema, type=candidate), label)
                return value
            except ContractError:
                pass
        raise ContractError(f"{label}: 値の型または条件が不正です。")
    if "const" in schema and value != schema["const"]:
        raise ContractError(f"{label}: 固定値と一致しません。")
    if "enum" in schema and value not in schema["enum"]:
        raise ContractError(f"{label}: 未対応の値です。")
    if kind == "object":
        if type(value) is not dict:
            raise ContractError(f"{label}: objectが必要です。")
        extra = sorted(set(value) - set(schema["properties"]))
        missing = sorted(set(schema["required"]) - set(value))
        if extra or missing:
            details = []
            if missing:
                details.append("不足=" + ",".join(missing))
            if extra:
                details.append("未対応=" + ",".join(extra))
            raise ContractError(f"{label}: フィールドが不足または未対応です（{' / '.join(details)}）。")
        for key, item in value.items():
            validate(item, schema["properties"][key], label + "." + key)
    elif kind == "array":
        if type(value) is not list or not schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", 10000):
            raise ContractError(f"{label}: 配列の型または長さが不正です。")
        for item in value:
            validate(item, schema["items"], label + "[]")
        if "contains" in schema:
            for item in value:
                try:
                    validate(item, schema["contains"], label + "[]")
                    break
                except ContractError:
                    continue
            else:
                raise ContractError(f"{label}: 必須の要素がありません（{schema['contains'].get('enum', [])}）。")
    elif kind == "string":
        if type(value) is not str or not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", 65536):
            raise ContractError(f"{label}: 文字列が不正です。")
        if "enum" in schema and value not in schema["enum"]:
            raise ContractError(f"{label}: 未対応の値です。")
    elif kind == "integer":
        if type(value) is not int or not schema.get("minimum", 0) <= value <= schema.get("maximum", math.inf):
            raise ContractError(f"{label}: 整数が不正です。")
    elif kind == "number":
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ContractError(f"{label}: 有限の数値が必要です。")
    elif kind == "boolean":
        if type(value) is not bool:
            raise ContractError(f"{label}: 真偽値が必要です。")
    elif kind == "null":
        if value is not None:
            raise ContractError(f"{label}: nullが必要です。")
    return value


def spec_checked(value, allow_extended=True):
    if isinstance(value, dict):
        if isinstance(value.get("name"), str) and not value["name"].strip():
            raise ContractError("名前が空です。")
        if isinstance(value.get("requirements"), list) and "nodes" not in value["requirements"]:
            raise ContractError("requirementsにnodesがありません。")
    validate(value, SPEC)
    value = deepcopy(value)
    for key in ("collector_plan", "collector_source"):
        if value.get(key) is None:
            value.pop(key, None)
    if len(set(value["requirements"])) != len(value["requirements"]):
        raise ContractError("要求Capabilityが重複しています。")
    collection = [key for key in ("collector_plan", "collector_source") if key in value]
    if len(collection) > 1 or ("collector" in value["requirements"]) != bool(collection):
        raise ContractError("collectorと、取得プランまたは取得Pythonのどちらか1つを指定してください。")
    if "collector_plan" in value:
        from .collectors import plan_checked
        value["collector_plan"] = plan_checked(value["collector_plan"])
        if any(step["query"].startswith("mesh_") for step in value["collector_plan"]["steps"]) and value["target"] != "mesh_shape":
            raise ContractError("フェース・頂点の取得対象はmesh_shapeにしてください。")
    if "collector_source" in value:
        from .collector_source import source_checked
        value["collector_source"] = source_checked(value["collector_source"], allow_extended=allow_extended)
    if any(cap in value["requirements"] for cap in ("mesh_summary", "materials")) and value["target"] != "mesh_shape":
        raise ContractError("mesh_summary / materialsはmesh_shape対象だけに対応しています。")
    ids = [r["id"] for r in value["rules"]]
    if len(set(ids)) != len(ids) or any(not re.fullmatch(r"R[1-9][0-9]{0,2}", i) for i in ids):
        raise ContractError("rule_idは重複のないR1、R2…で指定してください。")
    if any(not r["condition"].strip() for r in value["rules"]):
        raise ContractError("問題となる条件が空です。")
    if "logic" in value and (value["target"] != "mesh_shape" or set(value["requirements"]) != {"nodes", "mesh_summary"} or len(value["rules"]) != 1):
        raise ContractError("最大値・最小値の検出はメッシュ計測と単一条件のみ対応しています。")
    return deepcopy(value)


BUILTINS = {"len", "range", "enumerate", "zip", "min", "max", "sum", "abs", "round", "sorted",
            "reversed", "all", "any", "int", "float", "str", "bool", "list", "dict", "set", "tuple",
            "isinstance", "divmod"}
METHODS = {"get", "items", "keys", "values", "setdefault", "append", "extend", "add", "update",
           "startswith", "endswith", "split", "rsplit", "strip", "lstrip", "rstrip", "replace",
           "lower", "upper", "casefold", "isdigit", "join", "count", "index", "copy",
           "pop", "insert", "remove", "clear", "reverse", "sort", "discard",
           "find", "rfind", "isalpha", "isalnum", "isspace", "isnumeric", "islower", "isupper",
           "partition", "rpartition", "splitlines", "removeprefix", "removesuffix",
           "union", "intersection", "difference", "symmetric_difference",
           "issubset", "issuperset", "isdisjoint"}
ALLOWED_AST = {"Module", "FunctionDef", "arguments", "arg", "Return", "Assign", "AugAssign", "Expr",
               "For", "If", "While", "Break", "Continue", "Pass", "Name", "Load", "Store", "Constant",
               "List", "Tuple", "Dict", "Set", "Subscript", "Slice", "BinOp", "UnaryOp", "BoolOp",
               "Compare", "IfExp", "Call", "keyword", "Attribute", "ListComp", "SetComp", "DictComp",
               "GeneratorExp", "comprehension", "JoinedStr", "FormattedValue",
               "Add", "Sub", "Mult", "Div", "FloorDiv", "Mod", "Pow", "USub", "UAdd", "Not",
               "And", "Or", "Eq", "NotEq", "Lt", "LtE", "Gt", "GtE", "In", "NotIn", "Is", "IsNot"}


def _call_label(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Constant):
        return type(node.value).__name__
    if isinstance(node, ast.Attribute):
        return f"{_call_label(node.value)}.{node.attr}"
    return type(node).__name__


# Check target names that look like node types but never appear in node.type.
TARGET_ONLY_TYPES = {"mesh_shape", "mesh_transform"}


def _compares_target_name(node):
    values = []
    for operand in [node.left, *node.comparators]:
        values += operand.elts if isinstance(operand, (ast.List, ast.Tuple, ast.Set)) else [operand]
    return any(isinstance(item, ast.Constant) and isinstance(item.value, str)
               and item.value in TARGET_ONLY_TYPES for item in values)


def check_code(code):
    if type(code) is not str or len(code.encode("utf-8")) > 65536:
        raise ContractError("Pythonコードは64 KiB以内で指定してください。")
    try:
        tree = ast.parse(code)
    except (SyntaxError, RecursionError) as exc:
        raise ContractError("Pythonの構文が不正です。") from exc
    if len(tree.body) != 1 or not isinstance(tree.body[0], ast.FunctionDef):
        raise ContractError("validate(snapshot, params)関数だけを定義してください。")
    function = tree.body[0]
    if (function.name != "validate" or [a.arg for a in function.args.args] != ["snapshot", "params"]
            or function.decorator_list or function.returns or function.args.defaults
            or function.args.kwonlyargs or function.args.posonlyargs or function.args.vararg or function.args.kwarg):
        raise ContractError("関数の契約はvalidate(snapshot, params)です。")
    for node in ast.walk(tree):
        line = getattr(node, "lineno", None)
        loc = f"行{line}: " if line else ""
        if type(node).__name__ not in ALLOWED_AST:
            raise ContractError(f"未対応のPython構文（{loc}{type(node).__name__}）")
        if isinstance(node, ast.Compare) and _compares_target_name(node):
            raise ContractError(f"node.typeは'mesh_shape'になりません（{loc}Meshは'mesh'）。この比較では対象が一件も検査されません。")
        if isinstance(node, ast.FunctionDef) and node is not function:
            raise ContractError(f"入れ子関数は未対応です（{loc}'{node.name}'）。validate(snapshot, params)内に直接記述してください。")
        if isinstance(node, ast.Name) and ((node.id.startswith("_") and node.id != "_") or node.id in {"eval", "exec", "open", "compile", "getattr", "globals", "locals"}):
            raise ContractError(f"動的実行・ファイル操作・内部属性は使用できません（{loc}'{node.id}'）。")
        if isinstance(node, ast.Attribute) and node.attr not in METHODS:
            raise ContractError(f"未対応のメソッド・属性です（{loc}'.{node.attr}'）。")
        if isinstance(node, ast.Call):
            if not ((isinstance(node.func, ast.Name) and node.func.id in BUILTINS)
                    or (isinstance(node.func, ast.Attribute) and node.func.attr in METHODS)):
                label = _call_label(node.func)
                raise ContractError(f"許可されていない関数呼び出しです（{loc}'{label}'）。使用可能な組み込み関数: {', '.join(sorted(BUILTINS))}")
        if isinstance(node, ast.Constant) and isinstance(node.value, float) and not math.isfinite(node.value):
            raise ContractError("非有限数は使用できません。")
    return code


def snapshot_schema(spec):
    """Compile a strict record schema from the approved, versioned plan."""
    spec = spec_checked(spec)
    schema = deepcopy(SNAPSHOT)
    node = schema["properties"]["nodes"]["items"]
    required = set(NODE["required"])
    if "hierarchy" in spec["requirements"]:
        required |= {"parent_path", "parent_name", "child_paths"}
    if "mesh_summary" in spec["requirements"]:
        required |= {"vertex_count", "face_count", "triangle_count"}
    if "materials" in spec["requirements"]:
        required.add("materials")
    if "collector_plan" in spec:
        from .collectors import record_schema
        node["properties"]["collected"] = record_schema(spec["collector_plan"])
        required.add("collected")
    if "collector_source" in spec:
        from .collector_source import output_schema
        node["properties"]["collected"] = output_schema(spec["collector_source"])
        required.add("collected")
    node["required"] = sorted(required)
    node["properties"] = {key: value for key, value in node["properties"].items() if key in required}
    return schema


def generated_schema(spec):
    schema = deepcopy(GENERATED)
    schema["properties"]["tests"]["items"]["properties"]["snapshot"] = snapshot_schema(spec)
    return schema


def snapshot_checked(snapshot, spec):
    validate(snapshot, snapshot_schema(spec))
    ids = [n["id"] for n in snapshot["nodes"]]
    if len(ids) != len(set(ids)):
        raise ContractError("SnapshotのIDが重複しています。")
    required = set(NODE["required"])
    if "hierarchy" in spec["requirements"]:
        required |= {"parent_path", "parent_name", "child_paths"}
    if "mesh_summary" in spec["requirements"]:
        required |= {"vertex_count", "face_count", "triangle_count"}
    if "materials" in spec["requirements"]:
        required |= {"materials"}
    if "collector" in spec["requirements"]:
        required |= {"collected"}
    for node in snapshot["nodes"]:
        if set(node) != required:
            raise ContractError("Snapshotのデータが要求Capabilityと一致しません。")
        if "collector" in spec["requirements"]:
            if "collector_plan" in spec:
                from .collectors import record_checked
                record_checked(node["collected"], spec["collector_plan"])
            else:
                from .collector_source import output_schema
                validate(node["collected"], output_schema(spec["collector_source"]), "取得結果")
    if len(json.dumps(snapshot, ensure_ascii=False).encode("utf-8")) > 16 * 1024 * 1024:
        raise ContractError("Snapshotが16 MiBを超えました。対象を絞ってください。")
    return snapshot


def result_checked(result, snapshot, spec):
    validate(result, RESULT)
    ids = {n["id"] for n in snapshot["nodes"]}
    rules = {r["id"]: r["severity"] for r in spec["rules"]}
    for issue in result["issues"]:
        if not set(issue["target_ids"]) <= ids or rules.get(issue["rule_id"]) != issue["severity"]:
            raise ContractError("結果の対象ID・rule_id・severityが不正です。")
        if not issue["message"].strip():
            raise ContractError("問題の説明が空です。")
    return result


def generated_checked(generated, spec):
    validate(generated, generated_schema(spec))
    check_code(generated["code"])
    if "logic" in spec:
        from .templates import extrema_code
        if generated["code"] != extrema_code(spec):
            raise ContractError("確定条件の定義済み処理からコードが変更されています。条件を修正して再生成してください。")
    for test in generated["tests"]:
        snapshot_checked(test["snapshot"], spec)
        if any(node["type"] in TARGET_ONLY_TYPES for node in test["snapshot"]["nodes"]):
            raise ContractError("合成試験のnode.typeはMayaのnodeTypeにしてください（Meshは'mesh'）。")
        result_checked({"issues": [dict(issue, message="test") for issue in test["expected"]]}, test["snapshot"], spec)
    if len(json.dumps(generated).encode()) > MAX_PACKAGE:
        raise ContractError("生成Packageがサイズ上限を超えました。")
    return deepcopy(generated)


def fingerprint(spec, generated):
    value = {"version": VERSION, "spec": spec, "generated": generated}
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
