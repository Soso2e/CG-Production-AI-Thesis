"""Pythonコードを静的解析し、検証済みTypedActionへ変換するモジュール。"""
from __future__ import annotations

import ast
from typing import Any, Dict, List, Optional, Tuple
from .action_types import (
    TypedAction, SetAttrAction, TransformAction, SelectAction,
    CreatePrimitiveAction, ConnectAction, DisconnectAction, DeleteAction
)
from .protocol import SafetyError


ALLOWED_CMDS = {
    "setAttr",
    "select",
    "move",
    "rotate",
    "scale",
    "polyCube",
    "polySphere",
    "polyPlane",
    "polyCylinder",
    "group",
    "connectAttr",
    "disconnectAttr",
    "delete",
}

FORBIDDEN_NAMES = {
    "eval", "exec", "open", "compile", "globals", "locals", "vars",
    "__import__", "getattr", "setattr", "delattr", "hasattr", "input",
    "breakpoint", "help", "exit", "quit", "subprocess", "os", "sys",
    "socket", "urllib", "requests", "shutil", "builtins", "__builtins__"
}


class SafePythonError(SafetyError):
    """安全でないか未対応のPythonコードに対するエラー。"""
    pass


class SafePythonParser:
    """Pythonコードを解析し、許可された限定API呼び出しからTypedActionを抽出する。"""

    @classmethod
    def parse_to_actions(cls, code: str) -> List[TypedAction]:
        if not isinstance(code, str) or not code.strip():
            return []
        if len(code) > 12000:
            raise SafePythonError("Pythonコードが長すぎます（最大12000文字）")

        try:
            tree = ast.parse(code)
        except SyntaxError as exc:
            raise SafePythonError(f"Python構文エラー: {exc}")

        # ASTの全ノードを走査し、禁止構文・不正な名前・属性アクセスを検出
        for node in ast.walk(tree):
            # 禁止ノード
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                raise SafePythonError("import文は禁止されています")
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                raise SafePythonError("関数やクラスの定義は禁止されています")
            if isinstance(node, (ast.While, ast.For, ast.AsyncFor)):
                raise SafePythonError("ループ構文は禁止されています")
            if isinstance(node, (ast.Try, ast.With, ast.AsyncWith)):
                raise SafePythonError("try/with文は禁止されています")
            if isinstance(node, ast.Delete):
                raise SafePythonError("del構文は禁止されています")
            if isinstance(node, (ast.Global, ast.Nonlocal)):
                raise SafePythonError("global/nonlocalは禁止されています")

            # 禁止名・属性
            if isinstance(node, ast.Name):
                if node.id in FORBIDDEN_NAMES or node.id.startswith("__"):
                    raise SafePythonError(f"危険な識別子です: {node.id}")
            if isinstance(node, ast.Attribute):
                if node.attr.startswith("__"):
                    raise SafePythonError(f"特殊属性へのアクセスは禁止されています: {node.attr}")

        actions: List[TypedAction] = []
        variables: Dict[str, Any] = {}

        for stmt in tree.body:
            if isinstance(stmt, ast.Assign):
                # 簡単なリテラル代入のみ許可: var = "pCube1"
                if len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
                    var_name = stmt.targets[0].id
                    val = cls._eval_literal(stmt.value, variables)
                    variables[var_name] = val
                else:
                    raise SafePythonError("未対応の代入構文です")
            elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
                action = cls._parse_call(stmt.value, variables)
                if action is not None:
                    actions.append(action)
            elif isinstance(stmt, ast.Pass):
                continue
            else:
                raise SafePythonError(f"未対応の文です: {type(stmt).__name__}")

        return actions

    @classmethod
    def _eval_literal(cls, node: ast.AST, variables: Dict[str, Any]) -> Any:
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            if node.id in variables:
                return variables[node.id]
            raise SafePythonError(f"未定義の変数です: {node.id}")
        if isinstance(node, ast.UnaryOp):
            val = cls._eval_literal(node.operand, variables)
            if isinstance(node.op, ast.USub):
                return -val
            if isinstance(node.op, ast.UAdd):
                return +val
        if isinstance(node, (ast.List, ast.Tuple)):
            return [cls._eval_literal(elt, variables) for elt in node.elts]
        if isinstance(node, ast.Dict):
            return {
                cls._eval_literal(k, variables): cls._eval_literal(v, variables)
                for k, v in zip(node.keys, node.values)
            }
        raise SafePythonError(f"評価できない式です: {ast.dump(node)}")

    @classmethod
    def _parse_call(cls, call: ast.Call, variables: Dict[str, Any]) -> Optional[TypedAction]:
        # cmds.func(...) 形式のみ許可
        func = call.func
        if not (isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id in ("cmds", "mc")):
            raise SafePythonError("cmds (または mc) の呼び出しのみ許可されています")

        api_name = func.attr
        if api_name not in ALLOWED_CMDS:
            raise SafePythonError(f"許可されていないMaya APIです: cmds.{api_name}")

        args = [cls._eval_literal(a, variables) for a in call.args]
        kwargs = {kw.arg: cls._eval_literal(kw.value, variables) for kw in call.keywords if kw.arg}

        if api_name == "setAttr":
            if not args or len(args) < 2:
                raise SafePythonError("cmds.setAttr には plug と値が必要です")
            plug = str(args[0])
            val = args[1]
            return SetAttrAction(plug=plug, value=val)

        elif api_name in ("move", "rotate", "scale"):
            # cmds.move(x, y, z, [node], relative=True/False)
            if len(args) < 3:
                raise SafePythonError(f"cmds.{api_name} には x, y, z の値が必要です")
            vals = (float(args[0]), float(args[1]), float(args[2]))
            target = str(args[3]) if len(args) > 3 else ""
            rel = bool(kwargs.get("relative", kwargs.get("r", False)))
            return TransformAction(node=target, transform_type=api_name, values=vals, relative=rel)

        elif api_name == "select":
            nodes = []
            if args:
                if isinstance(args[0], (list, tuple)):
                    nodes = [str(x) for x in args[0]]
                else:
                    nodes = [str(x) for x in args]
            return SelectAction(nodes=nodes)

        elif api_name in ("polyCube", "polySphere", "polyPlane", "polyCylinder"):
            kind = api_name.replace("poly", "").lower()
            name = str(kwargs.get("name", kwargs.get("n", f"p{kind.capitalize()}1")))
            return CreatePrimitiveAction(kind=kind, name=name)

        elif api_name == "group":
            name = str(kwargs.get("name", kwargs.get("n", "group1")))
            return CreatePrimitiveAction(kind="group", name=name)

        elif api_name == "connectAttr":
            if len(args) < 2:
                raise SafePythonError("cmds.connectAttr には source と destination が必要です")
            return ConnectAction(source=str(args[0]), destination=str(args[1]))

        elif api_name == "disconnectAttr":
            if len(args) < 2:
                raise SafePythonError("cmds.disconnectAttr には source と destination が必要です")
            return DisconnectAction(source=str(args[0]), destination=str(args[1]))

        elif api_name == "delete":
            nodes = []
            if args:
                if isinstance(args[0], (list, tuple)):
                    nodes = [str(x) for x in args[0]]
                else:
                    nodes = [str(x) for x in args]
            return DeleteAction(nodes=nodes)

        return None
