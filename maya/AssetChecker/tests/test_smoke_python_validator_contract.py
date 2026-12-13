"""Pure-Python contract tests for mayapy smoke test and PIN validation parity.

Collected by standard unittest discovery so FakeAgent signature drift (#161/#169),
unsupported-OS skip guards (#165), and ASCII PIN validation (#170) are verified
in CI even without a Maya runtime.
"""
from __future__ import annotations

import ast
import inspect
from pathlib import Path
import sys
import unittest

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from ai.python_agent import PythonAgent  # noqa: E402
from ai.settings_store import _validate_pin  # noqa: E402


SMOKE_PATH = Path(__file__).resolve().with_name("smoke_python_validator_maya.py")


def _extract_fake_agent_class() -> type:
    """Compile only the FakeAgent class definition from the mayapy smoke script."""
    source = SMOKE_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(SMOKE_PATH))
    fake_node = next(
        (node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "FakeAgent"),
        None,
    )
    if fake_node is None:
        raise AssertionError("FakeAgent class not found in smoke_python_validator_maya.py")
    module = ast.Module(body=[fake_node], type_ignores=[])
    namespace: dict[str, object] = {"spec": {}, "package": {}}
    exec(compile(module, str(SMOKE_PATH), "exec"), namespace)
    return namespace["FakeAgent"]  # type: ignore[return-value]


class SmokeScriptContractTests(unittest.TestCase):
    """Ensure the mayapy smoke script stays in sync with production interfaces."""

    def test_smoke_script_parses_and_guards_unsupported_platforms(self) -> None:
        source = SMOKE_PATH.read_text(encoding="utf-8")
        ast.parse(source, filename=str(SMOKE_PATH))
        self.assertIn("platform_supported()", source)
        self.assertIn("PYTHON_VALIDATOR_SMOKE_SKIPPED", source)

    def test_fake_agent_signatures_match_production_python_agent(self) -> None:
        fake_cls = _extract_fake_agent_class()

        prod_init = inspect.signature(PythonAgent.__init__)
        fake_init = inspect.signature(fake_cls.__init__)
        # Verify FakeAgent accepts every keyword parameter that PythonValidatorTab passes.
        for kw in ("cancel", "progress"):
            self.assertIn(kw, prod_init.parameters)
            self.assertIn(kw, fake_init.parameters)
        # Bind a realistic call against both signatures.
        fake_init.bind(None, {}, cancel=None, progress=None)
        prod_init.bind(None, {}, cancel=None, progress=None)

        for method_name in ("plan", "generate"):
            prod_sig = inspect.signature(getattr(PythonAgent, method_name))
            fake_sig = inspect.signature(getattr(fake_cls, method_name))
            self.assertEqual(
                len(fake_sig.parameters),
                len(prod_sig.parameters),
                f"{method_name} parameter count drifted between FakeAgent and PythonAgent",
            )


class AssetCheckerPinValidationTests(unittest.TestCase):
    """Ensure AssetChecker PIN validation rejects non-ASCII digits like MayaAgent."""

    def test_validate_pin_accepts_four_ascii_digits_only(self) -> None:
        self.assertEqual(_validate_pin("0429"), "0429")
        for bad in ("", "123", "12345", "abcd", "12a4", "１２３４", "١٢٣٤"):
            with self.assertRaises(ValueError):
                _validate_pin(bad)


if __name__ == "__main__":
    unittest.main()
