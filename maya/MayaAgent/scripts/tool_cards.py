"""Local tool-card registration and comparison against the registered files."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import tempfile
from uuid import NAMESPACE_URL, uuid5


@dataclass(frozen=True)
class ToolCard:
    id: str
    name: str
    kind: str
    description: str = ""
    version: str = ""
    category: str = ""
    vendor: str = ""
    selection: str = ""
    source_url: str = ""
    aliases: tuple[str, ...] = ()
    schema_version: int = 1

    @classmethod
    def parse(cls, data: dict) -> ToolCard:
        if not isinstance(data, dict) or type(data.get("schema_version")) is not int or data["schema_version"] != 1:
            raise ValueError("schema_version は 1 を指定してください。")
        fields = {
            name: data.get(name, "") for name in
            ("id", "name", "kind", "description", "version", "category", "vendor", "selection", "source_url")
        }
        if any(not isinstance(value, str) for value in fields.values()):
            raise ValueError("カードの ID・名前・用途・版・分類は文字列で指定してください。")
        fields = {name: value.strip() for name, value in fields.items()}
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,127}", fields["id"]) or not fields["name"]:
            raise ValueError("名前と、英小文字・数字・ドット・ハイフン・アンダースコアで構成した ID が必要です。")
        if fields["kind"] not in {"sonatools", "mel", "python", "other"}:
            raise ValueError("kind は sonatools、mel、python、other のいずれかです。")
        limits = {"description": 3000, "source_url": 500, "selection": 300}
        if any(len(value) > limits.get(key, 160) for key, value in fields.items()):
            raise ValueError("カードの項目が長すぎます。")
        aliases = data.get("aliases", [])
        if not isinstance(aliases, list) or len(aliases) > 20 or any(
            not isinstance(alias, str) or not alias.strip() or len(alias) > 80 for alias in aliases
        ):
            raise ValueError("aliases は短い別名を最大 20 件まで指定できます。")
        return cls(**fields, aliases=tuple(alias.strip() for alias in aliases))


@dataclass(frozen=True)
class RegisteredTool:
    key: str
    card: ToolCard
    source: Path
    changes: tuple[tuple[Path, str], ...]
    observed_version: str | None = None

    @property
    def status(self) -> str:
        states = {state for _, state in self.changes}
        for state in ("ファイルなし", "確認できず", "変更あり"):
            if state in states:
                return state
        return "登録時と一致"


def _read_json(path: Path) -> dict:
    if not stat.S_ISREG(path.stat().st_mode):
        raise ValueError(f"通常のファイルを指定してください: {path}")
    with path.open("rb") as stream:
        data = stream.read(256 * 1024 + 1)
    if len(data) > 256 * 1024:
        raise ValueError(f"JSON ファイルが大きすぎます: {path}")
    return json.loads(data.decode("utf-8-sig"))


def _tracked_paths(source: Path, entries: object) -> tuple[Path, ...]:
    if not isinstance(entries, list) or not 1 <= len(entries) <= 32:
        raise ValueError("files には関連ファイルを 1〜32 件指定してください。")
    root = source.parent.resolve()
    paths = [source]
    for entry in entries:
        if not isinstance(entry, str) or not entry.strip():
            raise ValueError("files にはカードからの相対ファイルパスを指定してください。")
        relative = PureWindowsPath(entry)
        path = root.joinpath(*relative.parts)
        if relative.anchor or any(part == ".." or ":" in part for part in relative.parts):
            raise ValueError(f"カードのフォルダ内のファイルを指定してください: {entry}")
        if not path.resolve().is_relative_to(root):
            raise ValueError(f"カードのフォルダ内のファイルを指定してください: {entry}")
        paths.append(path)
    return tuple(dict.fromkeys(paths))


def _fingerprint(path: Path, previous: dict | None = None) -> dict:
    before = path.stat()
    if not stat.S_ISREG(before.st_mode):
        raise OSError("通常のファイルではありません。")
    metadata = {"size": before.st_size, "mtime_ns": before.st_mtime_ns}
    if previous is not None and all(previous[key] == value for key, value in metadata.items()):
        return previous
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    after = path.stat()
    if (after.st_size, after.st_mtime_ns) != (before.st_size, before.st_mtime_ns):
        raise OSError("確認中にファイルが変更されました。")
    return {**metadata, "sha256": digest.hexdigest()}


class ToolCardCatalog:
    """Keep one atomic registration per card ID and authored source path."""

    def __init__(self, directory: Path):
        self.directory = directory

    def register(self, source: Path, *, name: str = "", description: str = "") -> RegisteredTool:
        source = source.resolve(strict=True)
        paths = (source,)
        if source.suffix.lower() == ".json":
            data = _read_json(source)
            if source.name == "tool_info.json" and isinstance(data, dict) and "schema_version" not in data:
                package = data.get("name", "")
                metadata = {
                    "schema_version": 1, "id": f"sonatools.{str(package).lower()}" if package else "",
                    "name": data.get("display_name") or package, "kind": "sonatools",
                    "description": description or data.get("description", ""), "version": data.get("version", ""),
                    "category": data.get("category", ""), "vendor": "SonaTools",
                    "aliases": data.get("aliases", []), "selection": data.get("selection", ""),
                    "source_url": data.get("source_url", ""),
                }
                for package_dir in (source.parent / "scripts", source.parent):
                    if (package_dir / "__init__.py").is_file():
                        paths += (package_dir / "__init__.py",)
                        if (package_dir / "main.py").is_file():
                            paths += (package_dir / "main.py",)
                        break
                card = ToolCard.parse(metadata)
            else:
                card = ToolCard.parse(data)
                paths = _tracked_paths(source, data.get("files"))
        else:
            script_id = uuid5(NAMESPACE_URL, source.as_uri()).hex
            card = ToolCard.parse({
                "schema_version": 1, "id": f"local.{script_id}", "name": name or source.stem,
                "kind": {".mel": "mel", ".py": "python"}.get(source.suffix.lower(), "other"),
                "description": description,
            })
        key = uuid5(NAMESPACE_URL, f"{card.id}|{source.as_uri()}").hex
        files = {str(path): _fingerprint(path) for path in paths}
        record = {"card": asdict(card), "source": str(source), "files": files}
        self.directory.mkdir(parents=True, exist_ok=True)
        temp = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.directory, suffix=".tmp", delete=False
            ) as stream:
                temp = Path(stream.name)
                json.dump(record, stream, ensure_ascii=False, indent=2)
            temp.replace(self.directory / f"{key}.json")
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
        return RegisteredTool(key, card, source, ())

    def check(self, *, verify_contents: bool = False) -> tuple[list[RegisteredTool], list[str]]:
        registered = []
        errors = []
        for record_path in sorted(self.directory.glob("*.json")):
            try:
                record = _read_json(record_path)
                card = ToolCard.parse(record["card"])
                source = Path(record["source"])
                changes = []
                for location, previous in record["files"].items():
                    path = Path(location)
                    try:
                        current = _fingerprint(path, None if verify_contents else previous)
                    except FileNotFoundError:
                        changes.append((path, "ファイルなし"))
                    except OSError:
                        changes.append((path, "確認できず"))
                    else:
                        if current["sha256"] != previous["sha256"]:
                            changes.append((path, "変更あり"))
                observed_version = None
                if source.suffix.lower() == ".json" and (source, "変更あり") in changes:
                    try:
                        version = _read_json(source).get("version", "")
                        if isinstance(version, str) and len(version) <= 160:
                            observed_version = version.strip()
                    except (AttributeError, OSError, ValueError):
                        pass
                registered.append(RegisteredTool(record_path.stem, card, source, tuple(changes), observed_version))
            except (AttributeError, KeyError, OSError, TypeError, ValueError) as error:
                errors.append(f"{record_path.name}: {error}")
        return registered, errors
