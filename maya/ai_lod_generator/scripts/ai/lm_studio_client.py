# -*- coding: utf-8 -*-
"""Minimal OpenAI-compatible client using Python stdlib only.

The historical module/class name is kept for backward compatibility with the
existing LM Studio integration. Remote providers such as DeepSeek can use the
same Chat Completions interface when explicitly enabled in the UI.
"""

from __future__ import annotations

import base64
import json
import mimetypes
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
from urllib import error, request

from .config import normalize_base_url


class LMStudioError(RuntimeError):
    """Raised when an OpenAI-compatible endpoint cannot return a usable response."""


def image_data_url(path: str) -> str:
    """Encode an image file as a data URL for vision chat input."""
    image_path = Path(path)
    if not image_path.is_file():
        raise LMStudioError("プレビュー画像が見つかりません: {0}".format(path))
    mime_type = mimetypes.guess_type(str(image_path))[0] or "image/png"
    encoded = base64.b64encode(image_path.read_bytes()).decode("ascii")
    return "data:{0};base64,{1}".format(mime_type, encoded)


def parse_json_content(content: Any) -> Dict[str, Any]:
    """Parse a JSON object from a chat-completion content field."""
    if isinstance(content, dict):
        return content
    if not isinstance(content, str):
        raise LMStudioError("AI応答本文が文字列ではありません。")

    text = content.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()

    try:
        parsed = json.loads(text)
    except ValueError as exc:
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            raise LMStudioError("AI応答をJSONとして解析できません。") from exc
        try:
            parsed = json.loads(text[start : end + 1])
        except ValueError as nested:
            raise LMStudioError("AI応答をJSONとして解析できません。") from nested

    if not isinstance(parsed, dict):
        raise LMStudioError("AIの構造化応答はJSON objectである必要があります。")
    return parsed


EMPTY_CONTENT = "AI endpointが空のcontentを返しました。"


class LMStudioClient(object):
    """Small HTTP client for OpenAI-compatible `/models` and `/chat/completions`."""

    def __init__(
        self,
        base_url: str,
        timeout_seconds: float = 90.0,
        api_token: str = "lm-studio",
    ):
        self.base_url = normalize_base_url(base_url)
        self.timeout_seconds = float(timeout_seconds)
        self.api_token = api_token or "lm-studio"

    def _request_json(
        self,
        method: str,
        path: str,
        payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        url = self.base_url + "/" + path.lstrip("/")
        body = None
        headers = {
            "Accept": "application/json",
            "Authorization": "Bearer {0}".format(self.api_token),
        }
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"

        req = request.Request(url, data=body, headers=headers, method=method.upper())
        try:
            with request.urlopen(req, timeout=self.timeout_seconds) as response:
                raw = response.read().decode("utf-8")
        except error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            raise LMStudioError(
                "AI endpoint HTTP {0}: {1}".format(exc.code, detail or exc.reason)
            ) from exc
        except error.URLError as exc:
            raise LMStudioError("AI endpointへ接続できません: {0}".format(exc.reason)) from exc
        except OSError as exc:
            raise LMStudioError("AI endpoint通信に失敗しました: {0}".format(exc)) from exc

        try:
            parsed = json.loads(raw)
        except ValueError as exc:
            raise LMStudioError("AI endpointがJSON以外を返しました。") from exc
        if not isinstance(parsed, dict):
            raise LMStudioError("AI endpoint応答の形式が正しくありません。")
        return parsed

    def list_models(self) -> List[str]:
        """List model identifiers exposed by the OpenAI-compatible endpoint."""
        payload = self._request_json("GET", "/models")
        models = payload.get("data") or []
        result = []
        for item in models:
            if isinstance(item, dict) and item.get("id"):
                result.append(str(item["id"]))
        return result

    def _completion_payload(
        self,
        model: str,
        messages: Iterable[Dict[str, Any]],
        temperature: float,
        max_tokens: int,
        response_format: Dict[str, Any],
    ) -> Dict[str, Any]:
        payload = {
            "model": model,
            "messages": list(messages),
            "temperature": float(temperature),
            "max_tokens": int(max_tokens),
            "stream": False,
            "response_format": response_format,
        }
        if "api.deepseek.com" in self.base_url:
            # Thinking is on by default and eats max_tokens, leaving content empty.
            payload["thinking"] = {"type": "disabled"}
        return payload

    def _content_from_response(self, response: Dict[str, Any]) -> Dict[str, Any]:
        try:
            choice = response["choices"][0]
            content = choice["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LMStudioError("AI応答にchoices[0].message.contentがありません。") from exc
        if content in (None, ""):
            raise LMStudioError(
                "{0}(finish_reason={1})".format(EMPTY_CONTENT, choice.get("finish_reason"))
            )
        return parse_json_content(content)

    def chat_json(
        self,
        model: str,
        messages: Iterable[Dict[str, Any]],
        schema_name: str,
        schema: Dict[str, Any],
        temperature: float = 0.1,
        max_tokens: int = 1200,
    ) -> Dict[str, Any]:
        """Request JSON, preferring strict JSON Schema and falling back to JSON Object mode."""
        if not model:
            raise LMStudioError("AI model IDが指定されていません。")
        message_list = list(messages)
        strict_payload = self._completion_payload(
            model,
            message_list,
            temperature,
            max_tokens,
            {
                "type": "json_schema",
                "json_schema": {
                    "name": schema_name,
                    "strict": True,
                    "schema": schema,
                },
            },
        )
        try:
            return self._content_from_response(
                self._request_json("POST", "/chat/completions", strict_payload)
            )
        except LMStudioError as exc:
            error_text = str(exc)
            if EMPTY_CONTENT in error_text:
                # Reasoning models can spend the whole budget before writing any content.
                max_tokens = min(max(int(max_tokens) * 3, 8000), 16000)
            elif not any(token in error_text for token in ("HTTP 400", "HTTP 404", "HTTP 422")):
                raise

        schema_instruction = {
            "role": "system",
            "content": (
                "Return one valid JSON object only. It must match this JSON Schema exactly: "
                + json.dumps(schema, ensure_ascii=False, separators=(",", ":"))
            ),
        }
        compatibility_payload = self._completion_payload(
            model,
            [schema_instruction] + message_list,
            temperature,
            max_tokens,
            {"type": "json_object"},
        )
        return self._content_from_response(
            self._request_json("POST", "/chat/completions", compatibility_payload)
        )


def choose_models(
    models: Iterable[str],
    planner_model: str = "",
    vision_model: str = "",
) -> Dict[str, str]:
    """Choose model IDs while preferring explicit values and Qwen/VL naming hints."""
    model_list = [str(item) for item in models if str(item).strip()]
    lowered = {item: item.lower() for item in model_list}

    def is_vision(item: str) -> bool:
        value = lowered[item]
        return any(token in value for token in (
            "qwen-vl", "qwen2-vl", "qwen3-vl", "vision", "vl-", "deepseek-flash", "deepseek-v4-flash"
        ))

    planner = str(planner_model or "").strip()
    vision = str(vision_model or "").strip()

    if not vision:
        vision = next((item for item in model_list if is_vision(item)), "")
    if not planner:
        qwen_text = [item for item in model_list if "qwen" in lowered[item] and not is_vision(item)]
        planner = (qwen_text or [item for item in model_list if not is_vision(item)] or model_list or [""])[0]

    return {"planner_model": planner, "vision_model": vision}
