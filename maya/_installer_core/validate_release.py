"""CI/release check: installed tools must not ship a placeholder update URL."""
from __future__ import annotations

import json
import sys
import re
import math
from urllib.parse import urlparse
from pathlib import Path

try:
    from .versioning import Version
except ImportError:  # direct CLI
    from versioning import Version


def validate(root: Path) -> list[str]:
    errors = []
    for info_file in root.rglob("tool_info.json"):
        if "_installer_core" in info_file.parts:
            continue
        try:
            info = json.loads(info_file.read_text("utf-8"))
            if not isinstance(info, dict):
                raise ValueError("object required")
            url = str(info.get("update_url") or "")
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            errors.append("%s: JSON読込失敗: %s" % (info_file, exc)); continue
        if "YOUR-NETLIFY-SITE" in url.upper():
            errors.append("%s: update_url に YOUR-NETLIFY-SITE が残っています" % info_file)
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(info.get("name", ""))):
            errors.append("%s: name が不正です" % info_file)
        try:
            Version(str(info.get("version", "")))
        except ValueError:
            errors.append("%s: version は MAJOR.MINOR.PATCH 形式です" % info_file)
        interval = info.get("check_interval_hours", 24)
        if isinstance(interval, bool) or not isinstance(interval, (int, float)) or not math.isfinite(interval) or interval <= 0:
            errors.append("%s: check_interval_hours は正数です" % info_file)
        for field in ("update_url", "product_url"):
            value = info.get(field, "")
            if not isinstance(value, str) or (value and (urlparse(value).scheme not in {"http", "https"} or not urlparse(value).netloc)):
                errors.append("%s: %s は空文字またはHTTP(S) URLです" % (info_file, field))
    return errors


if __name__ == "__main__":
    problems = validate(Path(__file__).resolve().parents[1])
    print("\n".join(problems))
    raise SystemExit(bool(problems))
