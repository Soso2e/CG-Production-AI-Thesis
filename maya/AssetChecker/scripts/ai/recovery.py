"""Bounded, cancellable repair of scene-free AI responses."""
from copy import deepcopy
import json
import time

from custom_validation.definition import DefinitionError
from .client import AIHTTPError, AIResponseParseError, AISchemaError, AITokenLimitError, AITransportError
from python_validation.contracts import ContractError

MAX_ATTEMPTS = 4


def _emit(log, message):
    if log:
        try:
            log(message)
        except Exception:
            pass


def _summarize_response(response):
    """Return a concise, scene-free summary of an AI response for trace logs."""
    if not isinstance(response, dict):
        return f"type={type(response).__name__}"
    parts = []
    if "status" in response:
        parts.append(f"status={response.get('status')}")
    if response.get("definition") is not None:
        parts.append("mode=definition")
    if isinstance(response.get("spec"), dict):
        spec = response["spec"]
        mode = "collector_source" if spec.get("collector_source") else ("collector_plan" if spec.get("collector_plan") else "spec")
        parts.append(f"mode={mode}")
    if "code" in response and isinstance(response["code"], str):
        parts.append(f"code_chars={len(response['code'])}")
    return " ".join(parts) if parts else f"keys={','.join(sorted(response))}"


def request_checked(client, *, messages, check, cancel=None, progress=None,
                    reconsider_unsupported=False, log=None, **options):
    original = deepcopy(messages)
    client.cancel_event = cancel
    feedback = None
    reviewed = False
    schema_name = options.get("schema_name", "json")
    attempt_history = []
    for attempt in range(MAX_ATTEMPTS):
        if cancel is not None and cancel.is_set():
            raise ContractError("キャンセルしました。")
        if progress:
            progress(f"AIが作成・修正中… {attempt + 1}/{MAX_ATTEMPTS}")
        _emit(log, f"[AI ATTEMPT {attempt + 1}/{MAX_ATTEMPTS}] schema={schema_name} retry={feedback is not None}")
        response = None
        try:
            current = deepcopy(original)
            if feedback is not None:
                current.append({"role": "user", "content": json.dumps(feedback, ensure_ascii=False)})
            response = client.chat_json(messages=current, retry_schema_errors=False, **options)
            if cancel is not None and cancel.is_set():
                raise ContractError("キャンセルしました。")
            result = check(response)
            if (reconsider_unsupported and not reviewed and
                    result.get("status") in ("unsupported", "error") and attempt < MAX_ATTEMPTS - 1):
                reviewed = True
                reason = str(result.get("reason", ""))[:200]
                attempt_history.append(f"{attempt + 1}回目: 未対応判定のため再検討 ({reason})")
                _emit(log, f"[AI ATTEMPT {attempt + 1}/{MAX_ATTEMPTS} RECONSIDER] {_summarize_response(result)} reason={reason}")
                feedback = {"previous": response, "instruction":
                    "未対応と確定する前に、既存capabilities、collector_queriesの組合せ、collector_python_apiを使う取得Python、Snapshot上のPython判定で"
                    "元の依頼を実現できないか再検討してください。難しさや宣言型で表現できないことだけで諦めないでください。"
                    "不明な判定条件は質問してください。実際に取得できないデータを発明したり、条件を省略・変更したり、"
                    "Maya操作や安全制約を迂回してはいけません。取得不能なら不足データと理由を具体的に返してください。"}
                continue
            _emit(log, f"[AI ATTEMPT {attempt + 1}/{MAX_ATTEMPTS} OK] {_summarize_response(result)}")
            return result
        except (AIHTTPError, AITransportError) as error:
            if isinstance(error, AIHTTPError) and error.status not in (408, 429, 500, 502, 503, 504):
                _emit(log, f"[AI ATTEMPT {attempt + 1}/{MAX_ATTEMPTS} ABORT] HTTP {error.status}")
                raise
            # Do not echo HTTP bodies (which may contain provider diagnostics).
            failure = (f"AI接続の一時エラー HTTP {error.status}" if isinstance(error, AIHTTPError)
                       else "AI接続が中断されました。")
            attempt_history.append(f"{attempt + 1}回目: {failure}")
            _emit(log, f"[AI ATTEMPT {attempt + 1}/{MAX_ATTEMPTS} FAILED] {failure}")
            if attempt < MAX_ATTEMPTS - 1:
                delay = min(0.5 * (2 ** attempt), 2)
                if cancel is not None:
                    if cancel.wait(delay):
                        raise ContractError("キャンセルしました。") from error
                else:
                    time.sleep(delay)
        except (ContractError, DefinitionError, SyntaxError, AIResponseParseError, AITokenLimitError) as error:
            if cancel is not None and cancel.is_set():
                raise ContractError("キャンセルしました。") from error
            if response is None and isinstance(error, AISchemaError) and error.parsed is not None:
                response = error.parsed
            failure = str(error)
            attempt_history.append(f"{attempt + 1}回目: {failure}")
            _emit(log, f"[AI ATTEMPT {attempt + 1}/{MAX_ATTEMPTS} FAILED] {type(error).__name__} ({_summarize_response(response)}): {failure}")
            if isinstance(error, AITokenLimitError):
                options["max_tokens"] = min(options.get("max_tokens", 8192) * 2, 16384)
        if attempt == MAX_ATTEMPTS - 1:
            unique_history = list(dict.fromkeys(h.split(": ", 1)[1] for h in attempt_history if ": " in h))
            summary = f" / 試行履歴: {' | '.join(attempt_history)}" if len(unique_history) > 1 else ""
            raise ContractError(f"{MAX_ATTEMPTS}回の作成・修正で完了できませんでした。条件を保持して再試行できます: {failure}{summary}")
        feedback = {
            "error": failure,
            "previous": response,
            "previous_errors": list(attempt_history),
            "instruction":
                "元の依頼・回答・確定spec・安全制約を変えず、errorで指摘された具体的な原因を修正した完全なJSONを返してください。"
                "previous_errorsにある過去の失敗を繰り返さず、同じ方法で失敗した場合は実装方法を変えてください。"
                "確認が必要なら質問し、条件を黙って省略しないでください。",
        }
