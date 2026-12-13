# -*- coding: utf-8 -*-
"""SonaTools entrypoint for Asset Checker."""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

__version__ = "1.4.5"
__author__ = "Sona"


def _activate_package_root() -> None:
    """Keep the existing top-level imports working inside Maya."""
    package_root = str(Path(__file__).resolve().parent)
    if package_root not in sys.path:
        sys.path.insert(0, package_root)


def run():
    """Open the Asset Checker window from SonaTools."""
    _activate_package_root()
    launcher = importlib.import_module("framework.launcher")
    importlib.reload(launcher)
    return launcher.create_tool()


__all__ = ["run", "__version__"]
