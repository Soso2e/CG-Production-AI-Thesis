"""Install MayaAgent's Host dependencies into its transactional staging tree."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from _installer_core.uninstaller import reject_links
from _installer_core.paths import fix_surrogate_text, sanitize_path, fix_surrogate_environ


def core_source(source: Path) -> Path:
    source = sanitize_path(source)
    root = source / "vendor" / "core"
    if not root.is_dir():
        root = source.parent / "_capability_host" / "vendor"
    if not (root / "pyproject.toml").is_file() or not (root / "src/sona_agent_core/__init__.py").is_file():
        raise ValueError("MayaAgentの追加部品がありません。配布ZIPをすべて展開してください。")
    reject_links(root)
    return root


def release_resources(source: Path) -> dict[str, Path]:
    return {"vendor/core": core_source(source)}


def mayapy_executable() -> Path:
    executable = Path(sys.executable).resolve()
    filename = "mayapy.exe" if sys.platform == "win32" else "mayapy"
    candidates = [executable] if executable.name.lower() == filename else []
    if os.environ.get("MAYA_LOCATION"):
        candidates.append(Path(os.environ["MAYA_LOCATION"]) / "bin" / filename)
    candidates.extend([
        executable.parent / filename,
        executable.parent / "bin" / filename,
        executable.parent.parent / "bin" / filename,
    ])
    for candidate in candidates:
        if candidate.is_file():
            return sanitize_path(candidate)
    raise RuntimeError("Maya付属のmayapyが見つかりません。Maya 2026内からインストールしてください。")


def _run(executable: Path, arguments: list[str], *, temporary: Path | None = None) -> None:
    fix_surrogate_environ()
    clean_env = {}
    for key, val in os.environ.items():
        clean_env[fix_surrogate_text(key)] = fix_surrogate_text(val)
    if temporary is not None:
        for key in ("TEMP", "TMP", "TMPDIR"):
            clean_env[key] = str(temporary)

    clean_args = [fix_surrogate_text(arg) for arg in arguments]
    try:
        result = subprocess.run(
            [str(sanitize_path(executable)), "-I", *clean_args],
            capture_output=True, text=True, errors="replace", timeout=240,
            env=clean_env,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RuntimeError("MayaAgentの追加部品の準備を完了できませんでした: %s" % error) from error
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()[-4000:]
        raise RuntimeError(
            "MayaAgentの追加部品の準備に失敗しました。以下の詳細で接続・パス・アクセス権を確認してください。\n"
            + detail
        )


_PIP_RUNNER_SCRIPT = (
    "import sys, os\n"
    "for i, a in enumerate(sys.argv):\n"
    "    if any(0xDC00 <= ord(c) <= 0xDCFF for c in a):\n"
    "        try: sys.argv[i] = a.encode('utf-8', 'surrogateescape').decode('cp932')\n"
    "        except Exception: pass\n"
    "custom_tmp = sys.argv[1]\n"
    "os.environ['TEMP'] = custom_tmp\n"
    "os.environ['TMP'] = custom_tmp\n"
    "from pip._internal.cli.main import main\n"
    "sys.exit(main(sys.argv[2:]))\n"
)

_VERIFY_SCRIPT = (
    "import sys\n"
    "target = sys.argv[1]\n"
    "if any(0xDC00 <= ord(c) <= 0xDCFF for c in target):\n"
    "    try: target = target.encode('utf-8', 'surrogateescape').decode('cp932')\n"
    "    except Exception: pass\n"
    "sys.path.insert(0, target)\n"
    "from sona_agent_core import ToolExecutor\n"
    "from sona_agent_core.adapters.capability import CapabilityPolicyEngine\n"
    "from pydantic import BaseModel\n"
    "from jsonschema import Draft202012Validator\n"
)


def _dependency_workspace(staging: Path) -> tempfile.TemporaryDirectory:
    """Keep *all* nested mayapy command-line paths ASCII on Windows.

    mayapy 2026 decodes CP932 argv bytes as UTF-8, even with -X utf8.
    Repairing the first pip process cannot repair its build subprocesses.
    Use an existing writable ASCII parent, without relying on 8.3 aliases.
    """
    candidates = [sanitize_path(tempfile.gettempdir())]
    if sys.platform == "win32":
        candidates.extend(staging.parents)
        windows = os.environ.get("SystemRoot")
        if windows:
            candidates.insert(1, sanitize_path(windows) / "Temp")
    seen = set()
    for parent in candidates:
        if parent in seen or (sys.platform == "win32" and not str(parent).isascii()):
            continue
        seen.add(parent)
        try:
            return tempfile.TemporaryDirectory(prefix="sonatools-deps-", dir=parent)
        except OSError:
            continue
    raise RuntimeError(
        "MayaAgentの作業フォルダを作成できません。TEMPまたはインストール先に、"
        "書き込み可能な半角英数字のパスを指定してください。"
    )


_FINGERPRINT_FILENAME = ".sonatools_deps_fingerprint"


def _core_fingerprint(snapshot: Path) -> str:
    """Compute a deterministic hash for the vendored core package sources.

    Args:
        snapshot: Path to the vendored core package directory.

    Returns:
        Hexadecimal SHA-256 digest representing the source contents.
    """
    digest = hashlib.sha256()
    pyproject = snapshot / "pyproject.toml"
    if pyproject.is_file():
        digest.update(b"pyproject.toml\0")
        digest.update(pyproject.read_bytes())

    src_dir = snapshot / "src"
    if src_dir.is_dir():
        for file_path in sorted(src_dir.rglob("*")):
            if not file_path.is_file():
                continue
            if "__pycache__" in file_path.parts or file_path.suffix in {".pyc", ".pyo"}:
                continue
            relative = file_path.relative_to(snapshot).as_posix()
            digest.update(relative.encode("utf-8"))
            digest.update(b"\0")
            digest.update(file_path.read_bytes())
            digest.update(b"\0")
    return digest.hexdigest()


def _try_reuse_existing_dependencies(
    executable: Path,
    staging: Path,
    destination: Path,
    fingerprint: str,
) -> bool:
    """Reuse an already-installed _dependencies tree when its fingerprint matches.

    Args:
        executable: Path to the mayapy executable used for verification.
        staging: Transactional staging directory inside the modules folder.
        destination: Target _dependencies directory inside staging.
        fingerprint: Expected source fingerprint of the vendored core package.

    Returns:
        True if existing dependencies were copied and verified, False otherwise.
    """
    existing = staging.parent / "MayaAgent" / "_dependencies"
    marker = existing / _FINGERPRINT_FILENAME
    if not existing.is_dir() or not marker.is_file():
        return False
    try:
        reject_links(existing)
        if marker.read_text("utf-8").strip() != fingerprint:
            return False
        shutil.copytree(existing, destination)
        _run(executable, ["-c", _VERIFY_SCRIPT, str(destination)])
        return True
    except (OSError, RuntimeError, ValueError):
        shutil.rmtree(destination, ignore_errors=True)
        return False


def prepare(source: Path, staging: Path) -> None:
    """Prepare MayaAgent host dependencies inside the transactional staging tree.

    Args:
        source: Source directory of the MayaAgent tool.
        staging: Transactional staging directory where files are assembled.
    """
    fix_surrogate_environ()
    source = sanitize_path(source)
    staging = sanitize_path(staging)

    snapshot = core_source(source)
    executable = mayapy_executable()
    _run(executable, ["-c", "import sys; assert sys.version_info >= (3, 11), 'Maya Python 3.11+ is required'"])
    destination = staging / "_dependencies"
    fingerprint = _core_fingerprint(snapshot)
    if _try_reuse_existing_dependencies(executable, staging, destination, fingerprint):
        return

    # A new staging tree is used for every install. No loaded native extension
    # or Maya/user site-package is overwritten by pip.
    with _dependency_workspace(staging) as workspace:
        custom_temp = Path(workspace)
        build_source = custom_temp / "vendor"
        prepared = custom_temp / "dependencies"
        shutil.copytree(snapshot, build_source, ignore=shutil.ignore_patterns("__pycache__", "*.egg-info", "build"))
        _run(executable, [
            "-c", _PIP_RUNNER_SCRIPT,
            str(custom_temp),
            "install",
            "--isolated", "--disable-pip-version-check",
            "--target", str(prepared), "--no-compile", "--only-binary=:all:",
            "--no-cache-dir",
            "--retries", "1", "--timeout", "15", str(build_source) + "[capability]",
        ], temporary=custom_temp)
        _run(executable, ["-c", _VERIFY_SCRIPT, str(prepared)], temporary=custom_temp)
        shutil.copytree(prepared, destination)
    (destination / _FINGERPRINT_FILENAME).write_text(fingerprint, "utf-8")
    _run(executable, ["-c", _VERIFY_SCRIPT, str(destination)])
