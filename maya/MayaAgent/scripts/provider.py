"""Interchangeable provider boundary; HTTP runs exclusively off Maya's main thread."""

from __future__ import annotations

import json
import ipaddress
import ssl
from urllib import request, error, parse
from .protocol import AgentError, parse_decision, decision_schema


def _create_ssl_context():
    """Create an SSL context that prefers certifi's CA bundle when available."""
    try:
        import certifi
    except ImportError:
        return ssl.create_default_context()
    return ssl.create_default_context(cafile=certifi.where())


class AIProvider:
    """Provider interface used by the product layer."""

    def chat(self, messages):
        raise NotImplementedError

    def stream(self, messages):
        raise NotImplementedError

    def supports_tools(self):
        return False


class Provider(AIProvider):
    """Backward-compatible structured-decision provider."""

    def decide(self, messages):
        raise NotImplementedError


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class OpenAICompatibleProvider(Provider):
    def __init__(
        self,
        base_url,
        model,
        api_key="",
        timeout=60,
        json_mode=True,
        allow_remote=False,
        allow_lan_http=False,
        response_mode="auto",
        max_tokens=3000,
        temperature=0.2,
    ):
        url = parse.urlsplit(base_url.strip())
        local = url.hostname in ("localhost", "127.0.0.1", "::1")
        if url.username or url.password or url.query or url.fragment:
            raise AgentError("URLに認証情報・query・fragmentは指定できません")
        if url.scheme not in ("http", "https") or not url.hostname:
            raise AgentError("HTTP(S)のAPI Base URLを指定してください")
        try:
            address = ipaddress.ip_address(url.hostname)
            private_lan = any(
                address in ipaddress.ip_network(network)
                for network in (
                    "10.0.0.0/8",
                    "172.16.0.0/12",
                    "192.168.0.0/16",
                    "fc00::/7",
                )
                if address.version == ipaddress.ip_network(network).version
            )
        except ValueError:
            private_lan = False
        if not local:
            if not allow_remote:
                raise AgentError("LAN・外部APIへの送信許可が必要です")
            if url.scheme == "http" and not (allow_lan_http and private_lan):
                raise AgentError(
                    "HTTPは明示許可したLANのプライベートIPのみ利用できます。それ以外はHTTPSを指定してください"
                )
        if response_mode not in ("auto", "json_schema", "json_object", "text"):
            raise AgentError("不明な応答形式です")
        if not model.strip():
            raise AgentError("モデルIDを指定してください")
        self.base_url = base_url.strip().rstrip("/")
        self.model = model.strip()
        self.api_key = api_key
        self.timeout = min(max(float(timeout), 1), 120)
        self.json_mode = json_mode
        self.response_mode = response_mode if json_mode else "text"
        self.max_tokens = min(max(int(max_tokens), 256), 16000)
        self.temperature = min(max(float(temperature), 0.0), 2.0)
        self.response_format = (
            {
                "type": "json_schema"
                if self.response_mode == "auto"
                else self.response_mode
            }
            if self.response_mode != "text"
            else None
        )
        self.opener = request.build_opener(
            _NoRedirect(),
            request.HTTPSHandler(context=_create_ssl_context()),
        )

    def _headers(self):
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        return headers

    @staticmethod
    def _content(raw):
        data = json.loads(raw)
        choice = data["choices"][0]
        if choice.get("finish_reason") == "length":
            raise AgentError("AI応答が出力上限で切れました")
        content = choice["message"]["content"]
        if not isinstance(content, str):
            raise AgentError("AI応答contentが文字列ではありません")
        return content

    def chat(self, messages):
        """Return one provider-neutral assistant message."""

        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
        }
        try:
            raw = self._post(payload, self._headers())
            if len(raw) > 1_000_000:
                raise AgentError("API応答が1MBを超えました")
            return self._content(raw)
        except error.HTTPError as exc:
            raise AgentError(
                "API HTTP %s。URL・モデル・認証を確認してください" % exc.code
            ) from None
        except (error.URLError, OSError):
            raise AgentError(
                "APIへ接続できないか、応答待ちがタイムアウトしました"
            ) from None
        except (ValueError, KeyError, IndexError, TypeError):
            raise AgentError("API応答のchoices/message/contentが不正です") from None

    def stream(self, messages, cancelled=None):
        """Yield OpenAI-compatible SSE text deltas."""

        payload = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
        }
        req = request.Request(
            self.base_url + "/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers=self._headers(),
        )
        total = 0
        try:
            with self.opener.open(req, timeout=self.timeout) as response:
                for raw_line in response:
                    if callable(cancelled) and cancelled():
                        break
                    total += len(raw_line)
                    if total > 1_000_000:
                        raise AgentError("Streaming応答が1MBを超えました")
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line.startswith("data:"):
                        continue
                    payload_text = line[5:].strip()
                    if payload_text == "[DONE]":
                        break
                    try:
                        event = json.loads(payload_text)
                        delta = event["choices"][0].get("delta", {}).get("content", "")
                    except (ValueError, KeyError, IndexError, TypeError):
                        continue
                    if delta:
                        yield str(delta)
        except error.HTTPError as exc:
            raise AgentError(
                "Streaming API HTTP %s。URL・モデル・認証を確認してください" % exc.code
            ) from None
        except (error.URLError, OSError):
            raise AgentError("Streaming APIへ接続できません") from None

    def _post(self, payload, headers):
        for attempt in range(2):
            req = request.Request(
                self.base_url + "/chat/completions",
                data=json.dumps(payload).encode("utf-8"),
                headers=headers,
            )
            try:
                with self.opener.open(req, timeout=self.timeout) as response:
                    raw = response.read(1_000_001)
                    self.response_format = payload.get("response_format")
                    return raw
            except error.HTTPError as exc:
                # Retry ONLY a specifically rejected response_format, never arbitrary HTTP errors.
                body = exc.read(8192).decode("utf-8", errors="replace")
                if (
                    self.response_mode == "auto"
                    and attempt == 0
                    and exc.code in (400, 422)
                    and "response_format" in payload
                    and (
                        "response_format" in body
                        or "json_schema" in body.lower()
                    )
                    and any(
                        word in body.lower()
                        for word in (
                            "unsupported",
                            "not support",
                            "must be",
                            "json_schema",
                        )
                    )
                ):
                    payload = dict(payload)
                    current = payload["response_format"]["type"]
                    if current == "json_schema" and "json_object" in body:
                        payload["response_format"] = {"type": "json_object"}
                    elif current == "json_object" and "json_schema" in body:
                        payload["response_format"] = {
                            "type": "json_schema",
                            "json_schema": {
                                "name": "maya_agent_decision",
                                "schema": decision_schema(payload["messages"]),
                            },
                        }
                    else:
                        payload.pop("response_format")
                    continue
                raise
        raise AgentError("API応答形式の互換処理に失敗しました")

    def decide(self, messages):
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "max_tokens": self.max_tokens,
        }
        if self.response_format:
            payload["response_format"] = self.response_format
            if self.response_format["type"] == "json_schema":
                payload["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {
                        "name": "maya_agent_decision",
                        "schema": decision_schema(messages),
                    },
                }
        headers = self._headers()
        try:
            raw = self._post(payload, headers)
            if len(raw) > 1_000_000:
                raise AgentError("API応答が1MBを超えました")
            data = json.loads(raw)
            choice = data["choices"][0]
            if choice.get("finish_reason") == "length":
                raise AgentError(
                    "AI応答が出力上限で切れました。短い計画/コードに分割してください"
                )
            return parse_decision(choice["message"]["content"])
        except error.HTTPError as exc:
            # Never echo an untrusted error body (may contain request or credentials).
            raise AgentError(
                "API HTTP %s。URL・モデル・認証・JSON modeを確認してください" % exc.code
            ) from None
        except (error.URLError, OSError):
            raise AgentError(
                "APIへ接続できないか、応答待ちがタイムアウトしました"
            ) from None
        except (ValueError, KeyError, IndexError, TypeError):
            raise AgentError("API応答のchoices/message/contentが不正です") from None
