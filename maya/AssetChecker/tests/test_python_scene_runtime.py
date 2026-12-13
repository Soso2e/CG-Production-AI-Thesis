"""Production entry points must fail closed; no Maya/exec/subprocess fallback."""
import os as _os
_os.environ.setdefault("ASSETCHECKER_STRICT_VERIFY", "1")  # these tests pin the strict verified-only contract
import json
from pathlib import Path
import re
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from test_python_validator import example
from python_validation.contracts import ContractError, VERSION, fingerprint
from python_validation.engine import execute, identity, PythonStore, Verification, test_package
from python_validation.runtime import disabled_reason, find_python, in_scene, require_backend


@patch("python_validation.runtime.platform_supported", new=lambda: False)
class SceneRuntimeTests(unittest.TestCase):
    def test_no_host_compile_exec_or_subprocess_for_either_os(self):
        spec, package, snapshot = example()
        self.assertIsInstance(find_python(), str)
        for os_name in ('darwin', 'win32', 'linux'):
            fake_os_name = 'nt' if os_name == 'win32' else 'posix'
            expected_pattern = '未対応' if os_name == 'linux' else 'Windows専用'
            with self.subTest(os=os_name), patch('sys.platform', os_name), \
                 patch('python_validation.runtime.os.name', fake_os_name), \
                 patch('builtins.compile', side_effect=AssertionError('host compile')), \
                 patch('builtins.exec', side_effect=AssertionError('host exec')), \
                 patch('subprocess.Popen', side_effect=AssertionError('unsafe launch')):
                # AST validation uses compile itself; bypass it to test the execution gate.
                with patch('python_validation.contracts.check_code'):
                    with self.assertRaisesRegex(ContractError, expected_pattern):
                        execute('C:/missing/python.exe', package['code'], [snapshot], spec)

    def test_legacy_in_scene_callback_is_never_called(self):
        callback = Mock()
        with self.assertRaisesRegex(ContractError, '直接実行'): in_scene(callback)
        callback.assert_not_called()

    def test_cancelled_request_does_not_launch(self):
        spec, package, snapshot = example()
        event = threading.Event(); event.set()
        with self.assertRaisesRegex(ContractError, 'キャンセル'):
            execute('', package['code'], [snapshot], spec, event)

    def test_collector_and_unknown_backend_disabled(self):
        for kind in ('untrusted-maya-collector', 'untrusted-validator', 'unknown'):
            with self.subTest(kind=kind), self.assertRaises(ContractError): require_backend(kind)

    def test_saved_v1_can_be_edited_without_activating_or_rewriting(self):
        spec, package, snapshot = example()
        with tempfile.TemporaryDirectory() as folder:
            store = PythonStore(folder)
            item_id = '1' * 32
            path = store.path(item_id)
            payload = dict(version=VERSION, id=item_id, spec=spec, generated=package,
                           verified_hash=fingerprint(spec, package), runtime='in-scene-1')
            path.write_text(json.dumps(payload), encoding='utf-8')
            before = path.read_bytes()
            expected = re.escape(disabled_reason())
            self.assertEqual(store.load(path, '', check_runtime=False), payload)
            with self.assertRaisesRegex(ContractError, expected): store.load(path, '')
            with self.assertRaisesRegex(ContractError, expected):
                store.save(spec, package, Verification(payload['verified_hash'], 'in-scene-1'), '', item_id)
            with self.assertRaisesRegex(ContractError, expected):
                test_package('', spec, package, snapshot)
            self.assertEqual(before, path.read_bytes())
            self.assertFalse(path.with_suffix('.json.bak').exists())

    def test_old_identity_cannot_be_issued(self):
        with self.assertRaisesRegex(ContractError, re.escape(disabled_reason())): identity(sys.executable)
