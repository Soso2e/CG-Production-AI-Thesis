# -*- coding: utf-8 -*-
"""Maya-facing orchestration for Semantic LOD Phase 1."""
from __future__ import annotations

from typing import Any, Dict, Iterable, Optional

from . import (contract, importance_layers, importance_pipeline, intent_planner, map_builder, part_workflow,
               presets, region_detector, visualization, skin_weights)

try:
    from .. import report, scene_analyzer
except (ImportError, ValueError):
    import report  # type: ignore
    import scene_analyzer  # type: ignore


def _public_regions(regions):
    return [
        {
            "id": item.get("id"),
            "label": item.get("label"),
            "source": item.get("source"),
            "face_count": len(item.get("face_indices") or []),
            "face_indices": list(item.get("face_indices") or []),
            "metadata": item.get("metadata") or {},
        }
        for item in regions
    ]


def _enriched_pins(user_landmarks, region_contract):
    """Landmarks carrying ``face_id`` (and preset ``key``) for the humanoid template."""
    source = list(user_landmarks or []) or list((region_contract or {}).get("user_landmarks") or [])
    pins = []
    for item in source:
        try:
            face_id = int(item.get("face_id", -1))
        except (TypeError, ValueError):
            continue
        if face_id >= 0:
            pins.append(dict(item, face_id=face_id))
    return pins


def _project_components(report: Dict[str, Any], semantic_map: Dict[str, Any], mesh=None) -> None:
    """(Re)compute ``component_projection`` for every channel of ``semantic_map`` in place."""
    stats = report["source_stats"]
    if mesh is None:
        try:
            mesh = part_workflow.mesh_data(report["source"])
        except Exception:
            mesh = None
    adjacency = (part_workflow.fast_adjacency(mesh) if mesh is not None
                 else region_detector.topology_adjacency(report["source"]))
    semantic_map["component_projection"] = {
        channel: map_builder.project_faces_to_components(
            values, adjacency["face_vertices"], adjacency["face_edges"],
            vertex_count=int(stats.get("vertices", 0)), edge_count=int(stats.get("edges", 0)))
        for channel, values in semantic_map["channels"].items()
    }


def _refresh_from_layers(report: Dict[str, Any], layers: Dict[str, Any], mesh=None) -> Dict[str, Any]:
    """Store ``layers`` in the report and rebuild the legacy semantic map from them."""
    old = report.get("semantic_map") or {}
    report["importance_layers"] = layers
    semantic_map = importance_layers.to_semantic_map(
        layers, old.get("region_assignments") or (), old.get("unresolved_region_ids") or ())
    _project_components(report, semantic_map, mesh)
    report["semantic_map"] = semantic_map
    return report


def generate_semantic_map(
    transform: str,
    user_prompt: str,
    preset_name: str,
    ai_settings: Dict[str, Any],
    client=None,
    tool_version: str = "0.4.0",
    part_segmentation: bool = True,
    image_sink=None,
    cancel=None,
    user_landmarks=None,
) -> Dict[str, Any]:
    stats = scene_analyzer.analyze_mesh(transform)
    skin = skin_weights.read_skin(transform, mapping=ai_settings.get('joint_name_mapping'),
                                  aliases=ai_settings.get('joint_aliases'))
    regions = region_detector.discover_region_candidates(transform, skin_data=skin)
    region_contract = None
    part_error = ""
    mesh = None
    if part_segmentation and image_sink is None:
        try:
            from .. import run_log
        except (ImportError, ValueError):
            import run_log  # type: ignore
        image_sink = run_log.save_map_image
    if part_segmentation:
        # Default path: geometry part segmentation + AI labels (region contract).
        # Material/Set/Skin regions are only hints, so a single-object,
        # single-material, unskinned mesh is fully supported.
        try:
            mesh = part_workflow.mesh_data(transform)
            region_contract, sheet_png = part_workflow.build_document(
                transform, user_prompt, preset_name, ai_settings, hints=regions, data=mesh, client=client,
                cancel=cancel, user_landmarks=user_landmarks, reuse="user_only")
            if sheet_png is not None and image_sink is not None:
                region_contract.setdefault("preview", {})["image"] = image_sink(sheet_png, transform)
        except Exception as exc:  # explicit, reported fallback to the metadata-only path
            if type(exc).__name__ in ("Cancelled",):
                raise
            region_contract = None
            part_error = "%s: %s" % (type(exc).__name__, exc)
    if region_contract is not None:
        plan = presets.build_fallback_plan(preset_name, user_prompt, [])
        plan["priority_regions"] = contract.to_priority_regions(region_contract)
        plan["reasoning"] = "geometry part segmentation + %s labels" % region_contract["ai"]["mode"]
        ai_state = region_contract["ai"]
        planning = {
            "mode": "ai_assisted" if ai_state["mode"] in ("vlm", "llm") else "preset_fallback",
            "fallback_used": ai_state["mode"] == "fallback",
            "fallback_reason": ai_state.get("reason", ""),
            "model": ai_state.get("model", ""),
            "plan": plan,
            "labelling_mode": ai_state["mode"],
        }
        regions = [
            {"id": r["region_id"], "label": (r.get("semantic") or {}).get("label", r["region_id"]),
             "source": "geometry_part", "face_indices": r["face_indices"],
             "metadata": {"role": r.get("role")}}
            for r in contract.partition_regions(region_contract)
        ] + regions
    else:
        planning = intent_planner.plan_production_intent(
            user_prompt=user_prompt,
            preset_name=preset_name,
            source_stats=stats,
            regions=regions,
            ai_settings=ai_settings,
            client=client,
        )
    semantic_map = map_builder.build_face_map(
        face_count=int(stats.get("faces", 0)),
        regions=regions,
        plan=planning["plan"],
        deformation_importance=skin.get('deformation_importance'),
    )

    layers = None
    layer_info: Dict[str, Any] = {}
    layer_error = ""
    try:
        # Importance Map v2: continuous base (template / region semantics) + AI policy layer.
        if mesh is None:
            mesh = part_workflow.mesh_data(transform)
        if len(mesh["polygons"]) != int(stats.get("faces", 0)):
            raise ValueError("mesh face count differs from analysed faces")
        layers, layer_info = importance_pipeline.build_layers(
            mesh, part_workflow.scene_up_axis(), region_contract=region_contract,
            skin_deformation=skin.get('deformation_importance'),
            pins=_enriched_pins(user_landmarks, region_contract),
            user_prompt=user_prompt, preset=preset_name, ai_settings=ai_settings, client=client)
        semantic_map = importance_layers.to_semantic_map(
            layers, semantic_map.get("region_assignments") or (), semantic_map.get("unresolved_region_ids") or ())
    except Exception as exc:  # explicit, reported fallback to the legacy piecewise map
        if type(exc).__name__ in ("Cancelled",):
            raise
        layers = None
        layer_error = "%s: %s" % (type(exc).__name__, exc)

    adjacency = (part_workflow.fast_adjacency(mesh) if mesh is not None
                 else region_detector.topology_adjacency(transform))
    projected = {}
    for channel, values in semantic_map["channels"].items():
        projected[channel] = map_builder.project_faces_to_components(
            values,
            adjacency["face_vertices"],
            adjacency["face_edges"],
            vertex_count=int(stats.get("vertices", 0)),
            edge_count=int(stats.get("edges", 0)),
        )
    semantic_map["component_projection"] = projected

    result = {
        "tool": "AI LOD Generator",
        "version": tool_version,
        "feature": "semantic_lod_phase1",
        "generated_at": report.timestamp(),
        "source": transform,
        "source_stats": stats,
        "preset": preset_name,
        "production_intent": str(user_prompt).strip(),
        "planning": planning,
        "regions": _public_regions(regions),
        "semantic_map": semantic_map,
        "skin_analysis": {k: v for k, v in skin.items() if k != 'regions'},
        "region_contract": region_contract,
        "part_segmentation_error": part_error,
        "limitations": [
            "Skin importance estimates weight-transition risk, not pose deformation error.",
            "SkinCluster/BlendShape transfer and measured skin deformation error remain unsupported.",
            "Vertex colors are displayed on a duplicate overlay, not the source mesh.",
        ] + ([skin.get('reason','Skin analysis unavailable')] if skin.get('status')=='ambiguous' else [])
          + (["Part segmentation failed, metadata-only regions used: " + part_error] if part_error else [])
          + ([region_contract["ai"].get("notice", "")] if region_contract and region_contract["ai"]["mode"] == "fallback" else [])
          + (["Importance layers unavailable, legacy region map used: " + layer_error] if layer_error else []),
    }
    if layers is not None:
        result["importance_layers"] = layers
        result["importance_info"] = layer_info
    return result


def apply_manual_override(
    semantic_report: Dict[str, Any],
    channel: str,
    face_indices: Iterable[int],
    value: float,
) -> Dict[str, Any]:
    layers = semantic_report.get("importance_layers")
    if layers:
        faces = [int(f) for f in face_indices]
        return _refresh_from_layers(
            semantic_report, importance_layers.paint(layers, channel, faces, float(value), mode="set"))
    semantic_map = map_builder.apply_face_override(
        semantic_report["semantic_map"],
        channel,
        face_indices,
        value,
    )
    transform = semantic_report["source"]
    adjacency = region_detector.topology_adjacency(transform)
    stats = semantic_report["source_stats"]
    semantic_map["component_projection"][channel] = map_builder.project_faces_to_components(
        semantic_map["channels"][channel],
        adjacency["face_vertices"],
        adjacency["face_edges"],
        vertex_count=int(stats.get("vertices", 0)),
        edge_count=int(stats.get("edges", 0)),
    )
    semantic_report["semantic_map"] = semantic_map
    return semantic_report


def visualize(semantic_report: Dict[str, Any], channel: str) -> str:
    return visualization.create_overlay(
        semantic_report["source"],
        semantic_report["semantic_map"],
        channel,
    )


def selected_faces(semantic_report: Dict[str, Any], selection: Optional[Iterable[str]] = None):
    return region_detector.selected_face_indices(semantic_report["source"], selection=selection)


def apply_region_contract(semantic_report: Dict[str, Any], document: Dict[str, Any]) -> Dict[str, Any]:
    """Rebuild the importance map from an edited region contract (UI corrections).

    Returns a new report; the caller replaces the map, which invalidates any
    earlier plan approval by design.
    """
    from copy import deepcopy
    errors = contract.validate(document)
    if errors:
        raise ValueError("Region contract invalid: " + "; ".join(errors[:5]))
    report = deepcopy(semantic_report)
    stats = report["source_stats"]
    if int(stats.get("faces", 0)) != len(document.get("face_region") or []):
        raise ValueError("Region contract does not match the analysed mesh.")
    report["region_contract"] = deepcopy(document)
    plan = report["planning"]["plan"]
    plan["priority_regions"] = contract.to_priority_regions(document)
    report["planning"]["user_edited"] = any(
        (r.get("semantic") or {}).get("label_source") == "user" for r in contract.partition_regions(document))
    others = [r for r in report.get("regions", []) if r.get("source") != "geometry_part"]
    regions = [
        {"id": r["region_id"], "label": (r.get("semantic") or {}).get("label", r["region_id"]),
         "source": "geometry_part", "face_indices": r["face_indices"], "metadata": {"role": r.get("role")}}
        for r in contract.partition_regions(document)
    ] + others
    semantic_map = map_builder.build_face_map(
        face_count=int(stats.get("faces", 0)), regions=regions, plan=plan,
        deformation_importance=(report.get("skin_analysis") or {}).get("deformation_importance"))
    mesh = part_workflow.mesh_data(report["source"])
    adjacency = part_workflow.fast_adjacency(mesh)
    semantic_map["component_projection"] = {
        channel: map_builder.project_faces_to_components(
            values, adjacency["face_vertices"], adjacency["face_edges"],
            vertex_count=int(stats.get("vertices", 0)), edge_count=int(stats.get("edges", 0)))
        for channel, values in semantic_map["channels"].items()
    }
    report["semantic_map"] = semantic_map
    report["regions"] = _public_regions(regions)
    layers = report.get("importance_layers")
    if layers and int(layers.get("face_count", -1)) == int(stats.get("faces", 0)):
        try:
            fresh, info = importance_pipeline.build_layers(
                mesh, part_workflow.scene_up_axis(), region_contract=document,
                skin_deformation=(report.get("skin_analysis") or {}).get("deformation_importance"),
                pins=_enriched_pins(None, document), base_only=True)
            merged = importance_pipeline.rebuild_base(layers, fresh)
            report["importance_info"] = dict(report.get("importance_info") or {}, rebuilt_base=info)
            _refresh_from_layers(report, merged, mesh)
        except Exception as exc:
            report.setdefault("limitations", []).append(
                "Importance layers not rebuilt from region contract: %s: %s" % (type(exc).__name__, exc))
    return report


def apply_suggestions(semantic_report: Dict[str, Any], suggestions: Iterable[Dict[str, Any]],
                      mesh=None) -> Dict[str, Any]:
    """Accept AI/rule suggestions into the AI layer. Returns a new report (input is not modified)."""
    from copy import deepcopy
    layers = semantic_report.get("importance_layers")
    if not layers:
        raise ValueError("Importance layers are not available; generate the importance map first.")
    report = deepcopy(semantic_report)
    updated = importance_layers.apply_suggestions(layers, list(suggestions))
    return _refresh_from_layers(report, updated, mesh)


def propose_from_paint(semantic_report: Dict[str, Any], ai_settings: Dict[str, Any], client=None) -> Dict[str, Any]:
    """Ask the AI director to interpret the user's hand painting (never raises for AI failures)."""
    from . import ai_director
    layers = semantic_report.get("importance_layers")
    if not layers:
        return {"mode": "fallback", "reason": "重要度レイヤーがありません", "suggestions": []}
    summary = importance_layers.user_delta_summary(layers)
    labels = sorted({label for label in layers.get("face_labels") or [] if label})
    return ai_director.propose_from_user_deltas(
        summary, labels, semantic_report.get("production_intent", ""), ai_settings, client=client)


def critique_lod(semantic_report: Dict[str, Any], lod_node: str, ai_settings: Dict[str, Any],
                 client=None) -> Dict[str, Any]:
    """Measure ``lod_node`` against the source and let the AI director critique it.

    Returns ``{"mode","reason","suggestions","issues","summary","stats"}`` and stores the summary in
    ``semantic_report["lod_feedback"]``.
    """
    from . import ai_director, lod_feedback
    layers = semantic_report.get("importance_layers")
    up_axis = part_workflow.scene_up_axis()
    feedback = lod_feedback.evaluate_maya(semantic_report["source"], lod_node, layers, up_axis, with_images=True)
    images = feedback.get("images") or {}
    pngs = [images[k] for k in ("error_png", "comparison_png") if images.get(k)]
    payload = {"stats": feedback["stats"], "summary": feedback["summary"]}
    result = ai_director.critique_lod(payload, pngs, semantic_report.get("production_intent", ""),
                                      ai_settings, client=client)
    semantic_report["lod_feedback"] = {"lod_node": lod_node, "summary": feedback["summary"],
                                       "worst": feedback["stats"][:8], "mode": result.get("mode", "fallback")}
    return {"mode": result.get("mode", "fallback"), "reason": result.get("reason", ""),
            "suggestions": list(result.get("suggestions") or []), "issues": list(result.get("issues") or []),
            "summary": feedback["summary"], "stats": feedback["stats"]}
