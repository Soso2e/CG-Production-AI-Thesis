# -*- coding: utf-8 -*-
"""ヒューマノイド・テンプレート: 関節自動推定 → ボーン結合 → 連続的な重要度カーブ (純粋 Python).

T/A ポーズのヒューマノイドメッシュから比率ヒューリスティックで関節を推定し、
各フェースを最寄りボーン (左右ゲート付き) に結合して、パーツ単位の階段状ではなく
ボーン上の位置 ``t`` に応じて連続的に変化するチャンネルを返す。

座標規約 (``part_render.world_frame`` と同じ):
    axes = [up, lateral, front]。キャラクターは ``front`` (Y-up なら +Z) を向く。
    ``lateral`` (Y-up なら +X) の正側をキャラクターの **left** とする
    (Maya で +Z を向いたキャラの左手は +X)。 ``l_*`` は +lateral、 ``r_*`` は -lateral。
Maya / numpy 非依存。
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .part_render import world_frame
from .presets import CHANNELS

Vec = Tuple[float, float, float]

JOINT_NAMES = (
    "head_top", "neck", "chest", "pelvis",
    "l_shoulder", "r_shoulder", "l_elbow", "r_elbow", "l_wrist", "r_wrist",
    "l_hand_tip", "r_hand_tip",
    "l_hip", "r_hip", "l_knee", "r_knee", "l_ankle", "r_ankle", "l_toe", "r_toe",
)

# landmarks.HUMANOID_PRESETS の key → 関節名 (左右付きは l_/r_ に展開)
_PIN_ALIASES = {
    "head": "head_top", "torso": "chest",
    "left_hand": "l_hand_tip", "right_hand": "r_hand_tip",
    "left_foot": "l_toe", "right_foot": "r_toe",
    "left_elbow": "l_elbow", "right_elbow": "r_elbow",
    "left_knee": "l_knee", "right_knee": "r_knee",
    "left_shoulder": "l_shoulder", "right_shoulder": "r_shoulder",
    "left_wrist": "l_wrist", "right_wrist": "r_wrist",
    "left_hip": "l_hip", "right_hip": "r_hip",
    "left_ankle": "l_ankle", "right_ankle": "r_ankle",
    "left_toe": "l_toe", "right_toe": "r_toe",
}

# --- small vector helpers -------------------------------------------------


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _mul(a, s):
    return (a[0] * s, a[1] * s, a[2] * s)


def _lerp(a, b, t):
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)


def _len(a):
    return math.sqrt(_dot(a, a))


def _mean(points):
    n = float(len(points)) or 1.0
    return (sum(p[0] for p in points) / n, sum(p[1] for p in points) / n, sum(p[2] for p in points) / n)


def _percentile(values, q):
    if not values:
        return 0.0
    ordered = sorted(values)
    pos = max(0.0, min(1.0, q)) * (len(ordered) - 1)
    lo = int(math.floor(pos))
    hi = min(len(ordered) - 1, lo + 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo)


def _axes(vertices, up_axis):
    frame = world_frame(vertices, up_axis)
    up, lateral, front = [tuple(a) for a in frame["axes"]]
    return up, lateral, front


def _to_local(p, axes) -> Vec:
    return (_dot(p, axes[0]), _dot(p, axes[1]), _dot(p, axes[2]))


def _from_local(q, axes) -> Vec:
    return (axes[0][0] * q[0] + axes[1][0] * q[1] + axes[2][0] * q[2],
            axes[0][1] * q[0] + axes[1][1] * q[1] + axes[2][1] * q[2],
            axes[0][2] * q[0] + axes[1][2] * q[1] + axes[2][2] * q[2])


def _face_centroid(vertices, face):
    n = float(len(face)) or 1.0
    return (sum(vertices[i][0] for i in face) / n, sum(vertices[i][1] for i in face) / n,
            sum(vertices[i][2] for i in face) / n)


# --- A1. joint estimation -------------------------------------------------


def _refine(point: Vec, direction: Vec, local: Sequence[Vec], slab: float, radius: float) -> Vec:
    """``point`` をボーン軸に直交する断面の頂点平均へ寄せる (局所座標)。"""
    norm = _len(direction)
    if norm < 1e-12:
        return point
    d = _mul(direction, 1.0 / norm)
    acc = [0.0, 0.0, 0.0]
    count = 0
    for v in local:
        rel = _sub(v, point)
        s = _dot(rel, d)
        if abs(s) > slab:
            continue
        perp = _sub(rel, _mul(d, s))
        if _len(perp) > radius:
            continue
        acc[0] += perp[0]
        acc[1] += perp[1]
        acc[2] += perp[2]
        count += 1
    if not count:
        return point
    return (point[0] + acc[0] / count, point[1] + acc[1] / count, point[2] + acc[2] / count)


def _not_humanoid(reason: str) -> Dict[str, Any]:
    return {"joints": {}, "confidence": 0.0, "source": {}, "is_humanoid": False, "reason": reason}


def estimate_joints(vertices, polygons, up_axis=(0.0, 1.0, 0.0), pins=None) -> Dict[str, Any]:
    """T/A ポーズのヒューマノイドから関節を推定する.

    Args:
        vertices: ワールド頂点 ``[(x, y, z), ...]``。
        polygons: 頂点インデックス列のリスト (フェース index = polygon index)。
        up_axis: ワールド Up。
        pins: ``face_id`` と ``key`` を持つランドマーク辞書のリスト (``landmarks.HUMANOID_PRESETS`` の key,
            もしくは ``JOINT_NAMES`` の名前)。該当関節をフェース重心で上書きする。

    Returns:
        ``{"joints": {name: (x,y,z)}, "confidence": 0..1, "source": {name: "auto"|"pin"},
        "is_humanoid": bool, "reason": str}``。ヒューマノイドと判定できない場合 ``joints`` は空。
    """
    verts = [tuple(float(c) for c in v[:3]) for v in vertices]
    if len(verts) < 20 or not polygons:
        return _not_humanoid("too few vertices")
    axes = _axes(verts, up_axis)
    local = [_to_local(v, axes) for v in verts]
    h0 = min(p[0] for p in local)
    h1 = max(p[0] for p in local)
    l0 = min(p[1] for p in local)
    l1 = max(p[1] for p in local)
    height = h1 - h0
    width = l1 - l0
    if height < 1e-9 or width < 1e-9:
        return _not_humanoid("degenerate bbox")
    if not 0.35 <= width / height <= 2.2:
        return _not_humanoid("bbox aspect %.2f" % (width / height))
    cl = 0.5 * (l0 + l1)

    # ---- 股の高さ: 下から見て最初に中央付近に頂点が連続する高さ ----
    bin_h = 0.02 * height
    nbins = int(0.62 / 0.02)
    gap = 0.02 * height
    counts = [0] * (nbins + 2)
    for h, l, _f in local:
        b = int((h - h0) / bin_h)
        if 0 <= b < len(counts) and abs(l - cl) < gap:
            counts[b] += 1
    crotch_bin = None
    for i in range(nbins):
        if counts[i] > 0 and sum(counts[i + 1:i + 4]) > 0:
            crotch_bin = i
            break
    if crotch_bin is None:
        return _not_humanoid("no leg split")
    hc = h0 + crotch_bin * bin_h
    if not 0.2 * height <= hc - h0 <= 0.62 * height:
        return _not_humanoid("crotch height %.2f" % ((hc - h0) / height))
    left_leg = [p for p in local if p[0] < hc - 0.03 * height and p[1] - cl > gap]
    right_leg = [p for p in local if p[0] < hc - 0.03 * height and cl - p[1] > gap]
    if len(left_leg) < 4 or len(right_leg) < 4:
        return _not_humanoid("legs missing")

    # ---- 手先: 左右の横方向最端 ----
    tips = {}
    for side, sign in (("l", 1.0), ("r", -1.0)):
        ext = max(sign * (p[1] - cl) for p in local)
        if ext < 0.28 * height:
            return _not_humanoid("arms not extended")
        cluster = [p for p in local if sign * (p[1] - cl) >= ext - 0.02 * height]
        tip = _mean(cluster)
        if not h0 + 0.4 * height <= tip[0] <= h1 - 0.03 * height:
            return _not_humanoid("hand height %.2f" % ((tip[0] - h0) / height))
        tips[side] = tip

    # ---- 胴体半幅 ----
    extents = []
    nb = int(0.33 / 0.03) + 1
    per_bin = [[] for _ in range(nb + 1)]
    for h, l, _f in local:
        r = (h - h0) / height
        if 0.47 <= r < 0.80:
            per_bin[int((r - 0.47) / 0.03)].append(abs(l - cl))
    for ext_list in per_bin:
        if ext_list:
            extents.append(max(ext_list))
    # 腕が混ざった帯 (幅が最小の 1.35 倍超) を除いてから上位寄りの値を採る
    floor = min(extents) if extents else 0.04 * height
    usable = [e for e in extents if e <= 1.35 * floor] or [floor]
    tw = max(_percentile(usable, 0.7), 0.04 * height)

    joints_l: Dict[str, Vec] = {}
    # ---- 腕 ----
    for side, sign in (("l", 1.0), ("r", -1.0)):
        slab = [p for p in local if p[0] > h0 + 0.45 * height
                and 1.15 * tw <= sign * (p[1] - cl) <= 1.6 * tw]
        tip = tips[side]
        if slab:
            hs = sum(p[0] for p in slab) / len(slab)
            fs = sum(p[2] for p in slab) / len(slab)
        else:
            hs, fs = tip[0], tip[2]
        shoulder = (hs, cl + sign * 0.9 * tw, fs)
        direction = _sub(tip, shoulder)
        elbow = _refine(_lerp(shoulder, tip, 0.47), direction, local, 0.03 * height, 0.08 * height)
        wrist = _refine(_lerp(shoulder, tip, 0.88), direction, local, 0.03 * height, 0.08 * height)
        joints_l[side + "_shoulder"] = shoulder
        joints_l[side + "_elbow"] = elbow
        joints_l[side + "_wrist"] = wrist
        joints_l[side + "_hand_tip"] = tip

    # ---- 脚 ----
    hip_h = hc + 0.06 * height
    for side, sign in (("l", 1.0), ("r", -1.0)):
        side_pts = [p for p in local if sign * (p[1] - cl) > gap]
        thigh = [p for p in side_pts if hc - 0.12 * height <= p[0] <= hc]
        shin = [p for p in side_pts if h0 + 0.09 * height <= p[0] <= h0 + 0.18 * height]
        foot = [p for p in side_pts if p[0] <= h0 + 0.06 * height]
        t_mean = _mean(thigh or side_pts)
        s_mean = _mean(shin or thigh or side_pts)
        hip = (hip_h, t_mean[1], t_mean[2])
        ankle = (h0 + 0.055 * height, s_mean[1], s_mean[2])
        if foot:
            fmax = max(p[2] for p in foot)
            tip_pts = [p for p in foot if p[2] >= fmax - 0.03 * height]
            toe_m = _mean(tip_pts)
            toe = (h0 + 0.02 * height if toe_m[0] > h0 + 0.04 * height else toe_m[0], toe_m[1], fmax)
        else:
            toe = (h0 + 0.02 * height, ankle[1], ankle[2])
        knee = _refine(_lerp(hip, ankle, 0.5), _sub(ankle, hip), local, 0.03 * height, 0.1 * height)
        joints_l[side + "_hip"] = hip
        joints_l[side + "_knee"] = knee
        joints_l[side + "_ankle"] = ankle
        joints_l[side + "_toe"] = toe

    # ---- 体幹・頭 ----
    top_pts = [p for p in local if p[0] >= h1 - 0.04 * height]
    top_m = _mean(top_pts)
    head_top = (h1, top_m[1], top_m[2])
    shoulder_h = 0.5 * (joints_l["l_shoulder"][0] + joints_l["r_shoulder"][0])
    neck_h = max(h1 - 0.16 * height, shoulder_h + 0.01 * height)
    neck_h = min(neck_h, h1 - 0.08 * height)
    pelvis_h = hc + 0.08 * height

    def center_f(h_lo, h_hi, half):
        pts = [p for p in local if h_lo <= p[0] <= h_hi and abs(p[1] - cl) <= half]
        return sum(p[2] for p in pts) / len(pts) if pts else top_m[2]

    pelvis = (pelvis_h, cl, center_f(pelvis_h - 0.04 * height, pelvis_h + 0.04 * height, tw))
    neck = (neck_h, cl, center_f(neck_h - 0.03 * height, neck_h + 0.03 * height, 0.5 * tw))
    chest_h = pelvis_h + 0.62 * (neck_h - pelvis_h)
    chest = (chest_h, cl, center_f(chest_h - 0.04 * height, chest_h + 0.04 * height, tw))
    joints_l["head_top"] = head_top
    joints_l["neck"] = neck
    joints_l["chest"] = chest
    joints_l["pelvis"] = pelvis

    joints = {name: _from_local(joints_l[name], axes) for name in JOINT_NAMES}
    source = {name: "auto" for name in JOINT_NAMES}

    # ---- 信頼度: 左右対称性 ----
    hand_diff = abs(tips["l"][0] - tips["r"][0]) / height
    leg_l = abs(joints_l["l_hip"][1] - cl)
    leg_r = abs(joints_l["r_hip"][1] - cl)
    leg_diff = abs(leg_l - leg_r) / max(leg_l, leg_r, 1e-9)
    span_diff = abs(abs(tips["l"][1] - cl) - abs(tips["r"][1] - cl)) / width
    confidence = max(0.0, min(1.0, 1.0 - 4.0 * hand_diff - 0.5 * leg_diff - 2.0 * span_diff))

    result = {"joints": joints, "confidence": confidence, "source": source, "is_humanoid": True, "reason": "ok"}
    if pins:
        _apply_pins(result, verts, polygons, pins)
    return result


def _apply_pins(result: Dict[str, Any], vertices, polygons, pins) -> None:
    joints = result["joints"]
    source = result["source"]
    pinned = set()
    for pin in pins:
        if not isinstance(pin, Mapping):
            continue
        key = str(pin.get("key", ""))
        name = key if key in JOINT_NAMES else _PIN_ALIASES.get(key)
        try:
            face_id = int(pin.get("face_id", -1))
        except (TypeError, ValueError):
            continue
        if not name or not 0 <= face_id < len(polygons):
            continue
        point = _face_centroid(vertices, polygons[face_id])
        if name == "head_top":  # 頭ピンは頭の中心とみなし、半頭高ぶん上へ
            neck = joints["neck"]
            top = joints["head_top"]
            half = 0.5 * _len(_sub(top, neck)) * 0.55
            axis = _sub(top, neck)
            norm = _len(axis) or 1.0
            point = _add(point, _mul(axis, half / norm))
        joints[name] = point
        source[name] = "pin"
        pinned.add(name)
    for side in ("l", "r"):
        tip = side + "_hand_tip"
        if tip in pinned:
            for name, frac in ((side + "_elbow", 0.47), (side + "_wrist", 0.88)):
                if name not in pinned:
                    joints[name] = _lerp(joints[side + "_shoulder"], joints[tip], frac)


# --- A2. bones ------------------------------------------------------------


def bones(joints) -> List[Dict[str, Any]]:
    """関節 dict からボーン列を作る.

    Returns:
        ``[{"name","a","b","category","side","joint_a","joint_b"}]``。``category`` は
        ``contract.CATEGORIES``。``joint_a/joint_b`` は端点が関節の場合その名前 (合成端点は ``None``)。
        関節が足りなければ空リスト。
    """
    if isinstance(joints, Mapping) and "joints" in joints:
        joints = joints["joints"]
    if not joints or any(name not in joints for name in JOINT_NAMES):
        return []
    j = {k: tuple(v) for k, v in joints.items()}
    out: List[Dict[str, Any]] = []

    def add(name, a, b, category, side, ja=None, jb=None):
        out.append({"name": name, "a": tuple(a), "b": tuple(b), "category": category, "side": side,
                    "joint_a": ja, "joint_b": jb})

    lower = _lerp(j["pelvis"], j["chest"], 0.35)
    neck_end = _lerp(j["neck"], j["head_top"], 0.3)
    add("pelvis", j["pelvis"], lower, "pelvis", "center", "pelvis", None)
    add("torso", lower, j["neck"], "torso", "center", None, "neck")
    add("neck", j["neck"], neck_end, "neck", "center", "neck", None)
    add("head", neck_end, j["head_top"], "head", "center", None, None)
    for s, side in (("l", "left"), ("r", "right")):
        add(s + "_clavicle", j["chest"], j[s + "_shoulder"], "torso", side, None, s + "_shoulder")
        add(s + "_upper_arm", j[s + "_shoulder"], j[s + "_elbow"], "arm", side, s + "_shoulder", s + "_elbow")
        add(s + "_forearm", j[s + "_elbow"], j[s + "_wrist"], "arm", side, s + "_elbow", s + "_wrist")
        add(s + "_hand", j[s + "_wrist"], j[s + "_hand_tip"], "hand", side, s + "_wrist", None)
        add(s + "_thigh", j[s + "_hip"], j[s + "_knee"], "leg", side, s + "_hip", s + "_knee")
        add(s + "_shin", j[s + "_knee"], j[s + "_ankle"], "leg", side, s + "_knee", s + "_ankle")
        add(s + "_foot", j[s + "_ankle"], j[s + "_toe"], "foot", side, s + "_ankle", None)
    return out


# --- A3. binding ----------------------------------------------------------

# ボーンの太さ (身長比)。カプセル表面までの符号付き距離で最寄りボーンを選ぶ。
_RADIUS_FRAC = {
    "head": 0.06, "neck": 0.03, "upper_arm": 0.03, "forearm": 0.026, "hand": 0.028,
    "clavicle": 0.03, "thigh": 0.045, "shin": 0.033, "foot": 0.03,
}


def _bone_radii(blist, joints, axes, height):
    shoulders = [_to_local(joints[n], axes)[1] for n in ("l_shoulder", "r_shoulder")]
    torso_r = max(0.5 * abs(shoulders[0] - shoulders[1]) * 1.05, 0.05 * height)
    radii = []
    for b in blist:
        name = b["name"]
        if name in ("pelvis", "torso"):
            radii.append(torso_r)
            continue
        radii.append(height * _RADIUS_FRAC.get(name.split("_", 1)[-1] if name[:2] in ("l_", "r_") else name, 0.03))
    return radii


def _segment_param(p, a, b):
    ab = _sub(b, a)
    denom = _dot(ab, ab)
    if denom < 1e-18:
        return 0.0, _len(_sub(p, a))
    t = max(0.0, min(1.0, _dot(_sub(p, a), ab) / denom))
    q = (a[0] + ab[0] * t, a[1] + ab[1] * t, a[2] + ab[2] * t)
    return t, _len(_sub(p, q))


def bind_faces(vertices, polygons, joints, up_axis=(0.0, 1.0, 0.0)) -> Dict[str, Any]:
    """各フェース重心を最寄りボーンへ結合する (左右ゲート付き).

    左側 (+lateral) のフェースは右ボーン (``r_*``) に、右側のフェースは左ボーンに結合しない。
    体幹・頭 (side=center) のボーンは左右どちらも受け入れる。距離はカプセル表面までの符号付き距離。

    Returns:
        ``{"bone": [int], "t": [float], "dist": [float], "labels": [str], "categories": [str], "sides": [str]}``
        (各リスト長 = フェース数)。``bone`` は :func:`bones` が返すリストの index、 ``dist`` は軸線までの距離。
        ボーンが作れない場合 ``bone`` は全て -1。
    """
    if isinstance(joints, Mapping) and "joints" in joints:
        joints = joints["joints"]
    blist = bones(joints)
    count = len(polygons)
    if not blist:
        return {"bone": [-1] * count, "t": [0.0] * count, "dist": [0.0] * count,
                "labels": ["unknown"] * count, "categories": ["unknown"] * count,
                "sides": ["unknown"] * count}
    verts = [tuple(float(c) for c in v[:3]) for v in vertices]
    axes = _axes(verts, up_axis)
    heights = [_dot(joints[n], axes[0]) for n in JOINT_NAMES]
    height = max(max(heights) - min(heights), 1e-9)
    radii = _bone_radii(blist, joints, axes, height)
    cl = 0.5 * (_dot(joints["l_hip"], axes[1]) + _dot(joints["r_hip"], axes[1]))
    margin = 0.01 * height
    signs = [1.0 if b["side"] == "left" else (-1.0 if b["side"] == "right" else 0.0) for b in blist]
    segs = [(b["a"], b["b"]) for b in blist]

    bone_ids, ts, dists = [], [], []
    labels, cats, sides = [], [], []
    for face in polygons:
        c = _face_centroid(verts, face)
        lat = _dot(c, axes[1]) - cl
        best_i, best_score, best_t, best_d = -1, math.inf, 0.0, 0.0
        for i, (a, b) in enumerate(segs):
            sg = signs[i]
            if sg and sg * lat < -margin:
                continue
            t, d = _segment_param(c, a, b)
            score = d - radii[i]
            if score < best_score:
                best_i, best_score, best_t, best_d = i, score, t, d
        if best_i < 0:  # 到達しないはずだが安全側
            best_i = 1
            best_t, best_d = _segment_param(c, *segs[best_i])
        bone_ids.append(best_i)
        ts.append(best_t)
        dists.append(best_d)
        labels.append(blist[best_i]["name"])
        cats.append(blist[best_i]["category"])
        sides.append(blist[best_i]["side"])
    return {"bone": bone_ids, "t": ts, "dist": dists, "labels": labels, "categories": cats, "sides": sides}


# --- A4. continuous channels ---------------------------------------------

# 関節ごとの変形重要度 (左右 prefix を除いた名前)
_JOINT_DEFORM = {"elbow": 0.95, "knee": 0.95, "shoulder": 0.85, "hip": 0.8, "wrist": 0.7, "ankle": 0.7,
                 "neck": 0.6, "pelvis": 0.4}
_DEFORM_BASE = 0.12

_SEMANTIC = {"head": 0.88, "face": 0.92, "neck": 0.5, "torso": 0.42, "pelvis": 0.42, "arm": 0.36,
             "hand": 0.78, "leg": 0.34, "foot": 0.58}
# (t=0 側, t=1 側) の増減。カテゴリ内で連続的に変化させる
_SEMANTIC_SLOPE = {"head": 0.1, "torso": 0.14, "arm": 0.12, "hand": 0.12, "leg": 0.08, "foot": 0.08, "neck": 0.1,
                   "pelvis": -0.04}
_TEXTURE = {"head": 0.85, "face": 0.9, "neck": 0.3, "torso": 0.55, "pelvis": 0.4, "arm": 0.35, "hand": 0.6,
            "leg": 0.3, "foot": 0.28}
_GAMEPLAY = {"head": 0.7, "face": 0.75, "neck": 0.3, "torso": 0.5, "pelvis": 0.3, "arm": 0.45, "hand": 0.8,
             "leg": 0.35, "foot": 0.5}


def _joint_key(name):
    if not name:
        return None
    return name[2:] if name[:2] in ("l_", "r_") else name


def template_channels(binding, bones, profile=None) -> Dict[str, List[float]]:
    """結合結果から連続的なチャンネル曲線を作る (silhouette は含まない).

    * deformation: 肘/膝/肩/股/手首/足首/首の関節位置に t 方向ガウスバンプ (ボーン長に比例した幅)。
    * semantic: カテゴリ基準値 + ボーン内 t に沿った傾き (頭・顔 >= 0.85、手 ~0.8、足 ~0.6、胴 ~0.45)。
    * texture / gameplay: カテゴリ表 + 傾き。

    Args:
        binding: :func:`bind_faces` の戻り値。
        bones: :func:`bones` の戻り値。
        profile: 任意。``{"channel_scale": {ch: s}, "category_scale": {category: {ch: s}}}`` で値を拡縮。

    Returns:
        ``{channel: [float]}`` ( ``semantic_importance``, ``deformation_importance``, ``texture_importance``,
        ``gameplay_importance``; 値は 0..1)。
    """
    profile = profile or {}
    ch_scale = profile.get("channel_scale") or {}
    cat_scale = profile.get("category_scale") or {}
    out: Dict[str, List[float]] = {c: [] for c in CHANNELS if c != "silhouette_importance"}
    lengths = [_len(_sub(b["b"], b["a"])) for b in bones]
    for bone_i, t, cat in zip(binding["bone"], binding["t"], binding["categories"]):
        if bone_i < 0 or bone_i >= len(bones):
            vals = {"semantic_importance": 0.4, "deformation_importance": _DEFORM_BASE,
                    "texture_importance": 0.4, "gameplay_importance": 0.4}
        else:
            bone = bones[bone_i]
            length = max(lengths[bone_i], 1e-9)
            sigma = 0.17 * length
            deform = _DEFORM_BASE
            for joint, dist in ((bone["joint_a"], t * length), (bone["joint_b"], (1.0 - t) * length)):
                key = _joint_key(joint)
                weight = _JOINT_DEFORM.get(key) if key else None
                if weight is None:
                    continue
                bump = math.exp(-0.5 * (dist / sigma) ** 2)
                deform = max(deform, _DEFORM_BASE + (weight - _DEFORM_BASE) * bump)
            slope = _SEMANTIC_SLOPE.get(cat, 0.0)
            vals = {
                "semantic_importance": _SEMANTIC.get(cat, 0.4) + slope * (t - 0.5),
                "deformation_importance": deform,
                "texture_importance": _TEXTURE.get(cat, 0.35) + 0.5 * slope * (t - 0.5),
                "gameplay_importance": _GAMEPLAY.get(cat, 0.35) + 0.5 * slope * (t - 0.5),
            }
        for ch, v in vals.items():
            v *= float(ch_scale.get(ch, 1.0))
            v *= float((cat_scale.get(cat) or {}).get(ch, 1.0))
            out[ch].append(max(0.0, min(1.0, v)))
    return out
