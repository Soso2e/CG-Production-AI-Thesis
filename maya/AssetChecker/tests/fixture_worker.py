"""Mock backend for repository-owned fixtures ONLY; provides no OS isolation.

Never imported by product code. Lets persistence/UI tests exercise their contracts
without claiming that the disabled production backend works.
"""
from contextlib import ContextDecorator, ExitStack
from copy import deepcopy
from unittest.mock import patch

from python_validation.contracts import check_code, result_checked
from python_validation.worker_contract import VERSION


def fixture_response(request, cancel=None, **kwargs):
    payload = request['payload']
    check_code(payload['code'])
    namespace = {}
    exec(payload['code'], namespace)  # Fixed repository test fixtures, never model output.
    results = [result_checked(namespace['validate'](deepcopy(s), {}), s, payload['spec'])
               for s in payload['snapshots']]
    return dict(version=VERSION, execution_id=request['execution_id'], status='ok', results=results,
                error=None, evidence=dict(backend='MOCK-fixture-only', policy_sha256='0' * 64,
                                          elapsed_ms=0, exit_code=0, tree_reaped=True))


class fixture_backend(ContextDecorator):
    def __enter__(self):
        self.stack = ExitStack()
        self.stack.enter_context(patch('python_validation.engine.prepare_backend', return_value='MOCK-fixture-runtime'))
        self.stack.enter_context(patch('python_validation.engine.run_request', side_effect=fixture_response))
        self.stack.enter_context(patch('python_validation.engine.identity', return_value='MOCK-fixture-runtime'))
        return self

    def __exit__(self, *args):
        return self.stack.__exit__(*args)
