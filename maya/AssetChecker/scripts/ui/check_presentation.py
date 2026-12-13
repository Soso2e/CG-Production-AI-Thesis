"""User-facing descriptions shared by both safe generation paths."""
from __future__ import annotations

import re
from ui.qt_compat import QtWidgets
from framework.contracts import ValidationState


def disclosure(layout, title, widgets):
    button = QtWidgets.QToolButton()
    button.setAutoRaise(True)
    button.setText("▶ " + title)
    button.setCheckable(True)
    panel = QtWidgets.QWidget()
    content = QtWidgets.QVBoxLayout(panel)
    content.setContentsMargins(6, 4, 6, 4)
    content.setSpacing(6)
    for widget in widgets:
        content.addWidget(widget)
    panel.hide()
    def toggle(checked):
        panel.setVisible(checked)
        button.setText(("▼ " if checked else "▶ ") + title)
    button.toggled.connect(toggle)
    layout.addWidget(button)
    layout.addWidget(panel)
    return button


def needs_python(request):
    # A hint only: the declarative agent remains authoritative about schema support.
    return bool(re.search(
        r"LOD|集計|合計|平均|割合|比率|複数条件|かつ|または|両方|同じ親|階層.*(間|内)|"
        r"aggregate|average|ratio|\band\b|\bor\b", request, re.IGNORECASE))


def target_text(kind):
    return {"mesh_shape": "メッシュ", "mesh_transform": "メッシュのオブジェクト",
            "transform": "オブジェクト", "joint": "ジョイント", "node": "ノード"}.get(kind, kind)


def condition_text(condition):
    metric = {"triangle_count": "三角形数", "vertex_count": "頂点数", "face_count": "面数",
              "uv_set_count": "UVセット数", "material_count": "マテリアル数",
              "mesh_shape_count": "メッシュ数", "child_count": "子オブジェクト数",
              "translate_nonzero": "移動値がゼロ以外", "rotate_nonzero": "回転値がゼロ以外",
              "scale_not_one": "スケールが1以外", "shear_nonzero": "シアーがゼロ以外",
              "node_name": "名前", "node_type": "種類"}
    kind = condition.get("type")
    if kind in {"metric_compare", "count_compare", "attribute_compare"}:
        subject = condition.get("attribute") or metric.get(condition.get("metric"), condition.get("metric", "値"))
        operator = {">": "が次の値を超える", ">=": "が次の値以上", "<": "が次の値未満",
                    "<=": "が次の値以下", "==": "が次の値と等しい", "!=": "が次の値と異なる",
                    "contains": "に次の文字を含む", "not_contains": "に次の文字を含まない",
                    "matches_regex": "が次の名前パターンに一致する"}.get(condition.get("operator"), "")
        return f"{subject}{operator}: {condition.get('value')}"
    expected = condition.get("expected", False)
    if kind == "name_matches":
        return f"名前がパターン「{condition['pattern']}」に{'一致する' if expected else '一致しない'}"
    subject = {"attribute_exists": f"属性「{condition.get('attribute', '')}」",
               "file_exists": f"属性「{condition.get('attribute', '')}」が参照するファイル",
               "connection_exists": f"接続先（{condition.get('node_type') or 'すべての種類'}）",
               "child_type_exists": f"子オブジェクト（{condition.get('child_type', '')}）"}.get(kind)
    return f"{subject}が{'存在する' if expected else '存在しない'}" if subject else "-"


def result_text(result, prefix="テスト完了", count=None):
    if result.state == ValidationState.ERROR:
        return "チェックの実行に失敗しました。保存できません: " + result.message
    count = len(result.details) if count is None else count
    return f"{prefix}：{count}件の問題を検出 / {result.message}"
