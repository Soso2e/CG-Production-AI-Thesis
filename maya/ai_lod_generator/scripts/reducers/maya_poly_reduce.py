# -*- coding: utf-8 -*-
"""Maya standard polyReduce adapter with quad preservation, semantic weights, and partial face reduction.

Author: Sona
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence


def _cmds():
    try:
        import maya.cmds as cmds
    except ImportError as exc:
        raise RuntimeError("maya_poly_reduce must run inside Maya.") from exc
    return cmds


def measure_face_topology(transform: str) -> Dict[str, Any]:
    """Measure quad, triangle, n-gon counts and quad ratio on a Maya mesh.

    Args:
        transform: Maya transform or shape node path.

    Returns:
        Dictionary with ``total_faces``, ``quad_faces``, ``triangle_faces``,
        ``ngon_faces``, and ``quad_ratio``.
    """
    try:
        import maya.api.OpenMaya as om

        selection = om.MSelectionList()
        selection.add(transform)
        dag = selection.getDagPath(0)
        if dag.apiType() == om.MFn.kTransform:
            dag.extendToShape()
        poly_it = om.MItMeshPolygon(dag)
        quads = 0
        tris = 0
        ngons = 0
        while not poly_it.isDone():
            nv = int(poly_it.polygonVertexCount())
            if nv == 4:
                quads += 1
            elif nv == 3:
                tris += 1
            else:
                ngons += 1
            poly_it.next()
        total = quads + tris + ngons
        return {
            "total_faces": total,
            "quad_faces": quads,
            "triangle_faces": tris,
            "ngon_faces": ngons,
            "quad_ratio": round(float(quads) / float(total), 6) if total > 0 else 0.0,
        }
    except Exception:
        return {
            "total_faces": 0,
            "quad_faces": 0,
            "triangle_faces": 0,
            "ngon_faces": 0,
            "quad_ratio": 0.0,
        }


def _evaluate_and_clean_history(cmds: Any, transform: str, reduce_node: Optional[str]) -> None:
    if reduce_node:
        try:
            cmds.dgdirty(reduce_node)
        except (AttributeError, RuntimeError, TypeError):
            pass
    try:
        shapes = cmds.listRelatives(
            transform, shapes=True, noIntermediate=True, fullPath=True, type="mesh"
        ) or []
        if shapes:
            cmds.dgeval(shapes[0] + ".outMesh")
    except (AttributeError, RuntimeError, TypeError):
        pass
    try:
        cmds.delete(transform, constructionHistory=True)
    except RuntimeError:
        pass


def _compress_face_ranges(transform: str, face_indices: Sequence[int]) -> List[str]:
    """Compress integer face indices into compact Maya component range strings.

    Args:
        transform: Maya mesh transform path.
        face_indices: Sequence of polygon indices.

    Returns:
        List of component range strings such as ``["|mesh.f[0:15]", "|mesh.f[20]"]``.
    """
    sorted_ids = sorted(set(int(f) for f in face_indices if int(f) >= 0))
    if not sorted_ids:
        return []
    components: List[str] = []
    start = prev = sorted_ids[0]
    for fid in sorted_ids[1:]:
        if fid == prev + 1:
            prev = fid
            continue
        if start == prev:
            components.append("{0}.f[{1}]".format(transform, start))
        else:
            components.append("{0}.f[{1}:{2}]".format(transform, start, prev))
        start = prev = fid
    if start == prev:
        components.append("{0}.f[{1}]".format(transform, start))
    else:
        components.append("{0}.f[{1}:{2}]".format(transform, start, prev))
    return components


def _apply_vertex_weights(cmds, transform, reduce_node, weights, coefficient):
    if not reduce_node:
        raise RuntimeError("Maya did not return a polyReduce history node for vertex weights")
    cmds.setAttr(reduce_node + ".invertVertexWeights", True)
    cmds.setAttr(reduce_node + ".vertexWeightCoefficient", coefficient)
    cmds.setAttr(reduce_node + ".vertexWeights", weights, type="doubleArray")
    _evaluate_and_clean_history(cmds, transform, reduce_node)


def _reduce(cmds, components, transform, flag_sets, vertex_weights, coefficient):
    weights = [] if vertex_weights is None else [
        max(0.0, min(1.0, float(w))) for w in vertex_weights
    ]
    if weights and len(weights) != int(cmds.polyEvaluate(transform, vertex=True)):
        raise ValueError("polyReduce vertex weights do not match the input mesh")
    errors = []
    for flags in flag_sets:
        try:
            created = cmds.polyReduce(components, **flags)
        except (RuntimeError, TypeError) as exc:
            errors.append(str(exc))
            continue
        node = created[0] if isinstance(created, (list, tuple)) and created else None
        # Once Maya created a history node, do not retry flags on a modified mesh.
        if weights:
            _apply_vertex_weights(cmds, transform, node, weights, coefficient)
        else:
            _evaluate_and_clean_history(cmds, transform, None)
        return flags, errors, weights
    raise RuntimeError("polyReduce failed for {0}: {1}".format(transform, " | ".join(errors)))


def reduce_mesh(
    transform: str,
    remaining_ratio: float,
    preserve: Dict[str, Any],
    *,
    keep_quads_weight: Optional[float] = None,
    vertex_weights: Optional[Sequence[float]] = None,
    vertex_weight_coefficient: float = 1.0,
) -> Dict[str, Any]:
    """Reduce a full mesh to ``remaining_ratio`` while preserving requested attributes.

    Args:
        transform: Maya mesh transform path (modified in place; caller must duplicate first).
        remaining_ratio: Target remaining ratio in ``(0.01, 0.99)``.
        preserve: Attribute preservation flag dictionary.
        keep_quads_weight: Optional Maya ``keepQuadsWeight`` in ``[0, 1]``.
        vertex_weights: Optional per-vertex protection weights in ``[0, 1]``.
        vertex_weight_coefficient: Maya ``vertexWeightCoefficient`` strength multiplier.

    Returns:
        Dictionary recording applied algorithm, flags, fallbacks, and face topology.
    """
    cmds = _cmds()
    ratio = max(0.01, min(0.99, float(remaining_ratio)))
    percentage = round((1.0 - ratio) * 100.0, 4)
    use_weights = vertex_weights is not None and len(vertex_weights) > 0
    coefficient = max(0.0, float(vertex_weight_coefficient))

    full: Dict[str, Any] = {
        "version": 1,
        "termination": 0,
        "percentage": percentage,
        "preserveTopology": bool(preserve.get("topology", True)),
        "keepBorder": bool(preserve.get("border", True)),
        "keepMapBorder": bool(preserve.get("uv_border", True)),
        "keepHardEdge": bool(preserve.get("hard_edge", True)),
        "keepFaceGroupBorder": bool(preserve.get("material_border", True)),
        "keepCreaseEdge": bool(preserve.get("crease_edge", True)),
        "constructionHistory": bool(use_weights),
    }
    if keep_quads_weight is not None:
        full["keepQuadsWeight"] = max(0.0, min(1.0, float(keep_quads_weight)))
    if use_weights:
        full.pop("percentage")
        full.update(termination=2, triangleCount=max(1, round(cmds.polyEvaluate(transform, triangle=True) * ratio)))

    compatible = {
        key: value
        for key, value in full.items()
        if key not in ("keepFaceGroupBorder", "keepCreaseEdge")
    }
    minimal: Dict[str, Any] = {
        "version": 1,
        "percentage": percentage,
        "constructionHistory": bool(use_weights),
    }
    if keep_quads_weight is not None:
        minimal["keepQuadsWeight"] = max(0.0, min(1.0, float(keep_quads_weight)))
    if use_weights:
        minimal.pop("percentage")
        minimal.update(termination=2, triangleCount=full["triangleCount"])
    flags, errors, weights = _reduce(cmds, transform, transform, (full, compatible, minimal),
                                     vertex_weights, coefficient)
    semantic = keep_quads_weight is not None or use_weights
    result = {
        "algorithm": "maya.cmds.polyReduce(semantic_quad)" if semantic else "maya.cmds.polyReduce",
        "requested_remaining_ratio": ratio,
        "reduction_percentage": percentage,
        "applied_flags": flags,
        "fallback_count": len(errors),
        "fallback_errors": errors,
    }
    if semantic:
        result.update(keep_quads_weight=flags.get("keepQuadsWeight"),
                      vertex_weights_applied=bool(weights), vertex_weight_coefficient=coefficient,
                      input_vertex_weights=weights, invert_vertex_weights=bool(weights),
                      face_topology=measure_face_topology(transform))
    return result


def reduce_mesh_faces(
    transform: str,
    face_indices: Sequence[int],
    remaining_ratio: float,
    preserve: Dict[str, Any],
    *,
    keep_quads_weight: Optional[float] = 1.0,
    vertex_weights: Optional[Sequence[float]] = None,
    vertex_weight_coefficient: float = 0.65,
) -> Dict[str, Any]:
    """Reduce only a subset of polygon faces while keeping excluded regions untouched.

    Used as a targeted fallback when whole-mesh ``polyReduce`` collapses thin limbs
    or violates per-region triangle floors: excluded regions stay completely intact
    and border seams are preserved cleanly.

    Args:
        transform: Maya mesh transform path.
        face_indices: Polygon indices eligible for reduction.
        remaining_ratio: Desired remaining ratio for the selected subset in ``(0.05, 0.99)``.
        preserve: Attribute preservation flag dictionary.
        keep_quads_weight: Optional Maya ``keepQuadsWeight`` in ``[0, 1]``.
        vertex_weights: Optional per-vertex protection weights for the mesh.
        vertex_weight_coefficient: Maya ``vertexWeightCoefficient`` strength multiplier.

    Returns:
        Dictionary recording applied algorithm, subset size, flags, and face topology.
    """
    cmds = _cmds()
    components = _compress_face_ranges(transform, face_indices)
    if not components:
        return {
            "algorithm": "maya.cmds.polyReduce(region_subset_noop)",
            "requested_remaining_ratio": float(remaining_ratio),
            "selected_face_count": 0,
            "fallback_count": 0,
            "face_topology": measure_face_topology(transform),
        }

    ratio = max(0.05, min(0.99, float(remaining_ratio)))
    percentage = round((1.0 - ratio) * 100.0, 4)
    use_weights = vertex_weights is not None and len(vertex_weights) > 0

    full: Dict[str, Any] = {
        "version": 1,
        "termination": 0,
        "percentage": percentage,
        "preserveTopology": True,
        "keepBorder": True,
        "keepMapBorder": bool(preserve.get("uv_border", True)),
        "keepHardEdge": bool(preserve.get("hard_edge", True)),
        "keepFaceGroupBorder": bool(preserve.get("material_border", True)),
        "keepCreaseEdge": bool(preserve.get("crease_edge", True)),
        "constructionHistory": bool(use_weights),
    }
    if keep_quads_weight is not None:
        full["keepQuadsWeight"] = max(0.0, min(1.0, float(keep_quads_weight)))

    compatible = {
        key: value
        for key, value in full.items()
        if key not in ("keepFaceGroupBorder", "keepCreaseEdge")
    }
    minimal: Dict[str, Any] = {
        "version": 1,
        "percentage": percentage,
        "preserveTopology": True,
        "keepBorder": True,
        "constructionHistory": bool(use_weights),
    }
    if keep_quads_weight is not None:
        minimal["keepQuadsWeight"] = max(0.0, min(1.0, float(keep_quads_weight)))

    coefficient = max(0.0, float(vertex_weight_coefficient))
    flags, errors, weights = _reduce(cmds, components, transform, (full, compatible, minimal),
                                     vertex_weights, coefficient)
    return {
        "algorithm": "maya.cmds.polyReduce(region_subset)",
        "requested_remaining_ratio": ratio,
        "reduction_percentage": percentage,
        "selected_face_count": len(set(int(f) for f in face_indices if int(f) >= 0)),
        "applied_flags": flags,
        "fallback_count": len(errors),
        "fallback_errors": errors,
        "vertex_weights_applied": bool(weights),
        "vertex_weight_coefficient": coefficient,
        "input_vertex_weights": weights,
        "invert_vertex_weights": bool(weights),
        "face_topology": measure_face_topology(transform),
    }
