"""macOS lightweight subprocess worker with resource limits, Seatbelt, and tree reaping.

Provides process-group isolation, clean environment variables, isolated Python
flags (-I -S -B), POSIX rlimits (CPU, core dump, file write size, open files),
optional macOS sandbox-exec network/write denial, I/O byte caps, wall-clock
timeout, cancellation, and guaranteed process-group cleanup.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import os
from pathlib import Path
try:
    import resource
except ImportError:  # pragma: no cover - Windows does not provide Unix resource
    resource = None  # type: ignore[assignment]
import signal
import subprocess
import sys
import threading
import time

SANDBOX_EXEC_PATH = Path("/usr/bin/sandbox-exec")
SANDBOX_PROFILE = (
    "(version 1)"
    "(allow default)"
    "(deny network*)"
    "(deny file-write* (subpath \"/\"))"
    "(allow file-write* (literal \"/dev/null\"))"
)


class SandboxError(RuntimeError):
    """Raised when the macOS lightweight worker fails or exceeds a limit."""

    def __init__(self, code: str, *, exit_code: int | None = None, stderr: bytes = b"") -> None:
        """Initialize the error with a contract error code.

        Args:
            code: Worker contract error code (e.g. deadline, cpu_limit, cancelled).
            exit_code: Optional process exit status or negative signal number.
            stderr: Captured standard error bytes.
        """
        self.code = code
        self.exit_code = exit_code
        self.stderr = stderr
        super().__init__(code if exit_code is None else f"{code} (exit={exit_code})")


@dataclass(frozen=True)
class ProcessResult:
    """Captured result from a completed worker subprocess."""

    stdout: bytes
    stderr: bytes
    exit_code: int
    elapsed_ms: int


def _apply_rlimits(cpu_seconds: int) -> None:
    """Apply POSIX resource limits inside the child process before exec.

    Args:
        cpu_seconds: Maximum CPU seconds allowed for the child process.
    """
    if resource is None:
        return
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    soft_nofile, hard_nofile = resource.getrlimit(resource.RLIMIT_NOFILE)
    target_nofile = min(64, hard_nofile) if hard_nofile != resource.RLIM_INFINITY else 64
    if soft_nofile > target_nofile:
        resource.setrlimit(resource.RLIMIT_NOFILE, (target_nofile, target_nofile))


def _build_command(executable: Path, arguments: list[str], *, use_seatbelt: bool = True) -> list[str]:
    """Build the subprocess argv, wrapping with macOS sandbox-exec when available."""
    base = [str(executable), *arguments]
    if use_seatbelt and sys.platform == "darwin" and SANDBOX_EXEC_PATH.is_file():
        return [str(SANDBOX_EXEC_PATH), "-p", SANDBOX_PROFILE, *base]
    return base


def _reap_process_group(process: subprocess.Popen[bytes]) -> bool:
    """Terminate the worker's entire process group and wait for exit.

    Args:
        process: Active Popen handle started with start_new_session=True.

    Returns:
        True if the process has terminated cleanly, False otherwise.
    """
    sigkill = getattr(signal, "SIGKILL", None)
    if hasattr(os, "killpg") and sigkill is not None:
        try:
            os.killpg(process.pid, sigkill)
        except ProcessLookupError:
            pass
        except OSError:
            try:
                process.kill()
            except OSError:
                pass
    else:
        try:
            process.kill()
        except OSError:
            pass
    try:
        process.wait(timeout=2.0)
        return True
    except subprocess.TimeoutExpired:
        return False


def run(
    executable: Path,
    arguments: list[str],
    data: bytes,
    *,
    cwd: Path,
    cancel: threading.Event | None = None,
    timeout: float = 10.0,
    cpu_ms: int = 10000,
    output_limit: int = 4 * 1024 * 1024,
    stderr_limit: int = 65536,
    memory_bytes: int | None = None,
) -> ProcessResult:
    """Run the staged worker in an isolated macOS subprocess.

    Args:
        executable: Resolved external CPython executable path.
        arguments: Arguments passed to the executable (e.g. ['-I', '-S', '-B', 'worker.py']).
        data: Encoded JSON request payload written to stdin.
        cwd: Temporary staging directory used as working directory.
        cancel: Optional threading.Event used to abort execution.
        timeout: Wall-clock timeout in seconds.
        cpu_ms: CPU time budget in milliseconds.
        output_limit: Maximum allowed stdout bytes.
        stderr_limit: Maximum allowed stderr bytes.
        memory_bytes: Optional memory budget (retained for ABI parity).

    Returns:
        ProcessResult containing stdout, stderr, exit code, and elapsed milliseconds.

    Raises:
        SandboxError: On timeout, cancellation, resource limit, overflow, or crash.
    """
    del memory_bytes  # macOS RLIMIT_AS breaks CPython virtual memory reservations.
    if sys.platform != "darwin" or resource is None:
        raise SandboxError("backend_unavailable")
    if cancel is not None and cancel.is_set():
        raise SandboxError("cancelled")
    if timeout <= 0:
        raise SandboxError("deadline")

    started = time.monotonic()
    deadline = started + timeout
    cpu_seconds = max(1, int(math.ceil(cpu_ms / 1000.0)))
    clean_env = {
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TMPDIR": str(cwd),
    }

    process: subprocess.Popen[bytes] | None = None
    chunks = bytearray()
    errors = bytearray()
    overflow = threading.Event()
    write_errors: list[OSError] = []
    threads: list[threading.Thread] = []

    try:
        process = subprocess.Popen(
            _build_command(executable, arguments),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(cwd),
            env=clean_env,
            close_fds=True,
            start_new_session=True,
            preexec_fn=lambda: _apply_rlimits(cpu_seconds),
        )
        assert process.stdin is not None
        assert process.stdout is not None
        assert process.stderr is not None

        def _writer(stream) -> None:
            try:
                with stream:
                    view = memoryview(data)
                    while view:
                        written = stream.write(view)
                        if not written:
                            raise OSError("pipe closed")
                        view = view[written:]
            except OSError as error:
                write_errors.append(error)

        def _reader(stream, target: bytearray, limit: int) -> None:
            with stream:
                while True:
                    block = stream.read(65536)
                    if not block:
                        return
                    if len(target) + len(block) > limit:
                        overflow.set()
                        return
                    target.extend(block)

        threads = [
            threading.Thread(target=_writer, args=(process.stdin,), daemon=True),
            threading.Thread(target=_reader, args=(process.stdout, chunks, output_limit), daemon=True),
            threading.Thread(target=_reader, args=(process.stderr, errors, stderr_limit), daemon=True),
        ]
        for thread in threads:
            thread.start()

        while process.poll() is None:
            if cancel is not None and cancel.is_set():
                raise SandboxError("cancelled")
            if overflow.is_set():
                raise SandboxError("output_limit")
            if time.monotonic() > deadline:
                raise SandboxError("deadline")
            time.sleep(0.03)

        for thread in threads:
            thread.join(2.0)
        if any(thread.is_alive() for thread in threads):
            raise SandboxError("cleanup_failed")
        if overflow.is_set():
            raise SandboxError("output_limit")

        exit_code = process.returncode
        if write_errors and exit_code != 0:
            raise SandboxError("crashed", exit_code=exit_code, stderr=bytes(errors))
        if exit_code != 0:
            sigxcpu = getattr(signal, "SIGXCPU", None)
            if sigxcpu is not None and exit_code == -sigxcpu:
                raise SandboxError("cpu_limit", exit_code=exit_code, stderr=bytes(errors))
            raise SandboxError("crashed", exit_code=exit_code, stderr=bytes(errors))
        if write_errors:
            raise SandboxError("crashed", exit_code=exit_code, stderr=bytes(errors))
        return ProcessResult(
            bytes(chunks),
            bytes(errors),
            exit_code,
            int((time.monotonic() - started) * 1000),
        )
    except OSError as error:
        raise SandboxError("backend_unavailable") from error
    finally:
        cleanup_ok = True
        if process is not None:
            cleanup_ok &= _reap_process_group(process)
        for thread in threads:
            thread.join(2.0)
        cleanup_ok &= not any(thread.is_alive() for thread in threads)
        if not cleanup_ok:
            raise SandboxError("cleanup_failed")
