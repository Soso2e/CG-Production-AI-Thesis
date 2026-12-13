"""macOS external CPython discovery, inspection, identity, and staging.

Used only when the user explicitly opts into the macOS local lightweight
subprocess worker. Never launches mayapy or Maya's embedded binary.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from .contracts import ContractError

WORKER_FILES = (
    '__init__.py',
    'contracts.py',
    'collectors.py',
    'collector_source.py',
    'read_facade.py',
    'worker_contract.py',
    'worker_entry.py',
    'templates.py',
)
POLICY_VERSION = 'macos-local-subprocess-1'


def _is_maya_executable(path: Path) -> bool:
    """Return True if the candidate path belongs to Maya or mayapy.

    Args:
        path: Candidate executable path to check.

    Returns:
        True when the path points to Maya.app or a mayapy binary.
    """
    lowered = str(path).lower()
    name = path.name.lower()
    return 'maya.app' in lowered or 'mayapy' in name or name == 'maya'


def _candidate_paths() -> list[str]:
    """Collect candidate external Python 3 paths on macOS.

    Returns:
        Ordered list of candidate executable path strings.
    """
    home = Path.home()
    candidates: list[str] = []
    which_python = shutil.which('python3')
    if which_python:
        candidates.append(which_python)
    pyenv_shim = home / '.pyenv/shims/python3'
    if pyenv_shim.is_file():
        candidates.append(str(pyenv_shim))
    pyenv_versions = home / '.pyenv/versions'
    if pyenv_versions.is_dir():
        candidates.extend(str(p) for p in sorted(pyenv_versions.glob('3.*/bin/python3'), reverse=True))
    for fixed in ('/opt/homebrew/bin/python3', '/usr/local/bin/python3'):
        if Path(fixed).is_file():
            candidates.append(fixed)
    framework_root = Path('/Library/Frameworks/Python.framework/Versions')
    if framework_root.is_dir():
        candidates.extend(str(p) for p in sorted(framework_root.glob('3.*/bin/python3'), reverse=True))
    if Path('/usr/bin/python3').is_file():
        candidates.append('/usr/bin/python3')
    if sys.executable and not _is_maya_executable(Path(sys.executable)):
        candidates.append(sys.executable)
    return candidates


def discover_python() -> str:
    """Discover a usable external 64-bit CPython 3.10-3.14 executable on macOS.

    Returns:
        Resolved executable path string, or empty string if none is usable.
    """
    if sys.platform != 'darwin':
        return ''
    seen: set[str] = set()
    for candidate in _candidate_paths():
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        try:
            resolved, _, _ = inspect_python(candidate)
        except ContractError:
            continue
        return str(resolved)
    return ''


def inspect_python(python_exe: str) -> tuple[Path, tuple[int, int, int], Path]:
    """Validate an external macOS CPython executable and return its metadata.

    Args:
        python_exe: Path to the candidate Python executable (may be a shim or symlink).

    Returns:
        Tuple of (resolved_executable_path, version_tuple, stdlib_path).

    Raises:
        ContractError: If the OS is not macOS or the executable does not meet requirements.
    """
    if sys.platform != 'darwin':
        raise ContractError('macOSローカル軽量隔離はmacOS専用です。')
    raw_text = str(python_exe or '').strip()
    if not raw_text:
        raise ContractError('macOS版の外部CPython（python3）を詳細設定で指定してください。')
    raw_path = Path(raw_text)
    if _is_maya_executable(raw_path):
        raise ContractError('外部CPython（python3）を指定してください。Maya本体やmayapyは使用できません。')
    if not raw_path.is_file():
        raise ContractError('macOS版の外部CPython（python3）を詳細設定で指定してください。')
    if _is_maya_executable(raw_path.resolve()):
        raise ContractError('外部CPython（python3）を指定してください。Maya本体やmayapyは使用できません。')
    probe_code = (
        'import json, os, struct, sys, sysconfig; '
        'print(json.dumps(['
        'os.path.realpath(sys.executable), '
        'list(sys.version_info[:3]), '
        'sysconfig.get_path("stdlib"), '
        'struct.calcsize("P"), '
        'sys.implementation.name, '
        'bool(sysconfig.get_config_var("Py_GIL_DISABLED"))'
        ']))'
    )
    try:
        completed = subprocess.run(
            [str(raw_path), '-I', '-S', '-c', probe_code],
            capture_output=True,
            timeout=10,
            check=True,
        )
        real_exe, version, stdlib, pointer, implementation, free_threaded = json.loads(completed.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        raise ContractError('指定したCPythonの起動情報を取得できません。') from error

    resolved = Path(real_exe).resolve()
    if not resolved.is_file() or _is_maya_executable(resolved):
        raise ContractError('外部CPython（python3）を指定してください。Maya本体やmayapyは使用できません。')
    if version[0] != 3 or not 10 <= version[1] <= 14 or pointer != 8 or implementation != 'cpython' or free_threaded:
        raise ContractError('通常の64bit版CPython 3.10〜3.14が必要です（free-threaded版は未対応）。')
    lib = Path(stdlib).resolve()
    if not (lib / 'encodings' / '__init__.py').is_file():
        raise ContractError('CPython標準ライブラリを取得できません。通常のPython 3.10〜3.14を使用してください。')
    return resolved, (int(version[0]), int(version[1]), int(version[2])), lib


def runtime_identity(python_exe: str) -> str:
    """Compute a deterministic runtime identity bound to the binary and worker policy.

    Args:
        python_exe: Path to the external macOS CPython executable.

    Returns:
        Compact JSON string uniquely identifying the policy, binary, and worker sources.
    """
    executable, version, _ = inspect_python(python_exe)
    digest = hashlib.sha256(POLICY_VERSION.encode('utf-8'))
    digest.update(str(executable).encode('utf-8'))
    digest.update(executable.read_bytes())
    root = Path(__file__).parent
    for name in (*WORKER_FILES, 'macos_worker.py', 'macos_runtime.py', 'runtime.py'):
        digest.update(name.encode('utf-8'))
        digest.update((root / name).read_bytes())
    return json.dumps([POLICY_VERSION, str(executable), list(version), digest.hexdigest()], separators=(',', ':'))


@contextmanager
def staged_runtime(python_exe: str):
    """Stage the minimal worker package into a temporary directory.

    Args:
        python_exe: Path to the external macOS CPython executable.

    Yields:
        Tuple of (resolved_executable_path, staged_worker_script_path).
    """
    executable, _, _ = inspect_python(python_exe)
    with tempfile.TemporaryDirectory(prefix='assetchecker-macos-worker-') as directory:
        root = Path(directory)
        package = root / 'python_validation'
        package.mkdir()
        source_dir = Path(__file__).parent
        for name in WORKER_FILES:
            shutil.copy2(source_dir / name, package / name)
        worker_script = root / 'worker.py'
        worker_script.write_text(
            'from pathlib import Path\n'
            'import sys\n'
            'sys.path.insert(0, str(Path(__file__).resolve().parent))\n'
            'from python_validation.worker_entry import main\n'
            'main()\n',
            encoding='utf-8',
        )
        yield executable, worker_script
