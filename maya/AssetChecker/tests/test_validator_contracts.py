from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import ModuleType

SCRIPTS_ROOT = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_ROOT))

from framework.contracts import ValidationResult, ValidationState
from framework.reporting import build_markdown_report
from framework.validators import CheckFile, Detail, ValidatorLoadError


class ValidatorContractTests(unittest.TestCase):
    def test_valid_check_file_reads_metadata(self) -> None:
        module = ModuleType("validator_library.test.valid")
        module.name = "Valid"
        module.tooltip = "Valid validator"
        module.order = 25
        module.tags = ("mesh", "test")
        module.execute = lambda: ValidationResult.success()

        validator = CheckFile(module)
        result = validator.execute()

        self.assertEqual(validator.name, "Valid")
        self.assertEqual(validator.order, 25)
        self.assertEqual(validator.tags, ("mesh", "test"))
        self.assertEqual(result.state, ValidationState.SUCCESS)

    def test_warning_result_is_distinct_from_failure(self) -> None:
        result = ValidationResult.warning(details=[Detail(issue="review")])

        self.assertEqual(result.state, ValidationState.WARNING)
        self.assertNotEqual(result.state, ValidationState.FAIL)

    def test_check_file_rejects_missing_callable_execute(self) -> None:
        module = ModuleType("validator_library.test.invalid")
        module.name = "Invalid"
        module.execute = "not callable"

        with self.assertRaisesRegex(TypeError, "execute"):
            CheckFile(module)

    def test_check_file_rejects_invalid_return_type(self) -> None:
        module = ModuleType("validator_library.test.invalid_result")
        module.name = "Invalid result"
        module.execute = lambda: None

        validator = CheckFile(module)
        with self.assertRaisesRegex(TypeError, "ValidationResult"):
            validator.execute()

    def test_detail_fix_requires_registered_callback(self) -> None:
        detail = Detail(issue="manual")
        with self.assertRaises(NotImplementedError):
            detail.fix()

    def test_detail_fix_runs_registered_callback(self) -> None:
        calls: list[str] = []
        detail = Detail(issue="fixable", fixer=lambda: calls.append("fixed"))

        detail.fix()

        self.assertEqual(calls, ["fixed"])
        self.assertTrue(detail.can_fix)

    def test_detail_prefers_component_selection_targets(self) -> None:
        detail = Detail(
            asset="mesh1",
            components=("mesh1.f[1]", "mesh1.f[2]"),
        )

        self.assertEqual(
            detail.selection_targets,
            ("mesh1.f[1]", "mesh1.f[2]"),
        )
        self.assertTrue(detail.has_selection)

    def test_load_error_uses_error_state(self) -> None:
        validator = ValidatorLoadError(
            "validator_library.test.broken",
            ImportError("broken import"),
        )

        result = validator.execute()

        self.assertEqual(result.state, ValidationState.ERROR)
        self.assertIn("broken import", result.details[0].issue)

    def test_markdown_report_contains_summary_and_hints(self) -> None:
        result = ValidationResult.warning(
            "review",
            [
                Detail(
                    asset="mesh1",
                    issue="default material",
                    hint="assign a material",
                )
            ],
        )

        report = build_markdown_report("Material", [("Check", result)])

        self.assertIn("# Asset Checker Report — Material", report)
        self.assertIn("- 要確認: 1", report)
        self.assertIn("`mesh1`", report)
        self.assertIn("対応: assign a material", report)


if __name__ == "__main__":
    unittest.main()
