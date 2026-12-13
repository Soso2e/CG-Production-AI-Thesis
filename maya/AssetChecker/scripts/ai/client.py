# -*- coding: utf-8 -*-
"""Small OpenAI-compatible client using only Python's standard library where possible."""

from __future__ import annotations

import json
import re
import ssl
import time
from typing import Any, Callable, Iterable
from urllib import error, request

from .settings_store import normalize_base_url


class AIClientError(RuntimeError):
    pass


class AITransportError(AIClientError):
    """Transient connection failure; provider bodies stay out of repair prompts."""


class AIResponseParseError(AIClientError):
    """Raised when a successful endpoint response has no usable JSON content."""


class AIHTTPError(AIClientError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class AIEmptyResponseError(AIResponseParseError):
    pass


class AIReasoningOnlyError(AIResponseParseError):
    pass


class AISchemaError(AIResponseParseError):
    def __init__(self, message: str, parsed: Any = None):
        super().__init__(message)
        self.parsed = parsed


class AITokenLimitError(AIClientError):
    pass


def _create_ssl_context() -> ssl.SSLContext:
    """Create an SSL context that prefers certifi's CA bundle when available."""
    try:
        import certifi
    except ImportError:
        return ssl.create_default_context()
    return ssl.create_default_context(cafile=certifi.where())


def parse_json_content(content: Any) -> dict[str, Any]:
    """Return the first complete JSON object embedded in an AI response.

    OpenAI-compatible providers occasionally wrap a valid JSON object in prose,
    markdown fences, or append a second object. ``json.loads`` rejects those
    responses with ``Extra data``. Scan from each object opener with
    ``JSONDecoder.raw_decode`` instead so one complete object can be recovered
    without greedily spanning from the first ``{`` to the last ``}``.
    """
    if isinstance(content, dict):
        return content
    if not isinstance(content, str):
        raise AIResponseParseError("AI応答本文が文字列ではありません。")

    # 一部の互換APIは本文先頭にUTF-8 BOMを付ける。JSONとしては不要なので除去する。
    text = content.lstrip("\ufeff").strip()
    # Never recover a JSON example embedded in reasoning as the final response.
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    if "<think>" in text:
        raise AIReasoningOnlyError("AIの検討が完了せず、回答本文がありません。")
    if not text:
        raise AIEmptyResponseError("AI応答のJSON本文が空です。")

    decoder = json.JSONDecoder()

    # Fast path: providers that obey the JSON-only contract.
    try:
        payload = json.loads(text)
    except ValueError:
        payload = None
    else:
        if isinstance(payload, dict):
            return payload
        raise AIResponseParseError("AI応答はJSON objectである必要があります。")

    # Recovery path: tolerate prose/fences/trailing data and recover the first
    # complete JSON object. Starting only at ``{`` avoids accepting a top-level
    # array, which is outside this client's response contract.
    for index, char in enumerate(text):
        if char != "{":
            continue
        try:
            candidate, _ = decoder.raw_decode(text[index:])
        except ValueError:
            continue
        if isinstance(candidate, dict):
            return candidate

    raise AIResponseParseError("AI応答をJSONとして解析できません。")


class OpenAICompatibleClient:
    def __init__(self, base_url: str, *, timeout_seconds: float, api_key: str) -> None:
        self.base_url = normalize_base_url(base_url)
        self.timeout_seconds = float(timeout_seconds)
        self.api_key = api_key or "local"
        self.ssl_context = _create_ssl_context()
        self.log_callback: Callable[[str], None] | None = None
        self.error_log_callback: Callable[[str], None] | None = None
        self.reasoning = "auto"
        self.last_call = {}
        self.calls = []
        self._reasoning_cache = {}
        self.cancel_event = None

    def _check_cancel(self):
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise AIClientError("キャンセルしました。")

    def _log(self, message: str) -> None:
        if self.log_callback:
            self.log_callback(message)

    def _log_error(self, message: str) -> None:
        if self.error_log_callback:
            self.error_log_callback(message)

    def _request_json(self, method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        self._check_cancel()
        # LM Studio capability discovery lives beside /v1, at /api/v1/models.
        url = (self.base_url[:-3] if path.startswith("/api/") and self.base_url.endswith("/v1") else self.base_url) + "/" + path.lstrip("/")
        body = None
        headers = {"Accept": "application/json", "Authorization": f"Bearer {self.api_key}"}
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = request.Request(url, data=body, headers=headers, method=method.upper())
        try:
            with request.urlopen(
                req,
                timeout=self.timeout_seconds,
                context=self.ssl_context,
            ) as response:
                raw = response.read().decode("utf-8")
        except error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            raise AIHTTPError(exc.code, f"AI endpoint HTTP {exc.code}: {detail or exc.reason}") from exc
        except error.URLError as exc:
            raise AITransportError(f"AI endpointへ接続できません: {exc.reason}") from exc
        except OSError as exc:
            raise AITransportError(f"AI endpoint通信に失敗しました: {exc}") from exc
        try:
            parsed = json.loads(raw)
        except ValueError as exc:
            raise AIClientError("AI endpointがJSON以外を返しました。") from exc
        if not isinstance(parsed, dict):
            raise AIClientError("AI endpoint応答の形式が正しくありません。")
        return parsed

    def list_models(self) -> list[str]:
        response = self._request_json("GET", "/models")
        return [
            str(item["id"])
            for item in response.get("data", [])
            if isinstance(item, dict) and item.get("id")
        ]

    def reasoning_options(self, model):
        if model not in self._reasoning_cache:
            try:
                response = self._request_json("GET", "/api/v1/models")
                options = []
                for item in response.get("models", []):
                    ids = [item.get("key"), *[i.get("id") for i in item.get("loaded_instances", [])]]
                    if model in ids:
                        options = item.get("capabilities", {}).get("reasoning", {}).get("allowed_options", [])
                        break
                self._reasoning_cache[model] = [v for v in options if v in ("off", "on", "low", "medium", "high")]
            except (AIClientError, AttributeError, TypeError):
                self._reasoning_cache[model] = []
        return self._reasoning_cache[model]

    def chat_json(
        self,
        *,
        model: str,
        messages: Iterable[dict[str, Any]],
        schema_name: str,
        schema: dict[str, Any],
        json_example: dict[str, Any] | None = None,
        temperature: float = 0.1,
        max_tokens: int = 4096,
        use_compatibility_mode: bool = False,
        disable_thinking: bool = False,
        retry_schema_errors: bool = True,
        normalizer: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        self._check_cancel()
        if not model:
            raise AIClientError("Model IDを指定してください。")
        message_list = list(messages)
        started = time.perf_counter()
        self.last_call = {"model": model, "attempts": 0, "schema_valid": False, "elapsed_seconds": 0.0,
                          "reasoning": self.reasoning}
        self.calls.append(self.last_call)
        self._log(f"[AI REQUEST] model={model} messages={len(message_list)} schema={schema_name}")
        base_payload = {
            "model": model,
            "messages": message_list,
            "temperature": float(temperature),
            "max_tokens": int(max_tokens),
            "stream": False,
        }
        if disable_thinking:
            base_payload["thinking"] = {"type": "disabled"}
        elif self.reasoning != "auto":
            if self.reasoning not in self.reasoning_options(model):
                raise AIClientError("このモデル・接続先では指定した検討設定の対応を確認できません。AI設定を「モデルの標準」に戻してください。")
        # LM Studio's public off/on values belong to its native reasoning API.
        # Chat Completions documentation doesn't define their wire mapping.
        # Use that documented API explicitly rather than guessing aliases.
        native_mode = not disable_thinking and self.reasoning != "auto"
        self.last_call["endpoint"] = "native" if native_mode else "openai-compatible"

        def consume(payload):
            self._check_cancel()
            self.last_call["attempts"] += 1
            try:
                if native_mode:
                    native = {"model": model, "reasoning": self.reasoning, "store": False,
                              "stream": False, "temperature": float(temperature), "max_output_tokens": int(max_tokens),
                              "system_prompt": "\n\n".join(str(m["content"]) for m in payload["messages"] if m["role"] == "system"),
                              "input": [{"type": "text", "content": str(m["content"])} for m in payload["messages"] if m["role"] != "system"]}
                    raw = self._request_json("POST", "/api/v1/chat", native)
                    output = raw.get("output", [])
                    response = {"choices": [{"finish_reason": "stop", "message": {
                        "content": "\n".join(str(i.get("content", "")) for i in output if i.get("type") == "message"),
                        "reasoning": "\n".join(str(i.get("content", "")) for i in output if i.get("type") == "reasoning")}}]}
                    stats = raw.get("stats", {})
                    if stats.get("total_output_tokens", 0) >= max_tokens:
                        response["choices"][0]["finish_reason"] = "length"
                else:
                    response = self._request_json("POST", "/chat/completions", payload)
                raw_parsed = self._content(response)
                parsed = (
                    normalizer(raw_parsed)
                    if normalizer is not None and isinstance(raw_parsed, dict)
                    else raw_parsed
                )
                if "properties" in schema:
                    from python_validation.contracts import validate, ContractError
                    try:
                        validate(parsed, schema, "AI応答")
                    except ContractError as error:
                        raise AISchemaError("AIの回答形式が指定条件に一致しません: " + str(error), parsed=raw_parsed) from error
                self.last_call["schema_valid"] = True
                return parsed
            finally:
                self.last_call["elapsed_seconds"] = time.perf_counter() - started

        def compatibility_payload() -> dict[str, Any]:
            example = json_example if isinstance(json_example, dict) else {}
            payload = dict(base_payload)
            payload["messages"] = [
                {
                    "role": "system",
                    "content": (
                        "Return one complete valid JSON object only. Match this JSON Schema exactly; "
                        "include every required field, use null for unused nullable fields, and close "
                        "all strings, arrays, and objects. The following JSON is a format example only; "
                        "infer every value from the actual request and never copy example values: "
                        + json.dumps(example, ensure_ascii=False, separators=(",", ":"))
                        + ". Schema: "
                        + json.dumps(schema, ensure_ascii=False, separators=(",", ":"))
                    ),
                },
                *message_list,
            ]
            payload["response_format"] = {"type": "json_object"}
            return payload

        def request_compatibility(*, retry: bool = False) -> dict[str, Any]:
            payload = compatibility_payload()
            if retry:
                payload["messages"] = [
                    *payload["messages"],
                    {
                        "role": "user",
                        "content": (
                            "The previous response was empty or malformed. Generate the requested "
                            "result again and return exactly one complete JSON object."
                        ),
                    },
                ]
            try:
                return consume(payload)
            except AIResponseParseError as exc:
                if isinstance(exc, AISchemaError) and not retry_schema_errors:
                    raise
                self._log_error(f"[AI ERROR] JSON解析前のAI出力: {exc}")
                if retry:
                    raise type(exc)(
                        f"AI応答のJSON解析に2回失敗しました: {exc}"
                    ) from exc
                self._log(f"[AI RETRY] JSON content unusable; retrying once: {exc}")
                return request_compatibility(retry=True)

        if use_compatibility_mode or native_mode:
            self._log("[AI MODE] using native JSON prompt mode" if native_mode else "[AI MODE] using json_object compatibility mode directly")
            result = request_compatibility()
            self._log("[AI RESPONSE] compatibility response received")
            return result

        strict_payload = dict(base_payload)
        strict_payload["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": schema_name, "strict": True, "schema": schema},
        }
        try:
            result = consume(strict_payload)
            self._log("[AI RESPONSE] strict response_format accepted")
            return result
        except AIClientError as exc:
            if isinstance(exc, AISchemaError) and not retry_schema_errors:
                raise
            self._log(f"[AI STRICT] failed: {exc}")
            if not isinstance(exc, AIResponseParseError) and not (isinstance(exc, AIHTTPError) and exc.status in (400, 422)):
                raise
        self._log("[AI FALLBACK] retrying with json_object compatibility mode")
        result = request_compatibility()
        self._log("[AI RESPONSE] compatibility response received")
        return result

    def _content(self, response: dict[str, Any]) -> dict[str, Any]:
        try:
            choice = response["choices"][0]
            content = choice["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise AIClientError("AI応答にchoices[0].message.contentがありません。") from exc
        finish_reason = str(choice.get("finish_reason") or "unknown")
        self.last_call["finish_reason"] = finish_reason
        usage = response.get("usage") if isinstance(response.get("usage"), dict) else {}
        details = usage.get("completion_tokens_details")
        details = details if isinstance(details, dict) else {}
        self._log(
            f"[AI USAGE] finish_reason={finish_reason} "
            f"completion_tokens={usage.get('completion_tokens', '-')} "
            f"reasoning_tokens={details.get('reasoning_tokens', '-')}"
        )
        if isinstance(content, str):
            preview = content if len(content) <= 4000 else content[:4000] + "…(truncated)"
            self._log(f"[AI CONTENT] {preview}")
        else:
            self._log(f"[AI CONTENT] unexpected type={type(content).__name__}")
        if finish_reason == "length":
            raise AITokenLimitError(
                "AI応答が出力上限に達し、JSONが途中で切れました。出力上限を増やして再実行してください。"
            )
        try:
            if not content and (choice["message"].get("reasoning_content") or choice["message"].get("reasoning")):
                raise AIReasoningOnlyError("AIは検討内容だけを返しました。回答本文がありません。モデルの検討設定や出力上限を確認してください。")
            parsed = parse_json_content(content)
        except AIClientError as exc:
            self._log(f"[AI JSON] parse failed: {exc}")
            if isinstance(content, str):
                diagnostic = repr(content[:4000])
                self._log(f"[AI JSON] raw repr={diagnostic}")
            raise
        self._log(f"[AI JSON] parse succeeded keys={','.join(sorted(parsed))}")
        return parsed
