"""Translate tool results into a deliberately small telemetry schema."""
import hashlib
import math


def validator_id(validator):
    module = str(getattr(validator, "module_name", ""))
    if module.startswith("validator_library."):
        return module
    value = str(getattr(validator, "validator_id", type(validator).__name__))
    return "custom_" + hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def validation(results):
    states = [r.get("state") for r in results]
    return dict(check_count=len(states), success_count=states.count("SUCCESS"),
                warning_count=states.count("WARNING"), finding_count=states.count("FAIL"),
                error_count=states.count("ERROR"), skipped_count=states.count("skipped"), checks=results)


def model_tags(model, vision=None):
    """Group configured model identifiers without sending arbitrary strings."""
    result = {}
    for key, value in (("model_fingerprint", model), ("vision_model_fingerprint", vision)):
        if isinstance(value, str) and value.strip():
            result[key] = hashlib.sha256(value.strip().encode("utf-8")).hexdigest()[:16]
    return result


def _topology(data):
    topology = data.get("topology_quality") or {}
    result = _numbers(topology, ("sliver_ratio", "degenerate_faces", "duplicate_faces", "non_manifold_edges"))
    result["triangle_quality_mean"] = (topology.get("triangle_quality") or {}).get("mean")
    result["aspect_ratio_p95"] = (topology.get("aspect_ratio") or {}).get("p95")
    return result


def requirements(session):
    return dict(requirement_status=session.status, clarification_rounds=session.rounds,
                question_count=len(session.questions), answer_count=len(session.answers),
                requirement_revision=session.revision)


_QUALITY = ("chamfer_distance", "hausdorff_distance", "silhouette_difference",
            "normal_difference", "uv_seam_error", "material_boundary_error",
            "skin_deformation_error", "popping_error", "target_error", "triangle_reduction_ratio",
            "bounding_box_deviation", "surface_area_deviation", "uv_coordinate_deviation",
            "topology_issue_count", "quad_ratio", "pole_count")
_METHODS = {"maya_poly_reduce", "standard_qem", "semantic_qem", "semantic_quad_poly_reduce",
            "semantic_edge_loop_quad", "quality_retriangulation", "semantic_quad", "semantic_edge_loop"}


def _numbers(data, keys):
    return {k: data[k] for k in keys if isinstance(data.get(k), (int, float))
            and math.isfinite(data[k])}


def _lod_rows(meshes, prefix="", scenario=None, attempt=None):
    items, source_indices = [], {}
    for index, mesh in enumerate(meshes, 1):
        source = mesh.get("source")
        key = ("source", source) if isinstance(source, str) and source else ("index", index)
        source_index = source_indices.setdefault(key, len(source_indices) + 1)
        src = mesh.get("source_stats") or {}
        method = mesh.get("method")
        method = method if isinstance(method, str) and method in _METHODS else "other"
        contract = mesh.get("region_contract_result") or {}
        metadata = {r.get("region_id"): r for r in (contract.get("regions") or []) if isinstance(r, dict)}
        for result in mesh.get("lods") or []:
            level = result.get("level")
            if level not in (1, 2, 3):
                continue
            metrics = result.get("selected_metrics") or {}
            numeric = metrics.get("numeric") or {}
            stats = result.get("stats") or {}
            item = dict(item=prefix + "mesh_%d_lod_%d" % (index, level), lod_level=level,
                        method=method, source_index=source_index, source_triangles=src.get("triangles"),
                        source_faces=src.get("faces"), source_vertices=src.get("vertices"),
                        output_faces=stats.get("faces"), output_vertices=stats.get("vertices"),
                        target_remaining_ratio=result.get("target_remaining_ratio"),
                        actual_remaining_ratio=metrics.get("actual_remaining_ratio"),
                        output_triangles=metrics.get("candidate_triangles"), quality_score=metrics.get("score"),
                        generation_seconds=metrics.get("generation_seconds"),
                        numeric_status=result.get("numeric_status"),
                        warning_count=len(result.get("quality_warnings") or []),
                        retry_count=max(0, len(result.get("selection_trace") or []) - 1),
                        adopted_count=int(bool(result.get("human_adopted"))))
            if scenario is not None:
                item.update(scenario_index=scenario, attempt_index=attempt)
            item.update(_numbers(metrics, _QUALITY))
            item.update(_numbers(numeric, _QUALITY))
            item.update(_topology(numeric))
            review = result.get("vlm_review") or {}
            item.update(vlm_status=review.get("status"), vlm_quality_score=review.get("quality_score"),
                        vlm_acceptable=review.get("acceptable"))
            evaluation = result.get("region_evaluation") or {}
            if evaluation.get("status") == "measured":
                item.update(overall_region_score=evaluation.get("overall_score"),
                            mean_region_score=evaluation.get("mean_region_score"),
                            important_lost_region_count=len(evaluation.get("important_lost_region_ids") or []))
                item.update(_numbers(evaluation, ("worst_region_score", "lost_region_count", "global_silhouette_iou")))
            items.append(item)
            for n, (rid, region) in enumerate((evaluation.get("regions") or {}).items(), 1):
                if not isinstance(region, dict):
                    continue
                part = dict(item=item["item"] + "_region_%d" % n, lod_level=level, method=method,
                            source_index=source_index, region_score=region.get("score"),
                            region_sample_count=region.get("sample_count"), output_triangles=region.get("candidate_triangles"))
                if scenario is not None:
                    part.update(scenario_index=scenario, attempt_index=attempt)
                part.update(_numbers(region, ("source_triangles", "normalized_mean_error", "normalized_p95_error",
                           "coverage", "thickness_retention", "silhouette_iou", "triangle_retention",
                           "floor_triangles", "floor_violation", "lost")))
                importance = (metadata.get(rid, {}).get("semantic") or {}).get("importance") or {}
                scores = [v for v in importance.values() if isinstance(v, (int, float)) and math.isfinite(v)]
                if scores:
                    part["region_importance"] = max(scores)
                items.append(part)
    return items


def lod(report):
    meshes = report.get("meshes", []) if isinstance(report, dict) else []
    lods = [r for m in meshes for r in m.get("lods", [])]
    # Missing measurements must not look like a measured zero-triangle mesh.
    sources = {}
    for i, mesh in enumerate(meshes):
        source = mesh.get("source")
        key = ("source", source) if isinstance(source, str) and source else ("index", i)
        sources.setdefault(key, (mesh.get("source_stats") or {}).get("triangles"))
    outputs = [r.get("selected_metrics", {}).get("candidate_triangles") for r in lods]
    def measured_total(values):
        return sum(values) if values and all(type(v) in (int, float) for v in values) else None
    items = _lod_rows(meshes)
    return dict(mesh_count=len(sources), source_triangles=measured_total(list(sources.values())), output_triangles=measured_total(outputs), lods=items,
                target_count=len(lods), adopted_count=sum(bool(r.get("human_adopted")) for r in lods),
                warning_count=sum(len(r.get("quality_warnings", [])) for r in lods),
                error_count=sum(r.get("numeric_status") == "failed" for r in lods))


def lod_experiment(report):
    rows, scenarios, attempts = [], report.get("scenarios") or [], 0
    for si, scenario in enumerate(scenarios, 1):
        for ai, attempt in enumerate(scenario.get("attempts") or []):
            attempts += 1
            group = _lod_rows((attempt.get("phase2_report") or {}).get("meshes") or [],
                              "s%d_a%d_" % (si, ai), si, ai)
            results = {(r.get("method"), r.get("lod_level")): r for r in attempt.get("results") or []}
            for row in group:
                if "_region_" in row["item"]:
                    continue
                data = results.get((row["method"], row["lod_level"]), {})
                measured = data.get("phase3_metrics") or {}
                row.update(_numbers(measured, _QUALITY + ("quality_score",)))
                row.update(_topology(measured))
                row.update(_numbers(data, ("generation_seconds", "target_remaining_ratio")))
                review = data.get("vlm_review") or {}
                if review:
                    row.update(vlm_status=review.get("status"), vlm_quality_score=review.get("quality_score"),
                               vlm_acceptable=review.get("acceptable"))
            rows.extend(group)
    return dict(scenario_count=len(scenarios), attempt_count=attempts, seed=report.get("seed"),
                target_count=sum("_region_" not in r["item"] for r in rows), lods=rows)


def agent_call_metrics(events):
    calls = []
    for event in events:
        if event.get("kind") != "tool_started":
            continue
        target = event.get("target")
        if isinstance(target, str) and target:
            calls.append({"capability": target, "fingerprint": hashlib.sha256(target.encode("utf-8")).hexdigest()[:16]})
    return {"capability_calls": calls, "tool_event_count": len(events)}


def agent(result):
    metrics = dict(tool_calls=result.tool_calls, evidence_count=len(result.evidence),
                   unchecked_count=len(result.unchecked), error_count=len(result.errors),
                   action_count=len(result.executed_actions), agent_status=result.status,
                   claim_count=len(getattr(result, "claims", ())),
                   grounded_claim_count=sum(bool(getattr(c, "evidence_ids", ())) for c in getattr(result, "claims", ())))
    if result.plan:
        metrics["risk"] = result.plan.risk.value
        metrics["planned_action_count"] = len(getattr(result.plan, "actions", ()))
    if result.executed_actions:
        metrics["verification"] = "passed" if result.status == "success" else "unknown"
    status = {"observed": "completed", "success": "completed", "failed": "error",
              "warning": "partial", "no_action": "blocked", "mode_switch_required": "blocked",
              "needs_input": "blocked", "planned": "completed"}.get(result.status, result.status)
    return status, metrics
