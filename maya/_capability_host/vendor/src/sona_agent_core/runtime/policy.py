from __future__ import annotations

from ..models import CoreError, ExecutionContext, ToolCall, ToolDefinition
from ..models.base import CoreModel


class PolicyDecision(CoreModel):
    effect: str
    reason_code: str
    message: str | None = None
    required_approver: str | None = None
    matched_rules: tuple[str, ...] = ()
    metadata: dict[str, object] = {}


class DefaultPolicyEngine:
    async def evaluate_tool(
        self,
        context: ExecutionContext,
        definition: ToolDefinition,
        call: ToolCall,
    ) -> PolicyDecision:
        missing = tuple(
            capability
            for capability in definition.required_capabilities
            if capability not in context.actor.principal.capabilities
        )
        if missing:
            return PolicyDecision(
                effect="deny",
                reason_code="CAPABILITY_INSUFFICIENT",
                message="required capability missing",
                metadata={"missing_capabilities": missing},
            )
        if definition.confirmation_mode == "always":
            return PolicyDecision(
                effect="require_approval",
                reason_code="APPROVAL_REQUIRED",
                message="approval is required",
            )
        return PolicyDecision(effect="allow", reason_code="ALLOW")

    async def evaluate_disclosure(
        self,
        context: ExecutionContext,
        sources: tuple[object, ...],
        target_scope: object,
    ) -> PolicyDecision:
        return PolicyDecision(effect="allow", reason_code="ALLOW")
