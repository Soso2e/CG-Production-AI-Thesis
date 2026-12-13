# -*- coding: utf-8 -*-
"""ValidationBase adapter for strict declarative validator definitions."""

from __future__ import annotations

import re
from typing import Any

from framework.contracts import ValidationResult, ValidationState
from framework.validators import Detail, ValidationBase

from .definition import validate_definition
from .scene_query import SceneQuery


class SchemaValidator(ValidationBase):
    """Execute a validated declarative rule through a read-only SceneQuery."""

    def __init__(self, definition: dict[str, Any], scene_query: SceneQuery) -> None:
        self.definition = validate_definition(definition)
        self.scene_query = scene_query
        self.name = self.definition["name"]
        self.tooltip = self.definition["tooltip"]
        self.order = self.definition["order"]
        self.tags = tuple(self.definition["tags"])
        self.validator_id = self.definition["id"]

    @staticmethod
    def _compare(actual: Any, operator: str, expected: Any) -> bool:
        if operator == "==": return actual == expected
        if operator == "!=": return actual != expected
        if operator == ">": return actual > expected
        if operator == ">=": return actual >= expected
        if operator == "<": return actual < expected
        if operator == "<=": return actual <= expected
        if operator == "contains": return str(expected) in str(actual)
        if operator == "not_contains": return str(expected) not in str(actual)
        if operator == "matches_regex": return re.search(str(expected), str(actual)) is not None
        raise ValueError(f"未対応operatorです: {operator}")

    def _evaluate(self, target: str) -> tuple[bool, Any, Any, str, str]:
        condition = self.definition["condition"]
        condition_type = condition["type"]
        metric = condition.get("metric", "")
        attribute = condition.get("attribute", "")

        if condition_type in {"metric_compare", "count_compare"}:
            actual = self.scene_query.get_metric(target, metric)
            expected = condition["value"]
            matched = self._compare(actual, condition["operator"], expected)
        elif condition_type == "attribute_compare":
            actual = self.scene_query.get_attribute(target, attribute)
            expected = condition["value"]
            matched = self._compare(actual, condition["operator"], expected)
        elif condition_type == "attribute_exists":
            actual = self.scene_query.attribute_exists(target, attribute)
            expected = condition["expected"]
            matched = actual is expected
        elif condition_type == "connection_exists":
            actual = bool(self.scene_query.list_connections(target, condition.get("node_type", "")))
            expected = condition["expected"]
            matched = actual is expected
        elif condition_type == "file_exists":
            path = self.scene_query.get_attribute(target, attribute)
            actual = self.scene_query.path_exists(str(path or ""))
            expected = condition["expected"]
            matched = actual is expected
        elif condition_type == "name_matches":
            actual = str(self.scene_query.get_metric(target, "node_name"))
            expected = condition["expected"]
            matched = (re.search(condition["pattern"], actual) is not None) is expected
        elif condition_type == "child_type_exists":
            actual = self.scene_query.child_type_exists(target, condition["child_type"])
            expected = condition["expected"]
            matched = actual is expected
        else:
            raise ValueError(f"未対応condition.typeです: {condition_type}")
        return matched, actual, expected, metric, attribute

    def execute(self) -> ValidationResult:
        self.observations = []
        targets = self.scene_query.list_targets(
            self.definition["scope"], self.definition["target"]["kind"]
        )
        if not targets:
            return ValidationResult.success("対象がありません。")

        details: list[Detail] = []
        for target in targets:
            matched, actual, expected, metric, attribute = self._evaluate(target)
            self.observations.append({
                "target": target, "metric": metric or attribute or self.definition["condition"]["type"],
                "value": actual, "unit": "count" if metric.endswith("count") else None,
                "threshold": expected, "conditions": dict(self.definition["condition"]),
                "status": self.definition["severity"] if matched else "success",
            })
            if not matched:
                continue
            issue = self.definition["issue_template"].format(
                asset=target,
                actual=actual,
                expected=expected,
                metric=metric,
                attribute=attribute,
            )
            details.append(
                Detail(
                    asset=self.scene_query.selection_target(target),
                    issue=issue,
                    hint=self.definition["hint"],
                )
            )

        if not details:
            return ValidationResult.success()
        state = ValidationState.WARNING if self.definition["severity"] == "warning" else ValidationState.FAIL
        return ValidationResult(state, f"{len(details)}件の問題が見つかりました。", details)
