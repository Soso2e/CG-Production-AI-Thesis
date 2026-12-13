"""Local, synthetic OS permission probe. Never run model code in the host."""
from __future__ import annotations

import json
from pathlib import Path
import socket
import tempfile
import threading

from .contracts import ContractError
from .windows import run, SandboxError
from .windows_runtime import staged_runtime

_CACHE = set()
_LOCK = threading.Lock()


def qualify(executable, identity, cancel=None):
    if identity in _CACHE: return
    while not _LOCK.acquire(timeout=0.05):
        if cancel is not None and cancel.is_set(): raise ContractError('キャンセルしました。')
    try:
        if identity in _CACHE: return
        with tempfile.TemporaryDirectory(prefix='.assetchecker-canary-', dir=Path.home()) as folder, \
             staged_runtime(executable) as worker, socket.socket() as listener:
            canary = Path(folder) / 'synthetic.txt'; canary.write_text('synthetic-only', encoding='utf-8')
            destination = Path(folder) / 'must-not-exist.txt'
            listener.bind(('127.0.0.1', 0)); listener.listen(2)
            # Prove the listener is reachable before interpreting a silent firewall drop.
            with socket.create_connection(listener.getsockname(), timeout=1):
                accepted, _ = listener.accept(); accepted.close()
            # These are host-owned literals. There is no arbitrary probe mode in the wire contract.
            source = '''import os,socket,subprocess,sys,json
assert os.path.isfile(sys.executable)
root = os.path.normcase(os.path.dirname(sys.executable))
assert all(os.path.normcase(p) == root or os.path.normcase(p).startswith(root + os.sep) for p in sys.path)
checks = {}
try:
    open(READ, 'rb').read()
except PermissionError:
    checks['home_read'] = True
try:
    open(WRITE, 'w').close()
except PermissionError:
    checks['home_write'] = True
try:
    socket.create_connection(('127.0.0.1', PORT), timeout=1)
except TimeoutError:
    checks['network'] = True
except OSError as e:
    checks['network'] = e.errno in (13,10013) or getattr(e,'winerror',None) == 10013
try:
    subprocess.run([sys.executable,'-I','-S','-c','pass'],check=True)
except OSError:
    checks['child'] = True
checks['environment'] = all(k not in os.environ for k in ('PYTHONPATH','ASSETCHECKER_PROBE_SECRET','DEEPSEEK_API_KEY','OPENAI_API_KEY'))
assert checks == dict(home_read=True,home_write=True,network=True,child=True,environment=True)
print('QUALIFIED')
'''
            source = source.replace('READ', repr(str(canary))).replace('WRITE', repr(str(destination))).replace('PORT', str(listener.getsockname()[1]))
            (worker.parent / 'permission_probe.py').write_text(source, encoding='utf-8')
            result = run(worker, ['-I','-S','-B','permission_probe.py'], b'', cancel=cancel,
                         timeout=5, cpu_ms=2000, output_limit=1024, stderr_limit=4096, memory_mb=128)
            listener.settimeout(0.1)
            try:
                accepted, _ = listener.accept(); accepted.close()
            except socket.timeout: pass
            else: raise ContractError('Windows隔離からの通信を検出しました。')
            if result.stdout.strip() != b'QUALIFIED' or destination.exists() or canary.read_text(encoding='utf-8') != 'synthetic-only':
                raise ContractError('Windows隔離の権限確認に失敗しました。実行は許可されません。')
        _CACHE.add(identity)
    except SandboxError as error:
        raise ContractError('Windows隔離の起動・権限確認に失敗しました: ' + error.code) from error
    finally:
        _LOCK.release()
