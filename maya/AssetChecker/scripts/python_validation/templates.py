"""Host-owned extrema code and independent oracle fixtures; never execute AI here."""
from copy import deepcopy
from .contracts import VERSION, spec_checked, generated_checked


def extrema_description(logic):
    metric = {"triangle_count": "三角形数", "face_count": "面数", "vertex_count": "頂点数"}[logic["metric"]]
    return metric + ("が最大" if logic["operation"] == "maximum" else "が最小") + "の対象を検出。" + (
        "同数はすべて検出。" if logic["ties"] == "all" else "同数は対象一覧の先頭1つを検出。") + "除外名: " + ("、".join(logic["exclude_names"]) or "なし")


def extrema_code(spec):
    logic = spec["logic"]
    rule = spec["rules"][0]
    function = "max" if logic["operation"] == "maximum" else "min"
    # Interpolated strings are Python literals, never executable fragments.
    return ("def validate(snapshot, params):\n"
        f"    nodes = [n for n in snapshot['nodes'] if n['name'] not in {logic['exclude_names']!r}]\n"
        "    if not nodes:\n        return {'issues': []}\n"
        f"    value = {function}(n[{logic['metric']!r}] for n in nodes)\n"
        f"    selected = [n for n in nodes if n[{logic['metric']!r}] == value]\n" +
        ("    selected = selected[:1]\n" if logic["ties"] == "first" else "") +
        f"    return {{'issues': [{{'target_ids': [n['id']], 'rule_id': {rule['id']!r}, 'severity': {rule['severity']!r}, "
        f"'message': {extrema_description(logic)!r} + ' 計測値: ' + str(value)}} for n in selected]}}\n")


def independent_tests(spec):
    """Expected IDs come from fixed fixtures, not from executing generated code."""
    spec_checked(spec)
    logic, rule = spec["logic"], spec["rules"][0]
    high, low = (30, 10) if logic["operation"] == "maximum" else (10, 30)
    prefix = "fixture"
    while any((prefix + str(i)) in logic["exclude_names"] for i in range(3)):
        prefix += "_"
    rows = [("最大・最小が1つ", [low, high, low], [1]),
            ("同数", [high, low, high], [0, 2] if logic["ties"] == "all" else [0]),
            ("対象が1つ", [0], [0]), ("すべてゼロ", [0, 0], [0, 1] if logic["ties"] == "all" else [0])]
    tests = []
    for name, values, ids in rows:
        nodes = [{"id": f"n{i}", "uuid": f"mock-{i}", "name": prefix + str(i),
                  "path": "|" + prefix + str(i), "type": "mesh", "vertex_count": v,
                  "face_count": v, "triangle_count": v} for i, v in enumerate(values)]
        tests.append({"name": name, "snapshot": {"version": VERSION, "nodes": nodes},
                      "expected": [{"target_ids": [f"n{i}"], "rule_id": rule["id"], "severity": rule["severity"]} for i in ids]})
    if logic["exclude_names"]:
        excluded = deepcopy(tests[2]["snapshot"]["nodes"][0])
        excluded["name"] = logic["exclude_names"][0]
        tests.append({"name": "除外のみ", "snapshot": {"version": VERSION, "nodes": [excluded]}, "expected": []})
        nodes = deepcopy(tests[0]["snapshot"]["nodes"])
        nodes[1]["name"] = logic["exclude_names"][0]
        ids = [0, 2] if logic["ties"] == "all" else [0]
        tests.append({"name": "最大・最小を除外して再集計", "snapshot": {"version": VERSION, "nodes": nodes},
            "expected": [{"target_ids": [f"n{i}"], "rule_id": rule["id"], "severity": rule["severity"]} for i in ids]})
    return tests


def extrema_package(spec):
    return generated_checked({"code": extrema_code(spec), "tests": independent_tests(spec)}, spec)
