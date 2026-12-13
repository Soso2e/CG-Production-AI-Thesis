"""Trusted snapshot collection, isolated execution gate and compatible persistence."""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import uuid

from custom_validation.store import CustomValidatorStore
from framework.contracts import ValidationResult, ValidationState
from framework.validators import Detail
from .contracts import (VERSION, MAX_PACKAGE, ContractError, fingerprint,
                        generated_checked, snapshot_checked, spec_checked)
from .runtime import run_request, prepare_backend, allow_unverified_save
from .worker_contract import make_request, response_checked



def _material_signature(cmds, material):
    """Return a deterministic, read-only summary without leaking node names into equivalence."""
    try:
        attrs = cmds.listAttr(material, scalar=True, string=True, multi=False, read=True, visible=True) or []
    except Exception:
        attrs = []
    values = {}
    for attr in sorted(set(attrs)):
        plug = material + "." + attr
        try:
            if cmds.connectionInfo(plug, isDestination=True):
                continue
            value = cmds.getAttr(plug)
        except Exception:
            continue
        if isinstance(value, (str, int, float, bool)) or value is None:
            values[attr] = value
        elif isinstance(value, (list, tuple)) and len(value) <= 4:
            flat = value[0] if len(value) == 1 and isinstance(value[0], (list, tuple)) else value
            if isinstance(flat, (list, tuple)) and all(isinstance(x, (int, float, bool)) for x in flat):
                values[attr] = list(flat)
    return json.dumps(values, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _collect_materials(query, target):
    cmds = query.cmds
    engines = sorted(set(cmds.listConnections(target, type="shadingEngine") or []))
    result = []
    for engine in engines:
        materials = cmds.listConnections(engine + ".surfaceShader", source=True, destination=False) or []
        for material in sorted(set(materials)):
            result.append({
                "shading_engine": engine,
                "material_node": material,
                "material_type": cmds.nodeType(material),
                "signature": _material_signature(cmds, material),
            })
    return result

def collect(query, spec):
    """Must be called on Maya's main thread. No code from the model is called."""
    spec = spec_checked(spec)
    targets = query.list_targets(spec["scope"], spec["target"])
    if not hasattr(query, "cmds"):
        raise ContractError("このSceneQueryはPython用Snapshot収集に対応していません。")
    if spec["target"] == "mesh_shape":
        targets = [target for target in targets if not query.cmds.getAttr(target + ".intermediateObject")]
    if len(targets) > 10000:
        raise ContractError("対象が10000件を超えました。選択範囲を絞ってください。")
    collector = None
    if "collector_plan" in spec:
        from .collectors import CollectorExecutor, MAX_TARGETS
        if len(targets) > MAX_TARGETS:
            raise ContractError("追加データ取得の対象上限を超えました。選択範囲を絞ってください。")
        collector = CollectorExecutor(query.cmds, spec["collector_plan"])
    if "collector_source" in spec:
        from .collectors import MAX_TARGETS
        from .collector_source import SourceExecutor
        if len(targets) > MAX_TARGETS:
            raise ContractError("追加データ取得の対象上限を超えました。選択範囲を絞ってください。")
        collector = SourceExecutor(query.cmds, spec["collector_source"])
    nodes = []
    for index, target in enumerate(targets):
        uuids = query.cmds.ls(target, uuid=True) or []
        if len(uuids) != 1:
            raise ContractError("対象の識別情報を取得できません。")
        node = {"id": f"n{index}", "uuid": uuids[0], "name": target.rsplit("|", 1)[-1],
                "path": target, "type": query.get_metric(target, "node_type")}
        if "hierarchy" in spec["requirements"]:
            parent = target.rsplit("|", 1)[0]
            children = query.cmds.listRelatives(target, children=True, fullPath=True) or []
            node.update(parent_path=parent, parent_name=parent.rsplit("|", 1)[-1], child_paths=children)
        if "mesh_summary" in spec["requirements"]:
            for metric in ("vertex_count", "face_count", "triangle_count"):
                node[metric] = query.get_metric(target, metric)
        if "materials" in spec["requirements"]:
            node["materials"] = _collect_materials(query, target)
        if collector is not None:
            node["collected"] = collector.collect(target)
        nodes.append(node)
    return snapshot_checked({"version": VERSION, "nodes": nodes}, spec)


class ValidatorExecutionError(ContractError):
    """Generated code failed inside the isolated Worker without exposing scene data."""

    def __init__(self):
        self.feedback = {
            "stage": "isolated_worker",
            "kind": "invalid_output",
            "instruction": "元の仕様と既存tests/expectedを変更せず、型・ゼロ除算・欠損分岐などを再検討してください。実シーン情報は提供されません。",
        }
        super().__init__("隔離Worker内のPython評価が失敗しました（詳細は安全のため非公開）。")


class SyntheticTestError(ContractError):
    """Host-owned, sanitized mismatch index; the real snapshot never enters the AI request."""

    def __init__(self, index, name):
        self.feedback = {
            "stage": "synthetic",
            "kind": "expected_mismatch",
            "test_index": index,
            "instruction": "既存testsの入力とexpectedを変更せず、確定条件に従ってコードを修正してください。",
        }
        super().__init__("合成試験に失敗しました: " + name)


def execute(python_exe, code, snapshots, spec, cancel=None):
    # python_exe is retained for saved v1 callers, never used to launch code.
    prepare_backend(python_exe, cancel)
    request = make_request(code, snapshots, spec)
    response = response_checked(run_request(request, cancel, python_exe=python_exe), request)
    if response["status"] != "ok":
        if response["error"] == "invalid_output":
            raise ValidatorExecutionError()
        raise ContractError("隔離Workerが失敗しました: " + response["error"])
    return response["results"]


def _parse_runtime_identity(value):
    """Parse structured runtime identity ``[policy, executable, version, digest]``."""
    if not isinstance(value, str):
        return None
    try:
        parsed = json.loads(value)
    except ValueError:
        return None
    if (
        isinstance(parsed, list)
        and len(parsed) == 4
        and isinstance(parsed[0], str)
        and isinstance(parsed[1], str)
        and isinstance(parsed[2], list)
        and isinstance(parsed[3], str)
    ):
        return parsed[0], parsed[1], parsed[2]
    return None


def _runtime_compatible(saved_runtime, current_runtime):
    """Allow saved checks when policy, Python executable, and version match."""
    if saved_runtime == current_runtime:
        return True
    saved = _parse_runtime_identity(saved_runtime)
    current = _parse_runtime_identity(current_runtime)
    if saved is None or current is None:
        return False
    return (
        saved[0] == current[0]
        and os.path.normcase(saved[1]) == os.path.normcase(current[1])
        and saved[2] == current[2]
    )


def identity(python_exe):
    # Bound to the CPython binaries, stdlib, worker and OS policy implementation.
    return prepare_backend(python_exe)


@dataclass(frozen=True)
class Verification:
    digest: str
    runtime: str


def test_package(python_exe, spec, generated, snapshot, cancel=None):
    spec_checked(spec)
    generated_checked(generated, spec)
    before = identity(python_exe)
    independent = []
    if "logic" in spec:
        from .templates import independent_tests
        independent = independent_tests(spec)
    tests = [*generated["tests"], *independent]
    if tests:
        # Verify synthetic cases when present before running the real scene.
        synthetic_results = execute(
            python_exe, generated["code"], [test["snapshot"] for test in tests], spec, cancel
        )

        def canonical(issues):
            return sorted((i["rule_id"], i["severity"], tuple(sorted(i["target_ids"]))) for i in issues)

        for index, (test, result) in enumerate(zip(tests, synthetic_results)):
            if canonical(test["expected"]) != canonical(result["issues"]):
                raise SyntheticTestError(index, test["name"])
    if cancel is not None and cancel.is_set():
        raise ContractError("キャンセルしました。")

    # A separate isolated execution checks the real snapshot only after synthetic
    # validation succeeds. No real values or Worker traceback enter repair feedback.
    scene_result = execute(python_exe, generated["code"], [snapshot], spec, cancel)[0]
    if before != identity(python_exe):
        raise ContractError("試験中にPython環境が変更されました。再試験してください。")
    return scene_result, Verification(fingerprint(spec, generated), before)

def as_result(result, snapshot):
    nodes = {node["id"]: node for node in snapshot["nodes"]}
    details = [Detail(asset=nodes[target]["path"], issue=issue["message"], hint=issue["rule_id"])
               for issue in result["issues"] for target in issue["target_ids"]]
    state = ValidationState.SUCCESS
    if result["issues"]:
        state = ValidationState.FAIL if any(i["severity"] == "fail" for i in result["issues"]) else ValidationState.WARNING
    if not nodes:
        state = ValidationState.WARNING
    return ValidationResult(state, f"{len(nodes)}件を検査 / {len(result['issues'])}件の問題", details)


class PythonStore:
    """Separate directory/contract; drafts cannot enter the enabled check list."""
    def __init__(self, root):
        self.root = Path(root)
        self.io = CustomValidatorStore(self.root)

    def path(self, item_id):
        if len(item_id) != 32 or any(c not in "0123456789abcdef" for c in item_id):
            raise ContractError("Python Validator IDが不正です。")
        return self.root / (item_id + ".python.json")

    def save(self, spec, generated, proof, python_exe, item_id=None):
        spec = spec_checked(spec)
        generated = generated_checked(generated, spec)
        if allow_unverified_save():
            # macOS: save without a passing test. The hash still guards on-disk edits.
            proof = Verification(fingerprint(spec, generated), identity(python_exe))
        elif not isinstance(proof, Verification) or proof.digest != fingerprint(spec, generated) or proof.runtime != identity(python_exe):
            raise ContractError("仕様・コード・実行環境が変更されました。再試験が必要です。")
        item_id = item_id or uuid.uuid4().hex
        payload = {"version": VERSION, "id": item_id, "spec": spec, "generated": generated,
                   "verified_hash": proof.digest, "runtime": proof.runtime}
        path = self.path(item_id)
        if path.exists():
            import shutil
            shutil.copy2(path, path.with_suffix(".json.bak"))
        self.io._atomic_write(path, payload)
        return item_id

    def load(self, path, python_exe, *, check_runtime=True):
        path = Path(path).resolve()
        if path.parent != self.root.resolve() or path.stat().st_size > 2 * MAX_PACKAGE:
            raise ContractError("Python保存ファイルの場所またはサイズが不正です。")
        value = json.loads(path.read_text(encoding="utf-8"))
        if set(value) != {"version", "id", "spec", "generated", "verified_hash", "runtime"} or value["version"] != VERSION:
            raise ContractError("未対応のPython保存形式です。")
        if self.path(value["id"]).resolve() != path:
            raise ContractError("保存IDとファイル名が一致しません。")
        spec_checked(value["spec"])
        generated_checked(value["generated"], value["spec"])
        if value["verified_hash"] != fingerprint(value["spec"], value["generated"]):
            raise ContractError("保存後に定義が変更されています。再生成・再試験が必要です。")
        if check_runtime and not allow_unverified_save() and not _runtime_compatible(value["runtime"], identity(python_exe)):
            raise ContractError("Python環境が変わっています。再試験・保存が必要です。")
        return value

    # Library management. Enabled state lives in a sidecar file so the verified
    # package format (and its hash) stays unchanged.
    def items(self):
        return sorted(self.root.glob("*.python.json")) if self.root.is_dir() else []

    def _disabled_path(self):
        return self.root / "disabled_ids.json"

    def disabled_ids(self):
        try:
            value = json.loads(self._disabled_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return set()
        return {item for item in value if isinstance(item, str)} if isinstance(value, list) else set()

    def set_enabled(self, item_id, enabled):
        self.path(item_id)
        disabled = self.disabled_ids()
        (disabled.discard if enabled else disabled.add)(item_id)
        self.root.mkdir(parents=True, exist_ok=True)
        self.io._atomic_write(self._disabled_path(), sorted(disabled))

    def delete(self, item_id):
        path = self.path(item_id)
        if path.exists():
            path.unlink()
        if item_id in self.disabled_ids():
            self.set_enabled(item_id, True)

    def duplicate(self, item_id):
        value = json.loads(self.path(item_id).read_text(encoding="utf-8"))
        # The verified hash covers spec+generated only, so a copy stays verified.
        value["id"] = uuid.uuid4().hex
        self.io._atomic_write(self.path(value["id"]), value)
        return value["id"]
