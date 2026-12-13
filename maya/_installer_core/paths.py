"""インストール先とユーザーデータ先を一箇所で決める。"""
from __future__ import annotations

import os
import platform
from pathlib import Path


def fix_surrogate_text(text: str) -> str:
    """Repair surrogateescape code points caused by CP932 bytes read as UTF-8 in Maya Windows."""
    if not any(0xDC00 <= ord(c) <= 0xDCFF for c in text):
        return text
    try:
        return text.encode("utf-8", "surrogateescape").decode("cp932")
    except Exception:
        return text


def sanitize_path(path: Path | str) -> Path:
    return Path(fix_surrogate_text(str(path)))


def fix_surrogate_environ() -> None:
    """Sanitize surrogateescape strings in os.environ and reset tempfile cache."""
    import tempfile
    changed = False
    for key in list(os.environ.keys()):
        val = os.environ[key]
        clean_key = fix_surrogate_text(key)
        clean_val = fix_surrogate_text(val)
        if clean_key != key:
            del os.environ[key]
            changed = True
        if clean_key != key or clean_val != val:
            os.environ[clean_key] = clean_val
            changed = True
    if changed:
        tempfile.tempdir = None


def maya_root(system: str | None = None, home: Path | None = None) -> Path:
    fix_surrogate_environ()
    system = system or platform.system()
    home = sanitize_path(home or Path.home())
    if system == "Windows":
        return home / "Documents" / "maya"
    if system == "Darwin":
        return home / "Library" / "Preferences" / "Autodesk" / "maya"
    return home / "maya"


def modules_dir(system: str | None = None, home: Path | None = None) -> Path:
    return maya_root(system, home) / "modules"


def sonatools_data_dir(system: str | None = None, home: Path | None = None) -> Path:
    return maya_root(system, home) / "SonaTools"


def user_data_dir(tool_name: str | None = None, system: str | None = None, home: Path | None = None) -> Path:
    root = sonatools_data_dir(system, home)
    return root / tool_name if tool_name else root
