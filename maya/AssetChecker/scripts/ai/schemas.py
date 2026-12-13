# -*- coding: utf-8 -*-
"""JSON Schema supplied to LLMs for safe validator draft generation."""

from __future__ import annotations

from custom_validation.definition import (
    ALLOWED_CONDITION_TYPES,
    ALLOWED_METRICS,
    ALLOWED_OPERATORS,
    ALLOWED_SCOPES,
    ALLOWED_SEVERITIES,
    ALLOWED_TARGET_KINDS,
    SCHEMA_VERSION,
)


def _condition_schema() -> dict:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "type", "metric", "attribute", "operator", "value", "expected",
            "node_type", "pattern", "child_type",
        ],
        "properties": {
            "type": {"type": "string", "enum": sorted(ALLOWED_CONDITION_TYPES)},
            "metric": {"type": ["string", "null"], "enum": [None, *sorted(ALLOWED_METRICS)]},
            "attribute": {"type": ["string", "null"]},
            "operator": {"type": ["string", "null"], "enum": [None, *sorted(ALLOWED_OPERATORS)]},
            "value": {"type": ["string", "number", "integer", "boolean", "null"]},
            "expected": {"type": ["boolean", "null"]},
            "node_type": {"type": ["string", "null"]},
            "pattern": {"type": ["string", "null"]},
            "child_type": {"type": ["string", "null"]},
        },
    }


def agent_response_schema() -> dict:
    definition = {
        "type": ["object", "null"],
        "additionalProperties": False,
        "required": [
            "schema_version", "id", "name", "tooltip", "order", "tags", "severity",
            "scope", "target", "condition", "issue_template", "hint",
        ],
        "properties": {
            "schema_version": {"type": "integer", "const": SCHEMA_VERSION},
            "id": {"type": "string"},
            "name": {"type": "string"},
            "tooltip": {"type": "string"},
            "order": {"type": "integer", "minimum": 0, "maximum": 10000},
            "tags": {"type": "array", "items": {"type": "string"}, "maxItems": 20},
            "severity": {"type": "string", "enum": sorted(ALLOWED_SEVERITIES)},
            "scope": {"type": "string", "enum": sorted(ALLOWED_SCOPES)},
            "target": {
                "type": "object",
                "additionalProperties": False,
                "required": ["kind"],
                "properties": {"kind": {"type": "string", "enum": sorted(ALLOWED_TARGET_KINDS)}},
            },
            "condition": _condition_schema(),
            "issue_template": {"type": "string"},
            "hint": {"type": "string"},
        },
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["status", "definition", "reason", "required_capability", "duplicate_candidates"],
        "properties": {
            "status": {"type": "string", "enum": ["ok", "unsupported"]},
            "definition": definition,
            "reason": {"type": "string"},
            "required_capability": {"type": "string"},
            "duplicate_candidates": {
                "type": "array",
                "items": {"type": "string"},
                "maxItems": 10,
            },
        },
    }


def agent_response_example() -> dict:
    """Return a complete format example for providers whose JSON mode needs one."""
    return {
        "status": "ok",
        "definition": {
            "schema_version": SCHEMA_VERSION,
            "id": "example_validator",
            "name": "Example validator",
            "tooltip": "Example only",
            "order": 100,
            "tags": ["example"],
            "severity": "warning",
            "scope": "scene",
            "target": {"kind": "node"},
            "condition": {
                "type": "metric_compare",
                "metric": "node_name",
                "attribute": None,
                "operator": "contains",
                "value": "example",
                "expected": None,
                "node_type": None,
                "pattern": None,
                "child_type": None,
            },
            "issue_template": "{asset} is an example",
            "hint": "Example only",
        },
        "reason": "",
        "required_capability": "",
        "duplicate_candidates": [],
    }
