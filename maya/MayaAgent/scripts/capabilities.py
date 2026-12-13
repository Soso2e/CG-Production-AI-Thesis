"""Core-owned registry/policy/executorへのHost adapter。第二Runtimeなし。"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import threading
import time
import uuid

from sona_agent_core import (
    Actor,
    ApprovalDecision,
    Client,
    ExecutionContext,
    InMemoryToolRegistry,
    MemoryAuditSink,
    Principal,
    ScopeRef,
    ScopeSet,
    ToolCall,
    ToolDefinition,
    ToolExecutor,
    ToolInvocation,
)
from sona_agent_core.adapters.capability import (
    CapabilityPolicyEngine,
    SyncCapabilityHandler,
    validate_definition,
)

from .protocol import AgentError
from .router import DEFAULT_AGENT

DRAFT = "https://json-schema.org/draft/2020-12/schema"


def catalog_card(definition, product="", guide=""):
    """Registry定義からLLM/Router向けの短いカードを作る。Schemaや実行権限は含めない。"""
    agent = {**DEFAULT_AGENT.get(definition.name, {}), **(definition.metadata.get("agent") or {})}
    return {
        "name": definition.name,
        "description": definition.description[:500],
        "product": product,
        "risk": definition.risks[0],
        "selection": definition.metadata["capability"]["selection"],
        "domains": tuple(agent.get("domains", ())),
        "keywords": tuple(agent.get("keywords", ())),
        "arguments": agent.get(
            "arguments",
            {"targets": "$targets"} if "targets" in definition.input_schema.get("properties", {}) else {},
        ),
        "when_to_use": agent.get("when_to_use", ""),
        "guide": str(guide or "")[:1500],
        "verify_with": agent.get("verify_with", ""),
        "version": definition.version,
        "supports_undo": bool(definition.metadata["capability"]["supports_undo"]),
        "preconditions": tuple(definition.metadata["capability"]["preconditions"]),
        "input_schema": definition.input_schema,
        # 宣言でhintを出したCapabilityだけが自律選択の対象。hintなしは明示Skill経由のみ。
        "routable": bool(agent.get("domains") or agent.get("keywords") or agent.get("when_to_use")),
    }


def read_definition(
    name,
    description,
    input_schema,
    output_schema,
    *,
    selection="explicit_targets",
    agent=None,
):
    """Build a validated read-only ToolDefinition for host built-in capabilities.

    Args:
        name: Capability identifier.
        description: Short description of the capability.
        input_schema: JSON Schema object for capability inputs.
        output_schema: JSON Schema object for capability outputs.
        selection: Selection requirement (e.g. 'explicit_targets' or 'none').
        agent: Optional routing metadata (domains, keywords, when_to_use, arguments).

    Returns:
        ToolDefinition configured as read-only.
    """
    metadata = {
        "capability": {
            "contract_version": 1,
            "selection": selection,
            "preconditions": ["Maya main thread or typed DCC sidecar"],
            "verify": False,
            "supports_undo": False,
            "execution": "sync",
        }
    }
    if agent:
        metadata["agent"] = dict(agent)
    return ToolDefinition(
        name=name,
        description=description,
        version="1.0.0",
        input_schema={"$schema": DRAFT, **input_schema},
        output_schema={"$schema": DRAFT, **output_schema},
        risks=("read_only",),
        confirmation_mode="never",
        required_capabilities=("scene:read",),
        metadata=metadata,
    )


def _page_properties():
    """Return shared JSON Schema pagination properties for read-only scene tools.

    Returns:
        Dictionary of offset and limit schema definitions.
    """
    return {
        "offset": {"type": "integer", "minimum": 0, "maximum": 1000000},
        "limit": {"type": "integer", "minimum": 1, "maximum": 100},
    }


def _builtin_scene_reader_specs():
    """Return ToolDefinition specifications for built-in read-only scene capabilities.

    Returns:
        Dictionary mapping capability IDs to ToolDefinition instances.
    """
    open_output = {"type": "object", "additionalProperties": True}
    return {
        "scene.summary": read_definition(
            "scene.summary",
            "シーン内のオブジェクト数（表示・非表示含む）、メッシュ数、タイプ別構成を取得する",
            {"type": "object", "properties": {}, "additionalProperties": False},
            {
                "type": "object",
                "required": ["findings", "unchecked", "request_id"],
                "properties": {
                    "findings": {"type": "array"},
                    "unchecked": {"type": "array"},
                    "request_id": {"type": "string"},
                },
                "additionalProperties": False,
            },
            selection="none",
            agent={
                "domains": ["scene"],
                "keywords": [
                    "シーン",
                    "オブジェクト数",
                    "オブジェクトの数",
                    "オブジェクト",
                    "何個",
                    "いくつ",
                    "非表示",
                    "隠れ",
                    "表示",
                    "hidden",
                    "visible",
                    "一覧",
                    "構成",
                    "ノード数",
                    "シーン概要",
                    "シーンサマリー",
                    "アウトライナー",
                    "outliner",
                    "object count",
                    "objects",
                ],
                "when_to_use": "選択なしでシーン内のオブジェクト数（表示・非表示含む）やタイプ別構成を知りたいとき",
                "arguments": {},
            },
        ),
        "scene.info": read_definition(
            "scene.info",
            "現在のMayaバージョン、シーンファイル名、保存状態、現在フレーム、再生範囲、単位（linear/time）を取得する",
            {"type": "object", "properties": {}, "additionalProperties": False},
            open_output,
            selection="none",
            agent={"when_to_use": "シーン名、FPS/単位、現在フレーム、再生レンジを確認したいとき"},
        ),
        "scene.all_selection": read_definition(
            "scene.all_selection",
            "Meshに限らず現在選択中の全ノード（ライト・カメラ・ジョイント・グループ・マテリアル等）と型を取得する",
            {"type": "object", "properties": _page_properties(), "additionalProperties": False},
            open_output,
            selection="none",
            agent={"when_to_use": "現在選択中のオブジェクト名や種類を調べたいとき"},
        ),
        "scene.find_nodes": read_definition(
            "scene.find_nodes",
            "ワイルドカード・ノード型・表示/非表示フィルタでシーン内のノード一覧を検索する",
            {
                "type": "object",
                "properties": {
                    **_page_properties(),
                    "pattern": {"type": "string", "maxLength": 256},
                    "node_type": {"type": "string", "maxLength": 128},
                    "transforms_only": {"type": "boolean"},
                    "visible_only": {"type": "boolean"},
                    "hidden_only": {"type": "boolean"},
                },
                "additionalProperties": False,
            },
            open_output,
            selection="none",
            agent={"when_to_use": "特定タイプや名前パターン、非表示/表示オブジェクトの一覧を探したいとき"},
        ),
        "scene.node_details": read_definition(
            "scene.node_details",
            "指定ノードの型、UUID、可視性、参照/ロック状態、親・子・シェイプ一覧を取得する",
            {
                "type": "object",
                "required": ["node"],
                "properties": {"node": {"type": "string", "minLength": 1, "maxLength": 1024}},
                "additionalProperties": False,
            },
            open_output,
            selection="none",
            agent={"when_to_use": "特定ノードの親子階層、シェイプ、可視性、ロック/参照状態を調べたいとき"},
        ),
        "scene.attributes": read_definition(
            "scene.attributes",
            "指定ノードのアトリビュート名一覧（デフォルトはkeyable）を取得する",
            {
                "type": "object",
                "required": ["node"],
                "properties": {
                    **_page_properties(),
                    "node": {"type": "string", "minLength": 1, "maxLength": 1024},
                    "keyable": {"type": "boolean"},
                },
                "additionalProperties": False,
            },
            open_output,
            selection="none",
            agent={"when_to_use": "ノードが持つアトリビュート名を確認したいとき"},
        ),
        "scene.get_attribute": read_definition(
            "scene.get_attribute",
            "node.attribute 形式のプラグから現在値・型・ロック状態・入力接続を取得する",
            {
                "type": "object",
                "required": ["plug"],
                "properties": {"plug": {"type": "string", "minLength": 3, "maxLength": 1024}},
                "additionalProperties": False,
            },
            open_output,
            selection="none",
            agent={"when_to_use": "特定の数値・文字列・bool・ベクトル等のアトリビュート値を読みたいとき"},
        ),
        "scene.connections": read_definition(
            "scene.connections",
            "ノードまたはプラグの入力(incoming)/出力(outgoing)/両方(both)の接続一覧を取得する",
            {
                "type": "object",
                "required": ["target"],
                "properties": {
                    **_page_properties(),
                    "target": {"type": "string", "minLength": 1, "maxLength": 1024},
                    "direction": {"type": "string", "enum": ["incoming", "outgoing", "both"]},
                },
                "additionalProperties": False,
            },
            open_output,
            selection="none",
            agent={"when_to_use": "ノードやマテリアル、コンストレイント等の接続関係を調べたいとき"},
        ),
        "scene.history": read_definition(
            "scene.history",
            "指定ノードのコンストラクション履歴・デフォーマ履歴を取得する",
            {
                "type": "object",
                "required": ["node"],
                "properties": {
                    **_page_properties(),
                    "node": {"type": "string", "minLength": 1, "maxLength": 1024},
                },
                "additionalProperties": False,
            },
            open_output,
            selection="none",
            agent={"when_to_use": "メッシュのヒストリやスキン/デフォーマ構成を調べたいとき"},
        ),
        "scene.animation": read_definition(
            "scene.animation",
            "指定プラグのキーフレーム数・時間・値（最大100件）を取得する",
            {
                "type": "object",
                "required": ["plug"],
                "properties": {
                    "plug": {"type": "string", "minLength": 3, "maxLength": 1024},
                    "start": {"type": "number"},
                    "end": {"type": "number"},
                },
                "additionalProperties": False,
            },
            open_output,
            selection="none",
            agent={"when_to_use": "アニメーションキーの有無・フレーム・値を確認したいとき"},
        ),
        "scene.mesh_stats": read_definition(
            "scene.mesh_stats",
            "指定メッシュの頂点・エッジ・フェース・三角形数・UVセット・ワールドバウンディングボックスを取得する",
            {
                "type": "object",
                "required": ["node"],
                "properties": {"node": {"type": "string", "minLength": 1, "maxLength": 1024}},
                "additionalProperties": False,
            },
            open_output,
            selection="none",
            agent={"when_to_use": "個別メッシュのポリゴン数、UVセット、サイズ/バウンディングボックスを調べたいとき"},
        ),
    }


class CapabilityProvider:
    WRITE_RISKS = ("safe_write", "destructive_write")  # arbitrary_scriptは登録しない。

    def __init__(
        self,
        discovered,
        dispatcher,
        *,
        grounding=None,
        inspector=None,
        transform_inspector=None,
        scene_summary=None,
        scene_readers=None,
        cancelled=None,
        transaction=None,
    ):
        try:
            from SonaTools.scripts.capability_discovery import register_discovered as source_register
        except ImportError:
            from SonaTools.capability_discovery import register_discovered as source_register
        # Installed SonaTools has flattened scripts; handled by import fallback below.
        self.registry = InMemoryToolRegistry()
        self.audit = MemoryAuditSink()
        self.cancelled = cancelled or (lambda: False)
        self._thread_state = threading.local()
        self._catalog_meta = {}

        def guarded(callback):
            deadline = getattr(self._thread_state, "deadline", float("inf"))

            def check():
                if time.monotonic() >= deadline:
                    raise AgentError("timeout before Maya dispatch")
                if self.cancelled():
                    raise AgentError("cancelled before Maya dispatch")
                return callback()

            return dispatcher(check)

        self.diagnostics = discovered["products"]
        for binding in discovered["bindings"]:
            validate_definition(binding["definition"])
            self._catalog_meta[binding["definition"].name] = {
                "product": binding.get("product", ""),
                "guide": binding.get("guide", ""),
            }
        source_register(discovered, self.registry, guarded, read_only=True)

        # 書き込みCapabilityも登録する。ただしcall()では実行できず、Core Executorの
        # 承認（pending_approval → 承認 → execute_approved）を通った1回だけ実行される。
        run_in_transaction = transaction or (lambda label, callback: callback())
        for binding in discovered["bindings"]:
            definition = binding["definition"]
            if definition.risks[0] not in self.WRITE_RISKS or self.registry.get(definition.name) is not None:
                continue

            def facade(invocation, callback=binding["callback"]):
                return {"status": "success", "data": callback(invocation.call.arguments, invocation.call.tool_call_id)}

            def write_dispatch(callback, label=definition.name):
                return guarded(lambda: run_in_transaction(label, callback))

            self.registry.register(SyncCapabilityHandler(definition, facade, write_dispatch), replace=False)

        if grounding:
            definition = read_definition(
                "scene.selection",
                "Bounded explicit mesh selection grounding",
                {"type": "object", "properties": {}, "additionalProperties": False},
                {
                    "type": "object",
                    "required": ["targets"],
                    "properties": {"targets": {"type": "array", "maxItems": 64, "items": {"type": "string", "minLength": 1}}},
                    "additionalProperties": False,
                },
            )
            self.register(definition, lambda args, r: grounding(), guarded)
        if inspector:
            definition = read_definition(
                "scene.inspect",
                "Generic node inspection; no specialist validation",
                {
                    "type": "object",
                    "required": ["targets"],
                    "properties": {"targets": {"type": "array", "minItems": 1, "maxItems": 64, "items": {"type": "string"}}},
                    "additionalProperties": False,
                },
                {"type": "object", "required": ["nodes"], "properties": {"nodes": {"type": "array"}}, "additionalProperties": False},
            )
            self.register(definition, lambda args, r: inspector(args["targets"]), guarded)
        if transform_inspector:
            definition = read_definition(
                "scene.transform_channels",
                "Read local move, rotate or scale channel values and edit blockers at the current frame",
                {
                    "type": "object",
                    "properties": {
                        "targets": {"type": "array", "minItems": 1, "maxItems": 16,
                                    "items": {"type": "string", "minLength": 1}},
                        "operation": {"enum": ["move", "rotate", "scale"]},
                    },
                    "required": ["targets"], "additionalProperties": False,
                },
                {
                    "type": "object", "required": ["frame", "nodes"],
                    "properties": {"frame": {"type": "number"}, "nodes": {"type": "array"}},
                    "additionalProperties": False,
                },
            )
            self.register(definition, lambda args, r: transform_inspector(args["targets"], args.get("operation")), guarded)
        reader_callbacks = dict(scene_readers or {})
        if scene_summary and "scene.summary" not in reader_callbacks:
            reader_callbacks["scene.summary"] = lambda args, r, fn=scene_summary: fn(r)
        if reader_callbacks:
            specs = _builtin_scene_reader_specs()
            for cap_name, callback in reader_callbacks.items():
                definition = specs.get(cap_name)
                if definition is not None and self.registry.get(cap_name) is None:
                    self.register(definition, callback, guarded)
        self.executor = ToolExecutor(self.registry, policy_engine=CapabilityPolicyEngine(), audit_sink=self.audit)

    def register(self, definition, callback, dispatcher):
        validate_definition(definition)
        if definition.risks != ("read_only",):
            raise AgentError("Phase 5 only accepts READ_ONLY")

        def facade(invocation):
            return {"status": "success", "data": callback(invocation.call.arguments, invocation.call.tool_call_id)}

        self.registry.register(SyncCapabilityHandler(definition, facade, dispatcher), replace=False)

    def search(self, query="", domains=(), limit=8):
        context = getattr(self, "context", None)
        names = sorted(d.name for d in self.registry.list_for_context(context))  # Core sole registry.
        cards = self.catalog()
        matched = []
        words = [w.casefold() for w in str(query or "").split() if w.strip()]
        domain_set = set(domains or ())
        for name in names:
            card = cards.get(name, {})
            if domain_set and not (domain_set & set(card.get("domains", ()))):
                continue
            haystack = " ".join([
                name,
                card.get("description", ""),
                " ".join(card.get("keywords", ())),
                " ".join(card.get("domains", ())),
            ]).casefold()
            if not words or any(word in haystack for word in words):
                matched.append(self.describe(name))
        return matched[: min(20, max(1, int(limit)))]

    def describe(self, name):
        handler = self.registry.get(name)
        if handler is None:
            raise AgentError("Capability unavailable: " + name)
        return handler.definition.model_copy(deep=True)

    def catalog(self, *, risk=None):
        """登録済みCapabilityのカード一覧を返す（UI/Router向け）。"""
        context = getattr(self, "context", None)
        result = {}
        for definition in sorted(self.registry.list_for_context(context), key=lambda d: d.name):
            if risk is not None and definition.risks[0] != risk:
                continue
            meta = self._catalog_meta.get(definition.name, {})
            result[definition.name] = catalog_card(
                definition,
                product=meta.get("product", ""),
                guide=meta.get("guide", ""),
            )
        return result

    def list_skills(self, query=""):
        return [
            {"name": "asset_checker", "available": self.registry.get("asset.validate") is not None},
            {"name": "lod_assistant", "available": self.registry.get("lod.analyze") is not None},
        ]

    def load_skill(self, name):
        from .skills import load_skill

        return load_skill(name)

    def _invocation(self, name, arguments, request_id, approval_id=None):
        context = ExecutionContext(
            request_id=request_id,
            execution_id="exec-" + uuid.uuid4().hex,
            actor=self._actor(),
            client=Client(client_id="mayaagent", name="MayaAgent", version="0.1.0"),
            scopes=ScopeSet(primary=ScopeRef(type="scene", id="current", provider="maya")),
            channel="maya",
        )
        return ToolInvocation(
            context=context,
            call=ToolCall(tool_call_id=request_id + "-" + uuid.uuid4().hex[:8], name=name, arguments=arguments),
            idempotency_key=context.execution_id,
            requested_at=datetime.now(timezone.utc).isoformat(),
            approval_id=approval_id,
        )

    @staticmethod
    def _actor():
        return Actor(
            actor_id="maya-user",
            actor_type="human",
            principal=Principal(
                principal_id="local-maya-user",
                principal_type="local",
                provider="maya",
                capabilities=("scene:read",),
            ),
        )

    def _run(self, coroutine_factory, timeout):
        # Core synchronous dispatcher runs off the UI thread and explicitly dispatches Maya work.
        def execute():
            self._thread_state.deadline = time.monotonic() + timeout
            return asyncio.run(coroutine_factory())

        return asyncio.wait_for(asyncio.to_thread(execute), timeout=timeout)

    def validate_arguments(self, name, arguments):
        """登録Schemaに対して引数を検証し、不足引数や型エラーを構造化して返す。"""
        from jsonschema import Draft202012Validator

        definition = self.describe(name)
        schema = definition.input_schema
        try:
            normalized = json.loads(json.dumps(arguments, allow_nan=False))
        except Exception:
            return {"valid": False, "missing": [], "errors": ["引数をJSONとしてシリアライズできません"]}

        if not isinstance(normalized, dict):
            return {"valid": False, "missing": [], "errors": ["引数はオブジェクト（辞書）である必要があります"]}

        validator = Draft202012Validator(schema)
        missing = []
        errors = []
        for err in sorted(validator.iter_errors(normalized), key=lambda e: list(e.path)):
            if err.validator == "required":
                for req in schema.get("required", []):
                    if req not in normalized and req not in missing:
                        missing.append(req)
            elif err.path and err.path[0] == "targets" and err.validator == "minItems":
                if "targets" not in missing:
                    missing.append("targets")
            else:
                path = ".".join(str(p) for p in err.path)
                errors.append(f"{path}: {err.message}" if path else err.message)

        return {"valid": not missing and not errors, "missing": missing, "errors": errors}

    def can_bind(self, name, arguments):
        """Hostが組み立てた引数が登録Schemaを満たすか。満たさないツールは案内のみになる。"""
        try:
            return self.validate_arguments(name, arguments)["valid"]
        except Exception:
            return False

    async def call(self, name, arguments, request_id, timeout=30):
        definition = self.describe(name)
        if definition.risks != ("read_only",):
            raise AgentError("write capability requires approval")
        invocation = self._invocation(name, arguments, request_id)
        result = await self._run(lambda: self.executor.execute(invocation), timeout)
        if result.status not in ("success", "partial"):
            raise AgentError(result.error.code if result.error else "CAPABILITY_" + result.status.upper())
        json.dumps(result.data, allow_nan=False)
        return result.data, invocation.context.execution_id, invocation.call.tool_call_id

    async def propose(self, name, arguments, request_id):
        """書き込みCapabilityの承認待ちを作る。Sceneには触れない。"""
        definition = self.describe(name)
        if definition.risks[0] not in self.WRITE_RISKS:
            raise AgentError("not a write capability")
        approval_id = "approval-" + uuid.uuid4().hex
        invocation = self._invocation(name, arguments, request_id, approval_id)
        result = await self._run(lambda: self.executor.execute(invocation), 10)
        if result.status != "pending_approval":
            raise AgentError(result.error.code if result.error else "CAPABILITY_" + result.status.upper())
        request = await self.executor.approval_store.get(approval_id)
        return {
            "approval_id": approval_id,
            "capability": name,
            "version": definition.version,
            "risk": definition.risks[0],
            "arguments": json.loads(json.dumps(arguments, allow_nan=False)),
            "expires_at": request.expires_at,
            "preconditions": list(definition.metadata["capability"]["preconditions"]),
            "supports_undo": bool(definition.metadata["capability"]["supports_undo"]),
            "execution_id": invocation.context.execution_id,
            "tool_call_id": invocation.call.tool_call_id,
        }

    async def decide(self, approval_id, approved):
        return await self.executor.decide_approval(
            ApprovalDecision(
                approval_id=approval_id,
                approver=self._actor(),
                approved=bool(approved),
                decided_at=datetime.now(timezone.utc).isoformat(),
            )
        )

    async def execute_approved(self, approval_id, timeout=60):
        """承認済みの1件だけを実行する。定義や引数が承認時から変わっていればCoreが拒否する。"""
        result = await self._run(lambda: self.executor.execute_approved(approval_id), timeout)
        if result.status not in ("success", "partial"):
            raise AgentError(result.error.code if result.error else "CAPABILITY_" + result.status.upper())
        json.dumps(result.data, allow_nan=False)
        return result.data
