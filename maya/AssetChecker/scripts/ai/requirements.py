"""Scene-free requirement planning and revisioned, locally owned sessions."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
import json
import math
import re

from custom_validation.definition import with_source
from python_validation.contracts import CAPABILITIES, SPEC, EXTREMA, ContractError, obj, text, enum, array, validate, spec_checked
from .client import OpenAICompatibleClient
from .recovery import request_checked
from .schemas import agent_response_schema
from python_validation.collectors import catalog, INSTRUCTION as COLLECTOR_INSTRUCTION
from python_validation.collector_source import EXTENDED_INSTRUCTION, INSTRUCTION as SOURCE_INSTRUCTION, runtime_catalog as source_runtime_catalog
from python_validation.read_facade import catalog as source_catalog

OPTION = obj(value=text(100), label=text(300))
QUESTION = obj(id=text(64), label=text(), kind=enum("single", "multiple", "number", "text"),
               options=array(OPTION, maximum=10), recommended=array(text(100), maximum=10))
RECEIPT = obj(id=text(64), value=text())
nullable_spec = dict(deepcopy(SPEC), type=["object", "null"])
nullable_spec["properties"].pop("logic")
PLAN = obj(status=enum("ready", "needs_clarification", "unsupported", "error"),
           questions=array(QUESTION, maximum=3), reason=text(), alternative=text(),
           resolved_answers=array(RECEIPT, maximum=30),
           definition=agent_response_schema()["properties"]["definition"], spec=nullable_spec,
           logic=dict(deepcopy(EXTREMA), type=["object", "null"]))
PLAN_EXAMPLE = {
    "status": "ready",
    "questions": [],
    "reason": "",
    "alternative": "",
    "resolved_answers": [],
    "definition": None,
    "spec": {
        "name": "Example check",
        "scope": "scene",
        "target": "mesh_shape",
        "requirements": ["nodes", "mesh_summary"],
        "rules": [{"id": "R1", "condition": "Example condition", "severity": "warning"}],
        "exceptions": "",
        "assumptions": "",
        "collector_plan": None,
        "collector_source": None,
    },
    "logic": None,
}

INSTRUCTION = """あなたはAssetCheckerのチェック要件整理担当です。JSONのみ返してください。判定Pythonは次の生成段階で作ります。
表示文・説明は日本語にします。

【最重要方針】
ユーザーの依頼から意図を汲み取り、対応可能なら一度の応答で status="ready" を返して次の生成・テストステップへ進めてください。
specでは空でないnameとrequirementsのnodesが必須です。
依頼が「条件を満たす対象を検出」の場合、品質不足の検出へ条件を反転しません。「10フレームに1つ以上ある密な箇所」を「キー間隔が10フレームを超える疎な箇所」に置き換えないでください。密度の定義（隣接間隔か区間集計か）が判定を変える場合は質問します。
readyは提供された取得データだけで検査できる場合に限り、取得不能ならunsupportedを返してください。
未指定の項目（検査範囲=scene、重要度=warning、ポリゴン計測=triangle_count 等）は妥当なデフォルト値で自ら補完してください。
ただし依頼済みの条件を上書きしません。「五角形以上」は1フェースの頂点数>=5、「失敗/しっぱい」はfailです。これらを再質問しません。
「ポリゴン数」は総量、「五角形/四角形/Nゴン」はフェースの形状です。両者を混同しません。
既存query（collector_queries）で必要データを取得できるなら必ずcollector_planを選び、collector_sourceは使いません。collector_queriesにないMaya読み取りコマンド（collector_python_api）が必要な場合のみcollector_sourceを選びます。方式をユーザーに選ばせません。
不足APIは取得できない操作として説明し、面数など別の条件に置き換える質問をしません。範囲・重要度・除外名だけのために質問を増やしません。
existing_validatorsは利用可能な既存チェックの参考情報です。既存機能との一致だけを理由に作成を拒否しません。
質問(needs_clarification)は、何を検査したいのか全く推測できない重大な曖昧さがある場合のみ（最大3問）に限定し、些細な差異で質問を繰り返さないでください。
判定結果を左右する閾値・例外・比較単位が不明なら質問してください。回答済みの質問を繰り返さず回答を仕様へ反映します。
宣言型で表現できなくても、取得済みデータ上のPythonによる集計・比較・計算で実現できるならspecを返してください。複雑さだけを未対応の理由にしないでください。

【方式の選択（宣言型definitionを優先）】
宣言型definitionは通常のチェック一覧に並ぶ基本形式です。表現できる依頼は必ずdefinitionで返し、specを使いません。
宣言型で表現できる依頼 = 対象1件ごとに、basic_check_vocabularyの1つの計測値・属性・名前・接続・子ノード有無を、1つの演算子と定数で比べるだけで判定できるもの。
  例: 三角形数が100000を超える（metric_compare triangle_count > 100000）、名前に_tmpを含む（node_name contains）、
      UVセットが2つ以上（uv_set_count >= 2）、スケールが1でない（scale_not_one）、属性visibilityがfalse（attribute_compare）、
      特定属性の有無・接続の有無・参照ファイルの存在・子に特定typeがあるか。
specを使うのは次のどれかが必要な場合だけです:
  - 複数条件の組み合わせ（かつ/または）、複数ルール、重要度の出し分け
  - 他の対象との比較・グループ化・集計（LOD比較、同名重複、合計・平均・割合・最大最小）
  - basic_check_vocabularyにないデータ（フェースごとの頂点数・Nゴン、キー時刻、マテリアル設定の比較、独自の読み取り）
  - 計測値どうしの計算（例: 三角形数が頂点数の2倍を超える）
迷った場合は、上記に当てはまらなければdefinitionを選びます。

【応答ルール】
トップレベルJSONには必ず次の8キーすべてを含め、これ以外のキーは追加しないでください:
status, questions, reason, alternative, resolved_answers, definition, spec, logic
1. readyの場合（次の生成ステップへ進む）:
   - questions=[], reason="", alternative=""
   - 宣言型で表現できる場合（【方式の選択】参照）: definition を設定し spec=null, logic=null (definition.idは小文字英数字と_で先頭英字、未使用condition項目はnull)。
   - specが必要な場合のみ: spec を設定し definition=null。
   - logicを使用しない場合は logic=null。
2. needs_clarificationの場合:
   - questionsを設定し、reason="", alternative="", definition=null, spec=null, logic=null。
   - 質問idは英数字と_。選択肢は短いvalueと日本語label。
3. unsupported / errorの場合:
   - シーン変更・修正要求や取得不能なデータの場合、reasonを設定し、代替案があればalternative（なければ""）を設定し、questions=[], definition=null, spec=null, logic=null。
4. resolved_answers:
   - 受け取ったanswersを [{id, value}] で正確に復唱（未回答なら[]）。
""" + COLLECTOR_INSTRUCTION + SOURCE_INSTRUCTION


def basic_check_vocabulary():
    """What a declarative definition can express, sent so the model can route to it."""
    from custom_validation.definition import (ALLOWED_CONDITION_TYPES, ALLOWED_METRICS,
                                              ALLOWED_OPERATORS, ALLOWED_TARGET_KINDS)
    return {
        "target_kinds": sorted(ALLOWED_TARGET_KINDS),
        "condition_types": sorted(ALLOWED_CONDITION_TYPES),
        "metrics": sorted(ALLOWED_METRICS),
        "operators": sorted(ALLOWED_OPERATORS),
        "note": "1対象につき1条件。metric_compare/count_compareはmetric+operator+value、attribute_compareはattribute+operator+value、"
                "attribute_exists/file_existsはattribute+expected、connection_existsはnode_type+expected、"
                "name_matchesはpattern+expected、child_type_existsはchild_type+expected。",
    }


def checked_plan(response, runtime, prompt, *, context=None):
    validate(response, PLAN, "要件解析")
    result = deepcopy(response)
    ids = [q["id"] for q in result["questions"]]
    if len(ids) != len(set(ids)):
        raise ContractError("質問が重複しています。")
    for q in result["questions"]:
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", q["id"]) or not q["label"].strip():
            raise ContractError("質問の識別子または内容が不正です。")
        values = [o["value"] for o in q["options"]]
        if len(values) != len(set(values)) or any(not v or v == "__other__" for v in values):
            raise ContractError("選択肢が不正です。")
        if q["kind"] in ("single", "multiple"):
            if not values or not set(q["recommended"]) <= set(values):
                raise ContractError("推奨する選択肢が不正です。")
            if q["kind"] == "single" and len(q["recommended"]) > 1:
                raise ContractError("単一選択の推奨値は1つまでです。")
        elif q["options"] or q["recommended"]:
            raise ContractError("数値・自由回答は選択肢を使用できません。")
    status = result["status"]
    # These are contradiction checks, not keyword routing: the model still
    # designs the rule and chooses the engine. Never ask users to substitute
    # object totals for an explicitly requested face shape.
    # Supplementary edits can explicitly replace the original condition. Do
    # not use an old literal request to veto a user's later correction.
    context = context or {}
    current_request = "" if context.get("supplement", "").strip() else prompt
    face_shape = bool(re.search(r"(?:[0-9０-９一二三四五六七八九十]+角形(?!数)|[nNｎＮ][ -]?ゴン|ngon)", current_request, re.I))
    ignored = bool(re.search(r"無視|不要|気にしない", current_request))
    aggregate_metrics = {"face_count", "vertex_count", "triangle_count"}
    fail_requested = bool(re.search(r"失敗|しっぱい|\bfail\b", current_request, re.I))
    warning_requested = bool(re.search(r"警告|要確認|\bwarning\b", current_request, re.I))
    severity_answer = context.get("answers", {}).get("severity")
    if severity_answer in {"fail", "warning"}:
        fail_requested, warning_requested = severity_answer == "fail", severity_answer == "warning"
    for question in result["questions"]:
        options = {option["value"] for option in question["options"]}
        if face_shape and not ignored and options & aggregate_metrics:
            raise ContractError("フェースの形状はメッシュ全体の面数・頂点数・三角形数では判定できません。mesh_face_vertex_countsを使い、元の条件を保持してください。")
        if fail_requested != warning_requested and {"fail", "warning"} <= options:
            raise ContractError("問題の扱いは依頼文に指定済みです。再質問せず指定を採用してください。")
    if status == "ready":
        if result["questions"] or result["reason"] or (result["definition"] is None) == (result["spec"] is None):
            raise ContractError("確定した仕様の応答が不正です。")
        if result["definition"] is not None:
            draft = result["definition"]
            draft["condition"] = {k: v for k, v in draft["condition"].items() if v is not None}
            result["definition"] = with_source(draft, provider=runtime["provider"], model=runtime["model"], prompt=prompt)
            if face_shape and not ignored and draft["condition"].get("metric") in aggregate_metrics:
                raise ContractError("フェースの形状条件をメッシュ全体の計測値へ置き換えることはできません。取得プランを使ってください。")
        else:
            if result["logic"] is not None:
                from python_validation.templates import extrema_description
                result["spec"]["logic"] = result["logic"]
                if len(result["spec"]["rules"]) != 1:
                    raise ContractError("定義済み処理は単一条件のみ対応しています。")
                result["spec"]["rules"][0]["condition"] = extrema_description(result["logic"])
                result["spec"]["exceptions"] = "除外名は完全一致: " + ("、".join(result["logic"]["exclude_names"]) or "なし")
                result["spec"]["assumptions"] = "中間メッシュを除外。同数で1つを選ぶ場合は対象一覧の先頭。"
            result["spec"] = spec_checked(
                result["spec"],
                allow_extended=runtime.get("collector_access_mode") == "extended",
            )
        rules = ([{"severity": result["definition"]["severity"]}] if result["definition"] is not None else result["spec"]["rules"])
        if len(rules) == 1 and fail_requested != warning_requested and rules[0]["severity"] != ("fail" if fail_requested else "warning"):
            raise ContractError("問題の扱いが依頼文のFail/Warningと一致しません。")
        if result["definition"] is not None and result["logic"] is not None:
            raise ContractError("宣言型と集計条件が矛盾しています。")
    else:
        if result["definition"] is not None or result["spec"] is not None or result["logic"] is not None:
            raise ContractError("未確定の応答に実行用の仕様があります。")
        if status == "needs_clarification" and not result["questions"]:
            raise ContractError("確認質問がありません。")
        if status in ("unsupported", "error") and (not result["reason"].strip() or result["questions"]):
            raise ContractError("未対応・失敗の理由が不正です。")
    return result


PLAN_KEYS = frozenset(PLAN["properties"])
SPEC_KEYS = frozenset(nullable_spec["properties"])
SPEC_CORE_KEYS = frozenset({"name", "scope", "target", "requirements", "rules"})
DEFINITION_KEYS = frozenset(PLAN["properties"]["definition"]["properties"])
DEFINITION_CORE_KEYS = frozenset({"id", "name", "target", "condition", "severity"})


def _wrap_unwrapped_plan_payload(parsed: dict) -> dict | None:
    """トップレベルに spec または definition 本体だけが返った場合に PLAN 形式で包む.

    Args:
        parsed: AI から返却された JSON オブジェクト。

    Returns:
        dict | None: ラップ可能な場合は ready 形式の PLAN 辞書、対象外なら None。
    """
    keys = set(parsed)
    if keys & PLAN_KEYS:
        return None
    if SPEC_CORE_KEYS <= keys <= SPEC_KEYS:
        return {
            "status": "ready",
            "questions": [],
            "reason": "",
            "alternative": "",
            "resolved_answers": [],
            "definition": None,
            "spec": deepcopy(parsed),
            "logic": None,
        }
    if DEFINITION_CORE_KEYS <= keys <= DEFINITION_KEYS:
        return {
            "status": "ready",
            "questions": [],
            "reason": "",
            "alternative": "",
            "resolved_answers": [],
            "definition": deepcopy(parsed),
            "spec": None,
            "logic": None,
        }
    return None


def normalize_plan_response(parsed: dict) -> dict:
    """トップレベル PLAN 応答で無害な省略や未ラップ spec/definition のみ補完する.

    Args:
        parsed: AI から返却された JSON オブジェクト。

    Returns:
        dict: 補完後の新しい辞書。PLAN 構造でない不明な辞書は変更せず返す。
    """
    if not isinstance(parsed, dict):
        return parsed
    wrapped = _wrap_unwrapped_plan_payload(parsed)
    if wrapped is not None:
        return wrapped
    normalized = deepcopy(parsed)
    if "status" not in normalized:
        return normalized
    status = normalized.get("status")
    if "alternative" not in normalized:
        normalized["alternative"] = ""
    for nullable_key in ("definition", "spec", "logic"):
        if nullable_key not in normalized:
            normalized[nullable_key] = None
    if status == "ready":
        if "questions" not in normalized:
            normalized["questions"] = []
        if "reason" not in normalized:
            normalized["reason"] = ""
    elif status == "needs_clarification":
        if "reason" not in normalized:
            normalized["reason"] = ""
    elif status in ("unsupported", "error"):
        if "questions" not in normalized:
            normalized["questions"] = []
    return normalized


class RequirementPlanner:
    def __init__(self, runtime, client_factory=OpenAICompatibleClient, *, existing_catalog=(), cancel=None, progress=None, log_callback=None):
        self.runtime = dict(runtime)
        self.cancel = cancel
        self.progress = progress
        self.log_callback = log_callback
        self.client = client_factory(runtime["base_url"], timeout_seconds=runtime["timeout_seconds"], api_key=runtime["api_key"])
        self.client.reasoning = runtime.get("reasoning", "auto")
        if log_callback and runtime.get("trace_logging_enabled", False):
            self.client.log_callback = log_callback
            self.client.error_log_callback = log_callback
        self.existing_catalog = [{key: deepcopy(item.get(key, [] if key == "tags" else ""))
                                  for key in ("category", "name", "tooltip", "tags")} for item in existing_catalog]

    def plan(self, context):
        is_extended = self.runtime.get("collector_access_mode") == "extended"
        payload = deepcopy({key: context[key] for key in ("original_request", "answers", "questions", "supplement")})
        # Listed before the Python capabilities so the basic engine is considered first.
        payload["basic_check_vocabulary"] = basic_check_vocabulary()
        payload["capabilities"] = CAPABILITIES
        payload["collector_access_mode"] = "extended" if is_extended else "strict"
        payload["collector_queries"] = catalog()
        payload["collector_python_api"] = source_catalog()
        payload["collector_python_runtime"] = source_runtime_catalog()
        payload["existing_validators"] = self.existing_catalog
        system_instruction = INSTRUCTION + (EXTENDED_INSTRUCTION if is_extended else "")
        messages = [{"role": "system", "content": system_instruction},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]
        def checked(response):
            result = checked_plan(response, self.runtime, context["original_request"], context=context)
            # Repair receipt/answer contradictions here, before the UI has to stop.
            probe = RequirementSession(context["original_request"], answers=deepcopy(context["answers"]),
                                       questions={q["id"]: deepcopy(q) for q in context["questions"]})
            probe.apply(result, probe.revision)
            if probe.status == "manual":
                raise ContractError("回答済みの質問を繰り返さず、既存の回答を仕様へ反映してください。")
            return result

        return request_checked(self.client, messages=messages, check=checked,
            cancel=self.cancel, progress=self.progress, reconsider_unsupported=True, log=self.log_callback,
            model=self.runtime["model"], schema_name="asset_checker_requirements", schema=PLAN,
            json_example=PLAN_EXAMPLE, normalizer=normalize_plan_response, max_tokens=8192,
            use_compatibility_mode=self.runtime["provider"] == "deepseek",
            disable_thinking=self.runtime["provider"] == "deepseek")


@dataclass
class RequirementSession:
    original_request: str
    answers: dict = field(default_factory=dict)
    questions: dict = field(default_factory=dict)
    pending: list = field(default_factory=list)
    status: str = "idle"
    reason: str = ""
    alternative: str = ""
    result: dict | None = None
    revision: int = 0
    rounds: int = 0
    max_rounds: int = 3
    supplement: str = ""
    approved_revision: int | None = None

    def invalidate(self):
        self.revision += 1
        self.result = None
        self.approved_revision = None
        self.status = "idle"

    def snapshot(self):
        if not self.original_request.strip() or len(self.original_request) > 10000 or len(self.supplement) > 10000:
            raise ContractError("依頼・追加説明はそれぞれ1〜10000文字以内で入力してください。")
        return self.revision, deepcopy({"original_request": self.original_request, "answers": self.answers,
                                       "questions": list(self.questions.values()), "supplement": self.supplement})

    def answer(self, values):
        for key, value in values.items():
            if key not in self.questions or type(value) is not str or not value.strip() or len(value) > 2000:
                raise ContractError("すべての質問に回答してください。")
            q = self.questions[key]
            if q["kind"] == "number":
                try:
                    if not math.isfinite(float(value)):
                        raise ValueError()
                except ValueError:
                    raise ContractError("有限の数値を入力してください。") from None
        self.answers.update(values)
        self.invalidate()

    def apply(self, response, revision):
        if revision != self.revision:
            return False
        # Response must acknowledge every current answer; stale or conflicting values fail closed.
        receipts = response["resolved_answers"]
        acknowledged = {a["id"]: a["value"] for a in receipts}
        if len(acknowledged) != len(receipts) or acknowledged != self.answers:
            raise ContractError("回答と解析結果が一致しません。回答を確認して再解析してください。")
        if response["status"] == "ready":
            data = response["definition"] or response["spec"]
            bindings = {"scope": data["scope"]}
            if response["definition"]:
                bindings["severity"] = data["severity"]
                bindings["polygon_metric"] = data["condition"].get("metric")
            else:
                severities = {r["severity"] for r in data["rules"]}
                if len(severities) == 1:
                    bindings["severity"] = next(iter(severities))
                if "logic" in data:
                    bindings["polygon_metric"] = data["logic"]["metric"]
                    bindings["tie_handling"] = data["logic"]["ties"]
            for key, actual in bindings.items():
                if key in self.answers and self.answers[key] in ("scene", "selection", "fail", "warning", "triangle_count", "face_count", "vertex_count", "all", "first") and actual != self.answers[key]:
                    raise ContractError("確定仕様と回答が矛盾しています: " + self.questions[key]["label"])
        self.result = deepcopy(response) if response["status"] == "ready" else None
        self.status, self.reason, self.alternative = response["status"], response["reason"], response["alternative"]
        self.pending = []
        if self.status == "needs_clarification":
            if self.rounds >= self.max_rounds:
                self.status = "manual"
                self.reason = "確認回数の上限です。追加説明に条件を補足して再解析してください。"
                return True
            self.rounds += 1
            for q in response["questions"]:
                if q["id"] in self.answers:
                    self.status = "manual"
                    self.reason = "回答済みの質問が再提示されました。回答を修正するか、追加説明で補足してください。"
                    continue
                self.questions[q["id"]] = deepcopy(q)
                self.pending.append(q["id"])
        return True

    @property
    def engine(self):
        if self.status != "ready" or not self.result:
            raise ContractError("先に条件を確定してください。")
        return "declarative" if self.result["definition"] is not None else "python"

    def final_prompt(self):
        if not self.result:
            return self.original_request
        data = self.result["definition"] or self.result["spec"]
        return self.original_request + "\n\n確定条件:\n" + json.dumps(data, ensure_ascii=False, indent=2)

    def approve(self, displayed_prompt):
        if displayed_prompt != self.final_prompt():
            raise ContractError("編集した内容を再解析してから承認してください。")
        self.engine
        self.approved_revision = self.revision
        return deepcopy(self.result)
