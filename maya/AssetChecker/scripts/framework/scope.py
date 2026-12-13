"""明示対象を監査済みTopology検査へ渡す。Scene/Selectionは変更しない。"""
from contextvars import ContextVar
from contextlib import contextmanager

mesh_targets = ContextVar("assetchecker_mesh_targets", default=None)

@contextmanager
def explicit_meshes(targets):
    token = mesh_targets.set(tuple(targets))
    try:
        yield
    finally:
        mesh_targets.reset(token)
