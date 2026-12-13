"""Opt-in capability mapping onto existing Tool/Policy/Executor contracts.

No Maya imports, product engines, second registry or execution runtime.
Host code owns registration, dispatch, policy and approval.
"""
from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from datetime import datetime, timezone
from typing import Callable

from jsonschema import Draft202012Validator
from referencing import Registry
from referencing.exceptions import NoSuchResource

from ..models import ApprovalRequest, CoreError, ToolDefinition, ToolInvocation, ToolResult
from ..runtime.policy import DefaultPolicyEngine, PolicyDecision

PROFILE_VERSION = 1
RISKS = frozenset({"read_only", "safe_write", "destructive_write", "arbitrary_script"})
DRAFT = "https://json-schema.org/draft/2020-12/schema"


def _json(value):
    # A JSON round trip isolates mutable nested data and rejects NaN/callables.
    return json.loads(json.dumps(value, allow_nan=False, sort_keys=True))


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def _no_remote(uri):
    raise NoSuchResource(ref=uri)


def _validator(schema):
    if not isinstance(schema, dict):
        raise ValueError("capability requires an explicit object schema")
    schema = _json(schema)
    if schema.get("$schema", DRAFT) != DRAFT:
        raise ValueError("capability schema must use Draft 2020-12")

    def local_refs(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key in ("$ref", "$dynamicRef") and (not isinstance(item, str) or not item.startswith("#")):
                    raise ValueError("external schema references are not allowed")
                local_refs(item)
        elif isinstance(value, list):
            for item in value:
                local_refs(item)

    local_refs(schema)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, registry=Registry(retrieve=_no_remote))


def validate_definition(definition: ToolDefinition):
    if not re.fullmatch(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+", definition.name):
        raise ValueError("capability name must be namespaced")
    if not definition.version.strip() or not definition.description.strip():
        raise ValueError("capability version and description are required")
    profile = definition.metadata.get("capability")
    required = {"contract_version", "selection", "preconditions", "verify", "supports_undo", "execution"}
    if not isinstance(profile, dict) or set(profile) != required:
        raise ValueError("capability profile is missing or has unknown fields")
    if type(profile["contract_version"]) is not int or profile["contract_version"] != PROFILE_VERSION:
        raise ValueError("unsupported capability contract version")
    if profile["selection"] not in ("none", "explicit_targets"):
        raise ValueError("unknown selection requirement")
    if not isinstance(profile["preconditions"], list) or not all(isinstance(x, str) and x.strip() for x in profile["preconditions"]):
        raise ValueError("preconditions must be a list of descriptions")
    if type(profile["verify"]) is not bool or type(profile["supports_undo"]) is not bool:
        raise ValueError("verify and supports_undo must be explicit booleans")
    if profile["execution"] != "sync":
        raise ValueError("async product jobs require a separate verified protocol")
    if len(definition.risks) != 1 or definition.risks[0] not in RISKS:
        raise ValueError("missing, unknown or ambiguous capability risk")
    expected = "never" if definition.risks == ("read_only",) else "always"
    if definition.confirmation_mode != expected:
        raise ValueError("risk and confirmation_mode conflict")
    _validator(definition.input_schema)
    _validator(definition.output_schema)
    return profile


class CapabilityPolicyEngine(DefaultPolicyEngine):
    """Explicit opt-in; DefaultPolicyEngine and legacy callers stay unchanged."""

    async def evaluate_tool(self, context, definition, call):
        try:
            validate_definition(definition)
            if call.name != definition.name:
                raise ValueError("tool name mismatch")
            _validator(definition.input_schema).validate(_json(call.arguments))
        except Exception:
            return PolicyDecision(effect="deny", reason_code="CAPABILITY_CONTRACT_INVALID",
                                  message="capability definition or arguments are invalid")
        # Script escape hatches are outside the capability MVP, even if approved.
        if definition.risks == ("arbitrary_script",):
            return PolicyDecision(effect="deny", reason_code="ARBITRARY_SCRIPT_DISABLED")
        return await super().evaluate_tool(context, definition, call)

    def approval_preview(self, definition, invocation):
        return {
            "arguments": _json(invocation.call.arguments),
            "definition_digest": _digest(definition.model_dump(mode="json")),
            "invocation_digest": _digest(invocation.model_dump(mode="json")),
            "capability": definition.name,
            "version": definition.version,
            "preconditions": deepcopy(definition.metadata["capability"]["preconditions"]),
        }

    async def validate_approval(self, request: ApprovalRequest, definition: ToolDefinition):
        try:
            if datetime.fromisoformat(request.expires_at.replace("Z", "+00:00")) <= datetime.now(timezone.utc):
                raise ValueError("approval expired")
            expected = self.approval_preview(definition, request.invocation)
            if request.preview != expected:
                raise ValueError("approval binding changed")
        except (ValueError, TypeError, KeyError):
            return PolicyDecision(effect="deny", reason_code="CAPABILITY_APPROVAL_STALE",
                                  message="approval expired or approved operation changed")
        return await self.evaluate_tool(request.context, definition, request.invocation.call)


class SyncCapabilityHandler:
    """Sync facade -> async ToolHandler via an explicit Host dispatcher.

    dispatcher(callback) must return its result after running on the correct
    product thread; this adapter never assumes a thread pool is Maya-safe.
    facade(invocation) returns a JSON-compatible ToolResult field mapping.
    """

    def __init__(self, definition: ToolDefinition, facade: Callable, dispatcher: Callable):
        validate_definition(definition)
        self.definition = definition.model_copy(deep=True)
        self.facade = facade
        self.dispatcher = dispatcher

    async def invoke(self, invocation: ToolInvocation) -> ToolResult:
        try:
            validate_definition(self.definition)
            _validator(self.definition.input_schema).validate(_json(invocation.call.arguments))
            raw = self.dispatcher(lambda: self.facade(invocation.model_copy(deep=True)))
            # Product metrics, statuses, units, conditions, target and unchecked
            # items stay in data/metadata without inventing missing measurements.
            result = ToolResult.model_validate({
                **_json(raw), "tool_call_id": invocation.call.tool_call_id,
                "tool_name": self.definition.name,
            })
            if result.status not in {"success", "partial", "failed", "skipped"}:
                raise ValueError("unknown execution status")
            if result.status in {"success", "partial"}:
                _validator(self.definition.output_schema).validate(_json(result.data))
            return result
        except Exception:
            # Exception text and Scene arguments can contain secrets. Preserve
            # the distinction from asset findings while returning a safe error.
            return ToolResult(tool_call_id=invocation.call.tool_call_id,
                              tool_name=self.definition.name, status="failed",
                              error=CoreError(code="CAPABILITY_EXECUTION_ERROR",
                                              message="capability execution or result validation failed",
                                              category="validation"))
