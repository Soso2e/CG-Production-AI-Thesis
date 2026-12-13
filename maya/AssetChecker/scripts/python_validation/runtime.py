"""OS backend dispatch.

Windows: isolated AppContainer/Job worker only.
macOS: external lightweight subprocess worker by default when an external
CPython is available (with rlimits, Seatbelt network/write denial, and
process-group kill), falling back to in-process direct execution only when
explicitly opted out or no external CPython is found.
Linux / other OS: unsupported (fails closed with OS-accurate message).
Collector Source remains disabled.
"""
from __future__ import annotations

import hashlib
import os
import sys
import threading
import time
from pathlib import Path

from .contracts import ContractError

DISABLED_REASON = (
    '生成Pythonの完全隔離実行はWindows専用です。macOSではデフォルト無効ですが、'
    'ローカル利用向けに「詳細設定」から軽量隔離実行を許可できます。'
    '条件整理・候補の確認・保存済み定義の編集と宣言型チェックは利用できます。'
)
UNSUPPORTED_OS_REASON = (
    '生成Pythonの隔離実行はこのOS（Linux等）では未対応です（Windows / macOSのみ対応）。'
    '条件整理・候補の確認・保存済み定義の編集と宣言型チェックは利用できます。'
)
WINDOWS_HELP = (
    'Pythonは自動検出します。初回の動作確認も自動で行います。'
    '見つからない場合は、64bit版Python 3.10〜3.14をインストールし、「詳細設定」でpython.exeを指定してください。'
)
MACOS_HELP = (
    '外部Python 3は自動検出します。macOSローカル軽量隔離が有効です'
    '（外部CPython -I -S・空環境変数・リソース制限・sandbox-exec通信/書込遮断・AST制限で実行）。'
    'タイムアウトや強制停止でMaya本体のフリーズを防止します。'
)
MACOS_DIRECT_HELP = (
    'macOSでは隔離なしでMaya内で直接実行します（安全性の検証なし・ローカル利用前提）。'
    'テストに失敗しても、未テストでもチェック項目を保存して使えます。'
)
MACOS_DIRECT_BACKEND = 'macos-direct-1'
MACOS_DIRECT_IDENTITY = '["macos-direct-1"]'
STRICT_VERIFY_ENV = 'ASSETCHECKER_STRICT_VERIFY'
MACOS_OPT_IN_ENV = 'ASSETCHECKER_MACOS_LOCAL_WORKER'
MACOS_OPT_IN_OPTION_VAR = 'SonaTools_AssetChecker_MacOSLocalWorker_v1'

_MACOS_OPT_IN_STATE: bool | None = None


def strict_verify() -> bool:
    """Return True when the strict verified-only policy is forced on every OS.

    Set ``ASSETCHECKER_STRICT_VERIFY=1`` to restore the pre-relaxation macOS
    behaviour (opt-in external worker only, save requires a passing test).
    """
    return os.environ.get(STRICT_VERIFY_ENV, '').strip() == '1'


def is_macos() -> bool:
    """Return True when running on macOS.

    Returns:
        True on Darwin platforms, False otherwise.
    """
    return sys.platform == 'darwin'


def _read_maya_opt_in() -> bool | None:
    """Read persisted macOS opt-in state from Maya optionVar if available.

    Returns:
        Boolean optionVar value when running inside Maya with the key set, else None.
    """
    try:
        from maya import cmds
        if cmds.optionVar(exists=MACOS_OPT_IN_OPTION_VAR):
            return bool(cmds.optionVar(query=MACOS_OPT_IN_OPTION_VAR))
    except Exception:
        return None
    return None


def _write_maya_opt_in(enabled: bool) -> None:
    """Persist macOS opt-in state into Maya optionVar if Maya is available.

    Args:
        enabled: Whether macOS local lightweight worker is enabled.
    """
    try:
        from maya import cmds
        cmds.optionVar(intValue=(MACOS_OPT_IN_OPTION_VAR, 1 if enabled else 0))
    except Exception:
        pass


def disabled_reason() -> str:
    """Return an OS-accurate explanation when generated Python execution is unavailable."""
    if is_macos() or os.name == 'nt':
        return DISABLED_REASON
    return UNSUPPORTED_OS_REASON


def macos_local_opt_in_enabled() -> bool:
    """Return whether the macOS external lightweight worker is enabled.

    In normal macOS mode (strict_verify() is False), the external worker is
    enabled by default so runaway code can be killed cleanly without freezing
    Maya. In strict_verify() mode, explicit opt-in is still required.

    Returns:
        True on macOS when external worker execution is enabled.
    """
    if not is_macos():
        return False
    if _MACOS_OPT_IN_STATE is not None:
        return _MACOS_OPT_IN_STATE
    persisted = _read_maya_opt_in()
    if persisted is not None:
        return persisted
    env_value = os.environ.get(MACOS_OPT_IN_ENV, '').strip()
    if env_value in ('0', 'false', 'False'):
        return False
    if env_value in ('1', 'true', 'True'):
        return True
    return not strict_verify()


def set_macos_local_opt_in(enabled: bool, *, persist: bool = True) -> bool:
    """Set the macOS local lightweight worker opt-in state.

    Args:
        enabled: Desired opt-in state.
        persist: When True, also save to Maya optionVar if available.

    Returns:
        Normalized boolean state.
    """
    global _MACOS_OPT_IN_STATE
    value = bool(enabled)
    _MACOS_OPT_IN_STATE = value
    if persist:
        _write_maya_opt_in(value)
    return value


def reset_macos_local_opt_in() -> None:
    """Clear the in-memory macOS opt-in override (primarily for tests)."""
    global _MACOS_OPT_IN_STATE
    _MACOS_OPT_IN_STATE = None


def platform_supported() -> bool:
    """Return True when an isolated Python validator backend is available.

    Returns:
        True on Windows and macOS (macOS falls back to in-process direct mode).
    """
    if os.name == 'nt':
        return True
    if is_macos():
        return not strict_verify() or macos_local_opt_in_enabled()
    return False


def allow_unverified_save() -> bool:
    """Return True when checks may be saved and run without passing a test (macOS)."""
    return is_macos() and not strict_verify()


def _macos_external(python_exe: str | None) -> str:
    """Return the external CPython to use on macOS, or '' for direct mode."""
    if not is_macos() or not macos_local_opt_in_enabled():
        return ''
    executable = (python_exe if python_exe is not None else find_python()) or ''
    if not executable.strip():
        return ''
    try:
        from .macos_runtime import inspect_python
        inspect_python(executable)
    except ContractError:
        return ''
    return executable


def runtime_help_text() -> str:
    """Return user-facing guidance text for the current OS and opt-in state.

    Returns:
        Localized guidance string for the Python validator tab.
    """
    if os.name == 'nt':
        return WINDOWS_HELP
    if is_macos() and platform_supported():
        return MACOS_DIRECT_HELP if allow_unverified_save() and not macos_local_opt_in_enabled() else MACOS_HELP
    return disabled_reason()


def find_python() -> str:
    """Discover a suitable external CPython executable for the current OS.

    Returns:
        Executable path string, or empty string if not detected.
    """
    if os.name == 'nt':
        from .windows_runtime import discover_python
        return discover_python()
    if is_macos():
        from .macos_runtime import discover_python
        return discover_python()
    return sys.executable  # Legacy editable-definition field, never launched on unsupported OS.


def require_backend(kind: str = 'untrusted-validator', python_exe: str | None = None) -> str:
    """Validate that an active backend and Python executable are available.

    Args:
        kind: Worker execution kind. Only 'untrusted-validator' is permitted.
        python_exe: Optional explicit Python executable path.

    Returns:
        Non-empty path string to the external Python executable.

    Raises:
        ContractError: If the kind or platform is unsupported, or no executable is set.
    """
    if kind == 'untrusted-maya-collector':
        raise ContractError('Maya APIを直接呼ぶ任意Pythonは未対応です。読み取り専用APIを使う取得Pythonを利用してください。')
    if kind != 'untrusted-validator' or not platform_supported():
        raise ContractError(disabled_reason())
    if is_macos() and not strict_verify():
        # Direct mode needs no external interpreter; '' selects it.
        return _macos_external(python_exe)
    executable = python_exe if python_exe is not None else find_python()
    if not executable:
        if is_macos():
            raise ContractError('64bit版CPython（python3 3.10〜3.14）を詳細設定で指定してください。')
        raise ContractError('64bit版CPythonのpython.exeを詳細設定で指定してください。')
    return executable


def prepare_backend(python_exe: str | None, cancel=None) -> str:
    """Validate and compute the runtime identity for the active OS backend.

    Args:
        python_exe: External CPython executable path.
        cancel: Optional cancellation threading.Event.

    Returns:
        Runtime identity string bound to the executable and worker policy.

    Raises:
        ContractError: If cancelled, unsupported, or qualification fails.
    """
    if cancel is not None and cancel.is_set():
        raise ContractError('キャンセルしました。')
    executable = require_backend(python_exe=python_exe)
    if os.name == 'nt':
        from .windows_runtime import runtime_identity
        from .windows_qualification import qualify
        identity = runtime_identity(executable)
        qualify(executable, identity, cancel)
        return identity
    if is_macos():
        if not executable:
            return MACOS_DIRECT_IDENTITY
        from .macos_runtime import runtime_identity
        return runtime_identity(executable)
    raise ContractError(disabled_reason())


def _run_windows(request: dict, executable: str, cancel, remaining_at_start: float, started: float):
    """Execute a validator request inside the Windows AppContainer/Job worker.

    Args:
        request: Validated worker request dictionary.
        executable: External Windows CPython executable path.
        cancel: Optional cancellation event.
        remaining_at_start: Remaining wall-clock seconds before staging.
        started: Monotonic start timestamp.

    Returns:
        Tuple of (ProcessResult, backend_name, policy_sha256).
    """
    from .worker_contract import encode
    from .windows_runtime import staged_runtime
    from .windows import run, SandboxError

    policy = hashlib.sha256(Path(__file__).with_name('windows.py').read_bytes()).hexdigest()
    limits = request['limits']
    with staged_runtime(executable) as worker:
        remaining = remaining_at_start - (time.monotonic() - started)
        if remaining <= 0:
            raise ContractError('Workerの実行期限を超えました。')
        try:
            result = run(
                worker,
                ['-I', '-S', '-B', 'worker.py'],
                encode(request, limits['input_bytes']),
                cancel=cancel,
                timeout=remaining,
                cpu_ms=limits['cpu_ms'],
                output_limit=limits['stdout_bytes'],
                stderr_limit=limits['stderr_bytes'],
                memory_bytes=limits['memory_bytes'],
            )
        except SandboxError as error:
            raise ContractError('隔離Workerを停止しました: ' + error.code) from error
    return result, 'windows-appcontainer-job-2', policy


def _run_macos(request: dict, executable: str, cancel, remaining_at_start: float, started: float):
    """Execute a validator request inside the macOS opt-in lightweight worker.

    Args:
        request: Validated worker request dictionary.
        executable: External macOS CPython executable path.
        cancel: Optional cancellation event.
        remaining_at_start: Remaining wall-clock seconds before staging.
        started: Monotonic start timestamp.

    Returns:
        Tuple of (ProcessResult, backend_name, policy_sha256).
    """
    from .worker_contract import encode
    from .macos_runtime import staged_runtime, POLICY_VERSION
    from .macos_worker import run, SandboxError

    policy = hashlib.sha256(Path(__file__).with_name('macos_worker.py').read_bytes()).hexdigest()
    limits = request['limits']
    with staged_runtime(executable) as (resolved_executable, worker_script):
        remaining = remaining_at_start - (time.monotonic() - started)
        if remaining <= 0:
            raise ContractError('Workerの実行期限を超えました。')
        try:
            result = run(
                resolved_executable,
                ['-I', '-S', '-B', worker_script.name],
                encode(request, limits['input_bytes']),
                cwd=worker_script.parent,
                cancel=cancel,
                timeout=remaining,
                cpu_ms=limits['cpu_ms'],
                output_limit=limits['stdout_bytes'],
                stderr_limit=limits['stderr_bytes'],
                memory_bytes=limits['memory_bytes'],
            )
        except SandboxError as error:
            raise ContractError('隔離Workerを停止しました: ' + error.code) from error
    return result, POLICY_VERSION, policy


def _run_macos_direct(request: dict, cancel, remaining_at_start: float, started: float) -> dict:
    """Evaluate the request inside Maya's own interpreter (no sandbox).

    The evaluation runs on a daemon thread so a runaway check cannot freeze the
    caller past the deadline; the thread itself cannot be killed.
    """
    from .worker_contract import decode, encode
    from .worker_entry import respond

    box: dict = {}

    def target():
        try:
            box['value'] = respond(request)
        except BaseException as error:  # pragma: no cover - respond() catches Exception
            box['error'] = error

    thread = threading.Thread(target=target, name='AssetCheckerDirectCheck', daemon=True)
    thread.start()
    deadline = started + remaining_at_start
    while thread.is_alive():
        if cancel is not None and cancel.is_set():
            raise ContractError('キャンセルしました。')
        if time.monotonic() > deadline:
            raise ContractError('チェックの実行時間が上限を超えました。条件やコードを見直してください。')
        thread.join(0.03)
    if 'error' in box:
        raise ContractError('チェックの実行に失敗しました。') from box['error']
    limit = request['limits']['stdout_bytes']
    # Round-trip through the wire format so results are plain JSON values.
    return decode(encode(box['value'], limit), limit)


def run_request(request: dict, cancel=None, *, python_exe: str | None = None) -> dict:
    """Validate and execute a worker request on the active OS backend.

    Args:
        request: Worker wire-contract request payload.
        cancel: Optional cancellation threading.Event.
        python_exe: Optional external CPython executable path.

    Returns:
        Validated worker response dictionary with controller-supplied evidence.

    Raises:
        ContractError: On validation, backend, execution, or response errors.
    """
    from .worker_contract import request_checked, decode, response_checked

    request_checked(request)
    if cancel is not None and cancel.is_set():
        raise ContractError('キャンセルしました。')
    executable = require_backend(request['kind'], python_exe=python_exe)
    prepare_backend(executable, cancel)
    limits = request['limits']
    remaining_at_start = min(limits['wall_ms'] / 1000, request['deadline_unix_ms'] / 1000 - time.time())
    started = time.monotonic()
    if is_macos() and not executable:
        value = _run_macos_direct(request, cancel, remaining_at_start, started)
        value['evidence'] = dict(
            backend=MACOS_DIRECT_BACKEND,
            policy_sha256=hashlib.sha256(Path(__file__).with_name('worker_entry.py').read_bytes()).hexdigest(),
            elapsed_ms=int((time.monotonic() - started) * 1000),
            exit_code=0,
            tree_reaped=True,
        )
        return response_checked(value, request)
    if os.name == 'nt':
        result, backend, policy = _run_windows(request, executable, cancel, remaining_at_start, started)
    elif is_macos():
        result, backend, policy = _run_macos(request, executable, cancel, remaining_at_start, started)
    else:
        raise ContractError(disabled_reason())
    value = decode(result.stdout, limits['stdout_bytes'])
    if type(value) is not dict or set(value) != {'version', 'execution_id', 'status', 'results', 'error'}:
        raise ContractError('隔離Workerの応答形式が不正です。')
    # Only the OS controller supplies cleanup, exit and policy evidence.
    value['evidence'] = dict(
        backend=backend,
        policy_sha256=policy,
        elapsed_ms=result.elapsed_ms,
        exit_code=result.exit_code,
        tree_reaped=True,
    )
    return response_checked(value, request)


def in_scene(function):
    """Reject legacy in-scene execution unconditionally.

    Args:
        function: Unused legacy callback.

    Raises:
        ContractError: Always raised to enforce worker isolation.
    """
    raise ContractError('生成PythonのMaya内直接実行は廃止しました。隔離Workerでテストしてください。')
