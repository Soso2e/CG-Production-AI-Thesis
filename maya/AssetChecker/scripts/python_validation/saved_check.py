"""Expose saved, verified Python checks as ordinary ValidationBase rows.

Saved comparison/aggregate checks run through the same isolated Worker as the
builder, but their results go to the standard result table and detail panel so
they behave like every other check item.
"""
from __future__ import annotations

from framework.contracts import ValidationResult
from framework.validators import Detail, ValidationBase, ValidatorLoadError

from .contracts import ContractError
from .engine import as_result, collect, execute

KIND_TAG = "比較・集計"


def _severity_text(severity):
    return "Warning（要確認）" if severity == "warning" else "Fail（修正が必要）"


class SavedPythonCheck(ValidationBase):
    """One saved ``*.python.json`` package, re-verified on every run."""

    order = 100

    def __init__(self, store, path, value, scene_query, python_exe_provider):
        spec = value["spec"]
        self.store = store
        self.path = path
        self.item_id = value["id"]
        self.validator_id = self.item_id
        self.query = scene_query
        self.python_exe_provider = python_exe_provider
        self.name = spec["name"]
        self.tooltip = "\n".join(
            _severity_text(rule["severity"]) + ": " + rule["condition"] for rule in spec["rules"]
        )
        self.tags = ("python", KIND_TAG)

    def execute(self) -> ValidationResult:
        try:
            from .runtime import require_backend

            executable = self.python_exe_provider()
            require_backend(python_exe=executable)
            # Reload so edits on disk or runtime changes are never run unverified.
            value = self.store.load(self.path, executable)
            spec = value["spec"]
            snapshot = collect(self.query, spec)
            result = execute(executable, value["generated"]["code"], [snapshot], spec)[0]
            if collect(self.query, spec) != snapshot:
                raise ContractError("実行中にシーンまたは選択が変わりました。再実行してください。")
        except ContractError as error:
            return ValidationResult.error(str(error), [Detail(issue=str(error), hint="保存したチェックの「内容を編集」から再テスト・再保存してください。")])
        converted = as_result(result, snapshot)
        rules = {rule["id"]: rule for rule in spec["rules"]}
        details = []
        for detail in converted.details:
            rule = rules.get(detail.hint)
            hint = _severity_text(rule["severity"]) + ": " + rule["condition"] if rule else detail.hint
            details.append(Detail(asset=detail.asset, issue=detail.issue, hint=hint))
        return ValidationResult(converted.state, converted.message, details)


def load_python_checks(store, scene_query, python_exe_provider, *, include_disabled=False):
    """Return saved Python checks; unreadable files stay visible as load errors."""
    disabled = store.disabled_ids()
    checks = []
    for path in store.items():
        try:
            value = store.load(path, python_exe_provider(), check_runtime=False)
        except Exception as error:
            checks.append(ValidatorLoadError(f"python:{path.name}", error))
            continue
        if not include_disabled and value["id"] in disabled:
            continue
        checks.append(SavedPythonCheck(store, path, value, scene_query, python_exe_provider))
    return checks
