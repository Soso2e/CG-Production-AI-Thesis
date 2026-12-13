"""Pure contract and negative tests; these do not establish OS isolation."""
from copy import deepcopy
import unittest

from test_python_validator import example
from fixture_worker import fixture_response
from python_validation.contracts import ContractError
from python_validation.worker_contract import (VERSION, MAX_INPUT, encode, decode, make_request,
                                               request_checked, response_checked, cancel_checked)


class WorkerContractTests(unittest.TestCase):
    def setUp(self):
        spec, package, snapshot = example()
        self.request = make_request(package['code'], [snapshot], spec)

    def test_roundtrip_and_mock_response(self):
        self.assertEqual(decode(encode(self.request, MAX_INPUT), MAX_INPUT), self.request)
        response = fixture_response(self.request)
        self.assertEqual(response_checked(response, self.request), response)
        cancel_checked(dict(version=VERSION, execution_id=self.request['execution_id'], operation='cancel'))

    def test_request_unknown_version_kind_id_budget_payload_and_snapshot(self):
        changes = [('version', '2'), ('kind', 'untrusted-maya-collector'), ('kind', 'trusted-plan'),
                   ('execution_id', '../path'), ('deadline_unix_ms', True), ('payload', {}),
                   ('extra', 1), ('limits', dict(self.request['limits'], memory_bytes=2**40)),
                   ('limits', dict(self.request['limits'], wall_ms=True)),
                   ('limits', dict(self.request['limits'], records=0))]
        for key, value in changes:
            request = deepcopy(self.request); request[key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ContractError): request_checked(request)
        for snapshots in ([], [self.request['payload']['snapshots'][0]] * 129):
            request = deepcopy(self.request); request['payload']['snapshots'] = snapshots
            with self.assertRaises(ContractError): request_checked(request)
        request = deepcopy(self.request); request['limits']['records'] = 1
        with self.assertRaises(ContractError): request_checked(request)
        request = deepcopy(self.request); del request['payload']['snapshots'][0]['nodes'][0]['uuid']
        with self.assertRaises(ContractError): request_checked(request)

    def test_json_duplicates_nonfinite_depth_size_and_python_values(self):
        for raw in (b'{"a":1,"a":2}', b'NaN', b'Infinity', b'1e400', b'\xff', b'[] trailing'):
            with self.subTest(raw=raw), self.assertRaises(ContractError): decode(raw, 100)
        for value in ({'a': object()}, {1: 'x'}, {'a': (1, 2)}, {'a': float('nan')}):
            with self.assertRaises(ContractError): encode(value, 100)
        with self.assertRaises(ContractError): encode({'a': 'oversized'}, 2)
        with self.assertRaises(ContractError): decode(b'1234', 2)
        nested = []
        for _ in range(66): nested = [nested]
        with self.assertRaises(ContractError): encode(nested, 10000)

    def test_response_replay_unknown_fields_failure_and_incomplete_cleanup(self):
        response = fixture_response(self.request)
        changes = [('execution_id', 'f' * 32), ('version', '2'), ('status', 'partial'),
                   ('results', []), ('error', 'unknown'), ('extra', 1)]
        for key, value in changes:
            item = deepcopy(response); item[key] = value
            with self.subTest(key=key), self.assertRaises(ContractError): response_checked(item, self.request)
        for key, value in [('tree_reaped', False), ('policy_sha256', 'self-attested'),
                           ('exit_code', 1), ('elapsed_ms', 10001)]:
            item = deepcopy(response); item['evidence'][key] = value
            with self.subTest(key=key), self.assertRaises(ContractError): response_checked(item, self.request)
        error = dict(response, status='error', results=[], error='crashed')
        self.assertEqual(response_checked(error, self.request), error)
        error['error'] = 'raw stack/scene/secret'
        with self.assertRaises(ContractError): response_checked(error, self.request)

    def test_cancel_cannot_change_target_or_protocol(self):
        for value in ({'version': VERSION, 'execution_id': 'bad', 'operation': 'cancel'},
                      {'version': VERSION, 'execution_id': 'a' * 32, 'operation': 'execute'}):
            with self.assertRaises(ContractError): cancel_checked(value)
