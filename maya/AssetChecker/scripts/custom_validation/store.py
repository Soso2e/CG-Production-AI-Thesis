# -*- coding: utf-8 -*-
"""Persistent store for declarative custom validators."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .definition import DefinitionError, utc_now_iso, validate_definition


@dataclass(frozen=True)
class StoredDefinition:
    path: Path
    definition: dict[str, Any] | None = None
    error: Exception | None = None


class CustomValidatorStore:
    """Atomic, path-safe user data store outside the installed tool directory."""

    def __init__(
        self,
        root: str | Path | None = None,
        cmds_module=None,
        log_callback: Callable[[str], None] | None = None,
    ) -> None:
        self.root = Path(root) if root is not None else self._default_root(cmds_module)
        self.log_callback = log_callback
        self.root.mkdir(parents=True, exist_ok=True)

    def _log(self, message: str) -> None:
        if self.log_callback:
            self.log_callback(message)

    @staticmethod
    def _default_root(cmds_module=None) -> Path:
        if cmds_module is None:
            try:
                import maya.cmds as cmds_module
            except Exception:
                cmds_module = None
        if cmds_module is not None:
            try:
                user_root = Path(cmds_module.internalVar(userAppDir=True))
                return user_root / "SonaTools" / "AssetChecker" / "custom_validators"
            except Exception:
                pass
        return Path.home() / "maya" / "SonaTools" / "AssetChecker" / "custom_validators"

    def _path_for_id(self, validator_id: str) -> Path:
        if not validator_id or any(token in validator_id for token in ("..", "/", "\\")):
            raise DefinitionError("不正なValidator IDです。")
        path = (self.root / f"{validator_id}.validator.json").resolve()
        if self.root.resolve() not in path.parents:
            raise DefinitionError("保存先がCustom Validator領域外です。")
        return path

    def _atomic_write(self, path: Path, payload: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        encoded = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        fd, temp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, path)
        except Exception:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
            raise

    def save(self, definition: dict[str, Any], *, overwrite: bool = False) -> Path:
        normalized = validate_definition(definition)
        normalized["updated_at"] = utc_now_iso()
        path = self._path_for_id(normalized["id"])
        self._log(f"[VALIDATOR SAVE] target_path={path}")
        try:
            if path.exists() and not overwrite:
                raise FileExistsError(f"同じIDのValidatorが既に存在します: {normalized['id']}")
            if path.exists():
                shutil.copy2(path, path.with_suffix(path.suffix + ".bak"))
            self._atomic_write(path, normalized)
        except Exception as error:
            self._log(
                f"[VALIDATOR SAVE] failed error={type(error).__name__}: {error} "
                f"path={path}"
            )
            raise
        self._log(f"[VALIDATOR SAVE] success path={path}")
        return path

    def load_file(self, path: str | Path) -> dict[str, Any]:
        candidate = Path(path).resolve()
        if self.root.resolve() not in candidate.parents:
            raise DefinitionError("Custom Validator領域外のファイルは読み込めません。")
        payload = json.loads(candidate.read_text(encoding="utf-8"))
        return validate_definition(payload)

    def get(self, validator_id: str) -> dict[str, Any]:
        return self.load_file(self._path_for_id(validator_id))

    def scan(self) -> list[StoredDefinition]:
        records: list[StoredDefinition] = []
        for path in sorted(self.root.glob("*.validator.json")):
            try:
                records.append(StoredDefinition(path, self.load_file(path), None))
            except Exception as error:
                records.append(StoredDefinition(path, None, error))
        return records

    def delete(self, validator_id: str) -> None:
        path = self._path_for_id(validator_id)
        if path.exists():
            path.unlink()

    def set_enabled(self, validator_id: str, enabled: bool) -> dict[str, Any]:
        definition = self.get(validator_id)
        definition["enabled"] = bool(enabled)
        self.save(definition, overwrite=True)
        return definition

    def duplicate(self, validator_id: str) -> dict[str, Any]:
        source = self.get(validator_id)
        base = f"{source['id']}_copy"
        candidate = base
        index = 2
        while self._path_for_id(candidate).exists():
            candidate = f"{base}_{index}"
            index += 1
        duplicate = deepcopy(source)
        duplicate["id"] = candidate
        duplicate["name"] = f"{source['name']} Copy"
        duplicate["source"]["created_at"] = utc_now_iso()
        duplicate["updated_at"] = duplicate["source"]["created_at"]
        self.save(duplicate)
        return duplicate
