"""Maya setup, provider logging, and independent scene snapshots."""
from __future__ import annotations

from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from enum import Enum
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
BASE_URL = "https://api.deepseek.com"
MODEL = "deepseek-flash"
TRANSLATION_ROTATION_SCALE = ("tx", "ty", "tz", "rx", "ry", "rz", "sx", "sy", "sz")


def initialize():
    if not os.environ.get("MAYA_APP_DIR"):
        raise RuntimeError("Set MAYA_APP_DIR to an empty experiment directory.")
    sys.path.insert(0, str(ROOT / "maya"))
    sys.path.insert(0, str(ROOT / "maya/_capability_host/vendor/src"))
    import maya.standalone
    maya.standalone.initialize(name="python")
    from maya import cmds
    return cmds


def now():
    return datetime.now(timezone.utc).isoformat()


def plain(value):
    if is_dataclass(value):
        return plain(asdict(value))
    if isinstance(value, Enum):
        return value.name
    if isinstance(value, dict):
        return {str(key): plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [plain(item) for item in value]
    return value


def dump(data, *, pretty=False):
    return json.dumps(plain(data), ensure_ascii=False, allow_nan=False, sort_keys=True,
                      indent=2 if pretty else None)


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dump(data, pretty=True) + "\n", encoding="utf-8")


def append(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(dump(data) + "\n")


def fingerprint(data):
    return hashlib.sha256(dump(data).encode("utf-8")).hexdigest()


def text_file_sha256(path):
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def environment(cmds):
    versions = {}
    for name in ("pydantic", "jsonschema", "certifi"):
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            pass
    return {
        "git_head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "maya_version": cmds.about(version=True),
        "maya_api_version": cmds.about(apiVersion=True),
        "maya_build": cmds.about(cutIdentifier=True),
        "python": platform.python_version(), "os": platform.system(),
        "os_release": platform.release(), "os_build": platform.version(), "machine": platform.machine(),
        "cpu": os.environ.get("PROCESSOR_IDENTIFIER", ""), "logical_cpus": os.cpu_count(),
        "dependencies": versions, "model_requested": MODEL, "api_origin": BASE_URL,
        "experiment_protocol_sha256": text_file_sha256(ROOT / "validation/protocol.md"),
        "runner_sha256": {path.name: text_file_sha256(path)
                          for path in sorted(Path(__file__).parent.glob("*.py")) if path.name != "summarize.py"},
        "started_utc": now(),
    }


def record_call(log, payload, invoke):
    """Log actual request and completion fields, excluding HTTP headers and provider IDs."""
    record = {"request": payload, "started_utc": now()}
    log.append(record)
    start = perf_counter()
    try:
        raw = invoke()
        data = json.loads(raw) if isinstance(raw, bytes) else raw
        record["response"] = {key: data[key] for key in ("model", "choices", "usage", "created") if key in data}
        return raw
    except Exception as error:
        record["error_type"] = type(error).__name__
        code = getattr(error, "code", None) or getattr(error, "status", None)
        if isinstance(code, int):
            record["http_status"] = code
        raise
    finally:
        record["seconds"] = perf_counter() - start


def agent_provider(log):
    from MayaAgent.scripts.provider import OpenAICompatibleProvider

    class LoggedProvider(OpenAICompatibleProvider):
        def _post(self, payload, headers):
            payload = {**payload, "thinking": {"type": "disabled"}}
            send = super()._post
            return record_call(log, payload, lambda: send(payload, headers))

    return LoggedProvider(BASE_URL, MODEL, api_key=os.environ["DEEPSEEK_API_KEY"],
                          temperature=0, allow_remote=True, timeout=18)


def validator_client(log):
    from ai.client import OpenAICompatibleClient

    class LoggedClient(OpenAICompatibleClient):
        def _request_json(self, method, path, payload=None):
            send = super()._request_json
            return record_call(log, payload, lambda: send(method, path, payload))

    return LoggedClient


def mesh_signature(shape):
    from maya.api import OpenMaya as om
    selection = om.MSelectionList()
    selection.add(shape)
    mesh = om.MFnMesh(selection.getDagPath(0))
    vertices = [[p.x, p.y, p.z] for p in mesh.getPoints(om.MSpace.kObject)]
    sizes, indices = mesh.getVertices()
    uv_sets = {}
    for name in mesh.getUVSetNames():
        u, v = mesh.getUVs(name)
        counts, ids = mesh.getAssignedUVs(name)
        uv_sets[name] = [list(u), list(v), list(counts), list(ids)]
    return fingerprint([vertices, list(sizes), list(indices), uv_sets])


def reset(cmds):
    cmds.file(new=True, force=True)
    cmds.undoInfo(state=True)
    cmds.currentUnit(linear="cm", angle="deg", time="film")


def snapshot(cmds):
    """Record the measured safety boundary, including fixture geometry and assignments."""
    result = {"selection": sorted(cmds.ls(sl=True, long=True) or []),
              "scene_name": Path(cmds.file(q=True, sn=True)).name,
              "frame": cmds.currentTime(q=True), "nodes": {},
              "dg": sorted(cmds.ls(dependencyNodes=True, long=True) or [])}
    for node in sorted(cmds.ls(dag=True, long=True) or []):
        entry = {"type": cmds.nodeType(node), "node_locked": cmds.lockNode(node, q=True, lock=True)[0]}
        if cmds.objectType(node, isAType="transform"):
            attrs = TRANSLATION_ROTATION_SCALE + ("visibility", "shearXY", "shearXZ", "shearYZ")
            entry["attrs"] = {a: cmds.getAttr(f"{node}.{a}") for a in attrs}
            entry["locked"] = [a for a in attrs if cmds.getAttr(f"{node}.{a}", lock=True)]
            entry["inputs"] = {a: source for a in attrs
                               if (source := cmds.connectionInfo(f"{node}.{a}", sourceFromDestination=True))}
        elif entry["type"] == "mesh":
            entry["mesh"] = mesh_signature(node)
            entry["materials"] = sorted((sg, sorted(cmds.sets(sg, q=True) or []))
                                        for sg in set(cmds.listConnections(node, type="shadingEngine") or []))
        result["nodes"][node] = entry
    return plain(result)
