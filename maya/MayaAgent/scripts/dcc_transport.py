"""PR #51から限定移植したlocalhost HTTP transport。Maya APIを呼ばない。"""
import ipaddress
import json
from typing import Any, Dict, Iterable, List, Mapping, Optional
from urllib import error, parse, request
from .protocol import AgentError, clean
class CapabilityError(AgentError):
    pass

class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _is_loopback(hostname: str) -> bool:
    if hostname.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False


def _first(value: Any, keys: Iterable[str], default: Any = None) -> Any:
    if not isinstance(value, Mapping):
        return default
    for key in keys:
        candidate = value.get(key)
        if candidate not in (None, ""):
            return candidate
    return default


class DccMcpAdapter:
    """DCC-MCP Gateway REST adapter with no dcc-mcp Python dependency.

    The gateway sidecar owns Maya thread affinity. This client only performs
    HTTP from a worker thread and never calls ``maya.cmds`` itself.
    """

    MAX_RESPONSE_BYTES = 4 * 1024 * 1024

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:9765",
        timeout: float = 30.0,
        allow_remote: bool = False,
        opener: Any = None,
    ):
        parsed = parse.urlsplit(str(base_url).strip())
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise CapabilityError("DCC-MCP GatewayにはHTTP(S) URLが必要です")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise CapabilityError(
                "Gateway URLへ認証情報・query・fragmentは指定できません"
            )
        if not allow_remote and not _is_loopback(parsed.hostname):
            raise CapabilityError("DCC-MCP Gatewayは既定でlocalhostのみ許可されます")
        root = "%s://%s" % (parsed.scheme, parsed.netloc)
        path = parsed.path.rstrip("/")
        if path.endswith("/mcp"):
            path = path[:-4]
        if path.endswith("/v1"):
            path = path[:-3]
        self.base_url = (root + path).rstrip("/")
        self.timeout = min(max(float(timeout), 1.0), 120.0)
        self.opener = opener or request.build_opener(_NoRedirect())

    def _request(
        self, method: str, path: str, payload: Optional[Mapping[str, Any]] = None
    ) -> Any:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        req = request.Request(
            self.base_url + path, data=data, headers=headers, method=method
        )
        try:
            with self.opener.open(req, timeout=self.timeout) as response:
                raw = response.read(self.MAX_RESPONSE_BYTES + 1)
        except error.HTTPError as exc:
            raise CapabilityError("DCC-MCP Gateway HTTP %s" % exc.code) from None
        except (error.URLError, OSError):
            raise CapabilityError(
                "DCC-MCP Gatewayへ接続できません。Maya側プラグインとsidecarを確認してください"
            ) from None
        if len(raw) > self.MAX_RESPONSE_BYTES:
            raise CapabilityError("DCC-MCP応答が4MB上限を超えました")
        try:
            value = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeError):
            raise CapabilityError("DCC-MCP Gateway応答がJSONではありません") from None
        if (
            isinstance(value, Mapping)
            and value.get("error")
            and not value.get("success", True)
        ):
            message = _first(value, ("message", "error"), "DCC-MCP call failed")
            raise CapabilityError(str(clean(message))[:1000])
        return value

    def health(self) -> Mapping[str, Any]:
        """Return Gateway readiness without touching the Maya scene."""

        value = self._request("GET", "/v1/readyz")
        if not isinstance(value, Mapping):
            raise CapabilityError("Gateway readiness応答がobjectではありません")
        return value

    @staticmethod
    def _records(value: Any) -> List[Mapping[str, Any]]:
        if isinstance(value, list):
            return [item for item in value if isinstance(item, Mapping)]
        if not isinstance(value, Mapping):
            return []
        for key in ("results", "hits", "tools", "capabilities", "items", "data"):
            records = value.get(key)
            if isinstance(records, list):
                return [item for item in records if isinstance(item, Mapping)]
            if isinstance(records, Mapping):
                nested = DccMcpAdapter._records(records)
                if nested:
                    return nested
        return [value] if _first(value, ("tool_slug", "slug", "name")) else []

    def search(self, query, limit=8):
        return self._records(self._request('POST','/v1/search',{
            'query':str(query)[:1000],'dcc_type':'maya','loaded_only':True,'limit':min(limit,8)}))

    def describe(self, name):
        raw=self._request('POST','/v1/describe',{'tool_slug':name})
        records=self._records(raw)
        return records[0] if records else raw

    def call(self, name, arguments, request_id):
        return self._unwrap_result(self._request('POST','/v1/call',{
            'tool_slug':name,'arguments':arguments,'meta':{'request_id':request_id}}))

    def list_skills(self, query=''):
        return self._records(self._request('POST','/v1/list_skills',{'query':query[:500],'dcc_type':'maya'}))

    def load_skill(self, name):
        # Discovery-only API: activation can initialize untrusted code, deferred.
        raise CapabilityError('DCC skill activation is not enabled in Phase 5')

    @staticmethod
    def _unwrap_result(value: Any) -> Any:
        if not isinstance(value, Mapping):
            return value
        direct_failure = value.get("error") or value.get("traceback")
        if (
            value.get("success") is False
            or direct_failure
            or (value.get("error_type") and value.get("success") is not True)
        ):
            message = direct_failure or value.get("message") or value.get("error_type")
            raise CapabilityError("DCC-MCP tool failed: %s" % clean(message))
        output = value.get("output")
        if isinstance(output, Mapping):
            context = output.get("context")
            if context is not None:
                return DccMcpAdapter._unwrap_result(context)
            failure = output.get("error") or output.get("traceback")
            if output.get("success") is False or failure or output.get("error_type"):
                message = failure or output.get("message") or output.get("error_type")
                raise CapabilityError("DCC-MCP tool failed: %s" % clean(message))
            return output
        for key in ("structuredContent", "structured_content", "result", "data"):
            candidate = value.get(key)
            if candidate is not None:
                if key == "result" and isinstance(candidate, Mapping):
                    return DccMcpAdapter._unwrap_result(candidate)
                return candidate
        content = value.get("content")
        if isinstance(content, list):
            texts = [
                str(item.get("text"))
                for item in content
                if isinstance(item, Mapping) and item.get("text")
            ]
            if len(texts) == 1:
                try:
                    return json.loads(texts[0])
                except (TypeError, ValueError):
                    return texts[0]
        return value
