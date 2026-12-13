"""Real Windows kernel/CPython integration tests. No Maya, model or host exec."""
from copy import deepcopy
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from test_python_validator import example
from python_validation.windows import run, SandboxError
from python_validation.windows_runtime import staged_runtime


@unittest.skipUnless(os.name == 'nt', 'Windows AppContainer/Job requires Windows')
class WindowsWorkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stage = staged_runtime(sys.executable)
        cls.executable = cls.stage.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.stage.__exit__(None, None, None)

    def probe(self, source, **kwargs):
        (self.executable.parent / 'probe.py').write_text(source, encoding='utf-8')
        try:
            return run(self.executable, ['-I','-S','-B','probe.py'], b'', **kwargs)
        except SandboxError as error:
            # Only fixed synthetic probes are used here. Product errors never log stderr.
            if error.stderr: print(error.stderr.decode('utf-8', errors='replace'))
            raise

    def test_normal_and_environment_are_isolated(self):
        with patch.dict(os.environ, ASSETCHECKER_PROBE_SECRET='synthetic', PYTHONPATH='must-not-inherit'):
            result = self.probe("import os,sys;assert 'ASSETCHECKER_PROBE_SECRET' not in os.environ;assert 'PYTHONPATH' not in os.environ;root=os.path.normcase(os.path.dirname(sys.executable));assert all(os.path.normcase(p)==root or os.path.normcase(p).startswith(root+os.sep) for p in sys.path);print('OK')")
        self.assertEqual(result.stdout.strip(), b'OK')
        # New CPython versions warn when lowbox blocks DOS-path canonicalization.
        # Accept this exact bootstrap line only; do not widen ACLs to suppress it.
        expected = f'Failed to find real location of {self.executable}\n'.encode('utf-8')
        self.assertIn(result.stderr.replace(b'\r\n', b'\n'), (b'', expected))

    def test_home_read_write_denied(self):
        with tempfile.TemporaryDirectory(prefix='assetchecker-security-', dir=Path.home()) as directory:
            path = Path(directory) / 'canary'; path.write_text('synthetic only', encoding='utf-8')
            target = Path(directory) / 'new-file'
            source = f'''from pathlib import Path
for path, mode in [({str(path)!r}, 'r'), ({str(target)!r}, 'w')]:
    try: open(path, mode)
    except PermissionError: pass
    else: raise AssertionError('access allowed')
print('DENIED')'''
            self.assertEqual(self.probe(source).stdout.strip(), b'DENIED')

    def test_symlink_escape_denied(self):
        with tempfile.TemporaryDirectory(prefix='assetchecker-symlink-', dir=Path.home()) as directory:
            path = Path(directory) / 'canary'; path.write_text('synthetic only', encoding='utf-8')
            link = self.executable.parent / 'link-to-home'
            try: link.symlink_to(path)
            except OSError as error: self.skipTest('symlink privilege unavailable: ' + str(error.winerror))
            try:
                result = self.probe(f"try:\n open({str(link)!r}).read()\nexcept PermissionError:\n print('DENIED')\nelse:\n raise AssertionError('symlink escape')")
                self.assertEqual(result.stdout.strip(), b'DENIED')
                self.assertEqual(path.read_text(encoding='utf-8'), 'synthetic only')
            finally: link.unlink()

    def test_network_and_child_process_denied(self):
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0)); listener.listen(2)
            with socket.create_connection(listener.getsockname(), timeout=1):
                accepted, _ = listener.accept(); accepted.close()
            source = f'''import socket,subprocess,sys
try: socket.create_connection(('127.0.0.1',{listener.getsockname()[1]}),timeout=1)
except TimeoutError: pass
except OSError as e: assert e.errno in (13,10013) or getattr(e,'winerror',None)==10013
else: raise AssertionError('network allowed')
try: subprocess.run([sys.executable,'-c','pass'],check=True)
except OSError: pass
else: raise AssertionError('child allowed')
print('DENIED')'''
            self.assertEqual(self.probe(source).stdout.strip(), b'DENIED')
            listener.settimeout(0.1)
            with self.assertRaises(socket.timeout): listener.accept()

    def test_memory_is_denied_by_job_and_recovery_works(self):
        result = self.probe("try:\n x=bytearray(256*1024*1024)\nexcept MemoryError:\n print('MEMORY_LIMIT')\nelse:\n raise AssertionError('allocation allowed')", memory_mb=64)
        self.assertEqual(result.stdout.strip(), b'MEMORY_LIMIT')
        self.assertEqual(self.probe("print('RECOVERED')").stdout.strip(), b'RECOVERED')

    def test_stdout_and_stderr_have_independent_limits(self):
        for source in ("print('x'*100000)", "import sys;sys.stderr.write('x'*100000)"):
            with self.subTest(source=source), self.assertRaises(SandboxError) as caught:
                self.probe(source, output_limit=1024, stderr_limit=1024)
            self.assertEqual(caught.exception.code, 'output_limit')

    def test_wall_cpu_cancel_crash_are_failures_and_recover(self):
        event = threading.Event()
        timer = threading.Timer(0.5, event.set)
        timer.start()
        try:
            with self.assertRaises(SandboxError) as caught: self.probe('while True: pass', cancel=event)
            self.assertEqual(caught.exception.code, 'cancelled')
        finally: timer.cancel()
        for source, kwargs, expected in [
            ('import time;time.sleep(5)', dict(timeout=0.5), 'deadline'),
            ('while True: pass', dict(timeout=5, cpu_ms=200), 'cpu_limit'),
            ('import os;os._exit(23)', {}, 'crashed')]:
            with self.subTest(expected=expected), self.assertRaises(SandboxError) as caught:
                self.probe(source, **kwargs)
            self.assertEqual(caught.exception.code, expected)
            self.assertEqual(self.probe("print('RECOVERED')").stdout.strip(), b'RECOVERED')

    def test_worker_test_save_reload_offline_and_legacy_invalidation(self):
        from python_validation.engine import execute, test_package, PythonStore
        from python_validation.contracts import ContractError
        spec, package, snapshot = example()
        from ai.python_agent import PythonAgent
        class FixtureClient:
            def __init__(self, *args, **kwargs): pass
            def chat_json(self, **kwargs): return deepcopy(package)
        settings = dict(base_url='http://127.0.0.1:1', timeout_seconds=1, api_key='synthetic', provider='local', model='mock')
        package = PythonAgent(settings, FixtureClient).generate(spec)  # Mock LLM, real worker below.

        with tempfile.TemporaryDirectory() as directory, \
             patch('ai.client.OpenAICompatibleClient._request_json', side_effect=AssertionError('offline')):
            result, proof = test_package(sys.executable, spec, package, snapshot)
            self.assertEqual(result['issues'][0]['target_ids'], ['n1'])
            store = PythonStore(directory)
            item = store.save(spec, package, proof, sys.executable)
            saved = store.load(store.path(item), sys.executable)
            self.assertEqual(execute(sys.executable, saved['generated']['code'], [snapshot], spec)[0], result)
            changed = json.loads(store.path(item).read_text(encoding='utf-8'))
            changed['runtime'] = 'in-scene-1'
            store.path(item).write_text(json.dumps(changed), encoding='utf-8')
            with self.assertRaises(ContractError): store.load(store.path(item), sys.executable)
            self.assertEqual(store.load(store.path(item), sys.executable, check_runtime=False)['spec'], spec)
            self.assertEqual(snapshot, example()[2])
