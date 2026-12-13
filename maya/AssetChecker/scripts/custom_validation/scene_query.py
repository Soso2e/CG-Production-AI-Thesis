# -*- coding: utf-8 -*-
"""Read-only scene query adapters used by declarative validators."""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from typing import Any


class SceneQuery(ABC):
    """Read-only scene API. Implementations must not mutate Maya state."""

    @abstractmethod
    def list_targets(self, scope: str, kind: str) -> list[str]: ...

    @abstractmethod
    def get_metric(self, target: str, metric: str) -> Any: ...

    @abstractmethod
    def get_attribute(self, target: str, attribute: str) -> Any: ...

    @abstractmethod
    def attribute_exists(self, target: str, attribute: str) -> bool: ...

    @abstractmethod
    def list_connections(self, target: str, node_type: str = "") -> list[str]: ...

    @abstractmethod
    def child_type_exists(self, target: str, child_type: str) -> bool: ...

    @abstractmethod
    def path_exists(self, path: str) -> bool: ...

    def selection_target(self, target: str) -> str:
        return target


class MayaSceneQuery(SceneQuery):
    """Read-only Maya implementation backed by maya.cmds."""

    def __init__(self, cmds_module=None, *, strict=False) -> None:
        if cmds_module is None:
            import maya.cmds as cmds_module
        self.cmds = cmds_module
        self.strict = strict

    def _mesh_shapes(self) -> list[str]:
        return self.cmds.ls(type="mesh", ni=True, long=True) or []

    def _mesh_transform(self, shape: str) -> str:
        return (self.cmds.listRelatives(shape, parent=True, fullPath=True) or [shape])[0]

    def _mesh_shape_for_target(self, target: str) -> str:
        try:
            node_type = self.cmds.nodeType(target)
        except Exception:
            return target
        if node_type == "mesh":
            return target
        shapes = self.cmds.listRelatives(
            target,
            shapes=True,
            noIntermediate=True,
            fullPath=True,
            type="mesh",
        ) or []
        return shapes[0] if shapes else target

    def _normalize_selected(self, kind: str) -> list[str]:
        return self.targets_for(self.cmds.ls(selection=True, long=True, objectsOnly=True) or [], kind)

    def targets_for(self, raw, kind: str) -> list[str]:
        result: list[str] = []
        for item in raw:
            try:
                node_type = self.cmds.nodeType(item)
            except Exception:
                continue
            if kind == "node":
                result.append(item)
            elif kind == "joint" and node_type == "joint":
                result.append(item)
            elif kind == "transform" and node_type in {"transform", "joint"}:
                result.append(item)
            elif kind == "mesh_shape":
                if node_type == "mesh":
                    result.append(item)
                elif node_type in {"transform", "joint"}:
                    result.extend(
                        self.cmds.listRelatives(
                            item,
                            shapes=True,
                            noIntermediate=True,
                            fullPath=True,
                            type="mesh",
                        )
                        or []
                    )
            elif kind == "mesh_transform":
                if node_type == "mesh":
                    result.append(self._mesh_transform(item))
                elif node_type in {"transform", "joint"}:
                    shapes = self.cmds.listRelatives(
                        item,
                        shapes=True,
                        noIntermediate=True,
                        fullPath=True,
                        type="mesh",
                    ) or []
                    if shapes:
                        result.append(item)
        return list(dict.fromkeys(result))

    def list_targets(self, scope: str, kind: str) -> list[str]:
        if scope == "selection":
            return self._normalize_selected(kind)
        if kind == "mesh_shape":
            return self._mesh_shapes()
        if kind == "mesh_transform":
            return sorted({self._mesh_transform(shape) for shape in self._mesh_shapes()})
        if kind == "transform":
            return self.cmds.ls(type="transform", long=True) or []
        if kind == "joint":
            return self.cmds.ls(type="joint", long=True) or []
        return self.cmds.ls(long=True) or []

    def get_metric(self, target: str, metric: str) -> Any:
        shape = self._mesh_shape_for_target(target)
        def count(flag):
            value = self.cmds.polyEvaluate(shape, **{flag: True})
            if self.strict and value is None:
                raise ValueError("未計測: " + metric)
            return int(value or 0)
        if metric == "vertex_count":
            return count('vertex')
        if metric == "face_count":
            return count('face')
        if metric == "triangle_count":
            return count('triangle')
        if metric == "uv_set_count":
            return len(self.cmds.polyUVSet(shape, query=True, allUVSets=True) or [])
        if metric == "material_count":
            return len(set(self.cmds.listConnections(shape, type="shadingEngine") or []))
        if metric == "mesh_shape_count":
            return len(
                self.cmds.listRelatives(
                    target,
                    shapes=True,
                    noIntermediate=True,
                    fullPath=True,
                    type="mesh",
                )
                or []
            )
        if metric == "child_count":
            return len(self.cmds.listRelatives(target, children=True, fullPath=True) or [])
        if metric == "translate_nonzero":
            values = self.cmds.getAttr(f"{target}.translate")[0]
            return any(abs(float(value)) > 1e-8 for value in values)
        if metric == "rotate_nonzero":
            values = self.cmds.getAttr(f"{target}.rotate")[0]
            return any(abs(float(value)) > 1e-8 for value in values)
        if metric == "scale_not_one":
            values = self.cmds.getAttr(f"{target}.scale")[0]
            return any(abs(float(value) - 1.0) > 1e-8 for value in values)
        if metric == "shear_nonzero":
            values = self.cmds.getAttr(f"{target}.shear")[0]
            return any(abs(float(value)) > 1e-8 for value in values)
        if metric == "node_name":
            return target.rsplit("|", 1)[-1]
        if metric == "node_type":
            return self.cmds.nodeType(target)
        raise KeyError(metric)

    def get_attribute(self, target: str, attribute: str) -> Any:
        plug = attribute if "." in attribute and attribute.startswith(target) else f"{target}.{attribute}"
        return self.cmds.getAttr(plug)

    def attribute_exists(self, target: str, attribute: str) -> bool:
        return bool(self.cmds.attributeQuery(attribute, node=target, exists=True))

    def list_connections(self, target: str, node_type: str = "") -> list[str]:
        kwargs = {"type": node_type} if node_type else {}
        return self.cmds.listConnections(target, **kwargs) or []

    def child_type_exists(self, target: str, child_type: str) -> bool:
        return bool(
            self.cmds.listRelatives(
                target,
                allDescendents=True,
                fullPath=True,
                type=child_type,
            )
            or []
        )

    def path_exists(self, path: str) -> bool:
        return os.path.exists(os.path.expandvars(os.path.expanduser(str(path))))
