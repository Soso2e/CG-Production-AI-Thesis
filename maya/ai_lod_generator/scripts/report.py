# -*- coding: utf-8 -*-
"""LOD生成結果のJSONレポート。"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict


def timestamp() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def save_report(data: Dict[str, Any], path: str) -> str:
    output = Path(path).expanduser()
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2, sort_keys=False)
        stream.write("\n")
    return str(output)
