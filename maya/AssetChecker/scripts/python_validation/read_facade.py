"""Target-bound Maya read commands for interpreted collection Python.

Only explicitly reviewed long flags are accepted. Query mode is host-owned;
there is no arbitrary command, positional argument, target or MEL execution.
"""
from copy import deepcopy
import math
import re


def _flags(boolean="", string="", integer=""):
    return {**dict.fromkeys(boolean.split(), "boolean"), **dict.fromkeys(string.split(), "string"),
            **dict.fromkeys(integer.split(), "integer")}


MAX_UV_RANGE = 500000
MAX_JSON_ARRAY_ITEMS = 1000000

COMMANDS = {
    "maya.polyInfo": _flags("faceToVertex faceToEdge vertexToFace vertexToEdge edgeToVertex edgeToFace faceNormals nonManifoldEdges nonManifoldVertices laminaFaces invalidEdges invalidVertices nonManifoldUVs nonManifoldUVEdges"),
    "maya.polyEvaluate": _flags("vertex edge face triangle uvcoord shell area worldArea boundingBox boundingBox2d", "uvSetName"),
    "maya.xform": _flags("matrix translation rotation scale shear pivots rotatePivot scalePivot boundingBox worldSpace objectSpace"),
    "maya.polyUVSet": _flags("allUVSets currentUVSet allUVSetsIndices"),
    "maya.polyEditUV": _flags("uValue vValue"),
    "maya.getAttr": _flags("type size settable lock keyable channelBox multiIndices asString"),
    "maya.attributeQuery": _flags("exists attributeType listEnum listChildren listParent listDefault minExists maxExists minimum maximum multi readable writable storable connectable hidden"),
    "maya.listAttr": _flags("userDefined keyable locked scalar multi read write visible connectable channelBox", "string"),
    "maya.listConnections": _flags("source destination plugs connections skipConversionNodes", "type"),
    "maya.listRelatives": _flags("parent children shapes allDescendents fullPath noIntermediate", "type"),
    "maya.listHistory": _flags("future allConnections pruneDagObjects groupLevels allFuture breadthFirst", integer="levels interestLevel"),
    "maya.nodeType": _flags("inherited apiType"),
    "maya.exactWorldBoundingBox": _flags("ignoreInvisible"),
    # Skinning & deformers
    "maya.skinCluster": _flags("geometry influence weightedInfluence maximumInfluences obeyMaxInfluences skinMethod normalizeWeights"),
    "maya.skinPercent": _flags("value ignoreBelow", "transform"),
    "maya.blendShape": _flags("weightCount target geometry weight", integer="index"),
    # Animation
    "maya.keyframe": _flags("keyframeCount timeChange valueChange name selected", "attribute"),
    "maya.animLayer": _flags("root children parent mute solo lock weight selected", "findCurveForPlug"),
    "maya.playbackOptions": _flags("minTime maxTime animationStartTime animationEndTime by"),
    # Shading, sets & constraints
    "maya.sets": _flags("renderable edges vertices faces text"),
    "maya.listSets": _flags("allSets", integer="type"),
    "maya.parentConstraint": _flags("targetList weightAliasList maintainOffset"),
    "maya.orientConstraint": _flags("targetList weightAliasList maintainOffset"),
    "maya.pointConstraint": _flags("targetList weightAliasList maintainOffset"),
    "maya.scaleConstraint": _flags("targetList weightAliasList maintainOffset"),
    "maya.aimConstraint": _flags("targetList weightAliasList maintainOffset"),
    # Scene, files, references & general queries
    "maya.currentUnit": _flags("linear angle time"),
    "maya.file": _flags("sceneName shortName anyModified modified reference"),
    "maya.referenceQuery": _flags("filename withoutCopyNumber isLoaded referenceNode namespace nodes"),
    "maya.unknownPlugin": _flags("list"),
    "maya.ls": _flags("dagObjects shapes transforms geometry materials textures lights cameras joints selection", "type"),
    "maya.objExists": _flags(),
    "maya.workspace": _flags("rootDirectory active"),
}
QUERY_MODE = {
    "maya.xform", "maya.polyUVSet", "maya.polyEditUV",
    "maya.skinCluster", "maya.skinPercent", "maya.blendShape",
    "maya.keyframe", "maya.animLayer", "maya.playbackOptions",
    "maya.sets",
    "maya.parentConstraint", "maya.orientConstraint", "maya.pointConstraint",
    "maya.scaleConstraint", "maya.aimConstraint",
    "maya.currentUnit", "maya.file", "maya.unknownPlugin", "maya.workspace",
}
GLOBAL_COMMANDS = {
    "maya.ls", "maya.currentUnit", "maya.playbackOptions",
    "maya.file", "maya.unknownPlugin", "maya.workspace",
}
NODE_PATTERN = re.compile(r"\|?[A-Za-z_][A-Za-z0-9_:]*(?:\|[A-Za-z_][A-Za-z0-9_:]*)*")
DESCRIPTIONS = {
    "maya.polyInfo": "Read polygon topology, face normals, or invalid components on target/node or f[i]/e[i]/vtx[i]/map[i] (returns strings, not UV coordinates).",
    "maya.polyEvaluate": "Read mesh counts, area, 3D boundingBox, or 2D UV boundingBox2d (returns [[umin, umax], [vmin, vmax]] for UV range checks such as 0..1; pass uvSetName to query any UV set without mutating the scene).",
    "maya.xform": "Query transform or component matrix, translation, rotation, scale, shear, pivots, or boundingBox (query=True enforced).",
    "maya.polyUVSet": "Query UV set names (allUVSets, currentUVSet, allUVSetsIndices) on a mesh (query=True enforced).",
    "maya.polyEditUV": "Query current UV set coordinates as a flat [u0, v0, u1, v1, ...] list for required attribute map[index] or map[start:end] (max 50000 UVs per call; query=True enforced). For 0..1 UV range checks across any UV set, prefer maya.polyEvaluate with boundingBox2d=True and uvSetName.",
    "maya.getAttr": "Read attribute value or metadata on target/node.attribute.",
    "maya.attributeQuery": "Query attribute metadata (exists, attributeType, range, enum, flags) on target/node.",
    "maya.listAttr": "List attribute names on target/node with optional filters.",
    "maya.listConnections": "List directly connected nodes or plugs on target/node.",
    "maya.listRelatives": "List parent, child, shape, or descendant DAG paths of target/node.",
    "maya.listHistory": "List construction history nodes of target/node.",
    "maya.nodeType": "Query the Maya node type, inherited types, or API type of target/node.",
    "maya.exactWorldBoundingBox": "Query exact world-space 3D bounding box [xmin, ymin, zmin, xmax, ymax, zmax] of target/node.",
    "maya.skinCluster": "Query skinCluster metadata (influence, weightedInfluence, maximumInfluences, obeyMaxInfluences, geometry, skinMethod, normalizeWeights) on a skinCluster node (pass node=skinClusterName; query=True enforced).",
    "maya.skinPercent": "Query skin weights on a skinCluster node (pass node=skinClusterName) for attribute='vtx[i]' or 'mesh.vtx[i]' (query=True enforced). For full-mesh weight checks, prefer the skin_weights collector query.",
    "maya.blendShape": "Query blendShape weightCount, target, geometry, or weight values on a blendShape node (pass node=blendShapeName; query=True enforced).",
    "maya.keyframe": "Query keyframe counts, times, values, or curve names on target/node (query=True enforced).",
    "maya.animLayer": "Query animation layer hierarchy, mute/solo/lock/weight, or findCurveForPlug (query=True enforced).",
    "maya.playbackOptions": "Global query for scene playback range (minTime, maxTime, animationStartTime, animationEndTime, by; query=True enforced).",
    "maya.sets": "Query set membership or renderable/component flags on a set node such as shadingEngine (pass node=setName; query=True enforced).",
    "maya.listSets": "List sets associated with target/node or allSets in the scene.",
    "maya.parentConstraint": "Query targetList, weightAliasList, or maintainOffset on a parentConstraint node (query=True enforced).",
    "maya.orientConstraint": "Query targetList, weightAliasList, or maintainOffset on an orientConstraint node (query=True enforced).",
    "maya.pointConstraint": "Query targetList, weightAliasList, or maintainOffset on a pointConstraint node (query=True enforced).",
    "maya.scaleConstraint": "Query targetList, weightAliasList, or maintainOffset on a scaleConstraint node (query=True enforced).",
    "maya.aimConstraint": "Query targetList, weightAliasList, or maintainOffset on an aimConstraint node (query=True enforced).",
    "maya.currentUnit": "Global query for scene linear, angle, or time units (query=True enforced).",
    "maya.file": "Global query for sceneName, shortName, modified, anyModified, or reference list (query=True enforced).",
    "maya.referenceQuery": "Query reference filename, isLoaded, referenceNode, namespace, or nodes for target/node.",
    "maya.unknownPlugin": "Global query to list unknown plugins in the scene (query=True enforced).",
    "maya.ls": "Global read-only listing of scene nodes by type or category flags (e.g. type='skinCluster', textures=True).",
    "maya.objExists": "Check whether target/node (or target/node.attribute) exists in the scene.",
    "maya.workspace": "Global query for Maya project workspace rootDirectory or active project (query=True enforced).",
}


def _attribute_hint(command_name):
    """Return the catalog attribute requirement description for a command.

    Args:
        command_name: Whitelisted Maya command identifier (e.g., ``maya.polyEditUV``).

    Returns:
        Human-readable description of the allowed ``attribute`` argument.
    """
    if command_name in {"maya.getAttr", "maya.attributeQuery"}:
        return "required simple plug path"
    if command_name == "maya.objExists":
        return "optional simple plug path"
    if command_name == "maya.polyEditUV":
        return f"required map[index] or map[start:end] (max {MAX_UV_RANGE} UVs)"
    if command_name == "maya.skinPercent":
        return "required vtx[index] or <mesh>.vtx[index]"
    if command_name in {"maya.polyInfo", "maya.xform"}:
        return "optional f[index]/e[index]/vtx[index]/map[index]"
    return "empty"


def _validate_uv_component(component_spec):
    """Validate a single or bounded range UV component specification.

    Args:
        component_spec: Component string expected to match ``map[i]`` or ``map[start:end]``.

    Raises:
        ContractError: If the specification is malformed, reversed, or exceeds ``MAX_UV_RANGE``.
    """
    from .contracts import ContractError
    match = re.fullmatch(r"map\[([0-9]+)(?::([0-9]+))?\]", component_spec)
    if not match:
        raise ContractError("UV座標の読み取りには map[index] または map[start:end] を指定してください。")
    start = int(match.group(1))
    end = int(match.group(2)) if match.group(2) is not None else start
    if end < start or (end - start + 1) > MAX_UV_RANGE:
        raise ContractError(f"UVコンポーネントの範囲指定が不正または上限（{MAX_UV_RANGE}件）を超えています。")


def catalog():
    """Return the read-only Maya command catalog exposed to AI planners.

    Returns:
        Dictionary mapping each allowed command name to its description,
        allowed flags, attribute format, and target constraints.
    """
    return {name: {"description": DESCRIPTIONS[name],
                   "allowed_flags": deepcopy(flags),
                   "attribute": _attribute_hint(name),
                   "target": "global scene query (omit node)" if name in GLOBAL_COMMANDS
                   else "current target by default, or any existing node via optional node='<name>'; query=True is enforced when needed; JSON output only"}
            for name, flags in COMMANDS.items()}


def request_checked(query, attribute, flags, node=""):
    """Validate a read-only Maya facade request before execution.

    Args:
        query: Whitelisted command name (e.g., ``maya.polyEvaluate``).
        attribute: Attribute or component suffix bound to the subject node.
        flags: Keyword flag dictionary using whitelisted long flag names.
        node: Optional explicit Maya node name or DAG path to inspect instead of
            the current target. Empty string selects the current target.

    Returns:
        Tuple of ``(query, attribute, copied_flags)`` when valid.

    Raises:
        ContractError: If the command, node, attribute/component, or flags violate the read-only contract.
    """
    from .contracts import ContractError
    if query not in COMMANDS or type(attribute) is not str or type(flags) is not dict or type(node) is not str:
        raise ContractError("読み取りAPIの指定が不正です。")
    if len(node) > 512 or (node and not NODE_PATTERN.fullmatch(node)):
        raise ContractError("読み取り対象ノード名の指定が不正です。")
    if query in GLOBAL_COMMANDS and node:
        raise ContractError("グローバル読み取りAPIにはnodeを指定できません。")
    allowed = COMMANDS[query]
    if len(flags) > 16 or set(flags) - set(allowed):
        raise ContractError("未対応または変更を伴うAPIフラグです。読み取り専用の長いフラグ名を使ってください。")
    for name, value in flags.items():
        kind = allowed[name]
        if (kind == "boolean" and type(value) is not bool or
            kind == "string" and (type(value) is not str or len(value) > 128) or
            kind == "integer" and (type(value) is not int or not 0 <= value <= 1000)):
            raise ContractError("読み取りAPIフラグの型または値が不正です。")
    plug_pattern = r"[A-Za-z][A-Za-z0-9_]*(?:\[[0-9]+\])?(?:\.[A-Za-z][A-Za-z0-9_]*(?:\[[0-9]+\])?)*"
    if query in {"maya.getAttr", "maya.attributeQuery"}:
        if not re.fullmatch(plug_pattern, attribute) or len(attribute) > 128:
            raise ContractError("読み取る属性名を指定してください。別のノードやワイルドカードは指定できません。")
    elif query == "maya.objExists":
        if attribute and (not re.fullmatch(plug_pattern, attribute) or len(attribute) > 128):
            raise ContractError("存在確認の属性名が不正です。")
    elif query == "maya.polyEditUV":
        _validate_uv_component(attribute)
    elif query == "maya.skinPercent":
        vtx_pattern = r"(?:\|?[A-Za-z_][A-Za-z0-9_:]*(?:\|[A-Za-z_][A-Za-z0-9_:]*)*\.)?vtx\[[0-9]+\]"
        if not re.fullmatch(vtx_pattern, attribute) or len(attribute) > 512:
            raise ContractError("skinPercentの属性には vtx[index] または <mesh>.vtx[index] を指定してください。")
    elif attribute:
        if query not in {"maya.polyInfo", "maya.xform"} or not re.fullmatch(r"(?:f|e|vtx|map)\[[0-9]+\]", attribute):
            raise ContractError("このAPIでは属性またはコンポーネントを指定できません。")
    return query, attribute, deepcopy(flags)


def json_value(value, budget, depth=0):
    from .contracts import ContractError
    if depth == 0:
        budget(1)
    if depth > 16:
        raise ContractError("読み取りデータが深すぎます。")
    if type(value) in (list, tuple):
        if len(value) > MAX_JSON_ARRAY_ITEMS:
            raise ContractError("読み取りデータの件数上限です。")
        if value:
            budget(len(value))
        return [json_value(item, budget, depth + 1) for item in value]
    if type(value) is dict:
        if any(type(key) is not str for key in value):
            raise ContractError("読み取りデータの辞書キーが不正です。")
        if value:
            budget(len(value))
        return {key: json_value(item, budget, depth + 1) for key, item in value.items()}
    if (value is not None and type(value) not in (str, int, float, bool) or
            type(value) is str and len(value) > 65536 or
            type(value) is float and not math.isfinite(value)):
        raise ContractError("API結果をJSONデータとして読み取れません。")
    return value


def execute(cmds, target, query, attribute, flags, budget, node=""):
    query, attribute, flags = request_checked(query, attribute, flags, node=node)
    budget()
    subject = node or target
    if query in QUERY_MODE:
        flags["query"] = True
    # getattr only dispatches our fixed command table on the trusted Maya module.
    command = getattr(cmds, query.removeprefix("maya."))
    if query in GLOBAL_COMMANDS:
        value = command(**flags)
    elif query == "maya.attributeQuery":
        value = command(attribute, node=subject, **flags)
    elif query == "maya.listSets":
        if flags.get("allSets"):
            value = command(**flags)
        else:
            value = command(object=subject, **flags)
    elif query == "maya.skinPercent":
        vtx_arg = attribute if "." in attribute else f"{target}.{attribute}"
        value = command(subject, vtx_arg, **flags)
    else:
        value = command(subject + ("." + attribute if attribute else ""), **flags)
    value = json_value(value, budget)
    budget()
    return value


BLOCKED_CMDS = {
    "delete", "deleteAttr", "addAttr", "setAttr", "connectAttr", "disconnectAttr",
    "rename", "parent", "group", "ungroup", "duplicate", "instance",
    "createNode", "shadingNode", "makeIdentity", "freezeTransformations",
    "polyCreateFacet", "polyExtrudeFacet", "polyMergeVertex", "polySoftEdge", "polyNormal",
    "bakeResults", "cutKey", "pasteKey", "setKeyframe", "keyTangent",
    "loadPlugin", "unloadPlugin", "eval", "evalDeferred", "scriptJob",
    "python", "mel", "undo", "redo", "select", "system", "popen",
    "cmdFileOutput", "scriptEditorInfo", "newFile", "openFile", "saveFile",
    "importFile", "exportSelected", "exportAll", "unload", "removeReference",
}
BLOCKED_FLAGS = {
    "edit", "e", "create", "save", "open", "newFile", "import", "exportAll",
    "exportSelected", "force", "remove", "rm", "add", "clear", "reset",
    "rename", "delete", "write", "load", "unload",
}
QUERY_REQUIRED_CMDS = {
    "file", "workspace", "currentUnit", "playbackOptions", "xform",
    "skinCluster", "skinPercent", "blendShape", "sets", "keyframe",
    "animLayer", "polyUVSet", "polyEditUV", "parentConstraint",
    "orientConstraint", "pointConstraint", "scaleConstraint", "aimConstraint",
}


class ReadOnlyCmdsProxy:
    """Safe read-only proxy around maya.cmds for extended collection mode."""

    def __init__(self, cmds, budget=None):
        self._cmds = cmds
        self._budget = budget or (lambda items=0: None)

    def __getattr__(self, name):
        from .contracts import ContractError
        if name.startswith("_") or name in BLOCKED_CMDS:
            raise ContractError(f"読み取り専用モードではコマンド '{name}' は使用できません。")
        fn = getattr(self._cmds, name, None)
        if fn is None or not callable(fn):
            raise ContractError(f"未対応のMayaコマンドです: {name}")

        def wrapper(*args, **kwargs):
            self._budget(1)
            for flag in kwargs:
                if flag in BLOCKED_FLAGS:
                    raise ContractError(f"変更を伴うフラグ '{flag}' は使用できません。")
            if name in QUERY_REQUIRED_CMDS and not (kwargs.get("query") or kwargs.get("q")):
                raise ContractError(f"コマンド '{name}' は読み取りモード（query=True）でのみ使用できます。")
            result = fn(*args, **kwargs)
            return json_value(result, self._budget)

        return wrapper


class ReadOnlyOsPath:
    """Read-only subset of os.path for extended collection mode."""

    @staticmethod
    def _str(value):
        from .contracts import ContractError
        if type(value) is not str or len(value) > 2048:
            raise ContractError("パスは2048文字以内の文字列で指定してください。")
        return value

    def expand(self, path):
        import os
        return os.path.normpath(os.path.expandvars(os.path.expanduser(self._str(path))))

    def exists(self, path):
        import os
        return bool(os.path.exists(self.expand(path)))

    def isfile(self, path):
        import os
        return bool(os.path.isfile(self.expand(path)))

    def isdir(self, path):
        import os
        return bool(os.path.isdir(self.expand(path)))

    def isabs(self, path):
        import os
        return bool(os.path.isabs(self._str(path)))

    def normpath(self, path):
        import os
        return os.path.normpath(self._str(path))

    def abspath(self, path):
        import os
        return os.path.abspath(self.expand(path))

    def dirname(self, path):
        import os
        return os.path.dirname(self._str(path))

    def basename(self, path):
        import os
        return os.path.basename(self._str(path))

    def splitext(self, path):
        import os
        return list(os.path.splitext(self._str(path)))

    def join(self, *parts):
        import os
        return os.path.join(*(self._str(p) for p in parts))

    def getsize(self, path):
        import os
        resolved = self.expand(path)
        if not os.path.isfile(resolved):
            return -1
        return int(os.path.getsize(resolved))


def read_image_size(path):
    """Return [width, height] for an image file header, or None if unreadable."""
    import os
    import struct
    if type(path) is not str or len(path) > 2048:
        return None
    resolved = os.path.normpath(os.path.expandvars(os.path.expanduser(path)))
    if not os.path.isfile(resolved):
        return None
    try:
        from ui.qt_compat import QtGui
        reader = QtGui.QImageReader(resolved)
        size = reader.size()
        if size.isValid() and size.width() > 0 and size.height() > 0:
            return [int(size.width()), int(size.height())]
    except Exception:
        pass
    try:
        with open(resolved, "rb") as handle:
            head = handle.read(32)
            if head.startswith(b"\x89PNG\r\n\x1a\n") and len(head) >= 24:
                w, h = struct.unpack(">II", head[16:24])
                return [int(w), int(h)]
            if head[:2] == b"BM" and len(head) >= 26:
                w, h = struct.unpack("<ii", head[18:26])
                return [int(w), abs(int(h))]
            if head[:6] in (b"GIF87a", b"GIF89a") and len(head) >= 10:
                w, h = struct.unpack("<HH", head[6:10])
                return [int(w), int(h)]
            if head[:2] == b"\xff\xd8":
                handle.seek(2)
                while True:
                    marker = handle.read(2)
                    if len(marker) < 2:
                        break
                    while marker[0] == 0xFF and marker[1] == 0xFF:
                        marker = bytes([0xFF]) + handle.read(1)
                    if marker[0] != 0xFF:
                        break
                    if 0xC0 <= marker[1] <= 0xCF and marker[1] not in (0xC4, 0xC8, 0xCC):
                        sof = handle.read(7)
                        if len(sof) == 7:
                            h, w = struct.unpack(">HH", sof[3:7])
                            return [int(w), int(h)]
                        break
                    seg_len_bytes = handle.read(2)
                    if len(seg_len_bytes) < 2:
                        break
                    seg_len = struct.unpack(">H", seg_len_bytes)[0]
                    if seg_len < 2:
                        break
                    handle.seek(seg_len - 2, 1)
    except Exception:
        return None
    return None


def read_glob_files(pattern):
    """Return sorted matching file paths for a glob pattern (read-only)."""
    import glob
    from .contracts import ContractError
    if type(pattern) is not str or len(pattern) > 2048:
        raise ContractError("globパターンは2048文字以内の文字列です。")
    return sorted(glob.glob(pattern))[:10000]
