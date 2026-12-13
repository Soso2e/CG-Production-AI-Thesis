# -*- coding: utf-8 -*-
"""LLM orchestration for safe declarative validator generation."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Callable

from custom_validation.definition import DefinitionError, with_source

from .client import OpenAICompatibleClient
from .schemas import agent_response_example, agent_response_schema

SYSTEM_INSTRUCTION = """You create declarative Asset Checker validator definitions.
Return one JSON object only. Never return Python, MEL, shell commands, markdown code fences, or prose.
Use only the supplied targets, metrics, operators, scopes, condition types, and schema fields.
Do not invent unsupported fields. Do not request scene mutation. Do not create auto-fix behavior.
If the request cannot be represented safely, return status=\"unsupported\".
Check the existing validator catalog and list likely duplicate names.
For condition fields unused by the selected condition type, return null.
The condition describes when an asset should be reported as a problem.
Do not include source metadata; the application adds it locally.
Validator id must match ^[a-z][a-z0-9_]{2,63}$: lowercase ASCII letters, digits, and underscores only, starting with a letter.
issue_template may use only these placeholders: {asset}, {actual}, {expected}, {metric}, {attribute}.
For a measured value such as triangle_count, put the metric name in {metric} and its measured value in {actual}; never invent a placeholder named after the metric.
"""


@dataclass(frozen=True)
class AgentResult:
    status: str
    definition: dict[str, Any] | None
    reason: str = ""
    required_capability: str = ""
    duplicate_candidates: tuple[str, ...] = ()
    provider: str = ""
    model: str = ""


class ValidatorAgent:
    def __init__(
        self,
        existing_catalog: list[dict[str, Any]],
        *,
        client_factory: Callable[..., OpenAICompatibleClient] = OpenAICompatibleClient,
        log_callback: Callable[[str], None] | None = None,
    ) -> None:
        self.existing_catalog = list(existing_catalog)
        self.client_factory = client_factory
        self.log_callback = log_callback

    def _log(self, message: str) -> None:
        if self.log_callback:
            self.log_callback(message)

    def _catalog_for_prompt(self) -> list[dict[str, Any]]:
        return [
            {
                "category": str(item.get("category", "")),
                "name": str(item.get("name", "")),
                "tooltip": str(item.get("tooltip", "")),
                "tags": list(item.get("tags", ())),
            }
            for item in self.existing_catalog
        ]

    def _messages(self, prompt: str, repair_error: str = "", previous: dict | None = None) -> list[dict[str, str]]:
        context = {
            "request": prompt,
            "existing_validators": self._catalog_for_prompt(),
            "privacy": (
                "No Maya scene nodes, mesh data, files, screenshots, or API keys are included. "
                "Generate a generic rule only."
            ),
        }
        if repair_error:
            context["repair"] = {
                "validation_error": repair_error,
                "previous_response": previous,
                "instruction": (
                    "Repair once using only supported schema fields. Return exactly one complete JSON object. "
                    "Correct the validation error rather than explaining it."
                ),
            }
        return [
            {"role": "system", "content": SYSTEM_INSTRUCTION},
            {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
        ]

    @staticmethod
    def _clean_condition(draft: dict[str, Any]) -> dict[str, Any]:
        result = dict(draft)
        condition = dict(result.get("condition") or {})
        result["condition"] = {key: value for key, value in condition.items() if value is not None}
        return result

    @staticmethod
    def _tokens(value: str) -> set[str]:
        return {
            token
            for token in re.split(r"[^a-z0-9\u3040-\u30ff\u3400-\u9fff]+", value.casefold())
            if len(token) >= 2
        }

    def _local_duplicates(self, definition: dict[str, Any]) -> list[str]:
        candidates: list[str] = []
        wanted = self._tokens(
            " ".join(
                [definition.get("name", ""), definition.get("tooltip", ""), *definition.get("tags", [])]
            )
        )
        for item in self.existing_catalog:
            name = str(item.get("name", ""))
            haystack = self._tokens(
                " ".join([name, str(item.get("tooltip", "")), *item.get("tags", ())])
            )
            if name.casefold() == str(definition.get("name", "")).casefold() or (
                wanted and len(wanted & haystack) / max(1, len(wanted)) >= 0.6
            ):
                candidates.append(name)
        return list(dict.fromkeys(candidates))[:10]

    def generate(self, prompt: str, runtime: dict[str, Any]) -> AgentResult:
        request_text = str(prompt or "").strip()
        if not request_text:
            raise ValueError("Validator作成依頼を入力してください。")
        client = self.client_factory(
            runtime["base_url"],
            timeout_seconds=runtime["timeout_seconds"],
            api_key=runtime["api_key"],
        )
        client.log_callback = self.log_callback
        client.reasoning = runtime.get("reasoning", "auto")
        client.error_log_callback = self.log_callback
        model = str(runtime.get("model", "") or "").strip()
        self._log(f"[AI AGENT] generation started prompt_chars={len(request_text)}")
        try:
            response = client.chat_json(
                model=model,
                messages=self._messages(request_text),
                schema_name="asset_checker_validator_draft",
                schema=agent_response_schema(),
                json_example=agent_response_example(),
                use_compatibility_mode=runtime["provider"] == "deepseek",
                disable_thinking=runtime["provider"] == "deepseek",
            )
        except Exception as error:
            self._log(f"[AI AGENT] generation failed: {type(error).__name__}: {error}")
            raise
        self._log(
            f"[AI PARSED] status={response.get('status', '-')} "
            f"definition={isinstance(response.get('definition'), dict)}"
        )
        return self._consume(response, request_text, runtime, client, model)

    def _consume(
        self,
        response: dict[str, Any],
        prompt: str,
        runtime: dict[str, Any],
        client: OpenAICompatibleClient,
        model: str,
    ) -> AgentResult:
        status = str(response.get("status", ""))
        if status == "unsupported":
            return AgentResult(
                status="unsupported",
                definition=None,
                reason=str(response.get("reason", "")),
                required_capability=str(response.get("required_capability", "")),
                duplicate_candidates=tuple(response.get("duplicate_candidates") or ()),
                provider=runtime["provider"],
                model=model,
            )
        draft = response.get("definition")
        if not isinstance(draft, dict):
            raise DefinitionError("AI応答にValidator定義がありません。")
        draft = self._clean_condition(draft)
        try:
            definition = with_source(draft, provider=runtime["provider"], model=model, prompt=prompt)
        except DefinitionError as first_error:
            self._log(f"[AI REPAIR] validation failed; requesting one repair: {first_error}")
            repaired = client.chat_json(
                model=model,
                messages=self._messages(prompt, str(first_error), response),
                schema_name="asset_checker_validator_repair",
                schema=agent_response_schema(),
                json_example=agent_response_example(),
                use_compatibility_mode=runtime["provider"] == "deepseek",
                disable_thinking=runtime["provider"] == "deepseek",
            )
            self._log(f"[AI REPAIR] response received status={repaired.get('status', '-')}")
            if repaired.get("status") != "ok" or not isinstance(repaired.get("definition"), dict):
                raise DefinitionError(f"AI定義の修復に失敗しました: {first_error}")
            definition = with_source(
                self._clean_condition(repaired["definition"]),
                provider=runtime["provider"],
                model=model,
                prompt=prompt,
            )
            response = repaired
        duplicates = list(response.get("duplicate_candidates") or [])
        duplicates.extend(self._local_duplicates(definition))
        return AgentResult(
            status="ok",
            definition=definition,
            reason=str(response.get("reason", "")),
            duplicate_candidates=tuple(list(dict.fromkeys(duplicates))[:10]),
            provider=runtime["provider"],
            model=model,
        )
