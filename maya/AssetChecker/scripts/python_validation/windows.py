"""Windows AppContainer launcher with a one-process, memory-limited Job.

No capabilities are granted. Only the staged runtime receives read/execute ACLs.
Input/output use an explicit inherited-handle list; no user environment is passed.
See Document/Python_Validator.md for the boundary and supported environment.
"""
from __future__ import annotations

from dataclasses import dataclass

import ctypes as c
from ctypes import wintypes as w
import os
from pathlib import Path
import subprocess
import threading
import time
import uuid


class SandboxError(RuntimeError):
    def __init__(self, code, *, exit_code=None, stderr=b""):
        self.code, self.exit_code, self.stderr = code, exit_code, stderr
        super().__init__(code if exit_code is None else f"{code} (winerror/exit={exit_code})")


@dataclass(frozen=True)
class ProcessResult:
    stdout: bytes
    stderr: bytes
    exit_code: int
    elapsed_ms: int


_LAUNCH_LOCK = threading.Lock()


def run(executable: Path, arguments: list[str], data: bytes, *, cancel=None,
        timeout=10.0, cpu_ms=10000, output_limit=4 * 1024 * 1024,
        stderr_limit=65536, memory_mb=256, memory_bytes=None) -> ProcessResult:
    if os.name != "nt":
        raise SandboxError("backend_unavailable")
    if timeout <= 0 or (cancel is not None and cancel.is_set()):
        raise SandboxError("cancelled" if cancel is not None and cancel.is_set() else "deadline")
    started = time.monotonic()
    deadline = started + timeout
    import msvcrt

    k = c.WinDLL("kernel32", use_last_error=True)
    u = c.WinDLL("userenv", use_last_error=True)
    a = c.WinDLL("advapi32", use_last_error=True)
    P = c.c_void_p
    SIZE = c.c_size_t

    class SI(c.Structure):
        _fields_ = [("cb", w.DWORD), ("reserved", w.LPWSTR), ("desktop", w.LPWSTR),
                    ("title", w.LPWSTR), ("x", w.DWORD), ("y", w.DWORD),
                    ("xs", w.DWORD), ("ys", w.DWORD), ("xc", w.DWORD),
                    ("yc", w.DWORD), ("fill", w.DWORD), ("flags", w.DWORD),
                    ("show", w.WORD), ("cb2", w.WORD), ("reserved2", P),
                    ("stdin", w.HANDLE), ("stdout", w.HANDLE), ("stderr", w.HANDLE)]

    class SIX(c.Structure):
        _fields_ = [("si", SI), ("attrs", P)]

    class PI(c.Structure):
        _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE),
                    ("pid", w.DWORD), ("tid", w.DWORD)]

    class SC(c.Structure):
        _fields_ = [("sid", P), ("caps", P), ("count", w.DWORD), ("reserved", w.DWORD)]

    class BASIC(c.Structure):
        _fields_ = [("process_time", c.c_longlong), ("job_time", c.c_longlong),
                    ("flags", w.DWORD), ("min_ws", SIZE), ("max_ws", SIZE),
                    ("active", w.DWORD), ("affinity", SIZE), ("priority", w.DWORD),
                    ("scheduling", w.DWORD)]

    class IO(c.Structure):
        _fields_ = [(name, c.c_ulonglong) for name in ("r", "w", "o", "rb", "wb", "ob")]

    class LIMIT(c.Structure):
        _fields_ = [("basic", BASIC), ("io", IO), ("process_memory", SIZE),
                    ("job_memory", SIZE), ("peak_process", SIZE), ("peak_job", SIZE)]

    def api(dll, name, args, result=w.BOOL):
        fn = getattr(dll, name)
        fn.argtypes, fn.restype = args, result
        return fn

    create_profile = api(u, "CreateAppContainerProfile", [w.LPCWSTR, w.LPCWSTR, w.LPCWSTR, P, w.DWORD, P], c.c_long)
    delete_profile = api(u, "DeleteAppContainerProfile", [w.LPCWSTR], c.c_long)
    sid_string = api(a, "ConvertSidToStringSidW", [P, P])
    free_sid = api(a, "FreeSid", [P], P)
    local_free = api(k, "LocalFree", [P], P)
    init_attrs = api(k, "InitializeProcThreadAttributeList", [P, w.DWORD, w.DWORD, P])
    update_attrs = api(k, "UpdateProcThreadAttribute", [P, w.DWORD, SIZE, P, SIZE, P, P])
    delete_attrs = api(k, "DeleteProcThreadAttributeList", [P], None)
    create_process = api(k, "CreateProcessW", [w.LPCWSTR, w.LPWSTR, P, P, w.BOOL, w.DWORD, P, w.LPCWSTR, P, P])
    create_job = api(k, "CreateJobObjectW", [P, w.LPCWSTR], w.HANDLE)
    set_job = api(k, "SetInformationJobObject", [w.HANDLE, c.c_int, P, w.DWORD])
    assign_job = api(k, "AssignProcessToJobObject", [w.HANDLE, w.HANDLE])
    terminate = api(k, "TerminateProcess", [w.HANDLE, w.UINT])
    resume = api(k, "ResumeThread", [w.HANDLE], w.DWORD)
    wait = api(k, "WaitForSingleObject", [w.HANDLE, w.DWORD], w.DWORD)
    get_exit = api(k, "GetExitCodeProcess", [w.HANDLE, P])
    get_times = api(k, "GetProcessTimes", [w.HANDLE, P, P, P, P])
    close = api(k, "CloseHandle", [w.HANDLE])
    kill_job = api(k, "TerminateJobObject", [w.HANDLE, w.UINT])

    def check(ok):
        if not ok:
            raise SandboxError("backend_unavailable", exit_code=c.get_last_error())

    name = "SonaTools.AssetChecker." + uuid.uuid4().hex
    sid, sid_text = P(), w.LPWSTR()
    job = None
    pi = PI()
    attrs = None
    attrs_initialized = False
    fds = []
    workers = []
    chunks, errors = bytearray(), bytearray()
    lock_held = False
    overflow = threading.Event()
    write_errors = []
    profile_created = False
    try:
        hr = create_profile(name, name, "Temporary AssetChecker runner", None, 0, c.byref(sid))
        if hr < 0:
            raise SandboxError("backend_unavailable", exit_code=hr & 0xffffffff)
        profile_created = True
        check(sid_string(sid, c.byref(sid_text)))
        acl = subprocess.run(
            [str(Path(os.environ["SystemRoot"]) / "System32/icacls.exe"), str(executable.parent),
             "/grant", f"*{sid_text.value}:(OI)(CI)(RX)", "/T", "/L", "/Q"],
            capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=30,
        )
        if acl.returncode:
            raise SandboxError("backend_unavailable")

        # Serialize only the interval with inheritable parent handles.
        if not _LAUNCH_LOCK.acquire(timeout=max(0, deadline - time.monotonic())):
            raise SandboxError("deadline")
        lock_held = True
        in_r, in_w = os.pipe()
        fds.extend([in_r, in_w])
        out_r, out_w = os.pipe()
        fds.extend([out_r, out_w])
        err_r, err_w = os.pipe()
        fds.extend([err_r, err_w])
        for fd in (in_r, out_w, err_w):
            os.set_handle_inheritable(msvcrt.get_osfhandle(fd), True)
        handles = (w.HANDLE * 3)(*(msvcrt.get_osfhandle(fd) for fd in (in_r, out_w, err_w)))
        size = SIZE()
        init_attrs(None, 2, 0, c.byref(size))
        attrs = c.create_string_buffer(size.value)
        check(init_attrs(attrs, 2, 0, c.byref(size)))
        attrs_initialized = True
        caps = SC(sid, None, 0, 0)
        check(update_attrs(attrs, 0, 0x20009, c.byref(caps), c.sizeof(caps), None, None))
        check(update_attrs(attrs, 0, 0x20002, handles, c.sizeof(handles), None, None))
        six = SIX()
        six.si.cb = c.sizeof(six)
        six.si.flags = 0x100  # STARTF_USESTDHANDLES
        six.si.stdin, six.si.stdout, six.si.stderr = handles
        six.attrs = c.cast(attrs, P)
        job = create_job(None, None)
        check(job)
        limits = LIMIT()
        limits.basic.flags = 0x2000 | 0x8 | 0x100 | 0x200 | 0x4
        limits.basic.active = 1
        limits.basic.job_time = int(cpu_ms * 10_000)
        limits.process_memory = limits.job_memory = memory_mb * 1024 * 1024 if memory_bytes is None else memory_bytes
        check(set_job(job, 9, c.byref(limits), c.sizeof(limits)))
        clean_env = {key: os.environ[key] for key in ("SystemRoot", "SystemDrive") if key in os.environ}
        # No parent HOME/USERPROFILE/APPDATA/PYTHONPATH/API keys/startup code.
        clean_env.update(TEMP=str(executable.parent), TMP=str(executable.parent),
                         USERPROFILE=str(executable.parent), LOCALAPPDATA=str(executable.parent),
                         APPDATA=str(executable.parent),
                         PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        env = c.create_unicode_buffer("\0".join(f"{key}={clean_env[key]}" for key in
                                               sorted(clean_env, key=str.upper)) + "\0\0")
        if time.monotonic() >= deadline:
            raise SandboxError("deadline")
        if cancel is not None and cancel.is_set():
            raise SandboxError("cancelled")
        cmd = c.create_unicode_buffer(subprocess.list2cmdline([str(executable), *arguments]))
        check(create_process(str(executable), cmd, None, None, True,
                             0x80000 | 0x400 | 0x4 | 0x08000000, env,
                             str(executable.parent), c.byref(six), c.byref(pi)))
        check(assign_job(job, pi.process))
        for fd in (in_r, out_w, err_w):
            os.close(fd)
            fds.remove(fd)

        _LAUNCH_LOCK.release()
        lock_held = False

        def writer():
            try:
                with os.fdopen(in_w, "wb", buffering=0) as stream:
                    view = memoryview(data)
                    while view:
                        count = stream.write(view)
                        if not count:
                            raise OSError("pipe closed")
                        view = view[count:]
            except OSError as error:
                write_errors.append(error)

        def reader(fd, target, limit):
            with os.fdopen(fd, "rb", buffering=0) as stream:
                while True:
                    block = stream.read(65536)
                    if not block:
                        return
                    if len(target) + len(block) > limit:
                        overflow.set()
                        return
                    target.extend(block)

        workers = [threading.Thread(target=writer, daemon=True),
                   threading.Thread(target=reader, args=(out_r, chunks, output_limit), daemon=True),
                   threading.Thread(target=reader, args=(err_r, errors, stderr_limit), daemon=True)]
        pending = workers
        workers = []
        for fd, worker in zip((in_w, out_r, err_r), pending):
            worker.start()
            workers.append(worker)
            fds.remove(fd)
        if resume(pi.thread) == 0xffffffff:
            check(False)
        def cpu_ticks():
            created, exited, kernel, user = (w.FILETIME() for _ in range(4))
            check(get_times(pi.process, c.byref(created), c.byref(exited), c.byref(kernel), c.byref(user)))
            return sum((item.dwHighDateTime << 32) | item.dwLowDateTime for item in (kernel, user))

        while wait(pi.process, 30) == 258:
            if cpu_ticks() >= cpu_ms * 10_000:
                raise SandboxError("cpu_limit")
            if cancel is not None and cancel.is_set():
                raise SandboxError("cancelled")
            if overflow.is_set():
                raise SandboxError("output_limit")
            if time.monotonic() > deadline:
                raise SandboxError("deadline")
        for worker in workers:
            worker.join(2)
        if any(worker.is_alive() for worker in workers):
            raise SandboxError("cleanup_failed")
        if overflow.is_set():
            raise SandboxError("output_limit")
        code = w.DWORD()
        check(get_exit(pi.process, c.byref(code)))
        if write_errors:
            raise SandboxError("crashed", exit_code=code.value)
        if code.value:
            # CPU limit status used by the Job; every other crash stays a failure.
            error = "cpu_limit" if code.value == 0xc0000044 else "crashed"
            raise SandboxError(error, exit_code=code.value, stderr=bytes(errors))
        return ProcessResult(bytes(chunks), bytes(errors), code.value,
                             int((time.monotonic() - started) * 1000))
    finally:
        cleanup_ok = True
        if lock_held:
            _LAUNCH_LOCK.release()
        if job:
            kill_job(job, 1)
        if pi.process:
            terminate(pi.process, 1)
        if job:
            cleanup_ok &= bool(close(job))  # KILL_ON_JOB_CLOSE; no breakaway rights
        if pi.process:
            cleanup_ok &= wait(pi.process, 2000) == 0
        for worker in workers:
            worker.join(2)
        for handle in (pi.thread, pi.process):
            if handle:
                cleanup_ok &= bool(close(handle))
        for fd in fds:
            os.close(fd)
        if attrs_initialized:
            delete_attrs(attrs)
        if sid_text:
            local_free(c.cast(sid_text, P))
        if sid:
            free_sid(sid)
        if profile_created:
            cleanup_ok &= delete_profile(name) >= 0
        cleanup_ok &= not any(worker.is_alive() for worker in workers)
        if not cleanup_ok:
            raise SandboxError("cleanup_failed")
