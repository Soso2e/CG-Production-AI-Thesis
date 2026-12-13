"""Run the no-AI importance counterfactuals in Maya 2026 standalone."""
import argparse
import hashlib
import json
import statistics
import sys
import time
from collections import Counter
from pathlib import Path


def digest(data):
    return hashlib.sha256(json.dumps(data, separators=(",", ":")).encode()).hexdigest()


def summarize(values):
    histogram = [0] * 10
    for value in values:
        histogram[min(9, max(0, int(value * 10)))] += 1
    return {"count": len(values), "minimum": min(values), "maximum": max(values),
            "mean": statistics.fmean(values), "stddev": statistics.pstdev(values),
            "histogram_0_to_1": histogram, "sha256": digest(values)}


def region(point, human):
    x, y, _ = point
    if human:
        if y >= 157:
            return "head"
        if 74 <= y <= 148 and abs(x) >= 28:
            return "left_arm" if x > 0 else "right_arm"
        if y < 78:
            return "legs"
    else:
        if y >= 0.18:
            return "head"
        if abs(x) >= 0.18:
            return "left_arm" if x > 0 else "right_arm"
    return "body"


def centroid(vertices, face):
    return tuple(sum(vertices[v][axis] for v in face) / len(face) for axis in range(3))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--scene", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(args.repo / "maya"))
    import maya.standalone
    maya.standalone.initialize()
    try:
        run(args)
    finally:
        maya.standalone.uninitialize()


def run(args):
    from maya import cmds
    from ai_lod_generator.scripts.semantic import map_builder, part_render, part_workflow, workflow
    from ai_lod_generator.scripts.reducers import maya_poly_reduce, maya_semantic_qem, region_budget, semantic_vertex_weights as weights
    from ai_lod_generator.scripts.region_metrics import surface_pair

    cmds.file(str(args.scene), open=True, force=True, executeScriptNodes=False, loadReferenceDepth="none", prompt=False)
    cases = {
        "A": {}, "B": {"head": 1}, "C": {"head": 0},
        "D": {"left_arm": 1, "right_arm": 0}, "E": {"left_arm": 0, "right_arm": 1},
        "F": {}, "G": {},
    }
    preserve = {k: True for k in ("border", "uv_border", "material_border", "hard_edge", "crease_edge", "topology")}
    out = {"maya": cmds.about(version=True), "preserve": preserve, "sources": {}, "maps": {}, "rows": []}
    for human in (False, True):
        source = "|humanBody" if human else cmds.polyPlane(sx=24, sy=24, ax=(0, 0, 1), name="importanceFixture")[0]
        mesh = part_workflow.mesh_data(source)
        vertices, polygons = mesh["vertices"], mesh["polygons"]
        labels = [region(centroid(vertices, f), human) for f in polygons]
        original = maya_semantic_qem.extract_mesh(source)
        source_tris = Counter(region(centroid(vertices, f), human) for f in original["faces"])
        source_points = set(vertices)
        vertex_truth = [region(point, human) for point in vertices]
        adjacency = part_workflow.fast_adjacency(mesh)
        frame = part_render.world_frame(vertices, up_axis=part_workflow.scene_up_axis())
        views = part_render.THREE_VIEW_NAMES
        source_buffers = part_render.render_views(vertices, polygons, frame, views, size=96)
        out["sources"][source] = {"hash": digest(mesh), "triangle_counts": source_tris, "vertices": len(vertices)}
        out["sources"][source]["regional_vertices"] = Counter(vertex_truth)
        default = workflow.generate_semantic_map(source, "", "third_person_character", {"evaluation_mode": "rule_based"},
                                                 image_sink=lambda *_: "benchmark")
        assert default["planning"]["mode"] != "ai_assisted", "AI-off reused AI labels"
        contract = default["region_contract"]
        for mode in ("single", "combined"):
            active = {k: float(mode == "combined" or k == weights.CHANNELS[0]) for k in weights.CHANNELS}
            for case, overrides in cases.items():
                fill = {"B": 0, "C": 1, "F": 0, "G": 1}.get(case, .5)
                values = [overrides.get(label, fill) for label in labels]
                sem = {
                    "channels": {channel: values if weight else [0.0] * len(values)
                                 for channel, weight in active.items()},
                    "manual_overrides": [{"face": i, "channel": weights.CHANNELS[0], "value": value}
                                         for i, value in enumerate(values)] if mode == "single" else [],
                    "combined_overrides": {str(i): value for i, value in enumerate(values)}
                    if mode == "combined" else {},
                }
                sem["component_projection"] = {
                    ch: map_builder.project_faces_to_components(values, adjacency["face_vertices"], adjacency["face_edges"],
                                                                len(vertices), mesh["edge_count"])
                    for ch, values in sem["channels"].items()}
                case_key = f"{source}/{mode}/{case}"
                out["maps"][case_key] = {
                    "face": summarize(values),
                    "face_by_ground_truth": {
                        label: summarize([value for region_id, value in zip(labels, values) if region_id == label])
                        for label in sorted(set(labels))},
                    "projection": {
                        channel: {name: summarize(components[name + "_values"]) for name in ("vertex", "edge")}
                        for channel, components in sem["component_projection"].items()
                    },
                }
                report = {"semantic_map": sem, "region_contract": contract}
                for ratio in (.75, .50, .25, .10):
                    started = time.perf_counter()
                    alloc = region_budget.allocate_lod_budget(contract, ratio, policy="balanced", ui_channel_weights=active)
                    plan = weights.compute_budget_guided_vertex_weights(
                        report, len(vertices), ratio, faces=polygons, face_region=contract["face_region"],
                        budget_allocation=alloc, ui_weights=active)
                    node = cmds.duplicate(source, returnRootsOnly=True)[0]
                    reducer = maya_poly_reduce.reduce_mesh(
                        node, ratio, preserve, keep_quads_weight=1, vertex_weights=plan["vertex_weights"],
                        vertex_weight_coefficient=plan["adaptive_profile"]["vertex_weight_coefficient"])
                    result = maya_semantic_qem.extract_mesh(node)
                    points, triangles = result["vertices"], result["faces"]
                    elapsed = time.perf_counter() - started
                    region_tris = Counter(region(centroid(points, f), human) for f in triangles)
                    kept_vertices = Counter(region(tuple(v), human) for v in points if tuple(v) in source_points)
                    geometry = part_workflow.mesh_data(node)
                    buffers = part_render.render_views(geometry["vertices"], geometry["polygons"], frame, views,
                                                      size=96, span=source_buffers[0]["span"])
                    iou = {}
                    for view, a, b in zip(views, source_buffers, buffers):
                        pairs = [(x >= 0, y >= 0) for x, y in zip(a["face_ids"], b["face_ids"])]
                        union = sum(x or y for x, y in pairs)
                        iou[view] = sum(x and y for x, y in pairs) / union if union else None
                    row = dict(source=source, mode=mode, case=case, ratio=ratio,
                               triangles=len(triangles), vertices=len(points), regional_triangles=region_tris,
                               exact_coordinate_retention=kept_vertices, point_hash=digest(points),
                               topology_hash=digest(triangles), weight_summary=summarize(plan["vertex_weights"]),
                               weight_by_ground_truth={
                                   label: summarize([v for r, v in zip(vertex_truth, plan["vertex_weights"]) if r == label])
                                   for label in sorted(set(vertex_truth))},
                               adaptive_profile=plan["adaptive_profile"],
                               budget=alloc["regions"], target_triangles=round(ratio * len(original["faces"])),
                               map_hash=digest(sem["channels"]), silhouette_iou=iou,
                               surface=surface_pair(source, node, limit=96),
                               reducer_flags=reducer["applied_flags"], elapsed_seconds=elapsed)
                    out["rows"].append(row)
                    cmds.delete(node)
        assert digest(part_workflow.mesh_data(source)) == out["sources"][source]["hash"]
        print(source, len(out["rows"]), flush=True)
        args.result.write_text(json.dumps(out, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
