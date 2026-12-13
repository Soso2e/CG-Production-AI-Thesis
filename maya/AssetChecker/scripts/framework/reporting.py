# -*- coding: utf-8 -*-
"""Asset Checker の結果を共有用テキストへ整形する。"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence

from framework.contracts import ValidationResult, ValidationState

_STATE_ORDER = (
    ValidationState.PENDING,
    ValidationState.RUNNING,
    ValidationState.SUCCESS,
    ValidationState.WARNING,
    ValidationState.FAIL,
    ValidationState.ERROR,
)


def build_markdown_report(
    category_name: str,
    entries: Sequence[tuple[str, ValidationResult]],
) -> str:
    """カテゴリ内の結果を Markdown レポートに変換する。"""
    counts = Counter(result.state for _, result in entries)

    lines = [
        f"# Asset Checker Report — {category_name}",
        "",
        "## Summary",
    ]
    for state in _STATE_ORDER:
        count = counts.get(state, 0)
        if count:
            lines.append(f"- {state.design.text}: {count}")

    lines.append("")
    lines.append("## Results")

    for validator_name, result in entries:
        lines.extend(
            [
                "",
                f"### [{result.state.design.text}] {validator_name}",
                result.message or "メッセージなし",
            ]
        )
        for detail in result.details:
            target = f"`{detail.asset}`: " if detail.asset else ""
            component_note = (
                f" ({len(detail.components)} components)"
                if detail.components
                else ""
            )
            lines.append(f"- {target}{detail.issue}{component_note}")
            if detail.hint:
                lines.append(f"  - 対応: {detail.hint}")

    return "\n".join(lines).rstrip() + "\n"
