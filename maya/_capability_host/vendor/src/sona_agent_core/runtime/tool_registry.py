from __future__ import annotations

from ..models import ExecutionContext, ToolDefinition, ToolInvocation, ToolResult


class InMemoryToolRegistry:
    def __init__(self) -> None:
        self._handlers: dict[str, object] = {}

    def register(self, handler, *, replace: bool = True) -> None:
        if not replace and handler.definition.name in self._handlers:
            raise ValueError("duplicate tool name: " + handler.definition.name)
        self._handlers[handler.definition.name] = handler

    def get(self, name: str):
        return self._handlers.get(name)

    def list_for_context(self, context: ExecutionContext) -> tuple[ToolDefinition, ...]:
        return tuple(handler.definition for handler in self._handlers.values())

    async def invoke(self, invocation: ToolInvocation) -> ToolResult:
        handler = self.get(invocation.call.name)
        if handler is None:
            raise KeyError(invocation.call.name)
        return await handler.invoke(invocation)

