"""JSON-only worker. Runs in the OS sandbox on Windows; macOS direct mode calls respond() in-process."""
from __future__ import annotations

import builtins
from copy import deepcopy
import json
import sys

from .contracts import BUILTINS, result_checked
from .worker_contract import VERSION, MAX_INPUT, MAX_OUTPUT, decode, encode, request_checked


def evaluate(request):
    payload = request['payload']
    compiled = compile(payload['code'], '<AssetChecker isolated validator>', 'exec')
    results = []
    for snapshot in payload['snapshots']:
        namespace = {'__builtins__': {name: getattr(builtins, name) for name in BUILTINS}}
        exec(compiled, namespace)
        results.append(result_checked(namespace['validate'](deepcopy(snapshot), {}), snapshot, payload['spec']))
    return results


def main():
    # Deliberately no eval/exec mode, file paths, secrets or Maya API in the protocol.
    request = request_checked(decode(sys.stdin.buffer.read(MAX_INPUT + 1), MAX_INPUT))
    response = respond(request)
    sys.stdout.buffer.write(encode(response, min(MAX_OUTPUT, request['limits']['stdout_bytes'])))
    sys.stdout.buffer.flush()


def respond(request):
    """Evaluate a checked request and return the wire response (no evidence)."""
    response = dict(version=VERSION, execution_id=request['execution_id'], status='ok', results=[], error=None)
    try:
        response['results'] = evaluate(request)
    except MemoryError:
        response.update(status='error', results=[], error='memory_limit')
    except Exception:
        # Neither a traceback nor exception text may leak the input snapshot.
        response.update(status='error', results=[], error='invalid_output')
    return response
