# -*- coding: utf-8 -*-
"""validator_library の動的スキャンモジュール."""

from __future__ import annotations

import importlib
import sys
import traceback
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING

from framework.validators import CheckFile, ValidationBase, ValidatorLoadError

if TYPE_CHECKING:
    from ui.window import CreateTabRequest

_CATEGORY_DEFAULTS: dict[str, tuple[int, str]] = {
    "scene": (10, "Scene"),
    "name": (20, "Name"),
    "transform": (30, "Transform"),
    "geometry": (40, "Geometry"),
    "topology": (50, "Topology"),
    "uv": (60, "UV"),
    "material": (70, "Material"),
    "history": (80, "History"),
}

_VALIDATOR_MARKERS = ("name", "tooltip", "order", "tags", "execute")


def _module_declares_validator(module: ModuleType) -> bool:
    """Validator候補のモジュールか判定する。

    旧互換の集約・補助モジュールは ``filter_*`` 関数だけを持ち、
    Validator契約の属性を一つも持たないためスキャン対象から除外する。
    一方、契約属性を一部だけ持つ壊れたValidatorは候補として残し、
    ``CheckFile`` によって読み込みエラーを可視化する。
    """
    return any(hasattr(module, marker) for marker in _VALIDATOR_MARKERS)


def scan() -> list["CreateTabRequest"]:
    """validator_library をスキャンし、表示順を整えたタブ情報を返す."""
    import validator_library
    from ui.window import CreateTabRequest

    importlib.invalidate_caches()
    lib_path = Path(validator_library.__file__).parent
    requests: list[tuple[int, str, CreateTabRequest]] = []

    for folder in lib_path.iterdir():
        if not folder.is_dir() or folder.name.startswith("_"):
            continue

        validators = _load_validators_from_folder(folder, folder.name)
        if not validators:
            continue

        category_order, display_name = _load_category_metadata(folder)
        requests.append(
            (
                category_order,
                folder.name.casefold(),
                CreateTabRequest(display_name, validators),
            )
        )

    requests.sort(key=lambda item: (item[0], item[1]))
    return [request for _, _, request in requests]


def _import_or_reload(module_name: str) -> ModuleType:
    """既に読み込み済みなら再読み込みし、それ以外は新規 import する."""
    if module_name in sys.modules:
        return importlib.reload(sys.modules[module_name])
    return importlib.import_module(module_name)


def _load_category_metadata(folder: Path) -> tuple[int, str]:
    """カテゴリの表示名と順序を取得する。定義がなければ既定値を使う."""
    default_order, default_name = _CATEGORY_DEFAULTS.get(
        folder.name,
        (500, folder.name.replace("_", " ").title()),
    )
    metadata_file = folder / "_category.py"
    if not metadata_file.is_file():
        return default_order, default_name

    module_name = f"validator_library.{folder.name}._category"
    try:
        module = _import_or_reload(module_name)
        order = getattr(module, "order", default_order)
        display_name = getattr(module, "display_name", default_name)
        if not isinstance(order, int):
            raise TypeError("order は int が必要です。")
        if not isinstance(display_name, str) or not display_name.strip():
            raise TypeError("display_name は空でない str が必要です。")
        return order, display_name.strip()
    except Exception as error:
        print(f"[loader] {module_name} の読み込みに失敗しました: {error}")
        traceback.print_exc()
        return default_order, default_name


def _load_validators_from_folder(
    folder: Path,
    package_name: str,
) -> list[ValidationBase]:
    """フォルダ内のチェックファイルを読み込み、表示順を整えて返す."""
    validators: list[ValidationBase] = []

    for py_file in folder.glob("*.py"):
        if py_file.stem.startswith("_"):
            continue

        module_name = f"validator_library.{package_name}.{py_file.stem}"
        try:
            module = _import_or_reload(module_name)
            if not _module_declares_validator(module):
                continue
            validators.append(CheckFile(module))
        except Exception as error:
            print(f"[loader] {module_name} の読み込みに失敗しました: {error}")
            traceback.print_exc()
            validators.append(ValidatorLoadError(module_name, error))

    validators.sort(
        key=lambda validator: (
            getattr(validator, "order", 100),
            validator.name.casefold(),
        )
    )
    return validators


def load_engine_validators() -> list[ValidationBase]:
    """UIをimportせず既存の組込みLoaderを使用する。"""
    import validator_library
    lib_path = Path(validator_library.__file__).parent
    validators = []
    for folder in sorted(lib_path.iterdir()):
        if folder.is_dir() and not folder.name.startswith("_"):
            validators.extend(_load_validators_from_folder(folder, folder.name))
    return validators
