# -*- coding: utf-8 -*-
"""Colour-coded, numbered multi-view renders of a region partition (pure Python).

Views are taken along the mesh's own PCA axes (never world axes): two views
along the least-variance axis and two along the middle axis, with the
largest-variance axis pointing up in the image. The same face-id buffers are
reused for per-region silhouette metrics, so pictures and numbers agree.
PNG encoding uses only zlib/struct.
"""
from __future__ import annotations

import colorsys
import math
import struct
import zlib
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

VIEW_NAMES = ("pca_front", "pca_back", "pca_side_a", "pca_side_b")
THREE_VIEW_NAMES = ("pca_front", "pca_side_a", "pca_back")


def world_frame(
    vertices: Sequence[Sequence[float]],
    up_axis: Tuple[float, float, float] = (0.0, 1.0, 0.0),
) -> Dict[str, Any]:
    """ワールド Up 軸に正立した 3面図／4面図用フレームを生成する.

    Args:
        vertices: メッシュのワールド頂点座標列。
        up_axis: シーンのワールド上方向ベクトル（Y-up なら ``(0, 1, 0)``、Z-up なら ``(0, 0, 1)``）。

    Returns:
        Dict[str, Any]: ``origin``, ``axes``（``[up, right, toward_front]``）, ``extent``。
    """
    if not vertices:
        origin = (0.0, 0.0, 0.0)
    else:
        low = [min(float(v[i]) for v in vertices) for i in range(3)]
        high = [max(float(v[i]) for v in vertices) for i in range(3)]
        origin = tuple(0.5 * (low[i] + high[i]) for i in range(3))

    if abs(up_axis[2]) > abs(up_axis[1]) and abs(up_axis[2]) > abs(up_axis[0]):
        # Z-up
        up = (0.0, 0.0, 1.0 if up_axis[2] >= 0 else -1.0)
        right = (1.0, 0.0, 0.0)
        front = (0.0, -1.0, 0.0)
    elif abs(up_axis[0]) > abs(up_axis[1]):
        # X-up
        up = (1.0 if up_axis[0] >= 0 else -1.0, 0.0, 0.0)
        right = (0.0, 0.0, 1.0)
        front = (0.0, 1.0, 0.0)
    else:
        # Maya標準 Y-up: +Y が上、+X が右、+Z が正面カメラ方向
        up = (0.0, 1.0 if up_axis[1] >= 0 else -1.0, 0.0)
        right = (1.0, 0.0, 0.0)
        front = (0.0, 0.0, 1.0)

    axes = [up, right, front]
    if vertices:
        extent = [
            max(
                1e-9,
                max(
                    abs(_dot((float(v[0]) - origin[0], float(v[1]) - origin[1], float(v[2]) - origin[2]), axis))
                    for v in vertices
                ),
            )
            for axis in axes
        ]
    else:
        extent = [1.0, 1.0, 1.0]
    return {"origin": list(origin), "axes": [list(a) for a in axes], "extent": extent}


def draw_markers(
    rgb: List[List[int]],
    size: int,
    markers: Sequence[Mapping[str, Any]],
) -> None:
    """単一視点の RGB バッファ上にランドマークピン（丸マーカー＋番号）を上描きする.

    Args:
        rgb: ``size * size`` の RGB ピクセルリスト（インプレース更新）。
        size: 画像の一辺ピクセル数。
        markers: ``x``, ``y``, ``number``（任意）, ``color``（任意）を持つ辞書列。
    """
    radius = max(4, size // 44)
    r_sq = radius * radius
    outer_sq = (radius + 2) * (radius + 2)
    for idx, marker in enumerate(markers):
        cx = int(round(float(marker.get("x", -1))))
        cy = int(round(float(marker.get("y", -1))))
        if not (0 <= cx < size and 0 <= cy < size):
            continue
        color = list(marker.get("color") or (255, 70, 70))
        for dy in range(-radius - 2, radius + 3):
            py = cy + dy
            if not (0 <= py < size):
                continue
            for dx in range(-radius - 2, radius + 3):
                px = cx + dx
                if not (0 <= px < size):
                    continue
                dist_sq = dx * dx + dy * dy
                if dist_sq <= r_sq:
                    rgb[py * size + px] = color
                elif dist_sq <= outer_sq:
                    rgb[py * size + px] = [255, 255, 255]
        number = str(marker.get("number", idx + 1))
        _draw_label(rgb, size, size, cx, max(8, cy - radius - 8), number, scale=max(1, size // 160))

# 3x5 bitmap digits for region numbers.
_DIGITS = {
    "0": ("111", "101", "101", "101", "111"), "1": ("010", "110", "010", "010", "111"),
    "2": ("111", "001", "111", "100", "111"), "3": ("111", "001", "111", "001", "111"),
    "4": ("101", "101", "111", "001", "001"), "5": ("111", "100", "111", "001", "111"),
    "6": ("111", "100", "111", "101", "111"), "7": ("111", "001", "010", "010", "010"),
    "8": ("111", "101", "111", "101", "111"), "9": ("111", "101", "111", "001", "111"),
}


def palette(count: int) -> List[Tuple[int, int, int]]:
    """Distinct colours (golden-angle hues, alternating lightness)."""
    colours = []
    for index in range(max(0, count)):
        hue = (index * 0.618033988749895) % 1.0
        light = 0.55 if index % 2 == 0 else 0.42
        r, g, b = colorsys.hls_to_rgb(hue, light, 0.75)
        colours.append((int(r * 255), int(g * 255), int(b * 255)))
    return colours


def view_basis(frame: Mapping[str, Any], view: str):
    """(right, up, toward_camera) unit vectors for a PCA-relative view."""
    a0, a1, a2 = [tuple(axis) for axis in frame["axes"]]
    neg = lambda v: (-v[0], -v[1], -v[2])
    if view == "pca_front":
        return a1, a0, a2
    if view == "pca_back":
        return neg(a1), a0, neg(a2)
    if view == "pca_side_a":
        return neg(a2), a0, a1
    if view == "pca_side_b":
        return a2, a0, neg(a1)
    raise ValueError("Unknown view: %s" % view)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def rasterize(vertices: Sequence[Sequence[float]], faces: Sequence[Sequence[int]], frame: Mapping[str, Any],
              view: str, size: int = 256, span: Optional[float] = None, cancel=None) -> Dict[str, Any]:
    """Depth-tested orthographic raster; returns face-id/shade buffers.

    ``span`` fixes the image scale so source and LOD renders align pixel-wise.
    """
    if not 16 <= int(size) <= 2048:
        raise ValueError("size must be 16..2048")
    right, up, toward = view_basis(frame, view)
    origin = frame["origin"]
    projected = []
    for v in vertices:
        d = (v[0] - origin[0], v[1] - origin[1], v[2] - origin[2])
        projected.append((_dot(d, right), _dot(d, up), _dot(d, toward)))
    if span is None:
        span = 2.2 * max(max(abs(p[0]) for p in projected), max(abs(p[1]) for p in projected), 1e-9)
    scale = size / span
    half = size / 2.0
    screen = [(half + p[0] * scale, half - p[1] * scale, p[2]) for p in projected]
    face_ids = [-1] * (size * size)
    depth = [-math.inf] * (size * size)
    shade = [0.0] * (size * size)
    for face_index, face in enumerate(faces):
        if cancel and face_index % 512 == 0 and cancel():
            raise RuntimeError("Render cancelled")
        if len(face) < 3:
            continue
        p0 = projected[face[0]]
        normal = (0.0, 0.0, 0.0)
        for k in range(len(face)):  # Newell normal in view space
            a, b = projected[face[k]], projected[face[(k + 1) % len(face)]]
            normal = (normal[0] + (a[1] - b[1]) * (a[2] + b[2]), normal[1] + (a[2] - b[2]) * (a[0] + b[0]),
                      normal[2] + (a[0] - b[0]) * (a[1] + b[1]))
        length = math.sqrt(_dot(normal, normal)) or 1.0
        light = 0.35 + 0.65 * abs(normal[2] / length)
        for k in range(1, len(face) - 1):
            a, b, c = screen[face[0]], screen[face[k]], screen[face[k + 1]]
            den = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
            if abs(den) < 1e-12:
                continue
            x0 = max(0, int(math.floor(min(a[0], b[0], c[0]))))
            x1 = min(size - 1, int(math.ceil(max(a[0], b[0], c[0]))))
            y0 = max(0, int(math.floor(min(a[1], b[1], c[1]))))
            y1 = min(size - 1, int(math.ceil(max(a[1], b[1], c[1]))))
            for y in range(y0, y1 + 1):
                py = y + 0.5
                for x in range(x0, x1 + 1):
                    px = x + 0.5
                    w0 = ((b[1] - c[1]) * (px - c[0]) + (c[0] - b[0]) * (py - c[1])) / den
                    w1 = ((c[1] - a[1]) * (px - c[0]) + (a[0] - c[0]) * (py - c[1])) / den
                    w2 = 1.0 - w0 - w1
                    if w0 < -1e-9 or w1 < -1e-9 or w2 < -1e-9:
                        continue
                    z = w0 * a[2] + w1 * b[2] + w2 * c[2]
                    slot = y * size + x
                    if z > depth[slot]:
                        depth[slot] = z
                        face_ids[slot] = face_index
                        shade[slot] = light
        del p0
    return {"view": view, "size": size, "span": span, "face_ids": face_ids, "shade": shade}


def render_views(vertices, faces, frame, views: Iterable[str] = VIEW_NAMES, size: int = 256,
                 span: Optional[float] = None, cancel=None) -> List[Dict[str, Any]]:
    views = list(views)
    if span is None:
        span = 0.0
        for view in views:
            right, up, _ = view_basis(frame, view)
            origin = frame["origin"]
            for v in vertices:
                d = (v[0] - origin[0], v[1] - origin[1], v[2] - origin[2])
                span = max(span, abs(_dot(d, right)), abs(_dot(d, up)))
        span = 2.2 * max(span, 1e-9)
    return [rasterize(vertices, faces, frame, view, size, span, cancel) for view in views]


def _draw_label(rgb: List[List[int]], width: int, height: int, cx: int, cy: int, text: str, scale: int = 2):
    glyph_w, glyph_h = 3 * scale, 5 * scale
    total_w = len(text) * (glyph_w + scale) + scale
    total_h = glyph_h + 2 * scale
    left = max(0, min(width - total_w, cx - total_w // 2))
    top = max(0, min(height - total_h, cy - total_h // 2))
    for y in range(top, min(height, top + total_h)):
        for x in range(left, min(width, left + total_w)):
            rgb[y * width + x] = [255, 255, 255]
    for index, char in enumerate(text):
        pattern = _DIGITS.get(char)
        if not pattern:
            continue
        ox = left + scale + index * (glyph_w + scale)
        for row, bits in enumerate(pattern):
            for col, bit in enumerate(bits):
                if bit != "1":
                    continue
                for dy in range(scale):
                    for dx in range(scale):
                        x, y = ox + col * scale + dx, top + scale + row * scale + dy
                        if 0 <= x < width and 0 <= y < height:
                            rgb[y * width + x] = [0, 0, 0]


def colourise(buffer: Mapping[str, Any], face_label: Sequence[int], colours: Sequence[Tuple[int, int, int]],
              numbers: bool = True, label_text: Optional[Mapping[int, str]] = None,
              min_label_pixels: int = 12) -> List[List[int]]:
    """RGB pixels for one view; ``face_label`` maps face -> region index."""
    size = buffer["size"]
    rgb = [[245, 245, 245] for _ in range(size * size)]
    sums: Dict[int, List[float]] = {}
    for slot, face in enumerate(buffer["face_ids"]):
        if face < 0:
            continue
        label = face_label[face]
        if label < 0:
            rgb[slot] = [90, 90, 90]
            continue
        r, g, b = colours[label % len(colours)]
        s = buffer["shade"][slot]
        rgb[slot] = [int(r * s), int(g * s), int(b * s)]
        acc = sums.setdefault(label, [0.0, 0.0, 0])
        acc[0] += slot % size
        acc[1] += slot // size
        acc[2] += 1
    # Region outlines help a VLM see boundaries.
    ids = buffer["face_ids"]
    for y in range(1, size - 1):
        for x in range(1, size - 1):
            slot = y * size + x
            face = ids[slot]
            if face < 0:
                continue
            here = face_label[face]
            for other in (slot + 1, slot + size):
                of = ids[other]
                if of < 0 or face_label[of] != here:
                    rgb[slot] = [20, 20, 20]
                    break
    if numbers:
        for label, (sx, sy, count) in sorted(sums.items()):
            if count < min_label_pixels:
                continue
            text = (label_text or {}).get(label, str(label))
            # place the label on a pixel of the region nearest its pixel mean
            mx, my = sx / count, sy / count
            best, best_d = None, math.inf
            for slot, face in enumerate(ids):
                if face >= 0 and face_label[face] == label:
                    d = (slot % size - mx) ** 2 + (slot // size - my) ** 2
                    if d < best_d:
                        best, best_d = slot, d
            if best is not None:
                _draw_label(rgb, size, size, best % size, best // size, text, scale=max(1, size // 128))
    return rgb


def grid(images: Sequence[List[List[int]]], size: int, columns: int = 2, gap: int = 4) -> Tuple[int, int, List[List[int]]]:
    rows = int(math.ceil(len(images) / float(columns)))
    width = columns * size + (columns + 1) * gap
    height = rows * size + (rows + 1) * gap
    canvas = [[200, 200, 200] for _ in range(width * height)]
    for index, image in enumerate(images):
        ox = gap + (index % columns) * (size + gap)
        oy = gap + (index // columns) * (size + gap)
        for y in range(size):
            row = (oy + y) * width + ox
            canvas[row:row + size] = image[y * size:(y + 1) * size]
    return width, height, canvas


def encode_png(width: int, height: int, rgb: Sequence[Sequence[int]]) -> bytes:
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        for pixel in rgb[y * width:(y + 1) * width]:
            raw.extend(bytes((max(0, min(255, int(pixel[0]))), max(0, min(255, int(pixel[1]))),
                              max(0, min(255, int(pixel[2]))))))

    def chunk(tag, data):
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + \
        chunk(b"IEND", b"")


def region_sheet(vertices, faces, frame, face_region: Sequence[str], region_ids: Sequence[str],
                 size: int = 256, views: Iterable[str] = VIEW_NAMES, cancel=None,
                 markers_by_view: Optional[Mapping[str, Sequence[Mapping[str, Any]]]] = None) -> Dict[str, Any]:
    """Numbered colour sheet (2x2 views) for a partition; numbers = region list index."""
    index_of = {rid: i for i, rid in enumerate(region_ids)}
    face_label = [index_of.get(rid, -1) for rid in face_region]
    buffers = render_views(vertices, faces, frame, views, size, cancel=cancel)
    colours = palette(len(region_ids))
    images = []
    for buffer in buffers:
        rgb = colourise(buffer, face_label, colours)
        if markers_by_view:
            view_markers = markers_by_view.get(buffer["view"])
            if view_markers:
                draw_markers(rgb, size, view_markers)
        images.append(rgb)
    width, height, canvas = grid(images, size)
    return {
        "png": encode_png(width, height, canvas),
        "width": width,
        "height": height,
        "views": [b["view"] for b in buffers],
        "legend": {str(i): rid for i, rid in enumerate(region_ids)},
        "colours": {rid: "#%02x%02x%02x" % colours[i] for i, rid in enumerate(region_ids)},
        "buffers": buffers,
    }
