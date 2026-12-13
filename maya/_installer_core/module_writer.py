from __future__ import annotations

from pathlib import Path


def module_text(tool_name: str, version: str, root: Path) -> str:
    return "+ %s %s %s\nrequires maya any\nMAYA_SCRIPT_PATH +:= .\nPYTHONPATH +:= ..\nXBMLANGPATH +:= icon\n" % (tool_name, version, root.as_posix())


def write_module(modules: Path, tool_name: str, version: str, root: Path) -> Path:
    modules.mkdir(parents=True, exist_ok=True)
    path = modules / (tool_name + ".mod")
    path.write_text(module_text(tool_name, version, root), "utf-8")
    return path
