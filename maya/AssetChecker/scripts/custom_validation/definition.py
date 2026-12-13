# -*- coding: utf-8 -*-
"""Strict schema validation for declarative Asset Checker validators."""

from __future__ import annotations

import json
import re
import string
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Mapping

SCHEMA_VERSION = 1
MAX_JSON_BYTES = 64 * 1024
MAX_TEXT_LENGTH = 2000
ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]{2,63}$")
ATTRIBUTE_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_:\.\[\]]{0,127}$")

ALLOWED_SEVERITIES = {"warning", "fail"}
ALLOWED_SCOPES = {"scene", "selection"}
ALLOWED_TARGET_KINDS = {"mesh_shape", "mesh_transform", "transform", "joint", "node"}
ALLOWED_OPERATORS = {
    "==", "!=", ">", ">=", "<", "<=", "contains", "not_contains", "matches_regex",
}
ALLOWED_METRICS = {
    "vertex_count", "face_count", "triangle_count", "uv_set_count", "material_count",
    "mesh_shape_count", "child_count", "translate_nonzero", "rotate_nonzero",
    "scale_not_one", "shear_nonzero", "node_name", "node_type",
}
ALLOWED_CONDITION_TYPES = {
    "metric_compare", "attribute_compare", "count_compare", "attribute_exists",
    "connection_exists", "file_exists", "name_matches", "child_type_exists",
}
ALLOWED_TEMPLATE_FIELDS = {"asset", "actual", "expected", "metric", "attribute"}

TOP_LEVEL_FIELDS = {
    "schema_version", "id", "name", "tooltip", "order", "tags", "severity", "scope",
    "target", "condition", "issue_template", "hint", "source", "enabled", "updated_at",
}
REQUIRED_TOP_LEVEL_FIELDS = TOP_LEVEL_FIELDS - {"enabled", "updated_at"}
TARGET_FIELDS = {"kind"}
SOURCE_FIELDS = {"created_by", "provider", "model", "created_at", "prompt"}


class DefinitionError(ValueError):
    """Raised when a declarative validator definition is unsafe or invalid."""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _require_mapping(value: Any, label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise DefinitionError(f"{label} はJSON objectである必要があります。")
    return value


def _reject_unknown_fields(value: Mapping[str, Any], allowed: set[str], label: str) -> None:
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise DefinitionError(f"{label} に未対応フィールドがあります: {', '.join(unknown)}")


def _require_fields(value: Mapping[str, Any], required: set[str], label: str) -> None:
    missing = sorted(required - set(value))
    if missing:
        raise DefinitionError(f"{label} の必須フィールドが不足しています: {', '.join(missing)}")


def _text(value: Any, label: str, *, allow_empty: bool = False, max_length: int = MAX_TEXT_LENGTH) -> str:
    if not isinstance(value, str):
        raise DefinitionError(f"{label} は文字列である必要があります。")
    normalized = value.strip()
    if not allow_empty and not normalized:
        raise DefinitionError(f"{label} は空にできません。")
    if len(normalized) > max_length:
        raise DefinitionError(f"{label} は{max_length}文字以内で指定してください。")
    return normalized


def _iso_datetime(value: Any, label: str) -> str:
    text = _text(value, label, max_length=64)
    try:
        datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise DefinitionError(f"{label} はISO-8601日時である必要があります。") from exc
    return text


def _validate_template(value: Any) -> str:
    template = _text(value, "issue_template")
    try:
        fields = {
            field_name.split("!", 1)[0].split(":", 1)[0]
            for _, field_name, _, _ in string.Formatter().parse(template)
            if field_name
        }
    except ValueError as exc:
        raise DefinitionError("issue_template の書式が不正です。") from exc
    unsupported = sorted(fields - ALLOWED_TEMPLATE_FIELDS)
    if unsupported:
        raise DefinitionError("issue_template に未対応変数があります: " + ", ".join(unsupported))
    return template


def _validate_scalar(value: Any, label: str) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        if isinstance(value, str) and len(value) > MAX_TEXT_LENGTH:
            raise DefinitionError(f"{label} は{MAX_TEXT_LENGTH}文字以内で指定してください。")
        return value
    raise DefinitionError(f"{label} は文字列・数値・真偽値・nullのいずれかが必要です。")


def _validate_condition(condition: Any) -> dict[str, Any]:
    source = _require_mapping(condition, "condition")
    condition_type = _text(source.get("type"), "condition.type", max_length=64)
    if condition_type not in ALLOWED_CONDITION_TYPES:
        raise DefinitionError(f"未対応のcondition.typeです: {condition_type}")

    common_compare = {"type", "operator", "value"}
    normalized: dict[str, Any] = {"type": condition_type}

    if condition_type in {"metric_compare", "count_compare"}:
        allowed = common_compare | {"metric"}
        _reject_unknown_fields(source, allowed, "condition")
        _require_fields(source, allowed, "condition")
        metric = _text(source["metric"], "condition.metric", max_length=64)
        if metric not in ALLOWED_METRICS:
            raise DefinitionError(f"未対応のmetricです: {metric}")
        operator = _text(source["operator"], "condition.operator", max_length=32)
        if operator not in ALLOWED_OPERATORS:
            raise DefinitionError(f"未対応のoperatorです: {operator}")
        normalized.update(metric=metric, operator=operator, value=_validate_scalar(source["value"], "condition.value"))

    elif condition_type == "attribute_compare":
        allowed = common_compare | {"attribute"}
        _reject_unknown_fields(source, allowed, "condition")
        _require_fields(source, allowed, "condition")
        attribute = _text(source["attribute"], "condition.attribute", max_length=128)
        if not ATTRIBUTE_PATTERN.fullmatch(attribute):
            raise DefinitionError("condition.attribute の形式が不正です。")
        operator = _text(source["operator"], "condition.operator", max_length=32)
        if operator not in ALLOWED_OPERATORS:
            raise DefinitionError(f"未対応のoperatorです: {operator}")
        normalized.update(attribute=attribute, operator=operator, value=_validate_scalar(source["value"], "condition.value"))

    elif condition_type in {"attribute_exists", "file_exists"}:
        allowed = {"type", "attribute", "expected"}
        _reject_unknown_fields(source, allowed, "condition")
        _require_fields(source, allowed, "condition")
        attribute = _text(source["attribute"], "condition.attribute", max_length=128)
        if not ATTRIBUTE_PATTERN.fullmatch(attribute):
            raise DefinitionError("condition.attribute の形式が不正です。")
        expected = source["expected"]
        if not isinstance(expected, bool):
            raise DefinitionError("condition.expected はboolである必要があります。")
        normalized.update(attribute=attribute, expected=expected)

    elif condition_type == "connection_exists":
        allowed = {"type", "node_type", "expected"}
        _reject_unknown_fields(source, allowed, "condition")
        _require_fields(source, {"type", "expected"}, "condition")
        expected = source["expected"]
        if not isinstance(expected, bool):
            raise DefinitionError("condition.expected はboolである必要があります。")
        node_type = _text(source.get("node_type", ""), "condition.node_type", allow_empty=True, max_length=64)
        normalized.update(node_type=node_type, expected=expected)

    elif condition_type == "name_matches":
        allowed = {"type", "pattern", "expected"}
        _reject_unknown_fields(source, allowed, "condition")
        _require_fields(source, allowed, "condition")
        pattern = _text(source["pattern"], "condition.pattern", max_length=512)
        try:
            re.compile(pattern)
        except re.error as exc:
            raise DefinitionError(f"condition.pattern が不正な正規表現です: {exc}") from exc
        expected = source["expected"]
        if not isinstance(expected, bool):
            raise DefinitionError("condition.expected はboolである必要があります。")
        normalized.update(pattern=pattern, expected=expected)

    elif condition_type == "child_type_exists":
        allowed = {"type", "child_type", "expected"}
        _reject_unknown_fields(source, allowed, "condition")
        _require_fields(source, allowed, "condition")
        child_type = _text(source["child_type"], "condition.child_type", max_length=64)
        expected = source["expected"]
        if not isinstance(expected, bool):
            raise DefinitionError("condition.expected はboolである必要があります。")
        normalized.update(child_type=child_type, expected=expected)

    return normalized


def validate_definition(payload: Any) -> dict[str, Any]:
    """Validate and normalize one declarative validator definition."""
    source = _require_mapping(payload, "definition")
    try:
        encoded = json.dumps(source, ensure_ascii=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise DefinitionError("definition はJSONとして保存可能である必要があります。") from exc
    if len(encoded) > MAX_JSON_BYTES:
        raise DefinitionError(f"definition は{MAX_JSON_BYTES}bytes以内である必要があります。")

    _reject_unknown_fields(source, TOP_LEVEL_FIELDS, "definition")
    _require_fields(source, REQUIRED_TOP_LEVEL_FIELDS, "definition")
    if source["schema_version"] != SCHEMA_VERSION:
        raise DefinitionError(f"未対応のschema_versionです: {source['schema_version']}（対応: {SCHEMA_VERSION}）")

    validator_id = _text(source["id"], "id", max_length=64)
    if not ID_PATTERN.fullmatch(validator_id):
        raise DefinitionError("id は小文字英数字とアンダースコアのみ、3〜64文字で指定してください。")
    if ".." in validator_id or "/" in validator_id or "\\" in validator_id:
        raise DefinitionError("id にPath Traversal文字列は使用できません。")

    name = _text(source["name"], "name", max_length=120)
    tooltip = _text(source["tooltip"], "tooltip", max_length=500)
    order = source["order"]
    if not isinstance(order, int) or not 0 <= order <= 10000:
        raise DefinitionError("order は0〜10000の整数で指定してください。")

    tags = source["tags"]
    if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
        raise DefinitionError("tags は文字列配列である必要があります。")
    normalized_tags = []
    for tag in tags:
        normalized_tag = _text(tag, "tags[]", max_length=40).lower()
        if normalized_tag not in normalized_tags:
            normalized_tags.append(normalized_tag)
    if len(normalized_tags) > 20:
        raise DefinitionError("tags は20件以内で指定してください。")

    severity = _text(source["severity"], "severity", max_length=16).lower()
    if severity not in ALLOWED_SEVERITIES:
        raise DefinitionError(f"未対応のseverityです: {severity}")
    scope = _text(source["scope"], "scope", max_length=16).lower()
    if scope not in ALLOWED_SCOPES:
        raise DefinitionError(f"未対応のscopeです: {scope}")

    target = _require_mapping(source["target"], "target")
    _reject_unknown_fields(target, TARGET_FIELDS, "target")
    _require_fields(target, TARGET_FIELDS, "target")
    target_kind = _text(target["kind"], "target.kind", max_length=32)
    if target_kind not in ALLOWED_TARGET_KINDS:
        raise DefinitionError(f"未対応のtarget.kindです: {target_kind}")

    condition = _validate_condition(source["condition"])
    issue_template = _validate_template(source["issue_template"])
    hint = _text(source["hint"], "hint", allow_empty=True, max_length=1000)

    source_meta = _require_mapping(source["source"], "source")
    _reject_unknown_fields(source_meta, SOURCE_FIELDS, "source")
    _require_fields(source_meta, SOURCE_FIELDS, "source")
    normalized_source = {
        "created_by": _text(source_meta["created_by"], "source.created_by", max_length=40),
        "provider": _text(source_meta["provider"], "source.provider", max_length=80),
        "model": _text(source_meta["model"], "source.model", allow_empty=True, max_length=200),
        "created_at": _iso_datetime(source_meta["created_at"], "source.created_at"),
        "prompt": _text(source_meta["prompt"], "source.prompt", allow_empty=True, max_length=4000),
    }
    enabled = source.get("enabled", True)
    if not isinstance(enabled, bool):
        raise DefinitionError("enabled はboolである必要があります。")
    updated_at = _iso_datetime(source.get("updated_at", normalized_source["created_at"]), "updated_at")

    return {
        "schema_version": SCHEMA_VERSION,
        "id": validator_id,
        "name": name,
        "tooltip": tooltip,
        "order": order,
        "tags": normalized_tags,
        "severity": severity,
        "scope": scope,
        "target": {"kind": target_kind},
        "condition": condition,
        "issue_template": issue_template,
        "hint": hint,
        "source": normalized_source,
        "enabled": enabled,
        "updated_at": updated_at,
    }


def with_source(draft: Mapping[str, Any], *, provider: str, model: str, prompt: str, created_by: str = "agent") -> dict[str, Any]:
    """Attach trusted local source metadata to an LLM-produced draft."""
    result = deepcopy(dict(draft))
    now = utc_now_iso()
    result["source"] = {
        "created_by": created_by,
        "provider": provider,
        "model": model,
        "created_at": now,
        "prompt": prompt,
    }
    result.setdefault("enabled", True)
    result["updated_at"] = now
    return validate_definition(result)
