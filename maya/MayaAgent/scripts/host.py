"""Maya thread affinityと既存Discoveryを接続するHost。"""
from pathlib import Path
from .action_executor import ActionExecutor, TRANSFORM_CHANNELS
from .capabilities import CapabilityProvider, read_definition
from .protocol import AgentError
from .scene_readers import default_scene_readers, inspect_scene_summary


def maya_dispatch(callback):
    import threading
    if threading.current_thread() is threading.main_thread():return callback()
    import maya.utils
    return maya.utils.executeInMainThreadWithResult(callback)


def selection_grounding():
    import maya.cmds as cmds
    raw=cmds.ls(selection=True,long=True,objectsOnly=True) or []
    result=[]
    for target in raw:
        node=target.split('.',1)[0]
        node_type=cmds.nodeType(node)
        if node_type=='mesh':
            parents=cmds.listRelatives(node,parent=True,fullPath=True) or []
            result.extend(parents)
        elif node_type in ('transform','joint'):
            shapes=cmds.listRelatives(node,shapes=True,noIntermediate=True,fullPath=True,type='mesh') or []
            if shapes:result.append(node)
            for shape in cmds.listRelatives(node,allDescendents=True,fullPath=True,type='mesh') or []:
                if cmds.getAttr(shape+'.intermediateObject'):continue
                result.extend(cmds.listRelatives(shape,parent=True,fullPath=True) or [])
    result=list(dict.fromkeys(result))
    if len(result)>64:raise AgentError('対象Meshが64件を超えます。選択範囲を狭めてください。')
    return {'targets':result}


def action_selection():
    import maya.cmds as cmds

    selected = cmds.ls(selection=True, long=True, objectsOnly=True) or []
    if any(not cmds.objectType(node, isAType="transform") for node in selected):
        return []
    return selected


def inspect_nodes(targets):
    import maya.cmds as cmds
    return {'nodes':[{'target':target,'type':cmds.nodeType(target)} for target in targets]}


def inspect_transform_channels(targets, operation=None):
    import maya.cmds as cmds

    channels = TRANSFORM_CHANNELS[operation] if operation else tuple(
        channel for group in TRANSFORM_CHANNELS.values() for channel in group
    )
    nodes = []
    for target in targets:
        matches = cmds.ls(target, long=True) or []
        if len(matches) != 1 or not cmds.objectType(matches[0], isAType="transform"):
            nodes.append({"target": target, "error": "Transformノードを一意に特定できません"})
            continue
        node = matches[0]
        node_reason = None
        if cmds.referenceQuery(node, isNodeReferenced=True):
            node_reason = "参照ノード"
        elif any(cmds.lockNode(node, q=True, lock=True) or []):
            node_reason = "ノードロック"
        state = {}
        for channel in channels:
            plug = f"{node}.{channel}"
            state[channel] = {"value": cmds.getAttr(plug),
                              "blocked_by": node_reason or ActionExecutor.transform_block_reason(cmds, plug)}
        nodes.append({"target": node, "channels": state})
    return {"frame": cmds.currentTime(q=True), "nodes": nodes}


def create_host(
    modules_root=None,
    *,
    dispatcher=maya_dispatch,
    cancelled=None,
    grounding=selection_grounding,
    inspector=inspect_nodes,
    scene_summary=inspect_scene_summary,
    scene_readers=None,
):
    """Build a Maya-connected CapabilityProvider with discovered tools and built-in scene readers.

    Args:
        modules_root: Optional root directory for SonaTools capability discovery.
        dispatcher: Callable executing Maya work on the main thread.
        cancelled: Optional cancellation predicate.
        grounding: Selection grounding callback for mesh-scoped tools.
        inspector: Generic node inspection callback.
        scene_summary: Optional override for scene.summary callback.
        scene_readers: Optional mapping of built-in read-only scene callbacks.

    Returns:
        Configured CapabilityProvider instance.
    """
    try:
        from SonaTools.scripts.capability_discovery import discover
        from SonaTools.scripts.capability_diagnostics import default_modules_root
    except ImportError:
        from SonaTools.capability_discovery import discover
        from SonaTools.capability_diagnostics import default_modules_root
    discovered = dispatcher(lambda: discover(modules_root or default_modules_root()))
    readers = dict(default_scene_readers() if scene_readers is None else scene_readers)
    if scene_summary is not None:
        readers["scene.summary"] = lambda args, req_id, fn=scene_summary: fn(req_id)
    return CapabilityProvider(
        discovered,
        dispatcher,
        grounding=grounding,
        inspector=inspector,
        transform_inspector=inspect_transform_channels,
        scene_readers=readers,
        cancelled=cancelled,
    )


def attach_dcc_selection(provider,transport):
    """Optional typed Gateway fallback. Never infer permission from a tool's name."""
    if provider.registry.get('scene.selection'):return False
    for hit in transport.search('Maya current selection',limit=8):
        slug=hit.get('tool_slug',hit.get('name',''))
        if not isinstance(slug,str) or 'selection' not in slug.lower():continue
        if any(term in slug.lower() for term in ('python','mel','script','execute')):continue
        raw=transport.describe(slug)
        if not isinstance(raw,dict):continue
        if isinstance(raw.get('entry'),dict):raw={**raw,**raw['entry']}
        risk=raw.get('risk')
        hints=raw.get('annotations',{})
        if risk!='read_only' or raw.get('execution','sync')!='sync':continue
        if hints.get('destructiveHint') or hints.get('destructive_hint'):continue
        schema=raw.get('input_schema',raw.get('inputSchema'))
        if not isinstance(schema,dict):continue
        def callback(args,r,slug=slug):
            data=transport.call(slug,args,r)
            if not isinstance(data,dict):raise AgentError('DCC selection result invalid')
            targets=data.get('targets',data.get('selection'))
            if not isinstance(targets,list) or not all(isinstance(x,str) and x for x in targets):raise AgentError('DCC selection invalid')
            return {'targets':targets}
        definition=read_definition('scene.selection','Typed DCC-MCP selection read',schema,
            {'type':'object','required':['targets'],'properties':{'targets':{'type':'array','maxItems':64,'items':{'type':'string','minLength':1}}},'additionalProperties':False})
        provider.register(definition,callback,lambda fn:fn())  # HTTP only; sidecar owns Maya thread.
        return True
    return False
