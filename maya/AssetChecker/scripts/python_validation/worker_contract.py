"""Worker wire contract v1. Validation is not an OS security boundary."""
from __future__ import annotations

import json
import re
import time
import uuid

from .contracts import ContractError

VERSION = "assetchecker.worker/1"
MAX_INPUT = 20 * 1024 * 1024
MAX_OUTPUT = 4 * 1024 * 1024
MAX_RECORDS = 10000
LIMITS = {"wall_ms": 10000, "cpu_ms": 10000, "memory_bytes": 256 * 1024 * 1024,
          "stdout_bytes": MAX_OUTPUT, "stderr_bytes": 65536, "records": MAX_RECORDS,
          "input_bytes": MAX_INPUT}
ERRORS = {"cancelled", "deadline", "cpu_limit", "memory_limit", "output_limit", "crashed",
          "invalid_input", "invalid_output", "backend_unavailable", "permission_denied"}


def _keys(value, expected):
    if type(value) is not dict or set(value) != set(expected):
        raise ContractError("Worker契約のフィールドが不正です。")


def _id(value):
    if type(value) is not str or re.fullmatch(r"[0-9a-f]{32}", value) is None:
        raise ContractError("Worker実行IDが不正です。")


def encode(value, limit):
    # Reject Python-only values and non-finite numbers before transport.
    def walk(item, depth=0):
        if depth > 64:
            raise ContractError("Worker JSONの深さが上限を超えました。")
        if type(item) is dict:
            if any(type(key) is not str for key in item):
                raise ContractError("Worker JSONのキーが不正です。")
            for child in item.values(): walk(child, depth + 1)
        elif type(item) is list:
            for child in item: walk(child, depth + 1)
        elif item is not None and type(item) not in (str, int, float, bool):
            raise ContractError("Worker JSONの値が不正です。")
    walk(value)
    try:
        data = json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode("utf-8")
    except (ValueError, OverflowError) as error:
        raise ContractError("Worker JSONを符号化できません。") from error
    if len(data) > limit:
        raise ContractError("Worker JSONのサイズが上限を超えました。")
    return data


def decode(data, limit):
    if type(data) is not bytes or len(data) > limit:
        raise ContractError("Worker JSONのサイズまたは形式が不正です。")
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ContractError("Worker JSONのキーが重複しています。")
            result[key] = value
        return result
    def constant(_):
        raise ContractError("Worker JSONの数値が不正です。")
    try:
        value = json.loads(data, object_pairs_hook=pairs, parse_constant=constant)
    except (ValueError, UnicodeError, RecursionError) as error:
        raise ContractError("Worker JSONを復号できません。") from error
    encode(value, limit)
    return value


def request_checked(value):
    _keys(value, {"version", "execution_id", "kind", "deadline_unix_ms", "limits", "payload"})
    _id(value["execution_id"])
    if value["version"] != VERSION or value["kind"] != "untrusted-validator":
        raise ContractError("未対応のWorker版または実行種別です。Collector Sourceは無効です。")
    if type(value["deadline_unix_ms"]) is not int or value["deadline_unix_ms"] <= 0:
        raise ContractError("Worker期限が不正です。")
    _keys(value["limits"], LIMITS)
    for key, cap in LIMITS.items():
        actual = value["limits"][key]
        if type(actual) is not int or not 0 < actual <= cap:
            raise ContractError("Worker上限が不正です: " + key)
    _keys(value["payload"], {"code", "snapshots", "spec"})
    from .contracts import check_code, snapshot_checked, spec_checked
    payload = value["payload"]
    spec_checked(payload["spec"])
    check_code(payload["code"])
    snapshots = payload["snapshots"]
    if type(snapshots) is not list or not 1 <= len(snapshots) <= 128:
        raise ContractError("Worker Snapshot件数が不正です。")
    for snapshot in snapshots: snapshot_checked(snapshot, payload["spec"])
    if sum(len(s["nodes"]) for s in snapshots) > value["limits"]["records"]:
        raise ContractError("Workerレコード上限を超えました。")
    encode(value, value["limits"]["input_bytes"])
    return value


def make_request(code, snapshots, spec):
    return request_checked({"version": VERSION, "execution_id": uuid.uuid4().hex,
                            "kind": "untrusted-validator",
                            "deadline_unix_ms": time.time_ns() // 1000000 + LIMITS["wall_ms"],
                            "limits": dict(LIMITS),
                            "payload": {"code": code, "snapshots": snapshots, "spec": spec}})


def response_checked(value, request):
    request_checked(request)
    _keys(value, {"version", "execution_id", "status", "results", "error", "evidence"})
    if value["version"] != VERSION or value["execution_id"] != request["execution_id"]:
        raise ContractError("Worker応答の版または実行IDが一致しません。")
    _keys(value["evidence"], {"backend", "policy_sha256", "elapsed_ms", "exit_code", "tree_reaped"})
    ev = value["evidence"]
    if type(ev["backend"]) is not str or not 1 <= len(ev["backend"]) <= 128:
        raise ContractError("Worker backend識別子が不正です。")
    if type(ev["policy_sha256"]) is not str or re.fullmatch(r"[0-9a-f]{64}", ev["policy_sha256"]) is None:
        raise ContractError("Worker policy hashが不正です。")
    if (type(ev["elapsed_ms"]) is not int or ev["elapsed_ms"] < 0 or
            type(ev["exit_code"]) is not int or ev["tree_reaped"] is not True):
        raise ContractError("Worker終了・回復証跡が不正です。")
    if value["status"] == "ok":
        if (value["error"] is not None or ev["exit_code"] != 0 or
                ev["elapsed_ms"] > request["limits"]["wall_ms"] or
                type(value["results"]) is not list or
                len(value["results"]) != len(request["payload"]["snapshots"])):
            raise ContractError("Worker成功応答が不正です。")
        from .contracts import result_checked
        for result, snapshot in zip(value["results"], request["payload"]["snapshots"]):
            result_checked(result, snapshot, request["payload"]["spec"])
    elif value["status"] == "error":
        if type(value["error"]) is not str or value["error"] not in ERRORS or value["results"] != []:
            raise ContractError("Worker失敗応答が不正です。")
    else:
        raise ContractError("Worker応答状態が不正です。")
    encode(value, request["limits"]["stdout_bytes"])
    return value


def cancel_checked(value):
    _keys(value, {"version", "execution_id", "operation"})
    _id(value["execution_id"])
    if value["version"] != VERSION or value["operation"] != "cancel":
        raise ContractError("Worker取消要求が不正です。")
    return value
