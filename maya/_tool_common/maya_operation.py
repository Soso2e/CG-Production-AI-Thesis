"""Safe, single-undo Maya operation helpers."""
from __future__ import annotations

import logging
from contextlib import ContextDecorator

from maya import cmds

LOG = logging.getLogger("sonaTools")


class MayaOperation(ContextDecorator):
    def __init__(self, name, preserve_selection=True):
        self.name = name
        self.preserve_selection = preserve_selection
        self.selection = []

    def __enter__(self):
        self.selection = cmds.ls(sl=True, long=True) or [] if self.preserve_selection else []
        cmds.undoInfo(openChunk=True, chunkName=self.name)
        return self

    def __exit__(self, exc_type, exc, traceback):
        try:
            if self.preserve_selection:
                cmds.select(self.selection, r=True) if self.selection else cmds.select(clear=True)
        except Exception:
            LOG.exception("[%s] selection restore failed", self.name)
        finally:
            cmds.undoInfo(closeChunk=True)
        if exc:
            LOG.exception("[%s] failed: %s", self.name, exc)
        return False


def is_editable(node):
    """Return false for missing, referenced, or locked DAG nodes."""
    if not node or not cmds.objExists(node):
        return False
    try:
        if cmds.referenceQuery(node, isNodeReferenced=True):
            return False
        return not bool(cmds.lockNode(node, q=True, lock=True)[0])
    except Exception:
        LOG.exception("Could not determine editability: %s", node)
        return False


def maya_operation(name, preserve_selection=True):
    return MayaOperation(name, preserve_selection)
