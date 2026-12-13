"""MayaAgent 作業モード用の型付きAction定義とRisk判定モジュール。"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Sequence, Tuple


class RiskLevel(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


@dataclass
class TypedAction:
    """単一のMaya操作を表す基本クラス。"""
    action_type: str
    target_nodes: List[str]
    description: str
    undoable: bool = True
    details: Dict[str, Any] = field(default_factory=dict)
    before_state: Dict[str, Any] = field(default_factory=dict)
    after_state: Dict[str, Any] = field(default_factory=dict)
    side_effects: List[str] = field(default_factory=list)


@dataclass
class SetAttrAction(TypedAction):
    plug: str = ""
    value: Any = None
    expected: Optional[Any] = None

    def __init__(self, plug: str, value: Any, expected: Optional[Any] = None, **kwargs):
        node = plug.split(".")[0] if "." in plug else plug
        super().__init__(
            action_type="set_attribute",
            target_nodes=[node],
            description=f"属性変更: {plug} = {value}",
            undoable=True,
            details={"plug": plug, "value": value, "expected": expected},
            **kwargs,
        )
        self.plug = plug
        self.value = value
        self.expected = expected


@dataclass
class TransformAction(TypedAction):
    node: str = ""
    transform_type: str = "move"  # move, rotate, scale
    values: Tuple[float, ...] = (0.0, 0.0, 0.0)
    relative: bool = False
    local_channels: bool = False

    def __init__(self, node: str, transform_type: str, values: Sequence[float], relative: bool = False,
                 *, local_channels: bool = False, **kwargs):
        super().__init__(
            action_type="transform",
            target_nodes=[node],
            description=f"Transform ({transform_type}): {node} -> {values} (relative={relative})",
            undoable=True,
            details={"node": node, "transform_type": transform_type, "values": list(values),
                     "relative": relative, "local_channels": local_channels},
            **kwargs,
        )
        self.node = node
        self.transform_type = transform_type
        self.values = tuple(values)
        self.relative = relative
        self.local_channels = local_channels


@dataclass
class SelectAction(TypedAction):
    nodes: List[str] = field(default_factory=list)

    def __init__(self, nodes: Sequence[str], **kwargs):
        super().__init__(
            action_type="select",
            target_nodes=list(nodes),
            description=f"オブジェクト選択: {len(nodes)} 件",
            undoable=True,
            details={"nodes": list(nodes)},
            **kwargs,
        )
        self.nodes = list(nodes)


@dataclass
class CreatePrimitiveAction(TypedAction):
    kind: str = "cube"  # cube, sphere, plane, cylinder, group
    name: str = ""

    def __init__(self, kind: str, name: str, **kwargs):
        super().__init__(
            action_type="create_primitive",
            target_nodes=[name],
            description=f"プリミティブ作成: {kind} ({name})",
            undoable=True,
            details={"kind": kind, "name": name},
            side_effects=[f"ノード {name} が新規作成されます"],
            **kwargs,
        )
        self.kind = kind
        self.name = name


@dataclass
class ConnectAction(TypedAction):
    source: str = ""
    destination: str = ""

    def __init__(self, source: str, destination: str, **kwargs):
        src_node = source.split(".")[0] if "." in source else source
        dst_node = destination.split(".")[0] if "." in destination else destination
        super().__init__(
            action_type="connect",
            target_nodes=[src_node, dst_node],
            description=f"接続: {source} -> {destination}",
            undoable=True,
            details={"source": source, "destination": destination},
            side_effects=[f"{destination} の入力接続が変更されます"],
            **kwargs,
        )
        self.source = source
        self.destination = destination


@dataclass
class DisconnectAction(TypedAction):
    source: str = ""
    destination: str = ""

    def __init__(self, source: str, destination: str, **kwargs):
        src_node = source.split(".")[0] if "." in source else source
        dst_node = destination.split(".")[0] if "." in destination else destination
        super().__init__(
            action_type="disconnect",
            target_nodes=[src_node, dst_node],
            description=f"切断: {source} -x- {destination}",
            undoable=True,
            details={"source": source, "destination": destination},
            side_effects=[f"{destination} の入力接続が解除されます"],
            **kwargs,
        )
        self.source = source
        self.destination = destination


@dataclass
class DeleteAction(TypedAction):
    nodes: List[str] = field(default_factory=list)

    def __init__(self, nodes: Sequence[str], **kwargs):
        super().__init__(
            action_type="delete",
            target_nodes=list(nodes),
            description=f"ノード削除: {list(nodes)}",
            undoable=True,
            details={"nodes": list(nodes)},
            side_effects=["対象ノードおよびその依存関係が削除されます"],
            **kwargs,
        )
        self.nodes = list(nodes)


@dataclass
class CapabilityAction(TypedAction):
    """登録済み外部/自作ツールの書き込みCapabilityを実行するAction。"""
    capability_name: str = ""
    arguments: Dict[str, Any] = field(default_factory=dict)
    risk_level: str = "safe_write"
    verify_with: str = ""
    product: str = ""

    def __init__(
        self,
        capability_name: str,
        arguments: Dict[str, Any],
        *,
        risk_level: str = "safe_write",
        verify_with: str = "",
        product: str = "",
        undoable: bool = True,
        description: str = "",
        **kwargs,
    ):
        raw_targets = arguments.get("targets")
        target_nodes = [str(t) for t in raw_targets] if isinstance(raw_targets, list) else []
        desc = description or f"ツール実行: {capability_name} ({product or 'external'})"
        side_effects = [f"登録ツール {capability_name} を実行します"]
        if risk_level == "destructive_write":
            side_effects.append("破壊的変更を伴う可能性があります")
        super().__init__(
            action_type="capability",
            target_nodes=target_nodes,
            description=desc,
            undoable=bool(undoable),
            details={"capability": capability_name, "arguments": arguments, "verify_with": verify_with},
            side_effects=side_effects,
            **kwargs,
        )
        self.capability_name = capability_name
        self.arguments = dict(arguments)
        self.risk_level = risk_level
        self.verify_with = verify_with
        self.product = product


@dataclass
class ActionPlan:
    """一連の実行計画。"""
    goal: str
    actions: List[TypedAction] = field(default_factory=list)
    risk: RiskLevel = RiskLevel.MEDIUM
    requires_approval: bool = True
    explanation: str = ""
    postconditions: List[Dict[str, Any]] = field(default_factory=list)


class ActionClassifier:
    """ホスト側で操作のRiskと承認要否を決定する分類器。"""

    MAX_LOW_NODES = 5
    MAX_MEDIUM_NODES = 20

    @classmethod
    def classify_action(cls, action: TypedAction) -> RiskLevel:
        # Delete操作はHIGH
        if action.action_type == "delete":
            return RiskLevel.HIGH

        # 構造変更（connect/disconnect, create_primitive）はMEDIUM以上
        if action.action_type in ("connect", "disconnect", "create_primitive"):
            return RiskLevel.MEDIUM

        # 選択操作は対象が少なければLOW
        if action.action_type == "select":
            return RiskLevel.LOW if len(action.target_nodes) <= cls.MAX_LOW_NODES else RiskLevel.MEDIUM

        # 単純Transform操作
        if action.action_type == "transform":
            return RiskLevel.LOW if len(action.target_nodes) <= cls.MAX_LOW_NODES else RiskLevel.MEDIUM

        # 単純属性変更
        if action.action_type == "set_attribute":
            # ロックや接続の可能性、あるいは特定のリグ構造に関わる属性かをホストで検証する前提
            return RiskLevel.LOW if len(action.target_nodes) <= cls.MAX_LOW_NODES else RiskLevel.MEDIUM

        # 登録済みCapability
        if isinstance(action, CapabilityAction):
            if action.risk_level == "destructive_write":
                return RiskLevel.HIGH
            return RiskLevel.MEDIUM

        # 判定不能・未対応操作はHIGH（Fail-closed）
        return RiskLevel.HIGH

    @classmethod
    def classify_plan(cls, actions: Sequence[TypedAction]) -> Tuple[RiskLevel, List[str]]:
        """計画全体のリスクと副作用を判定。"""
        if not actions:
            return RiskLevel.LOW, []

        all_nodes = set()
        for act in actions:
            all_nodes.update(act.target_nodes)

        total_nodes = len(all_nodes)
        side_effects = []
        for act in actions:
            side_effects.extend(act.side_effects)

        # いずれかのアクションがHIGHなら全体もHIGH
        # 変更ノード数が20件を超える大量変更はHIGH
        if total_nodes > cls.MAX_MEDIUM_NODES:
            return RiskLevel.HIGH, side_effects + [f"変更対象ノードが{total_nodes}件と大量です"]
        if len(actions) > cls.MAX_MEDIUM_NODES:
            return RiskLevel.HIGH, side_effects + [f"操作が{len(actions)}件と大量です"]

        individual_risks = [cls.classify_action(act) for act in actions]
        if RiskLevel.HIGH in individual_risks:
            return RiskLevel.HIGH, side_effects

        # 変更ノード数が5件を超えるか、いずれかがMEDIUMならMEDIUM
        if total_nodes > cls.MAX_LOW_NODES or RiskLevel.MEDIUM in individual_risks or len(actions) > 5:
            return RiskLevel.MEDIUM, side_effects

        return RiskLevel.LOW, side_effects
