"""Controlled intent-to-weight experiment using the product's Maya polyReduce adapter."""
from __future__ import annotations

from collections import Counter, defaultdict
import json
import math
import os
from pathlib import Path
from time import perf_counter

from common import BASE_URL, MODEL, append, fingerprint, now, record_call, reset, save

MODELS = {
    "robot": {"regions": {"head": "頭と前面の目・口", "body": "胴", "arms": "両腕", "legs": "両脚"},
              "intent": "小型ロボットの顔を遠景でも判読できるよう、頭の輪郭と顔の細部を優先する。",
              "focal": "head"},
    "jar": {"regions": {"rim": "口縁と首", "body": "胴の曲面", "base": "底の接地部"},
            "intent": "壺の開口部の輪郭を優先し、遠景でも口縁の形が読めるようにする。",
            "focal": "rim"},
    "cover": {"regions": {"mount": "両端の取付フランジ", "top": "上に部品が載る隆起した天面", "sides": "側面と底"},
              "intent": "機械カバーの上に載る部品との接合形状を優先して保つ。",
              "focal": "top"},
}
PRESET = {"weight": 0.5, "description": "uniform neutral vertex weight"}
PRESERVE = {key: True for key in ("topology", "border", "uv_border", "hard_edge", "material_border", "crease_edge")}
COEFFICIENT = 0.65
KEEP_QUADS = 0.0


def add_surface(points, polygons, labels, vertices, faces, regions):
    offset = len(points)
    points.extend(vertices)
    polygons.extend([[index + offset for index in face] for face in faces])
    labels.extend(regions)


def ring_surface(rings, ring_regions, segments, cap=True):
    vertices = [point for ring in rings for point in ring]
    labels = [label for label in ring_regions for _ in range(segments)]
    faces = []
    for i in range(len(rings) - 1):
        for j in range(segments):
            k = (j + 1) % segments
            faces.append([i*segments+j, i*segments+k, (i+1)*segments+k, (i+1)*segments+j])
    if cap:
        faces.extend([list(range(segments - 1, -1, -1)),
                      list(range(len(vertices) - segments, len(vertices)))])
    return vertices, faces, labels


def ellipsoid(center, radius, label, rings=16, segments=32, power=1.0):
    def signed(value):
        return math.copysign(abs(value) ** power, value)

    vertices = []
    for i in range(1, rings):
        phi = math.pi * i / rings
        row = []
        for j in range(segments):
            t = 2 * math.pi * j / segments
            unit = (signed(math.sin(phi) * math.cos(t)), signed(math.cos(phi)),
                    signed(math.sin(phi) * math.sin(t)))
            row.append(tuple(c + r*u for c, r, u in zip(center, radius, unit)))
        vertices.append(row)
    points, faces, labels = ring_surface(vertices, [label] * len(vertices), segments, cap=False)
    top, bottom = len(points), len(points) + 1
    points.extend([(center[0], center[1] + radius[1], center[2]),
                   (center[0], center[1] - radius[1], center[2])])
    labels.extend([label, label])
    end = top - segments
    for j in range(segments):
        k = (j+1) % segments
        faces.extend([[top, k, j], [bottom, end+j, end+k]])
    return points, faces, labels


def fixture_geometry(model):
    if model == "robot":
        points, faces, labels = [], [], []
        parts = [((0, 2.45, 0), (.85,.68,.64), "head", .55),
                 ((0, 1.03, 0), (.88,.79,.54), "body", .40),
                 ((0, 2.27, .63), (.33,.08,.045), "head", .55)]
        for side in (-1, 1):
            parts.extend([((side*.31, 2.58, .64), (.17,.14,.10), "head", 1),
                          ((side*1.08, 1.17, 0), (.27,.61,.28), "arms", .55),
                          ((side*.43, -.20, .13), (.36,.63,.40), "legs", .55)])
        for center, radius, label, power in parts:
            add_surface(points, faces, labels, *ellipsoid(center, radius, label, power=power))
        return points, faces, labels
    if model == "jar":
        outline = [(0, .62), (.08, .82), (.22, .91), (.50, 1.10), (.9, 1.20),
                   (1.3, 1.13), (1.62, .96), (1.82, .70), (2.0, .61), (2.16, .63),
                   (2.22, .72), (2.31, .72), (2.34, .66), (2.32, .56), (2.2, .54),
                   (2.0, .52), (1.81, .60), (1.55, .83), (1.15, 1.01), (.75, 1.02),
                   (.42, .87), (.19, .57)]
        rings, regions = [], []
        for i, (y, radius) in enumerate(outline):
            row = []
            for j in range(64):
                angle = math.tau*j/64
                r = radius * (1 + .035 * math.cos(8*angle) * (1 if y > 1.96 else .4))
                row.append((r*math.cos(angle), y, r*math.sin(angle)))
            rings.append(row)
            regions.append("rim" if y >= 1.96 else "base" if y <= .22 else "body")
        return ring_surface(rings, regions, 64)
    rings, regions = [], []
    for i in range(41):
        x = (i - 20) * .09
        row = []
        for j in range(48):
            t = math.tau*j/48
            flange = .22 * math.exp(-((abs(x)-1.59)/.12)**2)
            cap = .25 * math.exp(-(x/.92)**6) * max(math.cos(t), 0)**9
            y = .46 * math.copysign(abs(math.cos(t))**.55, math.cos(t)) + cap
            z = (.80 + flange) * math.copysign(abs(math.sin(t))**.46, math.sin(t))
            row.append((x, y, z))
        rings.append(row)
        regions.append("mount" if abs(x) >= 1.44 else "sides")
    points, faces, labels = ring_surface(rings, regions, 48)
    labels = ["top" if label != "mount" and point[1] > .46 else label for point, label in zip(points, labels)]
    return points, faces, labels


def create_mesh(cmds, om, model, points, faces):
    mesh = om.MFnMesh()
    mesh.create([om.MPoint(*point) for point in points], [len(f) for f in faces],
                [i for face in faces for i in face])
    fn = om.MFnDagNode(mesh.object())
    node = cmds.rename(om.MFnDagNode(fn.parent(0)).fullPathName(), model)
    # All shapes use positively oriented, soft triangles with no arbitrary hard-edge differences.
    cmds.polyNormal(node, normalMode=2, userNormalMode=0, constructionHistory=False)
    cmds.polyTriangulate(node, constructionHistory=False)
    cmds.polySoftEdge(node, angle=180, constructionHistory=False)
    return node


def mesh_arrays(om, name):
    lookup = om.MSelectionList()
    lookup.add(name)
    dag = lookup.getDagPath(0)
    dag.extendToShape()
    fn = om.MFnMesh(dag)
    vertices = [[point.x, point.y, point.z] for point in fn.getPoints(om.MSpace.kWorld)]
    _, triangles = fn.getTriangles()
    return dag, vertices, [list(triangle) for triangle in zip(*[iter(triangles)]*3)]


def conditions(model, histogram):
    from ai_lod_generator.scripts.ai.lm_studio_client import LMStudioClient

    log = []

    class LoggedClient(LMStudioClient):
        def _request_json(self, method, path, payload=None):
            send = super()._request_json
            return record_call(log, payload, lambda: send(method, path, payload))

    spec = MODELS[model]
    request = {"model_fixture": model, "production_intent": spec["intent"],
               "regions": spec["regions"], "vertices_per_region": histogram,
               "budget_fractions": [.25, .10]}
    messages = [
        {"role": "system", "content": "既知の部位に対するMaya LODの頂点保護重みを決定してください。"
         "0は保護なし、1は最大保護です。JSONオブジェクトだけを返し、weightsには与えたID全ての0〜1の数値、"
         "reasonには制作意図と非優先部位のトレードオフの短い理由を日本語で書いてください。"
         "例: {\"weights\":{\"region_a\":0.9,\"region_b\":0.3},\"reason\":\"理由\"}"},
        {"role": "user", "content": json.dumps(request, ensure_ascii=False, sort_keys=True)},
    ]
    start = perf_counter()
    try:
        client = LoggedClient(BASE_URL, timeout_seconds=22, api_token=os.environ["DEEPSEEK_API_KEY"])
        schema = {"type": "object", "additionalProperties": False, "required": ["weights", "reason"],
                  "properties": {"reason": {"type": "string"}, "weights": {
                      "type": "object", "additionalProperties": False, "required": list(spec["regions"]),
                      "properties": {r: {"type": "number", "minimum": 0, "maximum": 1} for r in spec["regions"]}}}}
        reply = client.chat_json(model=MODEL, messages=messages, schema_name="lod_fixture_weights",
                                 schema=schema, temperature=0)
        weights = check_weights(reply["weights"], spec["regions"])
        if not isinstance(reply["reason"], str) or not reply["reason"].strip():
            raise ValueError("missing reason")
        return {"status": "ok", "weights": weights, "reason": reply["reason"], "api": log,
                "seconds": perf_counter() - start, "request": request}
    except Exception as error:
        return {"status": "error", "error_type": type(error).__name__, "api": log,
                "seconds": perf_counter() - start, "request": request}


def check_weights(weights, regions):
    if set(weights) != set(regions) or not all(type(w) in (int, float) and 0 <= w <= 1 for w in weights.values()):
        raise ValueError("missing, extraneous or invalid region weights")
    return weights


def surface_samples(om, vertices, triangles, labels):
    points = [om.MPoint(*vertex) for vertex in vertices]
    for face in triangles:
        a,b,c = [points[i] for i in face]
        label = Counter(labels[i] for i in face).most_common(1)[0][0]
        area = ((b-a) ^ (c-a)).length() / 2
        yield om.MPoint(*[(a[i] + b[i] + c[i]) / 3 for i in range(3)]), area, label


def topology(om, vertices, triangles, diagonal):
    edges = Counter()
    parent = list(range(len(vertices)))
    def root(node):
        while node != parent[node]:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    area_limit = diagonal**2 * 1e-12
    degenerate = 0
    for a,b,c in triangles:
        for v,w in ((a,b), (b,c), (c,a)):
            edges[tuple(sorted((v,w)))] += 1
            parent[root(w)] = root(v)
        u,v,w = [om.MPoint(*vertices[i]) for i in (a,b,c)]
        degenerate += (((v-u) ^ (w-u)).length() / 2) <= area_limit
    return {"boundary_edges": sum(n == 1 for n in edges.values()),
            "nonmanifold_edges": sum(n > 2 for n in edges.values()),
            "components": len({root(i) for i in range(len(vertices))}),
            "degenerate_triangles": degenerate}


def errors(om, dag, samples, focal, diagonal):
    tree = om.MMeshIntersector()
    tree.create(dag.node(), dag.inclusiveMatrix())
    totals = defaultdict(float)
    area_sums = defaultdict(float)
    for point, area, region in samples:
        hit = tree.getClosestPoint(point).point
        distance = (point - om.MPoint(hit)).length()
        for key in ("all", region, "focal" if region == focal else "other"):
            totals[key] += area*distance
            area_sums[key] += area
    return {key: totals[key]/(area_sums[key]*diagonal) for key in area_sums}


def reduce_trial(cmds, om, source, original_count, target, weights, node):
    from ai_lod_generator.scripts.reducers.maya_poly_reduce import reduce_mesh

    copy = cmds.duplicate(source, name=node)[0]
    started = now()
    start = perf_counter()
    try:
        receipt = reduce_mesh(copy, target/original_count, PRESERVE, keep_quads_weight=KEEP_QUADS,
                              vertex_weights=weights, vertex_weight_coefficient=COEFFICIENT)
        elapsed = perf_counter() - start
        dag, vertices, triangles = mesh_arrays(om, copy)
        if not triangles:
            raise ValueError("empty reduction")
        receipt.pop("input_vertex_weights")
        return copy, dag, vertices, triangles, {"status": "ok", "triangles": len(triangles),
                                                "receipt": receipt, "seconds": elapsed, "started_utc": started}
    except Exception as error:
        cmds.delete(copy)
        return None, None, None, None, {"status": "error", "error_type": type(error).__name__,
                                        "seconds": perf_counter()-start, "started_utc": started}


def signature(receipt):
    flags = receipt["applied_flags"]
    return {key: value for key, value in flags.items() if key != "triangleCount"}


def run(cmds, out: Path, human_path=None, replay_path=None):
    from maya.api import OpenMaya as om

    humans = json.loads(human_path.read_text(encoding="utf-8")) if human_path else {}
    for model, spec in MODELS.items():
        reset(cmds)
        points, faces, labels = fixture_geometry(model)
        source = create_mesh(cmds, om, model, points, faces)
        _, original, triangles = mesh_arrays(om, source)
        if len(original) != len(labels) or any(math.dist(a, b) > 1e-6 for a, b in zip(points, original)):
            raise RuntimeError("Maya vertex order did not match the frozen regions")
        diagonal = math.sqrt(sum((max(ax)-min(ax))**2 for ax in zip(*original)))
        samples = list(surface_samples(om, original, triangles, labels))
        source_hash = fingerprint([original, triangles])
        save(out / model / "source.json", {"vertices": original, "triangles": triangles,
                                          "vertex_regions": labels, "hash": source_hash,
                                          "region_area": {r: sum(a for _, a, l in samples if l == r)
                                                          for r in spec["regions"]},
                                          "topology": topology(om, original, triangles, diagonal)})
        if replay_path:
            previous = json.loads((replay_path / model / "conditions.json").read_text(encoding="utf-8"))
            previous_source = json.loads((replay_path / model / "source.json").read_text(encoding="utf-8"))
            if previous["spec"] != spec or previous_source["hash"] != source_hash:
                raise RuntimeError("Saved decision input does not match the fixture")
            ai = previous["decisions"]["ai"]
            if ai["status"] == "ok":
                check_weights(ai["weights"], spec["regions"])
        else:
            ai = conditions(model, dict(Counter(labels)))
        settings = {"fixed": {"status": "ok", "weights": dict.fromkeys(spec["regions"], PRESET["weight"]),
                              "reason": PRESET["description"], "seconds": 0}, "ai": ai}
        if model in humans:
            settings["human"] = {"status": "ok", "weights": check_weights(humans[model]["weights"], spec["regions"]),
                                 "reason": humans[model].get("reason"), "seconds": None}
        else:
            settings["human"] = {"status": "not_run", "reason": "no independent human settings", "seconds": None}
            settings["intent_rule"] = {"status": "ok", "seconds": 0, "reason": "focal 0.9, other 0.3",
                                       "weights": {r: .9 if r == spec["focal"] else .3 for r in spec["regions"]}}
        save(out / model / "conditions.json", {"spec": spec, "decisions": settings, "ai_replayed": bool(replay_path)})
        weights = {arm: [v["weights"][r] for r in labels] for arm, v in settings.items() if v["status"] == "ok"}
        for fraction in (.25, .10):
            nominal = round(fraction * len(triangles))
            tolerance = max(1, math.floor(.01 * nominal))
            possible = {arm: {} for arm in weights}
            budget = sorted(range(nominal-tolerance, nominal+tolerance+1), key=lambda n: (abs(n-nominal), n))
            chosen = None
            start = perf_counter()
            for requested in budget:
                for arm, field in weights.items():
                    node = f"{model}_{arm}_{int(100*fraction)}_{requested}"
                    output = reduce_trial(cmds, om, source, len(triangles), requested, field, node)
                    claim = output[-1]
                    append(out / "attempts.jsonl", {"model": model, "arm": arm, "fraction": fraction,
                                                   "requested": requested, "nominal": nominal, **claim})
                    if claim["status"] == "ok" and claim["triangles"] not in possible[arm]:
                        possible[arm][claim["triangles"]] = output
                    elif output[0]:
                        cmds.delete(output[0])
                common = set.intersection(*(set(pool) for pool in possible.values()))
                exact = [n for n in common if abs(n-nominal) <= tolerance and
                         all(signature(possible[arm][n][-1]["receipt"]) ==
                             signature(next(iter(possible.values()))[n][-1]["receipt"]) for arm in possible)]
                if exact:
                    chosen = min(exact, key=lambda n: (abs(n-nominal), n))
                    break
            budget_seconds = perf_counter() - start
            for arm, setting in settings.items():
                row = {"model": model, "arm": arm, "fraction": fraction, "status": setting["status"],
                       "original_triangles": len(triangles), "nominal": nominal, "tolerance": tolerance,
                       "common_count": chosen, "budget_search_seconds_all_arms": budget_seconds,
                       "decision_seconds": None if arm == "ai" and replay_path else setting["seconds"],
                       "ai_replayed": bool(replay_path)}
                pool = possible.get(arm, {})
                if pool:
                    count = chosen if chosen is not None else min(pool, key=lambda n: (abs(n-nominal), n))
                    _, dag, vertices, faces, trial = pool[count]
                    path = out / model / f"{int(100*fraction)}-{arm}.json"
                    save(path, {"vertices": vertices, "triangles": faces})
                    row.update(trial, mesh=path.relative_to(out).as_posix(),
                               errors=errors(om, dag, samples, spec["focal"], diagonal),
                               topology=topology(om, vertices, faces, diagonal),
                               source_unchanged=source_hash == fingerprint(list(mesh_arrays(om, source)[1:])))
                elif arm in possible:
                    row["status"] = "no_output"
                append(out / "trials.jsonl", row)
                print(model, fraction, arm, row["status"], row.get("triangles"), "common", chosen, flush=True)
            for pool in possible.values():
                for node, *_ in pool.values():
                    cmds.delete(node)
