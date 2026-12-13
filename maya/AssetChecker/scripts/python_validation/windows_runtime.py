"""Product-owned CPython staging; no mayapy, user packages or startup imports."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

from .contracts import ContractError

WORKER_FILES = ('__init__.py', 'contracts.py', 'collectors.py', 'collector_source.py', 'read_facade.py', 'worker_contract.py',
                'worker_entry.py', 'templates.py')
EXCLUDES = {'site-packages', '__pycache__', 'test', 'tests', 'idlelib', 'tkinter', 'ensurepip', 'turtledemo'}
POLICY_VERSION = 'appcontainer-job-2'


def discover_python():
    if os.name != 'nt': return ''
    candidates = [shutil.which('python'), sys_executable()]
    root = Path(os.environ.get('LOCALAPPDATA', '')) / 'Programs/Python'
    candidates += [str(p) for p in sorted(root.glob('Python3*/python.exe'), reverse=True)]
    # Standard all-user installations and Python.org installer registry.
    try:
        import winreg
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, r'Software\Python\PythonCore') as key:
                    for index in range(winreg.QueryInfoKey(key)[0]):
                        version = winreg.EnumKey(key, index)
                        try:
                            with winreg.OpenKey(key, version + r'\InstallPath') as install:
                                candidates.append(str(Path(winreg.QueryValue(install, None)) / 'python.exe'))
                        except OSError: pass
            except OSError: pass
    except ImportError: pass
    for candidate in candidates:
        if candidate and 'WindowsApps' not in candidate:
            path = Path(candidate)
            if path.name.lower() == 'python.exe' and path.is_file(): return str(path)
    return ''


def sys_executable():
    import sys
    return sys.executable


def inspect_python(python_exe):
    if os.name != 'nt': raise ContractError('生成Pythonの隔離実行はWindows専用です。')
    path = Path(python_exe).resolve()
    if path.name.lower() != 'python.exe' or not path.is_file():
        raise ContractError('Windows版CPythonのpython.exeを指定してください。mayapyは使用できません。')
    try:
        completed = subprocess.run([str(path), '-I', '-S', '-c',
            'import sys,sysconfig,json,struct;print(json.dumps([list(sys.version_info[:3]),sysconfig.get_path("stdlib"),struct.calcsize("P"),sys.implementation.name, bool(sysconfig.get_config_var("Py_GIL_DISABLED"))]))'],
            capture_output=True, timeout=10, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
        version, stdlib, pointer, implementation, free_threaded = json.loads(completed.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        raise ContractError('指定したCPythonの起動情報を取得できません。') from error
    if version[0] != 3 or not 10 <= version[1] <= 14 or pointer != 8 or implementation != 'cpython' or free_threaded:
        raise ContractError('通常の64bit版CPython 3.10〜3.14が必要です（free-threaded版は未対応）。')
    lib = Path(stdlib).resolve()
    if not (lib / 'encodings' / '__init__.py').is_file():
        raise ContractError('CPython標準ライブラリを取得できません。通常のPython.org版を使用してください。')
    return path, tuple(version), lib


def runtime_files(executable, lib):
    files = [('python.exe', executable)]
    for pattern in ('python*.dll', 'vcruntime*.dll'):
        files += [(p.name, p) for p in sorted(executable.parent.glob(pattern))]
    dlls = executable.parent / 'DLLs'
    if dlls.is_dir():
        files += [('DLLs/' + p.name, p) for p in sorted(dlls.iterdir()) if p.suffix.lower() in {'.dll', '.pyd'}]
    for current, dirs, names in os.walk(lib):
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDES and not (Path(current) / d).is_symlink())
        for name in sorted(names):
            path = Path(current) / name
            if name.endswith('.py') and name not in {'sitecustomize.py', 'usercustomize.py'} and not path.is_symlink():
                files.append(('stdlib/' + path.relative_to(lib).as_posix(), path))
    return files


def runtime_identity(python_exe):
    executable, version, lib = inspect_python(python_exe)
    digest = hashlib.sha256(POLICY_VERSION.encode())
    for name, path in runtime_files(executable, lib):
        digest.update(name.encode()); digest.update(path.read_bytes())
    root = Path(__file__).parent
    for name in (*WORKER_FILES, 'windows.py', 'windows_runtime.py', 'windows_qualification.py', 'runtime.py'):
        digest.update(name.encode()); digest.update((root / name).read_bytes())
    return json.dumps([POLICY_VERSION, str(executable), version, digest.hexdigest()], separators=(',', ':'))


@contextmanager
def staged_runtime(python_exe):
    executable, version, lib = inspect_python(python_exe)
    with tempfile.TemporaryDirectory(prefix='assetchecker-worker-') as directory:
        root = Path(directory)
        archive = f'python{version[0]}{version[1]}.zip'
        with zipfile.ZipFile(root / archive, 'w', zipfile.ZIP_DEFLATED) as bundle:
            for name, source in runtime_files(executable, lib):
                if name.startswith('stdlib/'):
                    bundle.write(source, name[len('stdlib/'):])
                else:
                    target = root / name.removeprefix('DLLs/')
                    shutil.copy2(source, target)
        # A ._pth file keeps sys.path independent of registry/environment/site.
        (root / f'python{version[0]}{version[1]}._pth').write_text(archive + '\n.\n', encoding='utf-8')
        package = root / 'python_validation'; package.mkdir()
        for name in WORKER_FILES: shutil.copy2(Path(__file__).parent / name, package / name)
        (root / 'worker.py').write_text('from python_validation.worker_entry import main\nmain()\n', encoding='utf-8')
        yield root / 'python.exe'
