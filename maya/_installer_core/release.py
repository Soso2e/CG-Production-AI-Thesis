"""Local, standard-library-only product ZIP builder; no publishing side effects."""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
import zipfile
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from _installer_core.installer import _info, _scripts_dir
from _installer_core.uninstaller import reject_links
from _installer_core.validate_release import validate

DOCS = {"README.md": "README_TEMPLATE.md", "TERMS_OF_USE.md": "TERMS_OF_USE.md", "CHANGELOG.md": "CHANGELOG.md"}
SKIP = {"__pycache__", "tests", "dev", ".git", ".idea", ".venv", "archive"}
SECRET = re.compile(r"(^\.env($|\.)|credential|secret|token|^settings\.json$|^config\.json$)", re.I)


def prepare_docs(source: Path) -> list[str]:
    info = _info(source)
    templates = Path(__file__).resolve().parents[1] / "template"
    created = []
    for target, template in DOCS.items():
        path = source / target
        if path.exists():
            continue
        text = (templates / template).read_text("utf-8")
        for key, value in info.items():
            text = text.replace("{{" + key + "}}", str(value))
        path.write_text(text, "utf-8")
        created.append(target)
    return created


def product_errors(source: Path, draft: bool = False) -> list[str]:
    errors = validate(source)
    try:
        info = _info(source)
    except (ValueError, OSError) as exc:
        return errors + [str(exc)]
    if info["name"] in {"AssetChecker", "SonaTools", "_installer_core"}:
        errors.append("このビルダーは標準単品ツール専用です")
    if source.name != info["name"]:
        errors.append("フォルダ名と name が一致していません")
    if info.get("scripts_dir", "scripts") != "scripts" or info.get("icon_dir", "icon") != "icon":
        errors.append("標準ZIPビルダーはscripts/・icon/構成専用です")
    if not isinstance(info.get("resource_dirs", []), list):
        errors.append("resource_dirs は相対パスの配列です")
    for key in ("name", "display_name", "category", "version", "update_url", "product_url", "check_interval_hours"):
        if key not in info:
            errors.append("tool_info.json の必須項目がありません: " + key)
    required = [*DOCS, "uninstall.py", "shelves/add_to_shelf.mel", "scripts/main.py", "scripts/__init__.py"]
    for name in required:
        if not (source / name).is_file():
            errors.append("不足: " + name)
    if len(list(source.glob("drag_and_drop_installer*.py"))) != 1:
        errors.append("D&Dインストーラーは1つ必要です")
    if not list((source / "icon").glob("*.png")):
        errors.append("icon/*.png が必要です")
    init = source / _scripts_dir(info) / "__init__.py"
    for node in ast.walk(ast.parse(init.read_text("utf-8"))):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__version__" for t in node.targets):
            if isinstance(node.value, ast.Constant) and node.value.value != info["version"]:
                errors.append("__version__ と tool_info.json が不一致です")
    if not draft:
        for name in DOCS:
            path = source / name
            if path.is_file() and re.search(r"\{\{|TODO|要確認", path.read_text("utf-8")):
                errors.append("販売者による記入・確認が未完了: " + name)
        changelog = source / "CHANGELOG.md"
        if changelog.exists() and not re.search(r"^## \[?" + re.escape(info["version"]) + r"\]?(?:\s|$)", changelog.read_text("utf-8"), re.M):
            errors.append("CHANGELOG に現バージョンの見出しが必要です")
    return errors


def _files(root: Path, entries: list[Path]):
    for entry in entries:
        reject_links(entry)
        for path in sorted(entry.rglob("*")) if entry.is_dir() else [entry]:
            relative = path.relative_to(root)
            if any(part in SKIP or part.startswith(".") for part in relative.parts):
                continue
            if path.is_file() and path.suffix.lower() not in {".pyc", ".pyo", ".log", ".zip"}:
                if SECRET.search(path.name):
                    raise ValueError("設定・秘密情報の可能性があるファイルを検出。配布対象を確認してください: %s" % relative)
                yield path, relative


def build(source: Path, output: Path, draft: bool = False) -> Path:
    source = source.resolve()
    reject_links(source)
    errors = product_errors(source, draft)
    framework, core = source.parent / "SonaTools", source.parent / "_installer_core"
    for path in [framework / "scripts/__init__.py", framework / "tool_info.json", core / "__init__.py", core / "uninstaller.py"]:
        if not path.is_file():
            errors.append("共有基盤が不足: %s" % path)
    if errors:
        raise ValueError("\n".join(errors))
    _info(framework)
    errors = validate(framework)
    if errors:
        raise ValueError("\n".join(errors))
    info = _info(source)
    entries = [source / name for name in [*DOCS, "tool_info.json", "uninstall.py", "scripts", "icon", "shelves"]]
    entries += list(source.glob("drag_and_drop_installer*.py"))
    if (source / "Document").is_dir():
        entries.append(source / "Document")
    entries += [source / item for item in info.get("resource_dirs", [])]
    # Validate resource paths using the same rules as installation.
    from _installer_core.installer import _relative_path
    for item in info.get("resource_dirs", []):
        _relative_path(item, "resource_dirs")
        if not (source / item).exists():
            raise ValueError("追加リソースがありません: " + item)
    if info.get("dependency_setup"):
        entries.append(source / _relative_path(info["dependency_setup"], "dependency_setup"))
    files = dict((str(rel).replace("\\", "/"), path) for path, rel in _files(source.parent, entries))
    if info.get("dependency_setup"):
        from _installer_core.dependency_setup import load_setup
        setup = load_setup(source, info)
        for destination, resource in setup.release_resources(source).items():
            relative = _relative_path(destination, "dependency resource")
            for path, _ in _files(resource.parent, [resource]):
                files[(Path(info["name"]) / relative / path.relative_to(resource)).as_posix()] = path
    for root, selected in [(framework, [framework / "scripts", framework / "tool_info.json"]), (core, list(core.glob("*.py")))]:
        for path, rel in _files(root.parent, selected):
            files[rel.as_posix()] = path
    output = output.resolve() / ("draft" if draft else "release")
    if output.is_relative_to(source):
        raise ValueError("出力先は商品フォルダ外にしてください")
    output.mkdir(parents=True, exist_ok=True)
    dest = output / ("%s_v%s.zip" % (info["name"], info["version"]))
    # Refuse to overwrite an earlier artifact with the same version.
    with dest.open("xb") as stream:
        with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
            for relative, path in sorted(files.items()):
                archive.writestr(relative, path.read_bytes())
    with zipfile.ZipFile(dest) as archive:
        if archive.testzip() is not None:
            raise ValueError("ZIP integrity check failed")
    return dest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tool", type=Path)
    parser.add_argument("--output", type=Path, default=Path("dist"))
    parser.add_argument("--prepare-docs", action="store_true", help="欠けている商品ドキュメントのみ作成")
    parser.add_argument("--draft", action="store_true", help="未記入ドキュメントを許可する検証用ZIP。販売禁止")
    args = parser.parse_args()
    try:
        if args.prepare_docs:
            print("作成: " + ", ".join(prepare_docs(args.tool)))
        else:
            print(build(args.tool, args.output, args.draft))
    except (ValueError, OSError, SyntaxError) as exc:
        parser.exit(1, str(exc) + "\n")


if __name__ == "__main__":
    main()
