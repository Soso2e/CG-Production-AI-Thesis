# -*- coding: utf-8 -*-
"""Save / load / reuse region contracts without touching the source mesh.

Documents are stored as JSON sidecars keyed by topology stamp (connectivity
hash). Reuse is only offered for the same topology, so user corrections of
labels/importance survive re-opening the scene, renaming the node, or moving
vertices, but never apply to a different mesh.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from . import contract


def store_dir(root: Optional[Path] = None) -> Path:
    if root is None:
        try:
            from .. import run_log
        except (ImportError, ValueError):
            import run_log  # type: ignore
        root = run_log.data_dir()
    path = Path(root) / "region_metadata"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _path(stamp: str, root: Optional[Path] = None) -> Path:
    return store_dir(root) / ("%s.json" % re.sub(r"[^0-9a-f]", "", str(stamp))[:32])


def save(document: Mapping[str, Any], root: Optional[Path] = None, path: Optional[str] = None) -> str:
    errors = contract.validate(document)
    if errors:
        raise ValueError("Region contract invalid: " + "; ".join(errors[:5]))
    stamp = (document.get("source") or {}).get("topology_stamp")
    target = Path(path) if path else _path(stamp or "unknown", root)
    payload = dict(document)
    payload["saved_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    payload.pop("lods", None)  # results belong to run reports, not reusable metadata
    payload["lods"] = []
    payload["budget"] = None
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(str(tmp), str(target))
    return str(target)


def load(path: str) -> Dict[str, Any]:
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    errors = contract.validate(document)
    if errors:
        raise ValueError("Saved region metadata is invalid: " + "; ".join(errors[:5]))
    return document


def find(stamp: str, face_count: int, root: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    path = _path(stamp, root)
    if not path.exists():
        return None
    try:
        document = load(str(path))
    except (ValueError, OSError):
        return None
    if contract.stale_reason(document, face_count, stamp):
        return None
    return document


def merge_user_labels(new_document: Dict[str, Any], saved: Mapping[str, Any]) -> List[str]:
    """Carry user-sourced semantics onto a fresh segmentation of the same topology.

    Matching is by face overlap (>= 80% both ways), not by id, so an improved
    segmentation algorithm does not silently mislabel parts.
    """
    notes = []
    saved_parts = [r for r in contract.partition_regions(saved) if (r.get("semantic") or {}).get("label_source") == "user"]
    for region in contract.partition_regions(new_document):
        faces = set(region.get("face_indices") or [])
        for old in saved_parts:
            old_faces = set(old.get("face_indices") or [])
            common = len(faces & old_faces)
            if faces and old_faces and common >= 0.8 * len(faces) and common >= 0.8 * len(old_faces):
                region["semantic"] = dict(old["semantic"])
                notes.append("%s: 保存済みのユーザー補正(%s)を再利用" % (region["region_id"], old["region_id"]))
                break
    return notes
