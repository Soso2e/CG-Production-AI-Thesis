# -*- coding: utf-8 -*-
"""Semantic Version bump and consistency checker for Maya tools.

Provides CLI commands and importable helpers to:
- List tools under maya/ and their current versions.
- Bump a tool's version across tool_info.json and scripts/__init__.py
  (and optionally public_update/ manifests).
- Validate that tool_info.json and scripts/__init__.py versions match.
- Validate that tools with runtime changes in a git diff bumped their version.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

__author__ = "Sona"

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from _installer_core.versioning import Version, bump_semver, is_newer

IGNORED_TOOL_DIRS = frozenset({"arch", "template"})
NON_RUNTIME_SUBDIRS = frozenset({"tests", "Document", "dev", "examples", "archive", "__pycache__"})
NON_RUNTIME_FILES = frozenset(
    {
        "README.md",
        "CHANGELOG.md",
        "TERMS_OF_USE.md",
        "PROGRESS.md",
        "tool_info.json",
    }
)

_INIT_VERSION_PATTERN = re.compile(
    r'^(?P<prefix>\s*(?:__version__|version)\s*=\s*)(?P<quote>["\'])(?P<value>[^"\']+)(?P=quote)',
    re.MULTILINE,
)


@dataclass(frozen=True)
class ToolVersionStatus:
    """Version status snapshot for a single Maya tool directory.

    Attributes:
        tool_name: Directory name of the tool under maya/.
        tool_dir: Absolute path to the tool directory.
        tool_info_version: Version string from tool_info.json.
        init_version: Version string from scripts/__init__.py, or None if missing.
    """

    tool_name: str
    tool_dir: Path
    tool_info_version: str | None
    init_version: str | None

    @property
    def is_synced(self) -> bool:
        """Return True if both versions exist, are valid SemVer, and match."""
        if not self.tool_info_version or not self.init_version:
            return False
        try:
            Version(self.tool_info_version)
            Version(self.init_version)
        except ValueError:
            return False
        return self.tool_info_version == self.init_version


def discover_tool_dirs(maya_root: Path, *, include_template: bool = False) -> list[Path]:
    """Discover Maya tool directories containing tool_info.json.

    Args:
        maya_root: Path to the repository's maya/ directory.
        include_template: Whether to include maya/template in the result.

    Returns:
        Sorted list of tool directory paths.
    """
    excluded = set(IGNORED_TOOL_DIRS)
    if include_template:
        excluded.discard("template")

    tool_dirs: list[Path] = []
    if not maya_root.is_dir():
        return tool_dirs

    for child in sorted(maya_root.iterdir()):
        if not child.is_dir():
            continue
        if child.name.startswith("_") or child.name.startswith("."):
            continue
        if child.name in excluded:
            continue
        if (child / "tool_info.json").is_file():
            tool_dirs.append(child)
    return tool_dirs


def read_tool_info(tool_dir: Path) -> dict:
    """Load and parse a tool's tool_info.json.

    Args:
        tool_dir: Path to the tool directory.

    Returns:
        Parsed JSON dictionary.

    Raises:
        ValueError: If tool_info.json cannot be parsed or is not a JSON object.
    """
    info_path = tool_dir / "tool_info.json"
    try:
        data = json.loads(info_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"{info_path}: JSON読込失敗: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{info_path}: JSONオブジェクトではありません")
    return data


def resolve_init_path(tool_dir: Path, tool_info: dict | None = None) -> Path:
    """Resolve the path to a tool's scripts/__init__.py file.

    Args:
        tool_dir: Path to the tool directory.
        tool_info: Optional already-loaded tool_info.json dict.

    Returns:
        Path to the tool's __init__.py file.
    """
    info = tool_info if tool_info is not None else read_tool_info(tool_dir)
    scripts_dir = str(info.get("scripts_dir", "scripts"))
    return tool_dir / scripts_dir / "__init__.py"


def read_init_version(init_path: Path) -> str | None:
    """Extract __version__ (or version) string literal from an __init__.py file.

    Args:
        init_path: Path to scripts/__init__.py.

    Returns:
        The version string if found, or None otherwise.
    """
    if not init_path.is_file():
        return None
    tree = ast.parse(init_path.read_text(encoding="utf-8"))
    fallback_version: str | None = None
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        if not (isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id == "__version__":
                return node.value.value
            if isinstance(target, ast.Name) and target.id == "version":
                fallback_version = node.value.value
    return fallback_version


def get_tool_version_status(tool_dir: Path) -> ToolVersionStatus:
    """Collect version status for a single tool directory.

    Args:
        tool_dir: Path to the tool directory.

    Returns:
        ToolVersionStatus describing tool_info.json and __init__.py versions.
    """
    info = read_tool_info(tool_dir)
    tool_info_version = info.get("version")
    if tool_info_version is not None:
        tool_info_version = str(tool_info_version)
    init_path = resolve_init_path(tool_dir, info)
    init_version = read_init_version(init_path)
    return ToolVersionStatus(
        tool_name=tool_dir.name,
        tool_dir=tool_dir,
        tool_info_version=tool_info_version,
        init_version=init_version,
    )


def check_version_sync(maya_root: Path, *, include_template: bool = True) -> list[str]:
    """Validate SemVer format and sync between tool_info.json and __init__.py.

    Args:
        maya_root: Path to the repository's maya/ directory.
        include_template: Whether to also validate maya/template.

    Returns:
        List of human-readable error messages. Empty list means all tools are valid.
    """
    errors: list[str] = []
    for tool_dir in discover_tool_dirs(maya_root, include_template=include_template):
        try:
            status = get_tool_version_status(tool_dir)
        except ValueError as exc:
            errors.append(str(exc))
            continue

        if not status.tool_info_version:
            errors.append(f"{status.tool_name}: tool_info.json に version がありません")
            continue

        try:
            Version(status.tool_info_version)
        except ValueError:
            errors.append(
                f"{status.tool_name}: tool_info.json の version ({status.tool_info_version!r}) が SemVer 形式ではありません"
            )
            continue

        if status.init_version is None:
            errors.append(
                f"{status.tool_name}: scripts/__init__.py に __version__ が定義されていません"
            )
            continue

        if status.tool_info_version != status.init_version:
            errors.append(
                f"{status.tool_name}: バージョン不一致 "
                f"(tool_info.json={status.tool_info_version}, scripts/__init__.py={status.init_version})"
            )
    return errors


def resolve_target_version(current_version: str, level_or_version: str) -> str:
    """Compute the target SemVer from a bump level or explicit version string.

    Args:
        current_version: Current SemVer string.
        level_or_version: "major", "minor", "patch", or an explicit SemVer string.

    Returns:
        The validated target SemVer string.

    Raises:
        ValueError: If level_or_version is neither a valid bump level nor SemVer.
    """
    normalized = level_or_version.strip().lower()
    if normalized in {"major", "minor", "patch"}:
        return bump_semver(current_version, normalized)
    return Version(level_or_version.strip()).value


def _update_init_version_text(source_text: str, new_version: str) -> str:
    """Replace the __version__ assignment inside __init__.py text.

    Args:
        source_text: Original file contents of scripts/__init__.py.
        new_version: Target SemVer string to write.

    Returns:
        Updated file contents.

    Raises:
        ValueError: If no __version__ or version assignment is found.
    """
    match = _INIT_VERSION_PATTERN.search(source_text)
    if not match:
        raise ValueError("__version__ の定義が見つかりません")
    replacement = f"{match.group('prefix')}{match.group('quote')}{new_version}{match.group('quote')}"
    return source_text[: match.start()] + replacement + source_text[match.end() :]


def _resolve_public_manifest_path(repo_root: Path, tool_name: str) -> Path | None:
    """Locate the matching public_update JSON manifest for a tool, if present.

    Args:
        repo_root: Repository root path.
        tool_name: Directory name of the tool under maya/.

    Returns:
        Path to the manifest JSON if it exists, otherwise None.
    """
    public_dir = repo_root / "public_update"
    if tool_name == "SonaTools":
        candidate = public_dir / "version.json"
        return candidate if candidate.is_file() else None
    candidate = public_dir / "tools" / f"{tool_name.lower()}.json"
    return candidate if candidate.is_file() else None


def bump_tool_version(
    tool_dir: Path,
    level_or_version: str,
    *,
    dry_run: bool = False,
    update_public_manifest: bool = False,
    repo_root: Path | None = None,
) -> tuple[str, str, list[Path]]:
    """Bump a tool's version in tool_info.json and scripts/__init__.py.

    Args:
        tool_dir: Path to the tool directory under maya/.
        level_or_version: "major", "minor", "patch", or an explicit SemVer string.
        dry_run: If True, compute changes without modifying any files.
        update_public_manifest: If True, also update matching public_update JSON.
        repo_root: Optional repository root for locating public_update/.

    Returns:
        Tuple of (old_version, new_version, updated_paths).

    Raises:
        ValueError: If tool_info.json or scripts/__init__.py is missing or invalid.
    """
    info_path = tool_dir / "tool_info.json"
    info = read_tool_info(tool_dir)
    current_version = str(info.get("version", "")).strip()
    if not current_version:
        raise ValueError(f"{info_path}: version が設定されていません")

    new_version = resolve_target_version(current_version, level_or_version)
    init_path = resolve_init_path(tool_dir, info)
    if not init_path.is_file():
        raise ValueError(f"{init_path}: ファイルが存在しません")

    original_init = init_path.read_text(encoding="utf-8")
    updated_init = _update_init_version_text(original_init, new_version)

    updated_paths: list[Path] = [info_path, init_path]
    manifest_path: Path | None = None
    manifest_data: dict | None = None
    if update_public_manifest:
        root = repo_root if repo_root is not None else tool_dir.resolve().parents[1]
        manifest_path = _resolve_public_manifest_path(root, tool_dir.name)
        if manifest_path is not None:
            manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest_data["version"] = new_version
            updated_paths.append(manifest_path)

    if not dry_run:
        info["version"] = new_version
        info_path.write_text(
            json.dumps(info, ensure_ascii=False, indent=4) + "\n",
            encoding="utf-8",
        )
        init_path.write_text(updated_init, encoding="utf-8")
        if manifest_path is not None and manifest_data is not None:
            manifest_path.write_text(
                json.dumps(manifest_data, ensure_ascii=False, indent=4) + "\n",
                encoding="utf-8",
            )

    return current_version, new_version, updated_paths


def is_runtime_tool_file(relative_tool_path: Path) -> bool:
    """Return True if a path relative to a tool directory affects runtime behavior.

    Changes restricted to tests, documentation, dev helpers, or tool_info.json
    alone do not require an additional version bump.

    Args:
        relative_tool_path: File path relative to maya/<tool>/.

    Returns:
        True when the file is considered runtime code or packaged asset.
    """
    parts = relative_tool_path.parts
    if not parts:
        return False
    if any(part.startswith(".") for part in parts):
        return False
    if parts[0] in NON_RUNTIME_SUBDIRS:
        return False
    if len(parts) == 1 and parts[0] in NON_RUNTIME_FILES:
        return False
    return True


def _run_git(repo_root: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    """Execute a git command in repo_root and return the completed process.

    Args:
        repo_root: Repository root directory.
        args: Git command arguments (excluding leading 'git').

    Returns:
        CompletedProcess with captured UTF-8 stdout and stderr.
    """
    return subprocess.run(
        ["git", *args],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def _git_diff_files(repo_root: Path, base_ref: str, head_ref: str) -> list[str]:
    """Return changed file paths between base_ref and head_ref.

    Tries three-dot merge-base diff first, falling back to two-dot diff.

    Args:
        repo_root: Repository root directory.
        base_ref: Base git reference (e.g., origin/main).
        head_ref: Head git reference (e.g., HEAD).

    Returns:
        List of POSIX-style relative paths reported by git.

    Raises:
        RuntimeError: If git diff fails for both ref specs.
    """
    result = _run_git(repo_root, ["diff", "--name-only", f"{base_ref}...{head_ref}"])
    if result.returncode != 0:
        result = _run_git(repo_root, ["diff", "--name-only", base_ref, head_ref])
    if result.returncode != 0:
        raise RuntimeError(f"git diff に失敗しました: {result.stderr.strip()}")
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def _read_git_tool_version(repo_root: Path, git_ref: str, tool_name: str) -> str | None:
    """Read tool_info.json version at a specific git ref.

    Args:
        repo_root: Repository root directory.
        git_ref: Git reference (commit, branch, tag).
        tool_name: Tool directory name under maya/.

    Returns:
        Version string if the file existed at git_ref, otherwise None.
    """
    spec = f"{git_ref}:maya/{tool_name}/tool_info.json"
    result = _run_git(repo_root, ["show", spec])
    if result.returncode != 0:
        return None
    data = json.loads(result.stdout)
    version = data.get("version")
    return str(version) if version is not None else None


def check_changed_tools_bumped(
    repo_root: Path,
    base_ref: str,
    head_ref: str = "HEAD",
) -> list[str]:
    """Verify that every Maya tool with runtime changes bumped its SemVer.

    Args:
        repo_root: Repository root directory.
        base_ref: Base git reference to compare against.
        head_ref: Head git reference (defaults to HEAD).

    Returns:
        List of error messages. Empty list means all changed tools were bumped.
    """
    maya_root = repo_root / "maya"
    changed_files = _git_diff_files(repo_root, base_ref, head_ref)
    runtime_changed_tools: set[str] = set()

    for raw_path in changed_files:
        rel_path = Path(raw_path)
        parts = rel_path.parts
        if len(parts) < 3 or parts[0] != "maya":
            continue
        tool_name = parts[1]
        if tool_name.startswith("_") or tool_name in IGNORED_TOOL_DIRS:
            continue
        tool_dir = maya_root / tool_name
        if not (tool_dir / "tool_info.json").is_file():
            continue
        if is_runtime_tool_file(Path(*parts[2:])):
            runtime_changed_tools.add(tool_name)

    errors: list[str] = []
    for tool_name in sorted(runtime_changed_tools):
        base_version = _read_git_tool_version(repo_root, base_ref, tool_name)
        if base_version is None:
            # Newly added tool; no bump required against base_ref.
            continue
        head_version = _read_git_tool_version(repo_root, head_ref, tool_name)
        if not head_version:
            errors.append(f"{tool_name}: {head_ref} の tool_info.json に version がありません")
            continue
        try:
            if not is_newer(head_version, base_version):
                errors.append(
                    f"{tool_name}: ランタイムコードが変更されていますがバージョンが更新されていません "
                    f"(base={base_version}, head={head_version})。"
                    f" `python3 maya/_installer_core/bump_version.py bump {tool_name} patch|minor` を実行してください。"
                )
        except ValueError as exc:
            errors.append(f"{tool_name}: バージョン検証失敗: {exc}")

    return errors


def _build_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser.

    Returns:
        Configured ArgumentParser instance.
    """
    parser = argparse.ArgumentParser(
        description="Maya ツールの SemVer 更新および整合性チェックツール"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("list", help="全ツールのバージョン一覧と同期状態を表示")

    subparsers.add_parser("check", help="全ツールの tool_info.json と __init__.py の一致を検証")

    bump_parser = subparsers.add_parser(
        "bump", help="指定ツールのバージョンを更新（tool_info.json と __init__.py を同期）"
    )
    bump_parser.add_argument("tool", help="maya/ 配下のツールディレクトリ名 (例: AssetChecker)")
    bump_parser.add_argument(
        "target",
        help="バンプ種別 (patch / minor / major) または明示的な SemVer (例: 1.4.0)",
    )
    bump_parser.add_argument("--dry-run", action="store_true", help="ファイルを書き換えずに結果のみ表示")
    bump_parser.add_argument(
        "--public",
        action="store_true",
        help="対応する public_update/ のマニフェスト JSON も同時に更新",
    )

    diff_parser = subparsers.add_parser(
        "check-diff",
        help="git 差分でランタイム変更があったツールのバージョン更新漏れを検知",
    )
    diff_parser.add_argument("--base", required=True, help="比較元の git ref (例: origin/main)")
    diff_parser.add_argument("--head", default="HEAD", help="比較先の git ref (既定: HEAD)")

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for bump_version.

    Args:
        argv: Optional list of CLI arguments (defaults to sys.argv[1:]).

    Returns:
        Process exit code (0 on success, 1 on validation failure or error).
    """
    parser = _build_parser()
    args = parser.parse_args(argv)
    maya_root = Path(__file__).resolve().parents[1]
    repo_root = maya_root.parent

    if args.command == "list":
        for tool_dir in discover_tool_dirs(maya_root, include_template=True):
            status = get_tool_version_status(tool_dir)
            state = "OK" if status.is_synced else "MISMATCH"
            print(
                f"{status.tool_name:24s} "
                f"tool_info={str(status.tool_info_version):10s} "
                f"init={str(status.init_version):10s} [{state}]"
            )
        return 0

    if args.command == "check":
        errors = check_version_sync(maya_root, include_template=True)
        if errors:
            print("\n".join(errors), file=sys.stderr)
            return 1
        print("OK: 全ツールのバージョンが同期されています。")
        return 0

    if args.command == "bump":
        tool_dir = maya_root / args.tool
        if not tool_dir.is_dir() or not (tool_dir / "tool_info.json").is_file():
            print(f"エラー: ツールが見つかりません: {tool_dir}", file=sys.stderr)
            return 1
        try:
            old_ver, new_ver, paths = bump_tool_version(
                tool_dir,
                args.target,
                dry_run=args.dry_run,
                update_public_manifest=args.public,
                repo_root=repo_root,
            )
        except ValueError as exc:
            print(f"エラー: {exc}", file=sys.stderr)
            return 1
        prefix = "[DRY-RUN] " if args.dry_run else ""
        print(f"{prefix}{args.tool}: {old_ver} -> {new_ver}")
        for path in paths:
            print(f"  - {path.relative_to(repo_root)}")
        return 0

    if args.command == "check-diff":
        sync_errors = check_version_sync(maya_root, include_template=True)
        try:
            diff_errors = check_changed_tools_bumped(repo_root, args.base, args.head)
        except RuntimeError as exc:
            print(f"エラー: {exc}", file=sys.stderr)
            return 1
        all_errors = sync_errors + diff_errors
        if all_errors:
            print("\n".join(all_errors), file=sys.stderr)
            return 1
        print("OK: 変更されたツールのバージョン更新を確認しました。")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
