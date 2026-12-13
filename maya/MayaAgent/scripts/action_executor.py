"""Maya メインスレッドでTypedActionを実行・検証・Undo管理するExecutorモジュール。"""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
import math
import threading
import uuid
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .action_types import (
    TypedAction, SetAttrAction, TransformAction, SelectAction,
    CreatePrimitiveAction, ConnectAction, DisconnectAction, DeleteAction,
    CapabilityAction, ActionPlan, RiskLevel, ActionClassifier
)
from .protocol import SafetyError, FatalSafetyError, clean

TRANSFORM_CHANNELS = {"move": ("tx", "ty", "tz"), "rotate": ("rx", "ry", "rz"), "scale": ("sx", "sy", "sz")}


def _transform_expected(action, before, index):
    value = action.values[index]
    if not action.relative:
        return value
    return before * value if action.transform_type == "scale" else before + value


@dataclass
class PreparedAction:
    plan: ActionPlan
    snapshot: dict

    @property
    def skipped_axes(self):
        return {
            f"{self.plan.actions[index].node}.{channel}": reason
            for index, axes in self.snapshot.get("skipped_axes", {}).items()
            for channel, reason in axes.items()
        }


class ActionExecutor:
    """MayaメインスレッドでTypedActionを実行し、Undoと事後検証を管理する。"""

    def __init__(self, cmds=None, dispatcher=None):
        self._maya_host = cmds is None
        if cmds is None:
            try:
                from maya import cmds
                from .host import maya_dispatch
                dispatcher = dispatcher or maya_dispatch
            except ImportError:
                cmds = None
        self.cmds = cmds
        self.dispatcher = dispatcher or (lambda fn: fn())
        self.last_chunk: Optional[str] = None
        self.pending_verifications: List[Dict[str, Any]] = []

    def main_thread(self):
        if self._maya_host and self.cmds is not None and threading.current_thread() is not threading.main_thread():
            raise SafetyError("Mayaメインスレッドでの実行が必要です")

    @contextmanager
    def transaction(self, name_prefix="MayaAgent_"):
        self.main_thread()
        c = self.cmds
        if c is None:
            yield
            return

        if not c.undoInfo(q=True, state=True):
            raise SafetyError("MayaのUndoが無効です。Undoを有効にしてください")


        chunk = name_prefix + uuid.uuid4().hex[:12]
        c.undoInfo(openChunk=True, chunkName=chunk)
        try:
            yield
        except BaseException:
            c.undoInfo(closeChunk=True)
            if c.undoInfo(q=True, undoName=True) == chunk:
                try:
                    c.undo()
                except Exception as rollback_err:
                    raise FatalSafetyError(f"ロールバック失敗: {rollback_err}") from rollback_err
            raise
        else:
            c.undoInfo(closeChunk=True)
            if c.undoInfo(q=True, undoName=True) == chunk:
                self.last_chunk = chunk

    def undo_last(self):
        """直前のAgent操作のみを安全にUndo。"""
        self.main_thread()
        c = self.cmds
        if c is None:
            return
        if not self.last_chunk or c.undoInfo(q=True, undoName=True) != self.last_chunk:
            raise SafetyError("最後の操作がMayaAgentの編集ではないためUndoを停止しました")
        c.undo()
        self.last_chunk = None
        self.pending_verifications.clear()

    @staticmethod
    def _is_plug_locked(c, plug: str) -> bool:
        try:
            return c.getAttr(plug, lock=True) is True
        except TypeError:
            return False

    @staticmethod
    def _is_plug_settable(c, plug: str) -> bool:
        try:
            res = c.getAttr(plug, settable=True)
            return res if isinstance(res, bool) else True
        except TypeError:
            return True

    @staticmethod
    def _plug_incoming_connections(c, plug: str):
        list_fn = getattr(c, "listConnections", None)
        if callable(list_fn):
            return list_fn(plug, source=True, destination=False) or []
        return []

    @classmethod
    def transform_block_reason(cls, c, plug):
        if cls._is_plug_locked(c, plug):
            return "属性ロック"
        if cls._plug_incoming_connections(c, plug):
            return "入力接続あり（リグ・アニメーションなど）"
        if not cls._is_plug_settable(c, plug):
            return "Mayaで編集不可"
        return None

    def snapshot_preconditions(self, actions: Sequence[TypedAction]) -> Dict[str, Any]:
        """アクション実行前のシーン状態スナップショットを取得。"""
        self.main_thread()
        c = self.cmds
        snapshot = {}
        values = {}
        action_inputs = deepcopy([
            {key: value for key, value in vars(action).items() if key not in ("before_state", "after_state")}
            for action in actions
        ])
        if c is None:
            if actions and all(isinstance(act, CapabilityAction) for act in actions):
                return {"nodes": {}, "values": {}, "selection": [], "action_inputs": action_inputs}
            raise SafetyError("Mayaのシーンに接続できません")

        skipped_axes = {}
        fully_skipped_actions = set()
        for index, act in enumerate(actions):
            for node in act.target_nodes:
                if isinstance(act, CreatePrimitiveAction):
                    continue
                if node not in snapshot:
                    ids = c.ls(node, uuid=True) if node and c.objExists(node) else []
                    if not ids or len(ids) != 1 or not ids[0]:
                        raise SafetyError(f"対象を一意に特定できません: {node or '未指定'}")
                    snapshot[node] = {
                        "uuid": ids[0],
                        "referenced": bool(c.referenceQuery(node, isNodeReferenced=True)),
                        "locked": any(c.lockNode(node, q=True, lock=True) or []),
                    }
                if not isinstance(act, SelectAction):
                    if snapshot[node]["referenced"]:
                        raise SafetyError(f"参照ノードは変更できません: {node}")
                    if snapshot[node]["locked"]:
                        raise SafetyError(f"ロックされたノードは変更できません: {node}")
            if isinstance(act, SetAttrAction):
                if not c.objExists(act.plug):
                    raise SafetyError(f"属性が存在しません: {act.plug}")
                if self._is_plug_locked(c, act.plug):
                    raise SafetyError(f"ロックされた属性は変更できません: {act.plug}")
                if self._plug_incoming_connections(c, act.plug):
                    raise SafetyError(f"他のノードから接続されている属性は変更できません: {act.plug}")
                if not self._is_plug_settable(c, act.plug):
                    raise SafetyError(f"変更できない属性です: {act.plug}")
                values[act.plug] = clean(c.getAttr(act.plug))
            elif isinstance(act, TransformAction):
                if act.transform_type not in TRANSFORM_CHANNELS or len(act.values) != 3 or not all(map(math.isfinite, act.values)):
                    raise SafetyError("Transformの操作名または数値が不正です")
                requested_axes = 0
                for idx, channel in enumerate(TRANSFORM_CHANNELS[act.transform_type]):
                    plug = act.node + "." + channel
                    if not c.objExists(plug):
                        raise SafetyError(f"Transform属性が存在しません: {plug}")
                    unchanged_rel = act.relative and (
                        (act.transform_type in ("move", "rotate") and act.values[idx] == 0.0)
                        or (act.transform_type == "scale" and act.values[idx] == 1.0)
                    )
                    if not unchanged_rel:
                        requested_axes += 1
                        reason = self.transform_block_reason(c, plug)
                        if reason:
                            if not act.local_channels:
                                raise SafetyError(f"Transform属性は変更できません: {plug}（{reason}）")
                            skipped_axes.setdefault(index, {})[channel] = reason
                    values[plug] = clean(c.getAttr(plug))
                if requested_axes and len(skipped_axes.get(index, {})) == requested_axes:
                    fully_skipped_actions.add(index)
            elif isinstance(act, ConnectAction):
                if not c.objExists(act.source) or not c.objExists(act.destination):
                    raise SafetyError(f"接続対象が存在しません: {act.source} -> {act.destination}")
                if self._is_plug_locked(c, act.destination):
                    raise SafetyError(f"ロックされた接続先には接続できません: {act.destination}")
                if self._plug_incoming_connections(c, act.destination):
                    raise SafetyError(f"接続先には既に別の入力接続があります: {act.destination}")
            elif isinstance(act, DisconnectAction):
                if not c.objExists(act.source) or not c.objExists(act.destination):
                    raise SafetyError(f"切断対象が存在しません: {act.source} -> {act.destination}")
                if not c.isConnected(act.source, act.destination):
                    raise SafetyError(f"指定された接続が存在しません: {act.source} -> {act.destination}")
        if actions and len(fully_skipped_actions) == len(actions):
            blocked = "、".join(
                f"{actions[index].node}.{channel}（{reason}）"
                for index, axes in skipped_axes.items() for channel, reason in axes.items()
            )
            raise SafetyError("編集できるTransform属性がありません: " + blocked)
        return {"nodes": snapshot, "values": values, "selection": c.ls(selection=True, long=True) or [],
                "skipped_axes": skipped_axes, "fully_skipped_actions": sorted(fully_skipped_actions),
                "action_inputs": action_inputs}

    def verify_drift(self, actions: Sequence[TypedAction], snapshot: Dict[str, Any]) -> bool:
        """承認時から実行直前までの間にシーン状態のドリフトが発生していないか検証。"""
        try:
            return self.snapshot_preconditions(actions) == snapshot
        except (SafetyError, RuntimeError):
            return False

    def prepare_plan(self, plan: ActionPlan, *, cancelled=lambda: False, validate_selection=None) -> PreparedAction:
        def observe():
            if cancelled():
                raise SafetyError("操作を停止しました")
            if validate_selection is not None:
                validate_selection()
            return self.snapshot_preconditions(plan.actions)

        snapshot = self.dispatcher(observe)
        risk, _ = ActionClassifier.classify_plan(plan.actions)
        plan.risk = RiskLevel.MEDIUM if risk == RiskLevel.LOW and snapshot.get("skipped_axes") else risk
        for action in plan.actions:
            if isinstance(action, SetAttrAction):
                action.before_state[action.plug] = snapshot["values"][action.plug]
            elif isinstance(action, TransformAction):
                for channel in TRANSFORM_CHANNELS[action.transform_type]:
                    plug = action.node + "." + channel
                    action.before_state[plug] = snapshot["values"][plug]
        return PreparedAction(plan, snapshot)

    def execute_plan(
        self,
        plan: ActionPlan,
        *,
        allow_auto_python: bool = False,
        approve_callback: Optional[Callable[[ActionPlan, Dict[str, Any]], bool]] = None,
        prepared: Optional[PreparedAction] = None,
        cancelled: Callable[[], bool] = lambda: False,
        validate_selection=None,
        capability_runner: Optional[Callable[[CapabilityAction], Dict[str, Any]]] = None,
        capability_verifier: Optional[Callable[[CapabilityAction], Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """ActionPlanを安全に検証・承認・実行・検証する。"""
        _, side_effects = ActionClassifier.classify_plan(plan.actions)
        if prepared is None:
            prepared = self.prepare_plan(plan, cancelled=cancelled, validate_selection=validate_selection)
            needs_approval = plan.risk != RiskLevel.LOW or not allow_auto_python
        else:
            if prepared.plan is not plan or not self.dispatcher(lambda: self.verify_drift(plan.actions, prepared.snapshot)):
                raise SafetyError("プレビュー後にシーン状態が変更されました。計画を作り直してください")
            needs_approval = True
        plan.requires_approval = needs_approval

        approval_info = {
            "risk": plan.risk.value,
            "goal": plan.goal,
            "actions_count": len(plan.actions),
            "target_nodes": sorted(list({n for a in plan.actions for n in a.target_nodes if n})),
            "undoable": all(a.undoable for a in plan.actions),
            "side_effects": side_effects,
            "skipped_axes": prepared.skipped_axes,
            "actions": [
                {
                    "description": a.description,
                    "target_nodes": a.target_nodes,
                    "before": a.before_state,
                    "details": a.details,
                }
                for a in plan.actions
            ],
        }

        if needs_approval:
            if approve_callback is None:
                raise SafetyError("操作の実行にはユーザーの承認が必要です（承認UIが未設定です）")
            approved = approve_callback(plan, approval_info)
            if not approved:
                return {
                    "status": "cancelled",
                    "reason": "ユーザーにより承認が拒否されました",
                    "executed": False,
                }

        if all(isinstance(act, CapabilityAction) for act in plan.actions) and capability_runner is not None:
            return self._commit_capabilities(
                plan,
                prepared.snapshot,
                cancelled,
                capability_runner=capability_runner,
                capability_verifier=capability_verifier,
            )

        return self.dispatcher(
            lambda: self._commit(
                plan,
                prepared.snapshot,
                cancelled,
                capability_runner=capability_runner,
                capability_verifier=capability_verifier,
            )
        )

    def _commit_capabilities(self, plan, snapshot, cancelled, *, capability_runner, capability_verifier=None):
        """CapabilityActionはProvider側でMayaメインスレッドへdispatchするため、ワーカースレッドから実行する。"""
        if cancelled():
            return {"status": "cancelled", "reason": "停止要求を受け付けました", "executed": False}
        if not self.dispatcher(lambda: self.verify_drift(plan.actions, snapshot)):
            raise SafetyError("承認後にシーン状態が変更されました。操作を中止し再承認を要求します")
        results = [capability_runner(act) for act in plan.actions]
        try:
            verification_passed, checks = self._verify_actions(plan.actions, capability_verifier=capability_verifier)
        except (RuntimeError, ValueError) as exc:
            verification_passed = False
            checks = [{"passed": False, "reason": f"事後観測に失敗しました: {exc}"}]
        return {
            "status": "success" if verification_passed else "warning",
            "executed": True,
            "risk": plan.risk.value,
            "actions_executed": len(plan.actions),
            "verification_passed": verification_passed,
            "verification_details": checks,
            "results": results,
        }

    def _commit(self, plan, snapshot, cancelled, *, capability_runner=None, capability_verifier=None):
        if cancelled():
            return {"status": "cancelled", "reason": "停止要求を受け付けました", "executed": False}
        if not self.verify_drift(plan.actions, snapshot):
            raise SafetyError("承認後にシーン状態が変更されました。操作を中止し再承認を要求します")
        results = []
        executed_actions = []
        executed_axes = {}
        fully_skipped = snapshot.get("fully_skipped_actions", ())
        with self.transaction("MayaAgentAction_"):
            for index, act in enumerate(plan.actions):
                if index in fully_skipped:
                    continue
                if isinstance(act, TransformAction) and act.local_channels:
                    skipped = snapshot.get("skipped_axes", {}).get(index, {})
                    res = self._execute_local_transform(act, skipped)
                    executed_axes[id(act)] = res["expected"]
                else:
                    res = self._execute_single_action(act, capability_runner=capability_runner)
                executed_actions.append(act)
                results.append(res)

        # 7. 事後検証 (Verification)
        try:
            verification_passed, checks = self._verify_actions(
                executed_actions, capability_verifier=capability_verifier, executed_axes=executed_axes,
            )
        except (RuntimeError, ValueError) as exc:
            verification_passed = False
            checks = [{"passed": False, "reason": f"事後観測に失敗しました: {exc}"}]

        return {
            "status": "success" if verification_passed and not snapshot.get("skipped_axes") else "warning",
            "executed": True,
            "risk": plan.risk.value,
            "actions_executed": len(executed_actions),
            "skipped_axes": PreparedAction(plan, snapshot).skipped_axes,
            "executed_actions": executed_actions,
            "verification_passed": verification_passed,
            "verification_details": checks,
            "results": results,
        }

    def _execute_local_transform(self, action, skipped):
        c = self.cmds
        expected = {}
        for index, channel in enumerate(TRANSFORM_CHANNELS[action.transform_type]):
            neutral = 1.0 if action.transform_type == "scale" else 0.0
            if channel in skipped or (action.relative and action.values[index] == neutral):
                continue
            plug = f"{action.node}.{channel}"
            reason = self.transform_block_reason(c, plug)
            if reason:
                raise SafetyError(f"実行中にTransform属性が編集不可になりました: {plug}（{reason}）")
            value = _transform_expected(action, c.getAttr(plug), index)
            if not math.isfinite(value):
                raise SafetyError(f"Transformの計算結果が有限値の範囲を超えました: {plug}")
            c.setAttr(plug, value)
            expected[channel] = value
        return {"action": "transform", "target": action.node, "type": action.transform_type,
                "expected": expected}

    def _execute_single_action(
        self,
        action: TypedAction,
        *,
        capability_runner: Optional[Callable[[CapabilityAction], Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        if isinstance(action, CapabilityAction):
            if capability_runner is None:
                raise SafetyError(f"Capability実行アダプタが未設定です: {action.capability_name}")
            return capability_runner(action)

        c = self.cmds
        if c is None:
            return {"action": action.action_type, "simulated": True}

        if isinstance(action, SetAttrAction):
            c.setAttr(action.plug, action.value)
            action.after_state[action.plug] = action.value
            return {"action": "set_attribute", "plug": action.plug, "value": action.value}

        elif isinstance(action, TransformAction):
            if not action.node or not c.objExists(action.node):
                raise SafetyError(f"Transform対象が存在しません: {action.node or '未指定'}")
            kwargs = {"relative": action.relative}
            method = getattr(c, action.transform_type)
            method(*action.values, action.node, **kwargs)
            return {"action": "transform", "type": action.transform_type, "values": action.values}

        elif isinstance(action, SelectAction):
            if action.nodes:
                c.select(action.nodes, replace=True)
            else:
                c.select(clear=True)
            return {"action": "select", "nodes": action.nodes}

        elif isinstance(action, CreatePrimitiveAction):
            name = action.name
            if action.kind == "group":
                created = c.group(empty=True, name=name)
            else:
                func_map = {"cube": c.polyCube, "sphere": c.polySphere, "plane": c.polyPlane, "cylinder": c.polyCylinder}
                if action.kind not in func_map:
                    raise SafetyError(f"未対応のプリミティブです: {action.kind}")
                cmd = func_map[action.kind]
                created = cmd(name=name, constructionHistory=False)[0]
            action.after_state["created"] = created
            return {"action": "create_primitive", "kind": action.kind, "created": created}

        elif isinstance(action, ConnectAction):
            c.connectAttr(action.source, action.destination)
            return {"action": "connect", "source": action.source, "destination": action.destination}

        elif isinstance(action, DisconnectAction):
            c.disconnectAttr(action.source, action.destination)
            return {"action": "disconnect", "source": action.source, "destination": action.destination}

        elif isinstance(action, DeleteAction):
            if action.nodes:
                c.delete(action.nodes)
            return {"action": "delete", "nodes": action.nodes}

        raise SafetyError(f"未対応のActionです: {action.action_type}")

    def _verify_actions(
        self,
        actions: Sequence[TypedAction],
        *,
        capability_verifier: Optional[Callable[[CapabilityAction], Dict[str, Any]]] = None,
        executed_axes=None,
    ) -> Tuple[bool, List[Dict[str, Any]]]:
        c = self.cmds
        if c is None and not any(isinstance(act, CapabilityAction) for act in actions):
            return True, []

        checks = []
        all_passed = True
        for act in actions:
            if isinstance(act, CapabilityAction):
                if capability_verifier is not None:
                    res = capability_verifier(act)
                    checks.append(res)
                    if not res.get("passed", False):
                        all_passed = False
                else:
                    checks.append({
                        "capability": act.capability_name,
                        "passed": False,
                        "reason": "事後再観測が未設定です",
                    })
                    all_passed = False
                continue
            if c is None:
                continue
            if isinstance(act, SetAttrAction):
                if c.objExists(act.plug):
                    current_val = c.getAttr(act.plug)
                    expected = act.value
                    passed = (
                        math.isclose(current_val, expected, rel_tol=1e-5, abs_tol=1e-5)
                        if isinstance(current_val, (int, float)) and isinstance(expected, (int, float))
                        else current_val == expected
                    )
                    checks.append({"target": act.plug, "expected": expected, "actual": current_val, "passed": passed})
                    if not passed:
                        all_passed = False
                else:
                    checks.append({"target": act.plug, "passed": False, "error": "Plugが存在しません"})
                    all_passed = False

            elif isinstance(act, CreatePrimitiveAction):
                created = act.after_state.get("created")
                exists = bool(created and c.objExists(created))
                checks.append({"target": created, "created_exists": exists, "passed": exists})
                if not exists:
                    all_passed = False

            elif isinstance(act, ConnectAction):
                connected = bool(c.isConnected(act.source, act.destination))
                checks.append({"source": act.source, "destination": act.destination, "connected": connected, "passed": connected})
                if not connected:
                    all_passed = False

            elif isinstance(act, DisconnectAction):
                connected = bool(c.isConnected(act.source, act.destination))
                checks.append({"source": act.source, "destination": act.destination, "connected": connected, "passed": not connected})
                if connected:
                    all_passed = False

            elif isinstance(act, DeleteAction):
                any_exists = any(c.objExists(n) for n in act.nodes)
                checks.append({"targets": act.nodes, "deleted": not any_exists, "passed": not any_exists})
                if any_exists:
                    all_passed = False

            elif isinstance(act, TransformAction):
                channels = TRANSFORM_CHANNELS[act.transform_type]
                observed = {}
                expected_map = {}
                act_passed = True
                for idx, channel in enumerate(channels):
                    if act.local_channels and channel not in executed_axes[id(act)]:
                        continue
                    plug = act.node + "." + channel
                    actual_val = c.getAttr(plug)
                    observed[channel] = actual_val
                    if act.local_channels:
                        expected_val = executed_axes[id(act)][channel]
                    elif act.relative:
                        before_val = act.before_state.get(plug)
                        if before_val is None:
                            act_passed = False
                            expected_map[channel] = None
                            continue
                        expected_val = _transform_expected(act, float(before_val), idx)
                    else:
                        expected_val = float(act.values[idx])
                    expected_map[channel] = expected_val
                    if not math.isclose(float(actual_val), expected_val, rel_tol=1e-4, abs_tol=1e-4):
                        act_passed = False
                checks.append({
                    "target": act.node,
                    "transform_type": act.transform_type,
                    "expected": expected_map,
                    "actual": observed,
                    "passed": act_passed,
                })
                if not act_passed:
                    all_passed = False

            elif isinstance(act, SelectAction):
                expected = set(c.ls(act.nodes, long=True) or []) if act.nodes else set()
                actual = set(c.ls(selection=True, long=True) or [])
                passed = actual == expected
                checks.append({"expected": sorted(expected), "actual": sorted(actual), "passed": passed})
                all_passed &= passed

        return all_passed, checks
