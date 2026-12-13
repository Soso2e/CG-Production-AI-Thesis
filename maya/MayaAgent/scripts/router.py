"""Small deterministic intent router used before skill/tool discovery."""

from __future__ import annotations

from dataclasses import dataclass
import math
import re
import unicodedata
from typing import Mapping, Optional, Sequence, Tuple


DOMAIN_KEYWORDS = {
    "animation": (
        "animation",
        "anim",
        "curve",
        "key",
        "tangent",
        "motion",
        "jitter",
        "アニメ",
        "カーブ",
        "キー",
        "震え",
        "揺れ",
        "動き",
        "フレーム",
    ),
    "rigging": (
        "rig",
        "joint",
        "control",
        "constraint",
        "skin",
        "deformer",
        "influence",
        "リグ",
        "ジョイント",
        "コントローラ",
        "コンストレイント",
        "スキン",
        "構造",
    ),
    "modeling": (
        "mesh",
        "polygon",
        "triangle",
        "vertex",
        "topology",
        "geometry",
        "poly",
        "メッシュ",
        "ポリゴン",
        "三角",
        "頂点",
        "トポロジ",
        "モデル",
    ),
    "materials": (
        "material",
        "shader",
        "texture",
        "uv",
        "lookdev",
        "マテリアル",
        "シェーダ",
        "テクスチャ",
        "材質",
    ),
    "render": (
        "render",
        "arnold",
        "camera",
        "light",
        "レンダ",
        "カメラ",
        "ライト",
        "照明",
    ),
    "scene": (
        "scene",
        "heavy",
        "slow",
        "performance",
        "unknown",
        "reference",
        "シーン",
        "重い",
        "遅い",
        "原因",
        "問題",
    ),
    "pipeline": (
        "pipeline",
        "publish",
        "reference",
        "パイプライン",
        "参照",
        "パブリッシュ",
    ),
    "asset-validation": (
        "asset",
        "validation",
        "validate",
        "game",
        "unity",
        "unreal",
        "budget",
        "アセット",
        "検証",
        "チェック",
        "ゲーム",
        "問題",
        "制作上",
    ),
    "export": ("export", "fbx", "alembic", "unity", "unreal", "書き出", "出力"),
    "node-graph": (
        "connection",
        "connected",
        "graph",
        "upstream",
        "downstream",
        "node",
        "接続",
        "繋が",
        "繋がって",
        "つなが",
        "つなぎ",
        "ノード",
        "履歴",
    ),
    "lod": ("lod", "reduce", "reduction", "decimate", "軽量化", "削減"),
    "general": (
        "maya",
        "object",
        "selection",
        "what",
        "オブジェクト",
        "選択",
        "何",
        "調べ",
    ),
}


def normalize_text(text: str) -> str:
    return unicodedata.normalize("NFKC", str(text)).casefold()


def tokens(text: str) -> Tuple[str, ...]:
    normalized = normalize_text(text)
    parts = re.findall(r"[a-z0-9_]+|[\u3040-\u30ff\u3400-\u9fff]+", normalized)
    return tuple(parts)


STRONG_ACTION_KEYWORDS = (
    "リセット", "削除", "消して", "消す", "消去", "変えて", "変更して", "修正して",
    "複製して", "整理して", "並べて", "並べる", "作って", "作る", "作成して",
    "つないで", "つなぐ", "接続して", "切断して", "外して", "動かして", "動かす",
    "移動して", "回して", "回転して", "拡大して", "縮小して", "スケールして",
    "リネームして", "名前を変更", "適用して", "実行して",
    "delete", "reset", "rename", "duplicate", "create", "disconnect", "apply", "execute",
)

AMBIGUOUS_ACTION_KEYWORDS = (
    "複製", "修正", "整理", "作成", "接続", "切断", "変更", "移動", "回転", "拡大", "縮小", "スケール",
    "set", "move", "rotate", "scale", "connect", "clean", "fix", "run",
)

QUESTION_CUES = (
    "?", "？", "教えて", "調べて", "確認", "見せて", "一覧", "いくつ", "何個",
    "値は", "値を", "状態", "どうなって", "ありますか", "あるか", "ですか", "ますか",
    "されている", "されてる", "つながって", "繋がって", "何", "どの", "どこ",
    "what", "which", "how ", "list ", "show ", "check ", "inspect ", "where ",
)

ACTION_KEYWORDS = STRONG_ACTION_KEYWORDS + AMBIGUOUS_ACTION_KEYWORDS


@dataclass(frozen=True)
class Route:
    """Narrow intent result; it does not answer the user request."""

    primary: str
    domains: Sequence[str]
    scores: Mapping[str, int]
    is_action: bool = False


class IntentRouter:
    """Keyword router chosen for transparent, offline MVP behavior."""

    def __init__(self, keywords: Optional[Mapping[str, Sequence[str]]] = None):
        self.keywords = dict(keywords or DOMAIN_KEYWORDS)

    def route(self, request_text: str, limit: int = 3) -> Route:
        text = normalize_text(request_text)
        request_tokens = set(tokens(text))
        scores = {}
        for domain, words in self.keywords.items():
            score = 0
            for word in words:
                normalized = normalize_text(word)
                if normalized in request_tokens:
                    score += 3
                elif len(normalized) >= 2 and normalized in text:
                    score += 2
            scores[domain] = score
        ranked = sorted(scores, key=lambda name: (-scores[name], name))
        selected = [name for name in ranked if scores[name] > 0][: max(1, int(limit))]
        if not selected:
            selected = ["general"]
        elif "general" not in selected and len(selected) < max(1, int(limit)):
            selected.append("general")

        # アクション（変更・操作）意図の判定
        def _matches_any(words: Sequence[str]) -> bool:
            for kw in words:
                normalized_kw = normalize_text(kw)
                if normalized_kw in request_tokens or (len(normalized_kw) >= 2 and normalized_kw in text):
                    return True
                if len(normalized_kw) == 1 and normalized_kw in text:
                    return True
            return False

        is_question = _matches_any(QUESTION_CUES)
        is_action = _matches_any(STRONG_ACTION_KEYWORDS) or (
            not is_question and _matches_any(AMBIGUOUS_ACTION_KEYWORDS)
        )

        return Route(primary=selected[0], domains=tuple(selected), scores=scores, is_action=is_action)


MESH_METRICS_KEYWORDS = (
    "ポリゴン数",
    "ポリ数",
    "頂点数",
    "フェース数",
    "フェイス数",
    "三角数",
    "トライアングル数",
    "何ポリ",
    "polycount",
    "poly count",
    "polygon count",
    "triangle count",
    "vertex count",
    "face count",
    "tris",
)

MESH_METRICS_BROAD_TERMS = (
    "ポリゴン",
    "頂点",
    "フェース",
    "フェイス",
    "三角",
    "polygon",
    "triangle",
    "vertex",
    "vertices",
    "face",
)

VALIDATION_INTENT_KEYWORDS = (
    "チェック",
    "検証",
    "検査",
    "問題",
    "ゲーム",
    "game",
    "アセット",
    "asset",
    "全体",
    "トポロジ",
    "topology",
    "不良",
    "エラー",
    "validate",
    "validation",
    "ngon",
    "nゴン",
    "非マニフォールド",
    "ノンマニフォールド",
    "ラミナ",
    "オープンエッジ",
    "ゼロ面積",
    "ゼロ長",
    "t字",
    "ポール",
)


def is_mesh_metrics_query(request_text: str) -> bool:
    """Return True when the request asks only for lightweight mesh counts/stats."""
    text = normalize_text(request_text)
    if any(normalize_text(kw) in text for kw in VALIDATION_INTENT_KEYWORDS):
        return False
    if any(normalize_text(kw) in text for kw in MESH_METRICS_KEYWORDS):
        return True
    if any(normalize_text(kw) in text for kw in MESH_METRICS_BROAD_TERMS):
        if any(cue in text for cue in ("いくつ", "何個", "数は", "数を", "数?", "数？", "count", "how many", "は?", "は？")):
            return True
    return False


def select_capabilities_for_route(
    route: Route,
    available_capabilities: Sequence[str],
    request_text: str = "",
) -> Tuple[str, ...]:
    """Routeの分類結果に基づいて、実行すべきCapabilityのリストを動的に決定する。"""
    available = set(available_capabilities)
    selected = []

    # 「ポリゴン数は？」「頂点数教えて」等の軽量計測質問では重いasset.validateを避ける
    if request_text and is_mesh_metrics_query(request_text) and "lod.analyze" in available:
        return ("lod.analyze",)

    # ドメインごとの優先Capabilityマッピング
    domain_capability_map = {
        "asset-validation": "asset.validate",
        "modeling": "asset.validate",
        "lod": "lod.analyze",
    }

    # 一般的な調査の場合は汎用inspect
    for domain in route.domains:
        cap = domain_capability_map.get(domain)
        if cap and cap in available and cap not in selected:
            selected.append(cap)

    # 特定の専門Capabilityが選ばれなかった場合、またはscene/general関連ドメインでscene.inspectが利用可能な場合
    if not selected:
        if "asset.validate" in available and "lod.analyze" in available:
            # 汎用チェックの場合は両方を候補にする
            selected.extend(["asset.validate", "lod.analyze"])
        elif "scene.inspect" in available:
            selected.append("scene.inspect")

    # 追加調査用としてscene.inspectが利用可能なら補助的に含める
    if "scene.inspect" in available and "scene.inspect" not in selected:
        if any(d in route.domains for d in ("scene", "node-graph", "rigging", "animation", "general")):
            selected.append("scene.inspect")

    return tuple(selected)


def match_declared_capabilities(
    route: Route,
    request_text: str,
    candidates: Sequence[str],
    catalog: Mapping[str, Mapping],
) -> Tuple[str, ...]:
    """各ツールが宣言したdomains/keywordsだけで候補を順位付けする。

    Host側にツール名の対応表を持たないため、ツールを追加してもこの関数は変更不要。
    一致しないCapabilityは選ばれない（「全部実行」へfallbackしない）。
    """
    text = normalize_text(request_text)
    request_tokens = set(tokens(text))
    domains = {name for name in route.domains if name != "general" and route.scores.get(name, 0) > 0}
    scored = []
    for name in candidates:
        card = catalog.get(name)
        if not card or not card.get("routable"):
            continue
        score = len(domains & set(card.get("domains", ())))
        for word in card.get("keywords", ()):
            normalized = normalize_text(word)
            if normalized in request_tokens:
                score += 3
            elif len(normalized) >= 2 and normalized in text:
                score += 2
        if score > 0:
            scored.append((-score, name))
    return tuple(name for _, name in sorted(scored))


# 旧版の製品はrouting hintを持たないため、Hostが既定値を補う。hintは選択の材料であり権限ではない。
DEFAULT_AGENT = {
    "asset.validate": {
        "domains": ["asset-validation", "modeling"],
        "arguments": {"scope": "selection", "targets": "$targets"},
    },
    "lod.analyze": {"domains": ["lod"]},
    "lod.generate": {
        "keywords": ["lod生成", "lodを生成", "lodを作", "lod作成", "generate lod"],
        "when_to_use": "LODメッシュを実際に生成したいとき",
        "verify_with": "lod.analyze",
    },
}


def arguments_for(catalog, name, targets):
    card = catalog.get(name)
    template = card["arguments"] if card else DEFAULT_AGENT.get(name, {}).get("arguments", {"targets": "$targets"})
    return bind_arguments(template, targets)


def bind_arguments(template, targets):
    """`$targets` / `$first_target`だけを置換する。値はCore PolicyがSchema検証する。"""
    def bind(value):
        if value == "$targets":
            return list(targets)
        if value == "$first_target":
            if not targets:
                raise ValueError("target required")
            return targets[0]
        if isinstance(value, dict):
            return {k: bind(v) for k, v in value.items()}
        if isinstance(value, list):
            return [bind(v) for v in value]
        return value

    return bind(dict(template))


def _search_terms(text: str) -> frozenset:
    """英数字の単語と、日本語の文字2-gram。ひらがなだけの2-gramは助詞等のノイズなので捨てる。"""
    normalized = normalize_text(text)
    found = {word for word in re.findall(r"[a-z0-9_]{2,}", normalized)}
    for run in re.findall(r"[\u3040-\u30ff\u3400-\u9fff]+", normalized):
        for index in range(len(run) - 1):
            gram = run[index : index + 2]
            if not re.fullmatch(r"[\u3040-\u309f]+", gram):
                found.add(gram)
    return frozenset(found)


def rank_local(
    request_text: str,
    candidates: Sequence[str],
    catalog: Mapping[str, Mapping],
    limit: int = 5,
) -> Tuple[str, ...]:
    """ツール検索をローカルで行い、AIへ見せる候補を上位数件に絞る。

    外部送信もモデルも使わない語彙一致（珍しい語ほど重い）。一致ゼロの候補は返さない。
    """
    query = _search_terms(request_text)
    documents = {}
    for name in candidates:
        card = catalog.get(name)
        if not card:
            continue
        text = " ".join([
            name.replace(".", " ").replace("_", " "),
            card.get("description", ""),
            card.get("when_to_use", ""),
            " ".join(card.get("keywords", ())),
            " ".join(card.get("domains", ())),
            card.get("guide", ""),
        ])
        documents[name] = _search_terms(text)
    if not query or not documents:
        return ()
    frequency = {}
    for doc_terms in documents.values():
        for term in doc_terms & query:
            frequency[term] = frequency.get(term, 0) + 1
    total = len(documents)
    scored = []
    for name, doc_terms in documents.items():
        score = sum(math.log(1.0 + total / frequency[term]) for term in doc_terms & query)
        if score > 0:
            scored.append((-score, name))
    return tuple(name for _, name in sorted(scored)[: max(0, int(limit))])

