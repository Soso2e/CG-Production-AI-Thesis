# -*- coding: utf-8 -*-
"""Pure Python metrics for Semantic LOD Phase 3 experiments.

The functions are deterministic and Maya-independent so experiment scoring can
be tested and reproduced without a DCC session.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

Vec3 = Tuple[float, float, float]


def _vec3(value: Sequence[float]) -> Vec3:
    return (float(value[0]), float(value[1]), float(value[2]))


def _distance(a: Vec3, b: Vec3) -> float:
    dx = a[0] - b[0]
    dy = a[1] - b[1]
    dz = a[2] - b[2]
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def _normalize(value: Vec3) -> Vec3:
    length = math.sqrt(value[0] ** 2 + value[1] ** 2 + value[2] ** 2)
    if length <= 1.0e-12:
        return (0.0, 0.0, 0.0)
    return (value[0] / length, value[1] / length, value[2] / length)


def _angular_error(a: Vec3, b: Vec3) -> float:
    first = _normalize(a)
    second = _normalize(b)
    dot = max(-1.0, min(1.0, sum(x * y for x, y in zip(first, second))))
    return math.acos(dot) / math.pi


def _sample_indices(length: int, limit: int) -> List[int]:
    count = max(0, int(length))
    cap = max(1, int(limit))
    if count <= cap:
        return list(range(count))
    if cap == 1:
        return [0]
    last = count - 1
    return [
        int(round(float(index) * float(last) / float(cap - 1)))
        for index in range(cap)
    ]


def deterministic_sample(values: Sequence[Any], limit: int = 512) -> List[Any]:
    """Return an evenly-spaced deterministic sample including both endpoints."""
    data = list(values)
    return [data[index] for index in _sample_indices(len(data), limit)]


def _nearest_distances(source: Sequence[Vec3], target: Sequence[Vec3]) -> List[float]:
    if not source or not target:
        return []
    return [min(_distance(point, candidate) for candidate in target) for point in source]


def surface_distance_metrics(
    source_points: Iterable[Sequence[float]],
    candidate_points: Iterable[Sequence[float]],
    sample_limit: int = 512,
    normalization_scale: float = 1.0,
) -> Dict[str, float]:
    """Approximate symmetric Chamfer and Hausdorff distances using sampled vertices."""
    source = [_vec3(item) for item in deterministic_sample(list(source_points), sample_limit)]
    candidate = [_vec3(item) for item in deterministic_sample(list(candidate_points), sample_limit)]
    scale = max(1.0e-12, float(normalization_scale))
    if not source or not candidate:
        return {
            "chamfer_distance": 1.0,
            "hausdorff_distance": 1.0,
            "source_sample_count": len(source),
            "candidate_sample_count": len(candidate),
        }
    forward = _nearest_distances(source, candidate)
    backward = _nearest_distances(candidate, source)
    chamfer = ((sum(forward) / len(forward)) + (sum(backward) / len(backward))) * 0.5
    hausdorff = max(max(forward), max(backward))
    return {
        "chamfer_distance": round(chamfer / scale, 8),
        "hausdorff_distance": round(hausdorff / scale, 8),
        "source_sample_count": len(source),
        "candidate_sample_count": len(candidate),
    }


def normal_difference(
    source_normals: Iterable[Sequence[float]],
    candidate_normals: Iterable[Sequence[float]],
    sample_limit: int = 512,
) -> float:
    """Return index-paired angular error; retained for direct normal-array tests."""
    source = [_vec3(item) for item in deterministic_sample(list(source_normals), sample_limit)]
    candidate = [_vec3(item) for item in deterministic_sample(list(candidate_normals), sample_limit)]
    count = min(len(source), len(candidate))
    if count <= 0:
        return 1.0
    return round(
        sum(_angular_error(source[index], candidate[index]) for index in range(count))
        / float(count),
        8,
    )


def _sample_points_normals(points, normals, limit):
    point_data = [_vec3(item) for item in points]
    normal_data = [_vec3(item) for item in normals]
    count = min(len(point_data), len(normal_data))
    indices = _sample_indices(count, limit)
    return [(point_data[index], normal_data[index]) for index in indices]


def _directed_spatial_normal_error(source, target) -> List[float]:
    if not source or not target:
        return []
    errors = []
    for point, normal in source:
        nearest = min(target, key=lambda item: _distance(point, item[0]))
        errors.append(_angular_error(normal, nearest[1]))
    return errors


def spatial_normal_difference(
    source_points: Iterable[Sequence[float]],
    candidate_points: Iterable[Sequence[float]],
    source_normals: Iterable[Sequence[float]],
    candidate_normals: Iterable[Sequence[float]],
    sample_limit: int = 512,
) -> float:
    """Compare normals through symmetric nearest spatial vertex correspondence."""
    source = _sample_points_normals(list(source_points), list(source_normals), sample_limit)
    candidate = _sample_points_normals(list(candidate_points), list(candidate_normals), sample_limit)
    if not source or not candidate:
        return 1.0
    forward = _directed_spatial_normal_error(source, candidate)
    backward = _directed_spatial_normal_error(candidate, source)
    return round(
        ((sum(forward) / len(forward)) + (sum(backward) / len(backward))) * 0.5,
        8,
    )


def preservation_error(source_count: int, candidate_count: int) -> float:
    """Return relative feature-count loss, clamped to 0..1."""
    source = max(0, int(source_count))
    candidate = max(0, int(candidate_count))
    if source <= 0:
        return 0.0
    retained = min(1.0, float(candidate) / float(source))
    return round(max(0.0, 1.0 - retained), 8)


def silhouette_difference(
    source_mask: Sequence[bool],
    candidate_mask: Sequence[bool],
) -> float:
    """Return 1-IoU for two equally-sized binary silhouettes."""
    if len(source_mask) != len(candidate_mask):
        raise ValueError("Silhouette masks must have the same pixel count.")
    if not source_mask:
        return 0.0
    intersection = 0
    union = 0
    for source, candidate in zip(source_mask, candidate_mask):
        source_value = bool(source)
        candidate_value = bool(candidate)
        intersection += int(source_value and candidate_value)
        union += int(source_value or candidate_value)
    if union <= 0:
        return 0.0
    return round(1.0 - float(intersection) / float(union), 8)


def rgba_to_silhouette_mask(
    rgba: Sequence[int],
    background_rgb: Optional[Sequence[int]] = None,
    tolerance: int = 10,
) -> List[bool]:
    """Convert packed RGBA pixels to a foreground mask using alpha/background distance."""
    if len(rgba) % 4:
        raise ValueError("RGBA data length must be divisible by four.")
    pixels = [
        tuple(int(rgba[index + offset]) for offset in range(4))
        for index in range(0, len(rgba), 4)
    ]
    if not pixels:
        return []
    background = tuple(int(value) for value in (background_rgb or pixels[0][:3]))
    threshold = max(0, int(tolerance))
    mask = []
    for red, green, blue, alpha in pixels:
        distance = max(
            abs(red - background[0]),
            abs(green - background[1]),
            abs(blue - background[2]),
        )
        mask.append(alpha > 8 and distance > threshold)
    return mask


def aggregate_quality(
    metrics: Mapping[str, Any],
    weights: Optional[Mapping[str, float]] = None,
) -> float:
    """Combine normalized errors into a 0..100 quality score."""
    default_weights = {
        "chamfer_distance": 1.4,
        "hausdorff_distance": 1.2,
        "silhouette_difference": 1.5,
        "normal_difference": 1.0,
        "uv_seam_error": 0.8,
        "material_boundary_error": 0.8,
        "skin_deformation_error": 1.3,
        "popping_error": 0.8,
    }
    if weights:
        for key, value in weights.items():
            if key in default_weights:
                default_weights[key] = max(0.0, float(value))
    weighted_error = 0.0
    weight_total = 0.0
    for key, weight in default_weights.items():
        value = metrics.get(key)
        if value is None:
            continue
        weighted_error += max(0.0, min(1.0, float(value))) * weight
        weight_total += weight
    if weight_total <= 0.0:
        return 100.0
    return round(max(0.0, 100.0 * (1.0 - weighted_error / weight_total)), 3)


def evaluate_numeric(
    source_points: Iterable[Sequence[float]],
    candidate_points: Iterable[Sequence[float]],
    source_normals: Iterable[Sequence[float]],
    candidate_normals: Iterable[Sequence[float]],
    normalization_scale: float,
    source_uv_seams: int = 0,
    candidate_uv_seams: int = 0,
    source_material_boundaries: int = 0,
    candidate_material_boundaries: int = 0,
    silhouette_error: Optional[float] = None,
    skin_deformation_error: Optional[float] = None,
    popping_error: Optional[float] = None,
) -> Dict[str, Any]:
    """Build the standard Phase 3 metric record and quality score."""
    source_point_data = list(source_points)
    candidate_point_data = list(candidate_points)
    source_normal_data = list(source_normals)
    candidate_normal_data = list(candidate_normals)
    result: Dict[str, Any] = surface_distance_metrics(
        source_point_data,
        candidate_point_data,
        normalization_scale=normalization_scale,
    )
    result.update({
        "normal_difference": spatial_normal_difference(
            source_point_data,
            candidate_point_data,
            source_normal_data,
            candidate_normal_data,
        ),
        "uv_seam_error": preservation_error(source_uv_seams, candidate_uv_seams),
        "material_boundary_error": preservation_error(
            source_material_boundaries,
            candidate_material_boundaries,
        ),
        "silhouette_difference": silhouette_error,
        "skin_deformation_error": skin_deformation_error,
        "popping_error": popping_error,
    })
    result["quality_score"] = aggregate_quality(result)
    return result
