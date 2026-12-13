"""Generated collection Python interpreted over JSON values and a read-only facade.

This is deliberately not arbitrary Maya Python: no exec, eval, import, bytecode,
Maya objects or callable values cross the interpreter boundary.
"""
from __future__ import annotations

import ast
from copy import deepcopy
import json
import math
import operator
import re

from .collectors import (CollectorExecutor, OUTPUTS, PLAN_VERSION, MAX_ITEMS,
                         MAX_BYTES, plan_checked, record_checked)
from .read_facade import COMMANDS, request_checked as api_checked, json_value

VERSION = "collector-python-1"
EXTENDED_VERSION = "collector-python-2"
MAX_OPERATIONS = 100000
TYPES = {
    "integer": {"type": "integer", "minimum": -(2 ** 63), "maximum": 2 ** 63 - 1}, "number": {"type": "number"},
    "string": {"type": "string", "maxLength": 65536}, "boolean": {"type": "boolean"},
}
for _name in ("integer", "number", "string"):
    TYPES[_name + "_list"] = {"type": "array", "items": deepcopy(TYPES[_name]), "maxItems": MAX_ITEMS}
    TYPES[_name + "_rows"] = {"type": "array", "items": deepcopy(TYPES[_name + "_list"]), "maxItems": MAX_ITEMS}


def _obj(**fields):
    return {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}


def _array(item, minimum, maximum):
    return {"type": "array", "items": item, "minItems": minimum, "maxItems": maximum}


_text = {"type": "string", "maxLength": 2000, "minLength": 1}
READ = _obj(query={"type": "string", "enum": [*OUTPUTS, *COMMANDS]},
            attribute={"type": "string", "maxLength": 128},
            value_json={"type": "string", "maxLength": 65536})
READ["properties"]["flags_json"] = {"type": "string", "maxLength": 2000}
READ["properties"]["node"] = {"type": "string", "maxLength": 512}
SCHEMA = _obj(version={"type": "string", "enum": [VERSION, EXTENDED_VERSION]}, description=_text,
    code={"type": "string", "maxLength": 16384},
    fields=_array(_obj(name={"type": "string", "maxLength": 64}, label=_text,
                      type={"type": "string", "enum": list(TYPES)}), 1, 16),
    tests=_array(_obj(name=_text, reads=_array(READ, 1, 16),
        expected_json={"type": "string", "maxLength": 65536}), 0, 6))

INSTRUCTION = """
collector_queries（固定query）で必要データを取得できる場合は、必ずcollector_planを使い、collector_sourceは使いません（collector_source=null）。
固定queryの組合せだけでは取得できないMayaコマンド呼び出し（collector_python_api）が必要な場合のみ、collector_sourceを設計してください。
判定・比較・グループ化などの複雑なロジックは後段の判定Python（validate）が行うため、collect(read)はデータ取得と最小限の整形だけに留めてください。
collector_planとcollector_sourceは同時に使わず、requirementsにはnodesとcollectorを含めます。
collector_sourceはversion='collector-python-1', description=日本語の取得内容,
code=def collect(read): の関数1個、fields=[{name,label,type}], tests=2〜6件。
read(query, attribute='', flags=None, node='')はcollector_queriesおよびcollector_python_apiの読み取り専用APIです。
nodeを省略または''にすると現在の対象ノードを読み取ります。listHistory・listConnections・maya.ls等で得た関連ノード（skinCluster・マテリアル・file・コンストレイント等）をnode=に指定して連鎖的に読み取ることができます。
専用queryにない取得はcollector_python_apiのMaya読み取りコマンドを使用できます。
例: read('maya.polyInfo', flags={'faceNormals': True})、read('maya.getAttr', attribute='translate')、read('maya.getAttr', attribute='fileTextureName', node=file_node)。
flagsはカタログの長いフラグ名・型だけに限定され、query=Trueはホストが固定します。短縮フラグや変更操作は使えません。
取得コードで使える関数・メソッドはpayloadのcollector_python_runtime（builtins/methods）に限定されます。
代入、for、if、内包表記、f文字列、べき乗(**)、return、isinstance(値, 型)に対応します。
import、math/re/cmds/mayaの直接呼び出し、str.format、type()、while、lambda、try/except、再帰、関数定義の入れ子、ファイル・通信操作は使えません。平方根は ** 0.5 を使ってください。
返却dictのキーはfieldsのnameに完全一致。typeはinteger/number/string/booleanとinteger_list/number_list/string_listおよびinteger_rows/number_rows/string_rows。
各testは{name, reads:[{query,attribute,value_json:架空のAPI結果のJSON文字列,flags_json:使用flagsのJSON文字列（省略時は{}）,node:使用node（省略時は""）}], expected_json:期待する返却dictのJSON文字列}。
readsはcodeが実際に呼ぶread()と過不足なく一致させ、正常・境界・問題例で異なる入力を最低2種類試験します。未使用ならcollector_source=null。
例: def collect(read):\n    pos = read('maya.xform', flags={'translation': True, 'worldSpace': True})\n    return {'tx': float(pos[0]) if isinstance(pos, list) and len(pos) >= 1 else 0.0}
未知のAPIを発明しません。不足がAPIの未対応なら、その読み取り操作を日本語で説明しunsupportedにします。
"""

EXTENDED_INSTRUCTION = """
【拡張読み取りモードが有効です（collector_source version='collector-python-2'）】
厳格ホワイトリストにない読み取り処理も、安全に自作して実行できます。
def collect(read): の中では read() に加えて以下の読み取り専用オブジェクトがそのまま使えます:
- target: 現在の対象ノード名文字列（例: cmds.getAttr(f"{target}.translate")）
- cmds: 読み取り専用 Maya cmds プロキシ（delete/setAttr/保存/edit=True等は自動拒否。ls, getAttr, listHistory, listConnections, skinCluster, skinPercent, workspace(query=True, rootDirectory=True), file(query=True, ...), polyEvaluate 等の読み取りコマンドを自由に使用可能）
- os_path: ファイル/パス検査（exists, isfile, isdir, isabs, normpath, abspath, dirname, basename, splitext, join, getsize, expand）
- image_size(path): 画像ファイルの [width, height] を取得（読めない場合は None）
- glob_files(pattern): パターンに一致するファイルパス一覧を取得
- math, re: 標準の数学・正規表現モジュール（例: math.sqrt, re.search）
read() に渡せる query は collector_queries と collector_python_api にある項目だけです。架空の read() 名を作らず、それ以外の読み取りには cmds を直接呼び出してください。
拡張読み取りモードでは、読み取りAPI不足を理由に unsupported を返さず、上記の cmds / os_path / image_size 等を使って collector_source(version='collector-python-2', tests=[]) を設計してください（testsは空配列[]で構いません）。
"""


def _error(message):
    from .contracts import ContractError
    return ContractError("データ取得処理: " + message)


def output_schema(source):
    return _obj(**{field["name"]: deepcopy(TYPES[field["type"]]) for field in source["fields"]})


def _json(text):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise _error("試験データのキーが重複しています。")
            result[key] = value
        return result
    def constant(_):
        raise _error("数値が不正です。")
    try:
        return json.loads(text, object_pairs_hook=pairs, parse_constant=constant)
    except (ValueError, RecursionError) as error:
        raise _error("試験データは正しいJSONにしてください。") from error


def _safe_pow(left, right):
    if type(left) not in (int, float) or type(right) not in (int, float):
        raise _error("べき乗は数値のみ対応しています。")
    if not (math.isfinite(left) and math.isfinite(right)) or abs(right) > 100:
        raise _error("べき乗の指数が大きすぎるか、有限値ではありません。")
    if left < 0 and type(right) is float and not right.is_integer():
        raise _error("負の数の非整数べき乗は使用できません。")
    if left == 0 and right < 0:
        raise _error("0の負のべき乗は計算できません。")
    try:
        result = left ** right
    except (OverflowError, ValueError, ZeroDivisionError) as error:
        raise _error("べき乗の計算結果が不正です。") from error
    if isinstance(result, complex):
        raise _error("複素数は扱えません。")
    return result


_TYPE_NAMES = {
    "int": int, "float": float, "str": str, "bool": bool,
    "list": list, "dict": dict, "set": set, "tuple": tuple,
}
BUILTINS = {name: value for name, value in dict(len=len, range=range, enumerate=enumerate, zip=zip,
    min=min, max=max, sum=sum, abs=abs, round=round, sorted=sorted, all=all, any=any, int=int,
    float=float, str=str, bool=bool, list=list, dict=dict, set=set, tuple=tuple, reversed=reversed,
    divmod=divmod, pow=_safe_pow, isinstance=isinstance).items()}
METHODS = {
    list: {"append", "extend", "count", "index", "copy", "pop", "insert", "remove", "clear", "reverse", "sort"},
    dict: {"get", "items", "keys", "values", "setdefault", "update", "copy", "pop", "clear"},
    str: {"startswith", "endswith", "split", "rsplit", "strip", "lstrip", "rstrip", "replace",
          "lower", "upper", "casefold", "isdigit", "join", "count", "index",
          "find", "rfind", "isalpha", "isalnum", "isspace", "isnumeric", "islower", "isupper",
          "partition", "rpartition", "splitlines", "removeprefix", "removesuffix"},
    set: {"add", "update", "copy", "discard", "remove", "pop", "clear",
          "union", "intersection", "difference", "symmetric_difference",
          "issubset", "issuperset", "isdisjoint"},
}
ALL_METHOD_NAMES = set().union(*METHODS.values())
BINOPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
          ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
          ast.Pow: _safe_pow}
COMPARE = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
           ast.Gt: operator.gt, ast.GtE: operator.ge, ast.In: lambda a, b: a in b,
           ast.NotIn: lambda a, b: a not in b, ast.Is: operator.is_, ast.IsNot: operator.is_not}
ALLOWED = {"Module", "FunctionDef", "arguments", "arg", "Assign", "AugAssign", "Expr", "For", "If",
    "Return", "Break", "Continue", "Pass", "Name", "Load", "Store", "Constant", "List", "Tuple", "Dict", "Set",
    "Subscript", "Slice", "Call", "keyword", "Attribute", "BinOp", "UnaryOp", "BoolOp", "Compare", "IfExp",
    "ListComp", "SetComp", "DictComp", "GeneratorExp", "comprehension", "JoinedStr", "FormattedValue",
    "Add", "Sub", "Mult", "Div", "FloorDiv", "Mod", "Pow", "USub", "UAdd", "Not", "And", "Or",
    "Eq", "NotEq", "Lt", "LtE", "Gt", "GtE", "In", "NotIn", "Is", "IsNot"}


def runtime_catalog():
    """Return exact allowed builtins and methods so LLMs do not guess unsupported calls."""
    return {
        "builtins": ["read", *sorted(BUILTINS)],
        "methods": {kind.__name__: sorted(names) for kind, names in METHODS.items()},
    }


def _call_label(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Constant):
        return type(node.value).__name__
    if isinstance(node, ast.Attribute):
        return f"{_call_label(node.value)}.{node.attr}"
    return type(node).__name__


def _syntax_hint(kind):
    hints = {
        "While": "whileの代わりにforとrange()を使用してください。",
        "Lambda": "lambdaは使えません。forまたは内包表記を使用してください。",
        "Try": "try/exceptは使えません。ifとisinstance()等で事前判定してください。",
        "FunctionDef": "入れ子関数は定義せずcollect(read)内に直接記述してください。",
        "Import": "importは禁止されています。組み込み関数とread()のみ使用してください。",
        "ImportFrom": "importは禁止されています。組み込み関数とread()のみ使用してください。",
    }
    return (" " + hints[kind]) if kind in hints else ""


EXTENDED_ENV_MODULES = {"cmds", "os_path", "re", "math"}
EXTENDED_ENV_FUNCS = {"image_size", "glob_files"}
EXTENDED_ENV_NAMES = EXTENDED_ENV_MODULES | EXTENDED_ENV_FUNCS | {"target"}


class _SafeRe:
    @staticmethod
    def search(pattern, text):
        m = re.search(pattern, text)
        return m.group(0) if m else None

    @staticmethod
    def match(pattern, text):
        m = re.match(pattern, text)
        return m.group(0) if m else None

    @staticmethod
    def fullmatch(pattern, text):
        m = re.fullmatch(pattern, text)
        return m.group(0) if m else None

    @staticmethod
    def findall(pattern, text):
        return re.findall(pattern, text)

    @staticmethod
    def sub(pattern, repl, text, count=0):
        return re.sub(pattern, repl, text, count=count)

    @staticmethod
    def split(pattern, text, maxsplit=0):
        return re.split(pattern, text, maxsplit=maxsplit)


class _SafeMath:
    pi = math.pi
    e = math.e
    tau = math.tau
    sqrt = staticmethod(math.sqrt)
    sin = staticmethod(math.sin)
    cos = staticmethod(math.cos)
    tan = staticmethod(math.tan)
    asin = staticmethod(math.asin)
    acos = staticmethod(math.acos)
    atan = staticmethod(math.atan)
    atan2 = staticmethod(math.atan2)
    degrees = staticmethod(math.degrees)
    radians = staticmethod(math.radians)
    floor = staticmethod(math.floor)
    ceil = staticmethod(math.ceil)
    fabs = staticmethod(math.fabs)
    log = staticmethod(math.log)
    log10 = staticmethod(math.log10)
    exp = staticmethod(math.exp)
    hypot = staticmethod(math.hypot)
    isclose = staticmethod(math.isclose)


def checked_tree(code, extended=False):
    if type(code) is not str or len(code.encode("utf-8")) > 16384:
        raise _error("コードは16 KiB以内です。")
    try:
        tree = ast.parse(code)
    except (SyntaxError, RecursionError) as error:
        raise _error("Pythonの構文を確認してください。") from error
    if len(tree.body) != 1 or not isinstance(tree.body[0], ast.FunctionDef):
        raise _error("collect(read)関数を1つ定義してください。")
    fn = tree.body[0]
    if (fn.name != "collect" or [a.arg for a in fn.args.args] != ["read"] or fn.decorator_list
            or fn.returns or fn.args.defaults or fn.args.kwonlyargs or fn.args.posonlyargs
            or fn.args.vararg or fn.args.kwarg or fn.args.args[0].annotation or fn.type_comment
            or getattr(fn, "type_params", [])):
        raise _error("関数の形式はcollect(read)です。")
    nodes = list(ast.walk(tree))
    if len(nodes) > 3000:
        raise _error("コードが複雑すぎます。")
    reserved_names = {*BUILTINS, "read", *(EXTENDED_ENV_NAMES if extended else ())}
    allowed_funcs = {*BUILTINS, "read", *(EXTENDED_ENV_FUNCS if extended else ())}
    for node in nodes:
        line = getattr(node, "lineno", None)
        loc = f"行{line}: " if line else ""
        if type(node).__name__ not in ALLOWED or isinstance(node, ast.FunctionDef) and node is not fn:
            kind = type(node).__name__
            raise _error(f"使用できない構文です（{loc}{kind}）。{_syntax_hint(kind)}".strip())
        if isinstance(node, ast.Name) and ((node.id.startswith("_") and node.id != "_") or
                isinstance(node.ctx, ast.Store) and node.id in reserved_names):
            raise _error(f"内部名・API名の上書きまたは使用はできません（{loc}'{node.id}'）。")
        if isinstance(node, ast.Call):
            is_ext_attr_call = (
                extended
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id in EXTENDED_ENV_MODULES
                and not node.func.attr.startswith("_")
            )
            if not ((isinstance(node.func, ast.Name) and node.func.id in allowed_funcs) or
                    (isinstance(node.func, ast.Attribute) and node.func.attr in ALL_METHOD_NAMES) or
                    is_ext_attr_call):
                label = _call_label(node.func)
                if isinstance(node.func, ast.Attribute):
                    raise _error(
                        f"許可されていない呼び出しです（{loc}'{label}'）。"
                        "Maya読み取りはread()のみ使用し、メソッドはlist/dict/str/setの許可メソッドのみ使用してください（math/cmds/format等は不可、平方根は ** 0.5 を使用）。"
                    )
                raise _error(
                    f"許可されていない呼び出しです（{loc}'{label}'）。"
                    f"使用可能な関数: {', '.join(sorted(allowed_funcs))}"
                )
            if any(k.arg is None for k in node.keywords):
                raise _error(f"キーワード引数の展開はできません（{loc}**kwargs）。")
            if isinstance(node.func, ast.Name) and node.func.id == "read":
                query_arg = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == "query"), None)
                if isinstance(query_arg, ast.Constant) and type(query_arg.value) is str:
                    query_name = query_arg.value
                    if query_name not in OUTPUTS and query_name not in COMMANDS:
                        hint = "それ以外の読み取りは cmds を直接呼び出してください。" if extended else ""
                        raise _error(
                            f"未対応の read() query です（{loc}{query_name!r}）。"
                            f"collector_queries または collector_python_api にある項目のみ指定してください。{hint}"
                        )
            if isinstance(node.func, ast.Name) and node.func.id == "sorted":
                extra = [k.arg for k in node.keywords if k.arg != "reverse"]
                if extra:
                    raise _error(f"sorted()で未対応のキーワード引数です（{loc}{', '.join(extra)}）。使用できるのはreverseのみです。")
            if isinstance(node.func, ast.Attribute) and node.func.attr == "sort":
                extra = [k.arg for k in node.keywords if k.arg != "reverse"]
                if extra:
                    raise _error(f"list.sort()で未対応のキーワード引数です（{loc}{', '.join(extra)}）。使用できるのはreverseのみです。")
        if isinstance(node, ast.Attribute):
            is_ext_attr = (
                extended
                and isinstance(node.value, ast.Name)
                and node.value.id in EXTENDED_ENV_MODULES
                and not node.attr.startswith("_")
            )
            if node.attr not in ALL_METHOD_NAMES and not is_ext_attr:
                raise _error(f"内部属性または未対応の属性にはアクセスできません（{loc}'.{node.attr}'）。")
        if isinstance(node, ast.comprehension) and node.is_async:
            raise _error("非同期処理は使用できません。")
    return fn


class _Flow(Exception):
    def __init__(self, kind, value=None):
        self.kind, self.value = kind, value


class Interpreter:
    def __init__(self, code, read, budget=lambda: None, *, extended=False, env_extras=None):
        self.extended = bool(extended)
        self.env_extras = dict(env_extras or {})
        self.fn, self.read, self.budget = checked_tree(code, extended=self.extended), read, budget
        self.operations = 0
        self.materialized = 0

    def tick(self):
        self.operations += 1
        if self.operations > MAX_OPERATIONS:
            raise _error("計算量の上限です。対象を絞ってください。")
        self.budget()

    def value(self, value, depth=0):
        self.tick()
        # Charge repeated visits too, bounding retained intermediate values.
        self.materialized += len(value) if type(value) is str else len(value) * 16 if type(value) in (list, tuple, set, dict) else 16
        if self.materialized > MAX_BYTES:
            raise _error("中間データのサイズ上限です。対象や計算を絞ってください。")
        if depth > 16:
            raise _error("データの入れ子が深すぎます。")
        if type(value) in (list, tuple, set, dict, str) and len(value) > MAX_ITEMS:
            raise _error("データ件数の上限です。")
        if type(value) in (int, float) and (abs(value) > 10 ** 100 or type(value) is float and not math.isfinite(value)):
            raise _error("計算結果が大きすぎるか、有限値ではありません。")
        if type(value) in (list, tuple, set):
            for item in value:
                self.value(item, depth + 1)
        elif type(value) is dict:
            for key, item in value.items():
                if type(key) not in (str, int, float, bool, type(None)):
                    raise _error("辞書のキーが不正です。")
                self.value(item, depth + 1)
        elif value is not None and type(value) not in (str, int, float, bool):
            raise _error("JSON値以外は扱えません。")
        return value

    def assign(self, node, value, env):
        if isinstance(node, ast.Name):
            env[node.id] = value
        elif isinstance(node, (ast.Tuple, ast.List)):
            if len(node.elts) != len(value):
                raise _error("代入する要素数が一致しません。")
            for target, item in zip(node.elts, value):
                self.assign(target, item, env)
        elif isinstance(node, ast.Subscript):
            self.expr(node.value, env)[self.expr(node.slice, env)] = value
        else:
            raise _error("この代入先は使えません。")

    def block(self, nodes, env):
        for node in nodes:
            self.tick()
            if isinstance(node, ast.Return):
                raise _Flow("return", self.expr(node.value, env))
            if isinstance(node, ast.Assign):
                value = self.expr(node.value, env)
                for target in node.targets:
                    self.assign(target, value, env)
            elif isinstance(node, ast.AugAssign):
                value = self.binary(type(node.op), self.expr(node.target, env), self.expr(node.value, env))
                self.assign(node.target, value, env)
            elif isinstance(node, ast.Expr):
                self.expr(node.value, env)
            elif isinstance(node, ast.If):
                self.block(node.body if self.expr(node.test, env) else node.orelse, env)
            elif isinstance(node, ast.For):
                for value in self.expr(node.iter, env):
                    self.tick()
                    self.assign(node.target, value, env)
                    try:
                        self.block(node.body, env)
                    except _Flow as flow:
                        if flow.kind == "break":
                            break
                        if flow.kind == "continue":
                            continue
                        raise
                else:
                    self.block(node.orelse, env)
            elif isinstance(node, (ast.Break, ast.Continue)):
                raise _Flow(type(node).__name__.lower())
            elif not isinstance(node, ast.Pass):
                raise _error("使用できない文です。")

    def binary(self, kind, left, right):
        if kind is ast.Mod and isinstance(left, str):
            raise _error("文字列整形にはstrと連結を使ってください。")
        if kind is ast.Mult:
            for sequence, count in ((left, right), (right, left)):
                if type(sequence) in (str, list, tuple) and type(count) is int and len(sequence) * count > MAX_ITEMS:
                    raise _error("データの展開が大きすぎます。")
        return self.value(BINOPS[kind](left, right))

    def expr(self, node, env):
        self.tick()
        if node is None:
            return None
        if isinstance(node, ast.Constant):
            return self.value(node.value)
        if isinstance(node, ast.Name):
            return env[node.id]
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            values = [self.expr(item, env) for item in node.elts]
            return self.value({ast.List: list, ast.Tuple: tuple, ast.Set: set}[type(node)](values))
        if isinstance(node, ast.Dict):
            if any(key is None for key in node.keys):
                raise _error("辞書の展開は使えません。")
            return self.value({self.expr(key, env): self.expr(value, env) for key, value in zip(node.keys, node.values)})
        if isinstance(node, ast.Slice):
            return slice(*(self.expr(part, env) for part in (node.lower, node.upper, node.step)))
        if isinstance(node, ast.Subscript):
            return self.expr(node.value, env)[self.expr(node.slice, env)]
        if isinstance(node, ast.BinOp):
            return self.binary(type(node.op), self.expr(node.left, env), self.expr(node.right, env))
        if isinstance(node, ast.UnaryOp):
            return self.value({ast.Not: operator.not_, ast.UAdd: operator.pos, ast.USub: operator.neg}[type(node.op)](self.expr(node.operand, env)))
        if isinstance(node, ast.BoolOp):
            for part in node.values:
                value = self.expr(part, env)
                if isinstance(node.op, ast.And) and not value or isinstance(node.op, ast.Or) and value:
                    return value
            return value
        if isinstance(node, ast.Compare):
            left = self.expr(node.left, env)
            for op, part in zip(node.ops, node.comparators):
                right = self.expr(part, env)
                if not COMPARE[type(op)](left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.IfExp):
            return self.expr(node.body if self.expr(node.test, env) else node.orelse, env)
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            result = []
            local = dict(env)
            def visit(index):
                self.tick()
                if index == len(node.generators):
                    result.append((self.expr(node.key, local), self.expr(node.value, local)) if isinstance(node, ast.DictComp) else self.expr(node.elt, local))
                    if len(result) > MAX_ITEMS:
                        raise _error("内包表記の件数上限です。")
                    return
                generator = node.generators[index]
                for item in self.expr(generator.iter, local):
                    self.tick()
                    self.assign(generator.target, item, local)
                    if all(self.expr(condition, local) for condition in generator.ifs):
                        visit(index + 1)
            visit(0)
            return self.value(dict(result) if isinstance(node, ast.DictComp) else set(result) if isinstance(node, ast.SetComp) else result)
        if isinstance(node, ast.JoinedStr):
            parts = []
            total = 0
            for part in node.values:
                piece = str(self.expr(part, env))
                total += len(piece)
                if total > MAX_ITEMS:
                    raise _error("文字列の展開が大きすぎます。")
                parts.append(piece)
            return self.value("".join(parts))
        if isinstance(node, ast.FormattedValue):
            value = self.expr(node.value, env)
            if node.conversion == 115:
                value = str(value)
            elif node.conversion == 114:
                value = repr(value)
            elif node.conversion == 97:
                value = ascii(value)
            elif node.conversion != -1:
                raise _error("未対応の文字列変換指定です。")
            spec = ""
            if node.format_spec is not None:
                spec = str(self.expr(node.format_spec, env))
                if spec and (len(spec) > 12 or not re.fullmatch(r"[0-9]{0,2}(?:\.[0-9]{1,2})?[dfgs%]?", spec)):
                    raise _error(f"未対応のf文字列書式指定です: '{spec}'")
            formatted = format(value, spec) if spec else str(value)
            if len(formatted) > MAX_ITEMS:
                raise _error("文字列の展開が大きすぎます。")
            return self.value(formatted)
        if isinstance(node, ast.Attribute):
            if self.extended and isinstance(node.value, ast.Name) and node.value.id in EXTENDED_ENV_MODULES:
                receiver = env[node.value.id]
                return self.value(getattr(receiver, node.attr))
            raise _error("未対応の属性アクセスです。")
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id == "isinstance":
                if node.keywords or len(node.args) != 2:
                    raise _error("isinstanceは isinstance(値, 型) の2引数で呼び出してください。")
                target_value = self.expr(node.args[0], env)
                type_spec = self._eval_type_spec(node.args[1])
                return self.value(isinstance(target_value, type_spec))
            args = [self.expr(arg, env) for arg in node.args]
            kwargs = {item.arg: self.expr(item.value, env) for item in node.keywords}
            if isinstance(node.func, ast.Name):
                name = node.func.id
                if name == "read":
                    return self.value(deepcopy(self.read(*args, **kwargs)))
                if self.extended and name in EXTENDED_ENV_FUNCS:
                    return self.value(env[name](*args, **kwargs))
                if name == "range":
                    result = range(*args, **kwargs)
                    if len(result) > MAX_ITEMS:
                        raise _error("繰り返しの件数上限です。")
                    return self.value(list(result))
                if name == "sorted" and set(kwargs) - {"reverse"}:
                    raise _error("sorted()のキーワード引数はreverseのみ使用できます。")
                result = BUILTINS[name](*args, **kwargs)
                if name in {"enumerate", "zip", "reversed"}:
                    result = list(result)
            else:
                if (self.extended and isinstance(node.func.value, ast.Name)
                        and node.func.value.id in EXTENDED_ENV_MODULES):
                    receiver = env[node.func.value.id]
                    name = node.func.attr
                    if name.startswith("_"):
                        raise _error(f"内部メソッド '{name}' は呼び出せません。")
                    return self.value(getattr(receiver, name)(*args, **kwargs))
                receiver = self.expr(node.func.value, env)
                name = node.func.attr
                if name not in METHODS.get(type(receiver), set()):
                    raise _error(f"型 '{type(receiver).__name__}' に対するメソッド '{name}' は使えません。")
                if type(receiver) is list and name == "sort":
                    if args or set(kwargs) - {"reverse"}:
                        raise _error("list.sort()の引数はreverseのみ使用できます。")
                if type(receiver) is str and name in {"replace", "join"}:
                    size = len(receiver) * max(1, sum(len(str(value)) for value in args))
                    if size > MAX_ITEMS:
                        raise _error("文字列の展開が大きすぎます。")
                # Dispatch only exact builtin JSON container types and fixed method names.
                result = getattr(type(receiver), name)(receiver, *args, **kwargs)
                if name in {"items", "keys", "values"}:
                    result = list(result)
                self.value(receiver)
            return self.value(result)
        raise _error("使用できない式です: " + type(node).__name__)

    def _eval_type_spec(self, node):
        if isinstance(node, ast.Name) and node.id in _TYPE_NAMES:
            return _TYPE_NAMES[node.id]
        if isinstance(node, ast.Tuple) and node.elts and all(
            isinstance(elt, ast.Name) and elt.id in _TYPE_NAMES for elt in node.elts
        ):
            return tuple(_TYPE_NAMES[elt.id] for elt in node.elts)
        raise _error("isinstanceの第2引数には int/float/str/bool/list/dict/set/tuple またはそのタプルのみ指定できます。")

    def run(self):
        try:
            self.block(self.fn.body, dict(self.env_extras))
        except _Flow as flow:
            if flow.kind == "return":
                value = self.value(flow.value)
                if type(value) is not dict:
                    raise _error("返却値は辞書にしてください。")
                return value
            raise _error("break/continueの位置が不正です。") from None
        raise _error("取得結果が返されませんでした。")


def _check_return_shapes(fn, fields):
    """Reject obvious return container/element mismatches against declared field types."""
    field_types = {field["name"]: field["type"] for field in fields}
    for node in ast.walk(fn):
        if not (isinstance(node, ast.Return) and isinstance(node.value, ast.Dict)):
            continue
        for key_node, val_node in zip(node.value.keys, node.value.values):
            if not (isinstance(key_node, ast.Constant) and type(key_node.value) is str):
                continue
            key_name = key_node.value
            ftype = field_types.get(key_name)
            if not ftype:
                continue
            is_rows, is_list = ftype.endswith("_rows"), ftype.endswith("_list")
            if not (is_rows or is_list):
                continue
            if isinstance(val_node, (ast.Dict, ast.Tuple, ast.Set)):
                raise _error(f"返却フィールド '{key_name}' の型は {ftype} です。辞書・タプル・集合ではなく list を返してください。")
            elts = [val_node.elt] if isinstance(val_node, ast.ListComp) else (
                val_node.elts if isinstance(val_node, ast.List) else []
            )
            for elt in elts:
                if is_rows and isinstance(elt, (ast.Dict, ast.Tuple, ast.Constant)):
                    raise _error(
                        f"返却フィールド '{key_name}' の型は {ftype}（listのlist）です。"
                        "辞書・タプル・単一値ではなく [要素, ...] の2次元listにしてください。"
                    )
                if is_list and isinstance(elt, (ast.Dict, ast.Tuple, ast.List, ast.ListComp)):
                    raise _error(
                        f"返却フィールド '{key_name}' の型は {ftype}（1次元list）です。"
                        "辞書・タプル・入れ子listにはできません。"
                    )


def source_checked(source, allow_extended=True):
    from .contracts import validate, ContractError
    import re
    validate(source, SCHEMA, "取得Python")
    extended = source["version"] == EXTENDED_VERSION
    if extended and not allow_extended:
        raise _error("拡張読み取りモード（collector-python-2）は現在の設定では無効です。")
    if len(json.dumps(source, ensure_ascii=True).encode()) > 256 * 1024:
        raise _error("取得コードと試験データは合計256 KiB以内です。")
    names = [field["name"] for field in source["fields"]]
    if len(set(names)) != len(names) or any(not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", name) for name in names):
        raise _error("取得項目名は重複のない英小文字の識別子です。")
    fn = checked_tree(source["code"], extended=extended)
    _check_return_shapes(fn, source["fields"])
    if not extended and len(source["tests"]) < 2:
        raise _error("合成試験は最低2件必要です。")
    inputs = set()
    for test in source["tests"]:
        fixtures = {}
        for item in test["reads"]:
            query, attr = item["query"], item["attribute"]
            flags = _json(item.get("flags_json", "{}"))
            node_name = item.get("node", "")
            key = query, attr, json.dumps(flags, sort_keys=True), node_name
            if key in fixtures:
                raise _error("試験の取得項目が重複しています。")
            value = _json(item["value_json"])
            if query in COMMANDS:
                api_checked(query, attr, flags, node=node_name)
                value = json_value(value, lambda items=0: None)
            elif query in OUTPUTS:
                if flags or node_name:
                    raise _error("固定queryにはflagsおよびnodeを指定しません。")
                plan = {"version": PLAN_VERSION, "steps": [{"field": "value", "query": query, "attribute": attr}]}
                plan_checked(plan)
                record_checked({"value": value}, plan)
            else:
                raise _error(f"未対応の読み取りqueryです: {query!r}。collector_queries または collector_python_api のみ使用できます。")
            fixtures[key] = value
        used = set()
        def read(query, attribute="", flags=None, node=""):
            flags_json = json.dumps(flags if flags is not None else {}, sort_keys=True)
            key = query, attribute, flags_json, node
            if key not in fixtures:
                raise _error(f"試験に必要な取得データがありません（テスト={test['name']}, query={query!r}, attribute={attribute!r}, flags={flags_json}, node={node!r}）。")
            used.add(key)
            return fixtures[key]
        try:
            actual = Interpreter(source["code"], read, extended=extended).run()
            expected = _json(test["expected_json"])
            validate(actual, output_schema(source), "取得試験結果")
            validate(expected, output_schema(source), "取得試験の期待値")
            if used != set(fixtures):
                unused = sorted(set(fixtures) - used)
                raise _error(f"合成試験「{test['name']}」に未使用のreadsがあります（未使用={unused[:3]}）。codeが実際に呼ぶread()と一致させてください。")
            if actual != expected:
                actual_preview = json.dumps(actual, ensure_ascii=False)[:300]
                expected_preview = json.dumps(expected, ensure_ascii=False)[:300]
                raise _error(f"合成試験「{test['name']}」の期待値と取得処理が一致しません（actual={actual_preview} / expected={expected_preview}）。")
        except ContractError:
            raise
        except Exception as error:
            raise _error(f"合成試験「{test['name']}」の実行に失敗しました（{type(error).__name__}: {str(error)[:200]}）。") from error
        inputs.add(json.dumps([[*key, value] for key, value in sorted(fixtures.items())], sort_keys=True))
    if not extended and len(inputs) < 2:
        raise _error("異なる入力の試験が2種類必要です。")
    return deepcopy(source)


class SourceExecutor:
    def __init__(self, cmds, source):
        self.source = source_checked(source)
        self.executor = CollectorExecutor(cmds, {"version": PLAN_VERSION, "steps": [
            {"field": "value", "query": "attribute_exists", "attribute": "visibility"}]})
        self.size = 0

    def collect(self, target):
        from .contracts import validate, ContractError
        cache = {}
        def read(query, attribute="", flags=None, node=""):
            if type(query) is not str or type(attribute) is not str or type(node) is not str:
                raise _error("読み取り項目、属性名、ノード名は文字列です。")
            flags = {} if flags is None else flags
            if type(flags) is not dict:
                raise _error("flagsは辞書で指定してください。")
            key = query, attribute, json.dumps(flags, sort_keys=True), node
            if key not in cache:
                if query in COMMANDS:
                    from .read_facade import execute
                    cache[key] = execute(self.executor.cmds, target, query, attribute, flags, self.executor._budget, node=node)
                    self.executor.size += len(json.dumps(cache[key], allow_nan=False, ensure_ascii=True).encode())
                    if self.executor.size > MAX_BYTES:
                        raise _error("取得データのサイズ上限です。")
                elif query in OUTPUTS:
                    if flags or node:
                        raise _error("固定queryにはflagsおよびnodeを指定しません。")
                    self.executor.plan = plan_checked({"version": PLAN_VERSION, "steps": [
                        {"field": "value", "query": query, "attribute": attribute}]})
                    cache[key] = self.executor.collect(target)["value"]
                else:
                    hint = "それ以外の読み取りは cmds を直接呼び出してください。" if self.source["version"] == EXTENDED_VERSION else ""
                    raise _error(f"未対応の読み取りqueryです: {query!r}。collector_queries または collector_python_api のみ使用できます。{hint}")
            return cache[key]
        extended = self.source["version"] == EXTENDED_VERSION
        env_extras = None
        if extended:
            from .read_facade import ReadOnlyCmdsProxy, ReadOnlyOsPath, read_image_size, read_glob_files
            env_extras = {
                "target": target,
                "cmds": ReadOnlyCmdsProxy(self.executor.cmds, self.executor._budget),
                "os_path": ReadOnlyOsPath(),
                "image_size": read_image_size,
                "glob_files": read_glob_files,
                "re": _SafeRe(),
                "math": _SafeMath(),
            }
        try:
            result = Interpreter(
                self.source["code"], read, self.executor._budget,
                extended=extended, env_extras=env_extras,
            ).run()
            validate(result, output_schema(self.source), "取得結果")
            self.size += len(json.dumps(result, ensure_ascii=True, allow_nan=False).encode())
            if self.size > MAX_BYTES:
                raise _error("出力サイズの上限です。")
            return result
        except ContractError:
            raise
        except Exception as error:
            raise _error("実行できませんでした。条件または読み取る属性を確認してください。") from error


def summary(source):
    return "追加で読み取る情報: " + source["description"] + "（" + "、".join(field["label"] for field in source["fields"]) + "）"
