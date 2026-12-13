from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from ..models import ApprovalDecision, ApprovalRequest, CoreError, ExecutionContext, ToolInvocation, ToolResult
from ..models.audit import AuditEvent
from .approval_store import InMemoryApprovalStore
from .audit_sink import MemoryAuditSink
from .policy import DefaultPolicyEngine
from .tool_registry import InMemoryToolRegistry


class ToolExecutor:
    def __init__(
        self,
        registry: InMemoryToolRegistry,
        policy_engine: DefaultPolicyEngine | None = None,
        approval_store: InMemoryApprovalStore | None = None,
        audit_sink: MemoryAuditSink | None = None,
        approval_ttl_seconds: int = 600,
    ) -> None:
        self.registry = registry
        self.policy_engine = policy_engine or DefaultPolicyEngine()
        self.approval_store = approval_store or InMemoryApprovalStore()
        self.audit_sink = audit_sink or MemoryAuditSink()
        self.approval_ttl_seconds = approval_ttl_seconds
        self._idempotent_results: dict[str, tuple[dict[str, object], ToolResult]] = {}

    def _json_value(self, value: object) -> object:
        if hasattr(value, "model_dump"):
            return self._json_value(value.model_dump())
        if isinstance(value, dict):
            return {str(key): self._json_value(subvalue) for key, subvalue in sorted(value.items(), key=lambda item: str(item[0]))}
        if isinstance(value, list):
            return [self._json_value(item) for item in value]
        if isinstance(value, tuple):
            return [self._json_value(item) for item in value]
        if isinstance(value, set):
            return sorted((self._json_value(item) for item in value), key=lambda item: json.dumps(item, sort_keys=True, separators=(",", ":"), ensure_ascii=False))
        return value

    def _idempotency_payload(self, invocation: ToolInvocation) -> dict[str, object]:
        return {
            "tool_name": invocation.call.name,
            "arguments": self._json_value(invocation.call.arguments),
        }

    def _idempotency_fingerprint(self, payload: dict[str, object]) -> str:
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    async def _emit_audit(
        self,
        context: ExecutionContext,
        status: str,
        invocation: ToolInvocation,
        *,
        error: CoreError | None = None,
        approval_id: str | None = None,
        result: ToolResult | None = None,
        event_type: str = "tool.completed",
        metadata: dict[str, object] | None = None,
    ) -> None:
        if result is not None and result.metadata:
            metadata = {**result.metadata, **(metadata or {})}
        event = AuditEvent(
            event_id=f"audit-{uuid4()}",
            event_type=event_type,
            occurred_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            context=context,
            actor=context.actor,
            client=context.client,
            scope=context.scopes.primary,
            tool_name=invocation.call.name,
            tool_call_id=invocation.call.tool_call_id,
            approval_id=approval_id,
            status=status,
            before=result.before if result is not None else None,
            after=result.after if result is not None else None,
            error=error,
            metadata=metadata or {},
        )
        await self.audit_sink.emit(event)

    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        definition = self.registry.get(invocation.call.name)
        if definition is None:
            result = ToolResult(
                tool_call_id=invocation.call.tool_call_id,
                tool_name=invocation.call.name,
                status="failed",
                error=CoreError(
                    code="TOOL_NOT_FOUND",
                    message="tool not found",
                    category="not_found",
                ),
            )
            await self._emit_audit(
                invocation.context,
                result.status,
                invocation,
                error=result.error,
                result=result,
                event_type="tool.failed",
            )
            return result
        if not invocation.context.scopes.primary:
            raise ValueError("scope required")
        decision = await self.policy_engine.evaluate_tool(invocation.context, definition.definition, invocation.call)
        if decision.effect == "deny":
            result = ToolResult(
                tool_call_id=invocation.call.tool_call_id,
                tool_name=invocation.call.name,
                status="denied",
                error=CoreError(code=decision.reason_code, message=decision.message or "denied", category="authorization"),
            )
            await self._emit_audit(
                invocation.context,
                result.status,
                invocation,
                error=result.error,
                result=result,
                event_type="tool.denied",
                metadata={"reason_code": decision.reason_code},
            )
            return result
        if decision.effect == "require_approval" or definition.definition.confirmation_mode == "always":
            created_at = datetime.fromisoformat(invocation.requested_at.replace("Z", "+00:00"))
            request = ApprovalRequest(
                approval_id=invocation.approval_id or f"approval-{uuid4()}",
                context=invocation.context,
                invocation=invocation,
                summary=f"Approve {invocation.call.name}",
                risk_summary=None,
                preview=(self.policy_engine.approval_preview(definition.definition, invocation)
                         if hasattr(self.policy_engine, "approval_preview")
                         else invocation.call.arguments),
                required_approver=decision.required_approver,
                status="pending",
                created_at=invocation.requested_at,
                expires_at=(created_at + timedelta(seconds=self.approval_ttl_seconds)).astimezone(timezone.utc).isoformat(timespec="seconds"),
            )
            await self.approval_store.create(request)
            result = ToolResult(
                tool_call_id=invocation.call.tool_call_id,
                tool_name=invocation.call.name,
                status="pending_approval",
                message="approval required",
            )
            await self._emit_audit(
                invocation.context,
                result.status,
                invocation,
                approval_id=request.approval_id,
                result=result,
                event_type="approval.requested",
                metadata={"idempotency_key": invocation.idempotency_key},
            )
            return result

        return await self._execute_tool(invocation)

    async def decide_approval(self, decision: ApprovalDecision) -> ApprovalRequest:
        existing = await self.approval_store.get(decision.approval_id)
        if existing is not None and existing.status == "expired":
            await self._emit_audit(
                existing.context, "expired", existing.invocation, approval_id=existing.approval_id,
                event_type="approval.expired", metadata={"idempotency_key": existing.invocation.idempotency_key},
            )
            raise ValueError("approval is expired")
        request = await self.approval_store.decide(decision)
        await self._emit_audit(
            request.context,
            request.status,
            request.invocation,
            approval_id=request.approval_id,
            event_type="approval.approved" if decision.approved else "approval.rejected",
            metadata={"idempotency_key": request.invocation.idempotency_key},
        )
        return request

    async def execute_approved(self, approval_id: str) -> ToolResult:
        request = await self.approval_store.get(approval_id)
        if request is None:
            raise KeyError(approval_id)
        if request.status == "expired":
            await self._emit_audit(
                request.context,
                "expired",
                request.invocation,
                approval_id=approval_id,
                event_type="approval.expired",
                metadata={"idempotency_key": request.invocation.idempotency_key},
            )
            raise ValueError("approval is expired")
        # Optional capability policy binds approval to the registered definition
        # and immutable preview. Legacy policy/approval behavior is preserved.
        validator = getattr(self.policy_engine, "validate_approval", None)
        if validator is not None:
            handler = self.registry.get(request.invocation.call.name)
            if handler is None:
                raise KeyError(request.invocation.call.name)
            decision = await validator(request, handler.definition)
            if decision.effect == "deny":
                result = ToolResult(
                    tool_call_id=request.invocation.call.tool_call_id,
                    tool_name=request.invocation.call.name,
                    status="denied",
                    error=CoreError(code=decision.reason_code,
                                    message=decision.message or "denied",
                                    category="authorization"),
                )
                await self._emit_audit(request.context, "denied", request.invocation,
                                       approval_id=approval_id, error=result.error,
                                       result=result, event_type="tool.denied")
                return result
        consumed = await self.approval_store.consume(approval_id)
        invocation = consumed.invocation.model_copy(update={"approval_id": approval_id})
        return await self._execute_tool(invocation)

    async def _execute_tool(self, invocation: ToolInvocation) -> ToolResult:
        definition = self.registry.get(invocation.call.name)
        if definition is None:
            raise KeyError(invocation.call.name)

        payload = self._idempotency_payload(invocation)
        fingerprint = self._idempotency_fingerprint(payload)
        key = invocation.idempotency_key
        existing = self._idempotent_results.get(key)
        if existing is not None:
            stored_payload, stored_result = existing
            if stored_payload != payload:
                result = ToolResult(
                    tool_call_id=invocation.call.tool_call_id,
                    tool_name=invocation.call.name,
                    status="conflict",
                    error=CoreError(
                        code="IDEMPOTENCY_CONFLICT",
                        message="idempotency key already used for different operation",
                        category="conflict",
                    ),
                )
                await self._emit_audit(
                    invocation.context,
                    result.status,
                    invocation,
                    error=result.error,
                    result=result,
                    event_type="tool.failed",
                    metadata={"idempotency_conflict": True},
                )
                return result
            await self._emit_audit(
                invocation.context,
                stored_result.status,
                invocation,
                result=stored_result,
                event_type="tool.idempotency_hit",
                metadata={"idempotency_key": key, "idempotency_cache_hit": True, "idempotency_fingerprint": fingerprint},
            )
            return stored_result

        reserve = getattr(self.approval_store, "reserve_execution", None)
        if definition.definition.idempotent and reserve is not None:
            state, result_json = await reserve(key, fingerprint, invocation.requested_at)
            if state == "conflict":
                result = ToolResult(
                    tool_call_id=invocation.call.tool_call_id,
                    tool_name=invocation.call.name,
                    status="conflict",
                    error=CoreError(code="IDEMPOTENCY_CONFLICT", message="idempotency key already used for different operation", category="conflict"),
                )
                await self._emit_audit(invocation.context, result.status, invocation, error=result.error, result=result, event_type="tool.failed", metadata={"idempotency_key": key})
                return result
            if state != "new":
                if result_json:
                    stored_result = ToolResult.model_validate_json(result_json)
                    self._idempotent_results[key] = (payload, stored_result)
                    await self._emit_audit(invocation.context, stored_result.status, invocation, approval_id=invocation.approval_id, result=stored_result, event_type="tool.idempotency_hit", metadata={"idempotency_key": key, "persistent": True})
                    return stored_result
                result = ToolResult(
                    tool_call_id=invocation.call.tool_call_id,
                    tool_name=invocation.call.name,
                    status="conflict",
                    error=CoreError(code="IDEMPOTENCY_IN_PROGRESS", message="operation already started", category="conflict", retryable=False),
                )
                await self._emit_audit(invocation.context, result.status, invocation, approval_id=invocation.approval_id, error=result.error, result=result, event_type="tool.idempotency_hit", metadata={"idempotency_key": key, "persistent": True})
                return result

        handler = definition
        await self._emit_audit(
            invocation.context,
            "started",
            invocation,
            approval_id=invocation.approval_id,
            event_type="tool.started",
            metadata={"idempotency_key": key},
        )
        result = await handler.invoke(invocation)
        self._idempotent_results[key] = (payload, result)
        complete = getattr(self.approval_store, "complete_execution", None)
        if definition.definition.idempotent and complete is not None:
            await complete(key, "completed" if result.status == "success" else "failed", result.model_dump_json())
        await self._emit_audit(
            invocation.context,
            result.status,
            invocation,
            result=result,
            event_type="tool.completed" if result.status == "success" else "tool.failed",
            approval_id=invocation.approval_id,
            metadata={"idempotency_key": key, "idempotency_fingerprint": fingerprint},
        )
        return result
