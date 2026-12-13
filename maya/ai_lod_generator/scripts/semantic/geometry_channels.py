# -*- coding: utf-8 -*-
"""ジオメトリ由来の重要度チャンネルとブラシ補助 (純粋 Python, Maya / numpy 非依存).

* ``silhouette_channel``: ``part_render.render_views`` の face_id バッファ上で、マスク境界(と深度不連続)に
  ピクセルを持つフェース + 二面角カーブチャンネル。
* ``skin_deformation_channel``: ``skin_weights`` の ``deformation_importance`` の正規化。
* ``face_adjacency`` / ``smooth`` / ``mirror_map`` / ``geodesic_falloff``: ペイント用ヘルパ。

左右規約: ``part_render.world_frame`` の ``axes[1]`` (lateral, Y-up なら +X) が左右軸。
"""
from __future__ import annotations

import heapq
import math
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .part_render import VIEW_NAMES, render_views, world_frame


def _centroid(vertices, face):
    n = float(len(face)) or 1.0
    return (sum(vertices[i][0] for i in face) / n, sum(vertices[i][1] for i in face) / n,
            sum(vertices[i][2] for i in face) / n)


def _newell(vertices, face):
    nx = ny = nz = 0.0
    for k in range(len(face)):
        a, b = vertices[face[k]], vertices[face[(k + 1) % len(face)]]
        nx += (a[1] - b[1]) * (a[2] + b[2])
        ny += (a[2] - b[2]) * (a[0] + b[0])
        nz += (a[0] - b[0]) * (a[1] + b[1])
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    if length < 1e-18:
        return (0.0, 0.0, 0.0)
    return (nx / length, ny / length, nz / length)


def face_adjacency(polygons) -> List[List[int]]:
    """辺共有によるフェース隣接 (昇順, 自己除外)。非多様体辺は共有フェース全てを相互接続する。"""
    edges: Dict[Tuple[int, int], List[int]] = {}
    for fi, face in enumerate(polygons):
        n = len(face)
        for k in range(n):
            a, b = int(face[k]), int(face[(k + 1) % n])
            if a == b:
                continue
            edges.setdefault((a, b) if a < b else (b, a), []).append(fi)
    sets: List[set] = [set() for _ in polygons]
    for owners in edges.values():
        if len(owners) < 2:
            continue
        for x in owners:
            for y in owners:
                if x != y:
                    sets[x].add(y)
    return [sorted(s) for s in sets]


def _curvature(vertices, polygons, adjacency) -> List[float]:
    """隣接フェースとの最大二面角を 0..1 (90度以上=1) に正規化。"""
    normals = [_newell(vertices, f) for f in polygons]
    out = []
    for fi, nbrs in enumerate(adjacency):
        n = normals[fi]
        worst = 0.0
        for nb in nbrs:
            m = normals[nb]
            d = max(-1.0, min(1.0, n[0] * m[0] + n[1] * m[1] + n[2] * m[2]))
            worst = max(worst, math.acos(d))
        out.append(min(1.0, worst / (0.5 * math.pi)))
    return out


def _outline_scores(buffer, adjacency, polygons, band: int) -> Dict[int, float]:
    """1 ビューのシルエット境界スコア: 境界ピクセル=1、距離 band px まで線形減衰、フェース毎に max。"""
    size = buffer["size"]
    ids = buffer["face_ids"]
    total = size * size
    dist = [-1] * total
    frontier: List[int] = []
    for y in range(size):
        row = y * size
        for x in range(size):
            slot = row + x
            f = ids[slot]
            if f < 0:
                continue
            edge = False
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1), (1, -1), (-1, 1)):
                nx, ny = x + dx, y + dy
                if not (0 <= nx < size and 0 <= ny < size) or ids[ny * size + nx] < 0:
                    edge = True
                    break
                g = ids[ny * size + nx]
                # 深度不連続 (自己遮蔽輪郭): 隣接でも頂点共有でもないフェース同士
                if g != f and g not in adjacency[f] and not _share_vertex(polygons[f], polygons[g]):
                    edge = True
                    break
            if edge:
                dist[slot] = 0
                frontier.append(slot)
    for step in range(1, band + 1):
        nxt = []
        for slot in frontier:
            x, y = slot % size, slot // size
            for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if 0 <= nx < size and 0 <= ny < size:
                    s2 = ny * size + nx
                    if ids[s2] >= 0 and dist[s2] < 0:
                        dist[s2] = step
                        nxt.append(s2)
        frontier = nxt
    scores: Dict[int, float] = {}
    for slot in range(total):
        d = dist[slot]
        if d < 0:
            continue
        w = 1.0 - d / float(band + 1)
        f = ids[slot]
        if w > scores.get(f, 0.0):
            scores[f] = w
    return scores


def _share_vertex(a, b) -> bool:
    for v in a:
        if v in b:
            return True
    return False


def silhouette_channel(vertices, polygons, up_axis=(0.0, 1.0, 0.0), size: int = 256,
                       views: Iterable[str] = VIEW_NAMES) -> List[float]:
    """シルエット重要度 (0..1)。

    各ビューの face_id バッファでマスク境界・深度不連続の数 px 内にピクセルを持つフェースを高く評価し
    (ビュー数に依らないよう全ビューの max)、二面角カーブ項を 0.25 の重みで加える。上位 1% で正規化。
    """
    count = len(polygons)
    if not count:
        return []
    verts = [tuple(float(c) for c in v[:3]) for v in vertices]
    adjacency = face_adjacency(polygons)
    frame = world_frame(verts, up_axis)
    buffers = render_views(verts, polygons, frame, tuple(views), size)
    band = max(1, int(round(size / 85.0)))
    outline = [0.0] * count
    for buf in buffers:
        for f, s in _outline_scores(buf, adjacency, polygons, band).items():
            if s > outline[f]:
                outline[f] = s
    curve = _curvature(verts, polygons, adjacency)
    raw = [0.75 * o + 0.25 * c * (0.4 + 0.6 * o) if o > 0 else 0.25 * c * 0.4 for o, c in zip(outline, curve)]
    ordered = sorted(raw)
    top = ordered[min(count - 1, int(0.99 * (count - 1)))]
    top = max(top, ordered[-1] * 0.5, 1e-9)
    return [max(0.0, min(1.0, v / top)) for v in raw]


def skin_deformation_channel(skin_deformation, face_count: int) -> List[float]:
    """``skin_weights`` の ``deformation_importance`` を face_count 長の 0..1 に整える.

    list は不足分を 0 で埋め/超過分を切り捨て、 dict は ``{face: value}``。最大が 1 を超える場合は最大で割る。
    """
    values = [0.0] * int(face_count)
    if isinstance(skin_deformation, Mapping):
        for k, v in skin_deformation.items():
            try:
                i = int(k)
                if 0 <= i < face_count:
                    values[i] = float(v)
            except (TypeError, ValueError):
                continue
    elif skin_deformation:
        for i, v in enumerate(list(skin_deformation)[:face_count]):
            try:
                values[i] = float(v)
            except (TypeError, ValueError):
                values[i] = 0.0
    peak = max(values) if values else 0.0
    if peak > 1.0:
        values = [v / peak for v in values]
    return [max(0.0, min(1.0, v)) for v in values]


def smooth(values, adjacency, iterations: int = 2, alpha: float = 0.5) -> List[float]:
    """隣接平均とのブレンド: v' = (1-alpha) v + alpha mean(neighbours)。新しいリストを返す。"""
    cur = [float(v) for v in values]
    for _ in range(max(0, int(iterations))):
        nxt = []
        for i, v in enumerate(cur):
            nbrs = adjacency[i] if i < len(adjacency) else ()
            if nbrs:
                mean = sum(cur[j] for j in nbrs) / len(nbrs)
                nxt.append((1.0 - alpha) * v + alpha * mean)
            else:
                nxt.append(v)
        cur = nxt
    return cur


def mirror_map(vertices, polygons, up_axis=(0.0, 1.0, 0.0), tol: Optional[float] = None) -> List[int]:
    """左右ミラー対応: フェース → lateral 平面で反転した位置の最寄りフェース (許容外は -1).

    平面は頂点バウンディングボックスの lateral 中心を通る (頂点密度に左右されない)。
    ``tol`` 省略時は平均辺長の 1.0 倍。平面上のフェースは自分自身に対応する。
    """
    count = len(polygons)
    if not count:
        return []
    verts = [tuple(float(c) for c in v[:3]) for v in vertices]
    frame = world_frame(verts, up_axis)
    lat = tuple(frame["axes"][1])
    lat_vals = [v[0] * lat[0] + v[1] * lat[1] + v[2] * lat[2] for v in verts]
    plane = 0.5 * (min(lat_vals) + max(lat_vals))
    cents = [_centroid(verts, f) for f in polygons]
    if tol is None:
        total, n = 0.0, 0
        for f in polygons[:2000]:
            for k in range(len(f)):
                a, b = verts[f[k]], verts[f[(k + 1) % len(f)]]
                total += math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)
                n += 1
        tol = (total / max(n, 1)) * 1.0
    tol = max(float(tol), 1e-9)
    cell = tol
    grid: Dict[Tuple[int, int, int], List[int]] = {}
    for i, c in enumerate(cents):
        grid.setdefault((int(math.floor(c[0] / cell)), int(math.floor(c[1] / cell)),
                         int(math.floor(c[2] / cell))), []).append(i)
    out = []
    for c in cents:
        offset = 2.0 * (plane - (c[0] * lat[0] + c[1] * lat[1] + c[2] * lat[2]))
        target = (c[0] + lat[0] * offset, c[1] + lat[1] * offset, c[2] + lat[2] * offset)
        base = (int(math.floor(target[0] / cell)), int(math.floor(target[1] / cell)),
                int(math.floor(target[2] / cell)))
        best, best_d = -1, tol * tol
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for j in grid.get((base[0] + dx, base[1] + dy, base[2] + dz), ()):
                        q = cents[j]
                        d = (q[0] - target[0]) ** 2 + (q[1] - target[1]) ** 2 + (q[2] - target[2]) ** 2
                        if d <= best_d:
                            best, best_d = j, d
        out.append(best)
    return out


def geodesic_falloff(adjacency, centroids, seeds, radius: float) -> Dict[int, float]:
    """シードからフェース隣接グラフ上 (重心間距離) の Dijkstra で radius 以内に滑らかな重みを返す.

    重み = 0.5 * (1 + cos(pi * d / radius)) (シード=1.0, radius で 0)。radius<=0 はシードのみ 1.0。
    """
    seeds = [int(s) for s in seeds if 0 <= int(s) < len(adjacency)]
    if radius <= 0:
        return {s: 1.0 for s in seeds}
    best: Dict[int, float] = {}
    heap = [(0.0, s) for s in seeds]
    heapq.heapify(heap)
    while heap:
        d, f = heapq.heappop(heap)
        if f in best and best[f] <= d:
            continue
        best[f] = d
        cf = centroids[f]
        for nb in adjacency[f]:
            cn = centroids[nb]
            nd = d + math.sqrt((cf[0] - cn[0]) ** 2 + (cf[1] - cn[1]) ** 2 + (cf[2] - cn[2]) ** 2)
            if nd < radius and (nb not in best or nd < best[nb]):
                heapq.heappush(heap, (nd, nb))
    return {f: 0.5 * (1.0 + math.cos(math.pi * d / radius)) for f, d in best.items() if d < radius}
