"""Bounded read-only Maya scene inspection functions for CapabilityProvider."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence

from .protocol import AgentError, clean

SCALAR_ATTR_TYPES = frozenset({
    "bool",
    "byte",
    "char",
    "short",
    "long",
    "float",
    "double",
    "doubleAngle",
    "doubleLinear",
    "time",
    "enum",
    "string",
    "float2",
    "float3",
    "double2",
    "double3",
    "matrix",
})

PLUG_ATTR_RE = re.compile(r"^[A-Za-z_][\w]*(?:\[\d+\])?(?:\.[A-Za-z_]\w*(?:\[\d+\])?)*$")


def _paginate(items: Sequence[Any], offset: int = 0, limit: int = 50) -> Dict[str, Any]:
    """Return a bounded slice of items with pagination metadata.

    Args:
        items: Sequence of items to slice.
        offset: Zero-based starting index.
        limit: Maximum number of items to return (clamped to 1..100).

    Returns:
        Dictionary containing items, total count, and next_offset.
    """
    all_items = list(items or ())
    safe_offset = max(0, int(offset))
    safe_limit = max(1, min(int(limit), 100))
    sliced = all_items[safe_offset:safe_offset + safe_limit]
    next_offset = safe_offset + safe_limit if safe_offset + safe_limit < len(all_items) else None
    return {"items": sliced, "total": len(all_items), "next_offset": next_offset}


def _resolve_unique_node(cmds: Any, node_name: str) -> str:
    """Resolve an explicit Maya node name to its unique full path.

    Args:
        cmds: Maya cmds module.
        node_name: Explicit node name without wildcards.

    Returns:
        Full DAG/DG node path.

    Raises:
        AgentError: If the name contains wildcards, does not exist, or is ambiguous.
    """
    if not isinstance(node_name, str) or not node_name or any(ch in node_name for ch in "*?[]"):
        raise AgentError("明示的なノード名を指定してください")
    found = cmds.ls(node_name, long=True) or []
    if len(found) != 1 or "." in found[0]:
        raise AgentError(f"ノードが存在しないか一意に特定できません: {node_name}")
    return found[0]


def _resolve_plug(cmds: Any, plug_name: str) -> str:
    """Resolve and validate a Maya node.attribute plug path.

    Args:
        cmds: Maya cmds module.
        plug_name: Plug string in node.attribute format.

    Returns:
        Resolved full plug path.

    Raises:
        AgentError: If the plug format is invalid or the plug does not exist.
    """
    if not isinstance(plug_name, str) or "." not in plug_name:
        raise AgentError("node.attribute 形式で指定してください")
    node_part, attr_part = plug_name.split(".", 1)
    if not PLUG_ATTR_RE.fullmatch(attr_part):
        raise AgentError(f"不正なAttribute名です: {attr_part}")
    resolved = f"{_resolve_unique_node(cmds, node_part)}.{attr_part}"
    if not cmds.objExists(resolved):
        raise AgentError(f"Attributeが存在しません: {resolved}")
    return resolved


def _is_startup_camera_transform(cmds: Any, transform_node: str) -> bool:
    """Return True when a transform owns a Maya startup camera shape.

    Args:
        cmds: Maya cmds module.
        transform_node: Full DAG path of a transform node.

    Returns:
        True if any child camera shape is marked as a startup camera.
    """
    shapes = cmds.listRelatives(transform_node, shapes=True, fullPath=True, type="camera") or []
    for shape in shapes:
        try:
            if cmds.camera(shape, q=True, startupCamera=True):
                return True
        except Exception:
            pass
    return False


def _classify_transform_object(cmds: Any, transform_node: str) -> str:
    """Classify a transform node into a coarse scene object category.

    Args:
        cmds: Maya cmds module.
        transform_node: Full DAG path of a transform node.

    Returns:
        Category name such as mesh, joint, camera, light, curve, locator, group, or other.
    """
    node_type = cmds.nodeType(transform_node)
    if node_type == "joint":
        return "joint"
    shapes = cmds.listRelatives(transform_node, shapes=True, noIntermediate=True, fullPath=True) or []
    if not shapes:
        return "group"
    shape_types = {cmds.nodeType(shape) for shape in shapes}
    if "mesh" in shape_types:
        return "mesh"
    if "camera" in shape_types:
        return "camera"
    if any("light" in shape_type.lower() for shape_type in shape_types):
        return "light"
    if "nurbsCurve" in shape_types:
        return "curve"
    if "locator" in shape_types:
        return "locator"
    return "other"


def _scene_finding(metric: str, value: Any, unit: Optional[str], request_id: str) -> Dict[str, Any]:
    """Build a single grounded finding dictionary for scene.summary.

    Args:
        metric: Metric identifier string.
        value: Measured scalar or structured value.
        unit: Unit label or None.
        request_id: Tool call identifier.

    Returns:
        Finding dictionary adhering to the MayaAgent finding contract.
    """
    return {
        "target": "scene",
        "source": "scene.summary",
        "metric": metric,
        "value": value,
        "unit": unit,
        "status": "measured",
        "conditions": {"scope": "scene", "include_hidden": True},
        "request_id": request_id,
    }


def inspect_scene_summary(request_id: str) -> Dict[str, Any]:
    """Count scene objects including hidden nodes and break them down by visibility and type.

    Args:
        request_id: Tool call identifier propagated into each finding.

    Returns:
        Capability result dict with grounded findings, unchecked list, and request_id.
    """
    import maya.cmds as cmds

    all_transforms = cmds.ls(transforms=True, long=True) or []
    visible_transforms = set(cmds.ls(transforms=True, visible=True, long=True) or [])
    all_dag_nodes = cmds.ls(dag=True, long=True) or []
    all_dg_nodes = cmds.ls() or []

    startup_cameras = [node for node in all_transforms if _is_startup_camera_transform(cmds, node)]
    startup_camera_set = set(startup_cameras)
    user_transforms = [node for node in all_transforms if node not in startup_camera_set]

    total_transforms = len(all_transforms)
    visible_count = sum(1 for node in all_transforms if node in visible_transforms)
    hidden_count = total_transforms - visible_count

    user_total = len(user_transforms)
    user_visible = sum(1 for node in user_transforms if node in visible_transforms)
    user_hidden = user_total - user_visible

    type_breakdown: Dict[str, int] = {}
    meshes_total = 0
    meshes_visible = 0
    for node in user_transforms:
        category = _classify_transform_object(cmds, node)
        type_breakdown[category] = type_breakdown.get(category, 0) + 1
        if category == "mesh":
            meshes_total += 1
            if node in visible_transforms:
                meshes_visible += 1
    meshes_hidden = meshes_total - meshes_visible

    findings = [
        _scene_finding("transforms_total_including_hidden", total_transforms, "objects", request_id),
        _scene_finding("transforms_visible", visible_count, "objects", request_id),
        _scene_finding("transforms_hidden", hidden_count, "objects", request_id),
        _scene_finding("startup_cameras_count", len(startup_cameras), "objects", request_id),
        _scene_finding("user_objects_total_including_hidden", user_total, "objects", request_id),
        _scene_finding("user_objects_visible", user_visible, "objects", request_id),
        _scene_finding("user_objects_hidden", user_hidden, "objects", request_id),
        _scene_finding("meshes_total_including_hidden", meshes_total, "meshes", request_id),
        _scene_finding("meshes_visible", meshes_visible, "meshes", request_id),
        _scene_finding("meshes_hidden", meshes_hidden, "meshes", request_id),
        _scene_finding("user_object_type_breakdown", type_breakdown, None, request_id),
        _scene_finding("dag_nodes_total", len(all_dag_nodes), "nodes", request_id),
        _scene_finding("all_dg_nodes_total", len(all_dg_nodes), "nodes", request_id),
    ]
    return {"findings": findings, "unchecked": [], "request_id": request_id}


def inspect_scene_info(args: Dict[str, Any], request_id: str) -> Dict[str, Any]:
    """Read general Maya scene metadata including filename, units, and playback range.

    Args:
        args: Unused input dictionary.
        request_id: Tool call identifier.

    Returns:
        Dictionary describing current Maya version, scene file, units, and timeline.
    """
    import maya.cmds as cmds

    return clean({
        "scene_name": cmds.file(q=True, sceneName=True) or "",
        "modified": bool(cmds.file(q=True, modified=True)),
        "maya_version": str(cmds.about(version=True)),
        "current_frame": float(cmds.currentTime(q=True)),
        "playback_min": float(cmds.playbackOptions(q=True, minTime=True)),
        "playback_max": float(cmds.playbackOptions(q=True, maxTime=True)),
        "animation_start": float(cmds.playbackOptions(q=True, animationStartTime=True)),
        "animation_end": float(cmds.playbackOptions(q=True, animationEndTime=True)),
        "linear_unit": str(cmds.currentUnit(q=True, linear=True)),
        "time_unit": str(cmds.currentUnit(q=True, time=True)),
        "request_id": request_id,
    })


def inspect_all_selection(args: Dict[str, Any], request_id: str) -> Dict[str, Any]:
    """List all currently selected Maya nodes or components regardless of node type.

    Args:
        args: Optional pagination arguments (offset, limit).
        request_id: Tool call identifier.

    Returns:
        Paginated list of selected entries with their Maya node types.
    """
    import maya.cmds as cmds

    raw = cmds.ls(selection=True, long=True) or []
    entries = []
    for item in raw:
        owner = item.split(".", 1)[0]
        node_type = cmds.nodeType(owner) if cmds.objExists(owner) else "unknown"
        entries.append({"target": item, "node": owner, "type": node_type})
    paged = _paginate(entries, args.get("offset", 0), args.get("limit", 50))
    return {"selection": paged["items"], "total": paged["total"], "next_offset": paged["next_offset"], "request_id": request_id}


def find_scene_nodes(args: Dict[str, Any], request_id: str) -> Dict[str, Any]:
    """Search Maya nodes by glob pattern, node type, and visibility filters.

    Args:
        args: Filter options (pattern, node_type, transforms_only, visible_only, hidden_only, offset, limit).
        request_id: Tool call identifier.

    Returns:
        Paginated list of matching full node paths.
    """
    import maya.cmds as cmds

    pattern = str(args.get("pattern") or "*")
    node_type = str(args.get("node_type") or "")
    transforms_only = bool(args.get("transforms_only", False))
    visible_only = bool(args.get("visible_only", False))
    hidden_only = bool(args.get("hidden_only", False))

    kwargs: Dict[str, Any] = {"long": True, "objectsOnly": True}
    if node_type:
        kwargs["type"] = node_type
    if transforms_only:
        kwargs["transforms"] = True

    matches = sorted(cmds.ls(pattern, **kwargs) or [])
    if visible_only or hidden_only:
        vis_kwargs = dict(kwargs)
        vis_kwargs["visible"] = True
        visible_set = set(cmds.ls(pattern, **vis_kwargs) or [])
        if visible_only and not hidden_only:
            matches = [node for node in matches if node in visible_set]
        elif hidden_only and not visible_only:
            matches = [node for node in matches if node not in visible_set]

    paged = _paginate(matches, args.get("offset", 0), args.get("limit", 50))
    return {**paged, "request_id": request_id}


def inspect_node_details(args: Dict[str, Any], request_id: str) -> Dict[str, Any]:
    """Read structural details for a single Maya node.

    Args:
        args: Dictionary containing the required 'node' name.
        request_id: Tool call identifier.

    Returns:
        Dictionary with node type, UUID, lock/reference/visibility state, parents, children, and shapes.
    """
    import maya.cmds as cmds

    node = _resolve_unique_node(cmds, args["node"])
    visibility = None
    if cmds.objExists(f"{node}.visibility"):
        try:
            visibility = bool(cmds.getAttr(f"{node}.visibility"))
        except Exception:
            visibility = None
    uuid_list = cmds.ls(node, uuid=True) or [None]
    return clean({
        "node": node,
        "uuid": uuid_list[0],
        "type": cmds.nodeType(node),
        "visibility": visibility,
        "referenced": bool(cmds.referenceQuery(node, isNodeReferenced=True)),
        "locked": bool(any(cmds.lockNode(node, q=True, lock=True) or [])),
        "parents": cmds.listRelatives(node, allParents=True, fullPath=True) or [],
        "children": _paginate(cmds.listRelatives(node, children=True, fullPath=True) or []),
        "shapes": _paginate(cmds.listRelatives(node, shapes=True, fullPath=True) or []),
        "request_id": request_id,
    })


def list_node_attributes(args: Dict[str, Any], request_id: str) -> Dict[str, Any]:
    """List attribute names on a Maya node with pagination.

    Args:
        args: Dictionary with required 'node', optional 'keyable', 'offset', 'limit'.
        request_id: Tool call identifier.

    Returns:
        Paginated attribute name list.
    """
    import maya.cmds as cmds

    node = _resolve_unique_node(cmds, args["node"])
    keyable = args.get("keyable", True)
    kwargs = {"keyable": True} if keyable else {}
    attrs = cmds.listAttr(node, **kwargs) or []
    paged = _paginate(attrs, args.get("offset", 0), args.get("limit", 50))
    return {"node": node, **paged, "request_id": request_id}


def read_plug_attribute(args: Dict[str, Any], request_id: str) -> Dict[str, Any]:
    """Read a bounded scalar, vector, or string attribute value and its lock/input state.

    Args:
        args: Dictionary with required 'plug' in node.attribute format.
        request_id: Tool call identifier.

    Returns:
        Dictionary with plug path, type, value, lock flag, and incoming connections.

    Raises:
        AgentError: If the attribute type is bulky or an unindexed multi attribute.
    """
    import maya.cmds as cmds

    plug = _resolve_plug(cmds, args["plug"])
    attr_type = cmds.getAttr(plug, type=True)
    if attr_type not in SCALAR_ATTR_TYPES:
        raise AgentError(f"大量データ型は取得対象外です: {attr_type}")
    node_part, attr_part = plug.split(".", 1)
    root_attr = attr_part.split("[", 1)[0].split(".", 1)[0]
    if cmds.attributeQuery(root_attr, node=node_part, multi=True) and "[" not in attr_part:
        raise AgentError("配列Attributeは要素インデックスを指定してください")
    return clean({
        "plug": plug,
        "type": attr_type,
        "value": cmds.getAttr(plug),
        "locked": bool(cmds.getAttr(plug, lock=True)),
        "inputs": _paginate(cmds.listConnections(plug, source=True, destination=False, plugs=True) or []),
        "request_id": request_id,
    })


def list_node_connections(args: Dict[str, Any], request_id: str) -> Dict[str, Any]:
    """List incoming and/or outgoing plug connections for a node or plug.

    Args:
        args: Dictionary with required 'target', optional 'direction' ('incoming'|'outgoing'|'both'), 'offset', 'limit'.
        request_id: Tool call identifier.

    Returns:
        Paginated list of connection pairs.
    """
    import maya.cmds as cmds

    raw_target = args["target"]
    target = _resolve_plug(cmds, raw_target) if "." in raw_target else _resolve_unique_node(cmds, raw_target)
    direction = args.get("direction", "incoming")
    pairs: List[Dict[str, str]] = []
    if direction in ("incoming", "both"):
        raw_in = cmds.listConnections(target, source=True, destination=False, plugs=True, connections=True) or []
        for idx in range(0, len(raw_in) - 1, 2):
            pairs.append({"direction": "incoming", "local": raw_in[idx], "other": raw_in[idx + 1]})
    if direction in ("outgoing", "both"):
        raw_out = cmds.listConnections(target, source=False, destination=True, plugs=True, connections=True) or []
        for idx in range(0, len(raw_out) - 1, 2):
            pairs.append({"direction": "outgoing", "local": raw_out[idx], "other": raw_out[idx + 1]})
    paged = _paginate(pairs, args.get("offset", 0), args.get("limit", 50))
    return {"target": target, **paged, "request_id": request_id}


def list_node_history(args: Dict[str, Any], request_id: str) -> Dict[str, Any]:
    """List bounded upstream construction history for a node.

    Args:
        args: Dictionary with required 'node', optional 'offset', 'limit'.
        request_id: Tool call identifier.

    Returns:
        Paginated list of history node names.
    """
    import maya.cmds as cmds

    node = _resolve_unique_node(cmds, args["node"])
    history = cmds.listHistory(node, pruneDagObjects=True) or []
    paged = _paginate(history, args.get("offset", 0), args.get("limit", 50))
    return {"node": node, **paged, "request_id": request_id}


def inspect_plug_animation(args: Dict[str, Any], request_id: str) -> Dict[str, Any]:
    """Read keyframe count, times, and values for a plug within a bounded frame interval.

    Args:
        args: Dictionary with required 'plug' and optional 'start', 'end' frame numbers.
        request_id: Tool call identifier.

    Returns:
        Dictionary with keyframe count and bounded times/values.

    Raises:
        AgentError: If the requested frame span is negative or exceeds 10000 frames.
    """
    import maya.cmds as cmds

    plug = _resolve_plug(cmds, args["plug"])
    start = float(args["start"]) if "start" in args and args["start"] is not None else float(
        cmds.playbackOptions(q=True, animationStartTime=True)
    )
    end = float(args["end"]) if "end" in args and args["end"] is not None else float(
        cmds.playbackOptions(q=True, animationEndTime=True)
    )
    if end < start or end - start > 10000:
        raise AgentError("フレーム範囲は0〜10000フレーム幅で指定してください")
    count = int(cmds.keyframe(plug, q=True, time=(start, end), keyframeCount=True) or 0)
    if count > 100:
        return {
            "plug": plug,
            "start": start,
            "end": end,
            "count": count,
            "message": "100キー以下になるようフレーム範囲を絞ってください",
            "request_id": request_id,
        }
    return clean({
        "plug": plug,
        "start": start,
        "end": end,
        "count": count,
        "times": cmds.keyframe(plug, q=True, time=(start, end), timeChange=True) or [],
        "values": cmds.keyframe(plug, q=True, time=(start, end), valueChange=True) or [],
        "request_id": request_id,
    })


def inspect_mesh_stats(args: Dict[str, Any], request_id: str) -> Dict[str, Any]:
    """Read bounded mesh statistics (vertices, edges, faces, triangles, UV sets, bounds).

    Args:
        args: Dictionary with required 'node' name (transform or mesh shape).
        request_id: Tool call identifier.

    Returns:
        Dictionary with per-shape statistics up to 20 shapes.

    Raises:
        AgentError: If no non-intermediate mesh shape is found on the node.
    """
    import maya.cmds as cmds

    node = _resolve_unique_node(cmds, args["node"])
    if cmds.nodeType(node) == "mesh":
        shapes = [node]
    else:
        shapes = cmds.listRelatives(node, shapes=True, fullPath=True, type="mesh", noIntermediate=True) or []
    if not shapes:
        raise AgentError(f"Meshが見つかりません: {node}")
    meshes = []
    for shape in shapes[:20]:
        meshes.append({
            "shape": shape,
            "vertices": cmds.polyEvaluate(shape, vertex=True),
            "edges": cmds.polyEvaluate(shape, edge=True),
            "faces": cmds.polyEvaluate(shape, face=True),
            "triangles": cmds.polyEvaluate(shape, triangle=True),
            "uv_sets": cmds.polyUVSet(shape, q=True, allUVSets=True) or [],
            "bounds": cmds.exactWorldBoundingBox(shape),
        })
    return clean({"node": node, "meshes": meshes, "total_shapes": len(shapes), "request_id": request_id})


def default_scene_readers() -> Dict[str, Any]:
    """Return the mapping of built-in read-only scene capability callbacks.

    Returns:
        Dictionary mapping capability IDs to their synchronous callback functions.
    """
    return {
        "scene.summary": lambda args, req_id: inspect_scene_summary(req_id),
        "scene.info": inspect_scene_info,
        "scene.all_selection": inspect_all_selection,
        "scene.find_nodes": find_scene_nodes,
        "scene.node_details": inspect_node_details,
        "scene.attributes": list_node_attributes,
        "scene.get_attribute": read_plug_attribute,
        "scene.connections": list_node_connections,
        "scene.history": list_node_history,
        "scene.animation": inspect_plug_animation,
        "scene.mesh_stats": inspect_mesh_stats,
    }
