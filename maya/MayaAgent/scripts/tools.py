"""Host-owned tool catalogue. Model arguments never determine permissions."""
from __future__ import annotations

from dataclasses import dataclass
import math
from .protocol import SafetyError


def field(kind, **kwargs):
    return dict(type=kind, **kwargs)


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    risk: str
    properties: dict
    required: tuple = ()

    def public(self):
        return dict(name=self.name, description=self.description, risk=self.risk,
                    parameters=dict(type="object", properties=self.properties,
                                    required=list(self.required), additionalProperties=False))

    def validate(self, args):
        if not isinstance(args, dict) or set(args) - set(self.properties):
            raise SafetyError("未定義のTool引数です")
        if set(self.required) - set(args):
            raise SafetyError("必須引数がありません: " + ", ".join(set(self.required) - set(args)))
        for name, value in args.items():
            schema = self.properties[name]
            kind = schema["type"]
            valid = {"string": isinstance(value, str), "integer": type(value) is int,
                     "number": type(value) in (int, float), "boolean": type(value) is bool,
                     "array": isinstance(value, list), "object": isinstance(value, dict)}
            if not valid.get(kind, False):
                raise SafetyError("引数の型が不正です: " + name)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                if not math.isfinite(value) or value < schema.get("minimum", -1e12) or value > schema.get("maximum", 1e12):
                    raise SafetyError("数値が範囲外です: " + name)
            if isinstance(value, str) and (len(value) > schema.get("maxLength", 1024) or "\x00" in value):
                raise SafetyError("文字列が長すぎるか不正です: " + name)
            if isinstance(value, list) and len(value) > schema.get("maxItems", 100):
                raise SafetyError("配列が長すぎます: " + name)
            if "enum" in schema and value not in schema["enum"]:
                raise SafetyError("未対応の値です: " + name)
        return args


def checks_schema():
    def item(properties):
        return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}
    return {"type": "array", "maxItems": 30, "items": {"anyOf": [
        item({"kind": {"const": "exists"}, "node": {"type": "string"}, "value": {"type": "boolean"}}),
        item({"kind": {"const": "attribute"}, "plug": {"type": "string"}, "value": {"type": "number"}}),
        item({"kind": {"const": "connection"}, "source": {"type": "string"},
              "destination": {"type": "string"}, "value": {"type": "boolean"}}),
    ]}}


def validate_checks(checks):
    if not isinstance(checks, list) or len(checks) > 30:
        raise SafetyError("検証条件は30個以下の配列にしてください")
    fields = {"exists": {"kind", "node", "value"}, "attribute": {"kind", "plug", "value"},
              "connection": {"kind", "source", "destination", "value"}}
    for check in checks:
        if not isinstance(check, dict) or check.get("kind") not in fields or set(check) != fields[check["kind"]]:
            raise SafetyError("checks: exists(node,value:bool) / attribute(plug,value:number) / connection(source,destination,value:bool)")
        if check["kind"] == "attribute":
            if type(check["value"]) not in (int, float) or not math.isfinite(check["value"]):
                raise SafetyError("attribute検証値は有限の数値にしてください")
        elif type(check["value"]) is not bool:
            raise SafetyError("検証値にはboolが必要です")
        for key in set(check) - {"kind", "value"}:
            if not isinstance(check[key], str) or not check[key] or len(check[key]) > 1024:
                raise SafetyError("検証対象は明示的な名前で指定してください")
            if any(char in check[key] for char in "*?"):
                raise SafetyError("検証対象にワイルドカードは使えません")


S = field("string")
PAGE = {"offset": field("integer", minimum=0, maximum=1000000),
        "limit": field("integer", minimum=1, maximum=100)}
TOOLS = [
    Tool("scene", "Current Maya version, scene name, units, frame; no scene dump.", "read", {}),
    Tool("selection", "Selected nodes/components, paginated.", "read", PAGE),
    Tool("find_nodes", "Find nodes using a glob pattern and optional Maya type.", "read",
         dict(PAGE, pattern=S, node_type=S)),
    Tool("inspect_node", "Type, UUID, parents, children, shapes, locks and reference state.", "read", {"node": S}, ("node",)),
    Tool("hierarchy", "Direct parents/children (walk with repeated calls).", "read", dict(PAGE, node=S), ("node",)),
    Tool("attributes", "Attribute names (keyable by default), paginated; inspect values separately.", "read",
         dict(PAGE, node=S, keyable=field("boolean")), ("node",)),
    Tool("get_attribute", "Read a bounded scalar/vector/string attribute and lock/connections.", "read", {"plug": S}, ("plug",)),
    Tool("connections", "Incoming/outgoing plug pairs for a node or plug.", "read",
         dict(PAGE, target=S, direction=field("string", enum=["incoming", "outgoing"])), ("target",)),
    Tool("history", "Bounded upstream history for rig/deformer diagnosis.", "read", dict(PAGE, node=S), ("node",)),
    Tool("animation", "Key count, times and values for a plug in a bounded frame interval (<=100 keys).", "read",
         {"plug": S, "start": field("number"), "end": field("number")}, ("plug", "start", "end")),
    Tool("mesh", "Mesh vertex/edge/face counts and world bounds; no full geometry transfer.", "read", {"node": S}, ("node",)),
    Tool("errors", "Warnings/errors captured since this UI opened (not past Script Editor history).", "read", PAGE),
    Tool("select", "Replace selection with up to 100 explicit objects/components.", "edit", {"nodes": field("array", items={"type": "string"})}, ("nodes",)),
    Tool("create_primitive", "Create a bounded polygon primitive or empty group, without replacing objects.", "edit",
         {"kind": field("string", enum=["cube", "sphere", "plane", "cylinder", "group"]), "name": S}, ("kind", "name")),
    Tool("set_attribute", "Set one unlocked unconnected numeric scalar. expected must match the observed value.", "edit",
         {"plug": S, "value": field("number"), "expected": field("number")}, ("plug", "value", "expected")),
    Tool("connect", "Connect explicit plugs only when destination has no input; requires confirmation.", "confirm",
         {"source": S, "destination": S}, ("source", "destination")),
    Tool("disconnect", "Disconnect an existing explicit pair; requires confirmation.", "confirm",
         {"source": S, "destination": S}, ("source", "destination")),
    Tool("check_conditions", "Measure explicit exists/attribute/connection success criteria from the current scene.", "read",
         {"checks": checks_schema()}, ("checks",)),
    Tool("verify_changes", "Re-read ALL host-tracked postconditions from prior edits. Mandatory after edits.", "read", {}),
    Tool("execute_python", "UNSANDBOXED trusted script; disabled by default, exact code approval every call. Set result.", "code",
         {"code": field("string", maxLength=12000), "checks": checks_schema()}, ("code", "checks")),
    Tool("execute_mel", "UNSANDBOXED MEL; disabled by default, exact code approval every call.", "code",
         {"code": field("string", maxLength=12000), "checks": checks_schema()}, ("code", "checks")),
]
REGISTRY = {tool.name: tool for tool in TOOLS}


class Policy:
    def __init__(self, allow_edits=True, allow_code=False):
        self.allow_edits = allow_edits
        self.allow_code = allow_code

    def authorize(self, tool, args, approve):
        tool.validate(args)
        if tool.risk not in ("read", "edit", "confirm", "code"):
            raise SafetyError("未定義のRiskは実行できません")
        if tool.risk != "read" and not self.allow_edits:
            raise SafetyError("読み取り専用モードです")
        if tool.risk == "code" and not self.allow_code:
            raise SafetyError("Python/MEL実行は無効です。型付きToolを使用してください")
        if tool.risk in ("confirm", "code") and not approve(tool, args):
            raise SafetyError("ユーザーがこの操作を拒否しました。再要求しないでください")
