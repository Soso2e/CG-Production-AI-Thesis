"""Load a product-owned dependency setup declared in tool_info.json."""
import importlib.util
from pathlib import Path


def load_setup(source: Path, info: dict):
    from .installer import _relative_path
    from .uninstaller import reject_links
    entry = source / _relative_path(info["dependency_setup"], "dependency_setup")
    reject_links(entry)
    if not entry.is_file():
        raise ValueError("追加部品の準備処理がありません: %s" % entry)
    spec = importlib.util.spec_from_file_location("_sonatools_product_dependencies", entry)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def prepare_dependencies(source: Path, staging: Path, info: dict) -> None:
    load_setup(source, info).prepare(source, staging)
