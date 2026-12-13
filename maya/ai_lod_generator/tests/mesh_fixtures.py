# -*- coding: utf-8 -*-
"""Pure-Python closed test meshes built as the boundary of a voxel union.

Each shape is one connected manifold quad mesh (one object, no material/skin),
optionally rotated so tests cannot rely on world axes. ``truth`` maps a ground
truth part name to the boxes that build it; faces are labelled by the box that
owns the voxel behind them.
"""
import math

DIRS = (
    ((1, 0, 0), ((1, 0, 0), (1, 1, 0), (1, 1, 1), (1, 0, 1))),
    ((-1, 0, 0), ((0, 0, 0), (0, 0, 1), (0, 1, 1), (0, 1, 0))),
    ((0, 1, 0), ((0, 1, 0), (0, 1, 1), (1, 1, 1), (1, 1, 0))),
    ((0, -1, 0), ((0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1))),
    ((0, 0, 1), ((0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1))),
    ((0, 0, -1), ((0, 0, 0), (0, 1, 0), (1, 1, 0), (1, 0, 0))),
)


def _rotate(point, angles):
    x, y, z = point
    ax, ay, az = angles
    y, z = y * math.cos(ax) - z * math.sin(ax), y * math.sin(ax) + z * math.cos(ax)
    x, z = x * math.cos(ay) + z * math.sin(ay), -x * math.sin(ay) + z * math.cos(ay)
    x, y = x * math.cos(az) - y * math.sin(az), x * math.sin(az) + y * math.cos(az)
    return (x, y, z)


def voxel_mesh(boxes, rotation=(0.0, 0.0, 0.0), scale=1.0, resolution=1):
    """boxes: list of (name, (x0,y0,z0), (x1,y1,z1)) half-open integer ranges.

    ``resolution`` subdivides every unit voxel (more faces, same shape).
    """
    owner = {}
    r = int(resolution)
    scale = scale / float(r)
    for name, low, high in boxes:
        low = tuple(c * r for c in low)
        high = tuple(c * r for c in high)
        for x in range(low[0], high[0]):
            for y in range(low[1], high[1]):
                for z in range(low[2], high[2]):
                    owner.setdefault((x, y, z), name)
    vertex_index, vertices, faces, labels = {}, [], [], []
    for cell in sorted(owner):
        for normal, corners in DIRS:
            neighbour = (cell[0] + normal[0], cell[1] + normal[1], cell[2] + normal[2])
            if neighbour in owner:
                continue
            face = []
            for corner in corners:
                key = (cell[0] + corner[0], cell[1] + corner[1], cell[2] + corner[2])
                if key not in vertex_index:
                    vertex_index[key] = len(vertices)
                    vertices.append(_rotate(tuple(c * scale for c in key), rotation))
                face.append(vertex_index[key])
            faces.append(face)
            labels.append(owner[cell])
    return vertices, faces, labels


def humanoid(rotation=(0.3, 0.7, 0.2), resolution=1):
    boxes = [
        ("torso", (-3, 0, -2), (3, 10, 2)),
        ("head", (-2, 12, -2), (2, 16, 2)),
        ("neck", (-1, 10, -1), (1, 12, 1)),
        ("arm_a", (3, 7, -1), (13, 9, 1)),
        ("arm_b", (-13, 7, -1), (-3, 9, 1)),
        ("leg_a", (1, -12, -1), (3, 0, 1)),
        ("leg_b", (-3, -12, -1), (-1, 0, 1)),
    ]
    return voxel_mesh(boxes, rotation, resolution=resolution)


def quadruped(rotation=(0.0, 1.1, 0.4), resolution=1):
    boxes = [
        ("body", (-8, 0, -3), (8, 5, 3)),
        ("head", (10, 3, -2), (14, 7, 2)),
        ("neck", (8, 2, -1), (10, 6, 1)),
        ("tail", (-18, 3, -1), (-8, 4, 0)),
        ("leg_fa", (5, -8, 1), (7, 0, 3)),
        ("leg_fb", (5, -8, -3), (7, 0, -1)),
        ("leg_ba", (-7, -8, 1), (-5, 0, 3)),
        ("leg_bb", (-7, -8, -3), (-5, 0, -1)),
    ]
    return voxel_mesh(boxes, rotation, resolution=resolution)


def hard_surface(rotation=(0.5, 0.2, 0.9), resolution=1):
    """A crate with a handle bar and an antenna (mechanical, no limbs)."""
    boxes = [
        ("crate", (-6, 0, -4), (6, 6, 4)),
        ("handle_post_a", (-4, 6, -1), (-3, 9, 1)),
        ("handle_post_b", (3, 6, -1), (4, 9, 1)),
        ("handle_bar", (-4, 9, -1), (4, 10, 1)),
        ("antenna", (5, 6, 2), (6, 16, 3)),
    ]
    return voxel_mesh(boxes, rotation, resolution=resolution)


def asymmetric(rotation=(1.2, 0.1, 0.3), resolution=1):
    """One big claw arm, one thin arm, a tail on one side only."""
    boxes = [
        ("torso", (-3, 0, -2), (3, 8, 2)),
        ("claw_arm", (3, 4, -2), (12, 8, 2)),
        ("thin_arm", (-12, 6, 0), (-3, 7, 1)),
        ("tail", (-1, -10, 0), (1, 0, 1)),
        ("head", (-1, 8, -1), (2, 11, 1)),
    ]
    return voxel_mesh(boxes, rotation, resolution=resolution)


FIXTURES = {
    "humanoid": humanoid,
    "quadruped": quadruped,
    "hard_surface": hard_surface,
    "asymmetric": asymmetric,
}


def taubin_smooth(vertices, faces, iterations=12, lam=0.5, mu=-0.53):
    """Topology-preserving smoothing: organic shapes with unchanged face ids/labels."""
    neighbours = [set() for _ in vertices]
    for face in faces:
        for k in range(len(face)):
            a, b = face[k], face[(k + 1) % len(face)]
            neighbours[a].add(b)
            neighbours[b].add(a)
    points = [list(v) for v in vertices]
    for _ in range(iterations):
        for factor in (lam, mu):
            moved = []
            for index, point in enumerate(points):
                ring = neighbours[index]
                if not ring:
                    moved.append(point)
                    continue
                mean = [sum(points[n][i] for n in ring) / len(ring) for i in range(3)]
                moved.append([point[i] + factor * (mean[i] - point[i]) for i in range(3)])
            points = moved
    return [tuple(p) for p in points]


# ---------------------------------------------------------------------------
# Procedural T-pose / A-pose humanoid (smooth capsule shells, Y-up, faces +Z).
# Character LEFT = +X (matches part_render.world_frame lateral axis).
# ---------------------------------------------------------------------------

def _sub3(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _norm3(a):
    n = math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2]) or 1.0
    return (a[0] / n, a[1] / n, a[2] / n)


def _cross3(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _capsule_shell(vertices, faces, labels, name, p0, p1, ru, rv, segments=14, ring_step=0.04):
    """Append a closed capsule shell (elliptical section ru x rv) from p0 to p1."""
    axis = _sub3(p1, p0)
    length = math.sqrt(sum(c * c for c in axis))
    a = _norm3(axis)
    helper = (1.0, 0.0, 0.0) if abs(a[1]) > 0.9 else (0.0, 1.0, 0.0)
    v_dir = _norm3(_cross3(a, helper))
    u_dir = _norm3(_cross3(v_dir, a))
    cap = min(ru, rv)
    rings = []  # (distance from p0, section scale)
    for phi in (math.radians(35), math.radians(70)):
        rings.append((cap * (1 - math.cos(phi)), math.sin(phi)))
    body_len = max(length - 2 * cap, 1e-6)
    n_mid = max(1, int(round(body_len / ring_step)))
    for k in range(n_mid + 1):
        rings.append((cap + body_len * k / n_mid, 1.0))
    for phi in (math.radians(70), math.radians(35)):
        rings.append((length - cap * (1 - math.cos(phi)), math.sin(phi)))
    base = len(vertices)
    start_pole = base
    vertices.append(p0)
    ring_ids = []
    for dist, scale in rings:
        ids = []
        for i in range(segments):
            ang = 2.0 * math.pi * i / segments
            cu, cv = math.cos(ang) * ru * scale, math.sin(ang) * rv * scale
            vertices.append(tuple(p0[c] + a[c] * dist + u_dir[c] * cu + v_dir[c] * cv for c in range(3)))
            ids.append(len(vertices) - 1)
        ring_ids.append(ids)
    end_pole = len(vertices)
    vertices.append(p1)
    centre = tuple(0.5 * (p0[c] + p1[c]) for c in range(3))

    def add(face):
        pts = [vertices[i] for i in face]
        cen = tuple(sum(p[c] for p in pts) / len(pts) for c in range(3))
        nrm = (0.0, 0.0, 0.0)
        for k in range(len(pts)):
            q, r = pts[k], pts[(k + 1) % len(pts)]
            nrm = (nrm[0] + (q[1] - r[1]) * (q[2] + r[2]), nrm[1] + (q[2] - r[2]) * (q[0] + r[0]),
                   nrm[2] + (q[0] - r[0]) * (q[1] + r[1]))
        out = _sub3(cen, tuple(centre[c] + a[c] * sum((cen[k] - centre[k]) * a[k] for k in range(3))
                               for c in range(3)))
        if cap and sum(nrm[c] * out[c] for c in range(3)) < 0:
            face = list(reversed(face))
        faces.append(face)
        labels.append(name)

    first, last = ring_ids[0], ring_ids[-1]
    for i in range(segments):
        add([start_pole, first[(i + 1) % segments], first[i]])
    for r in range(len(ring_ids) - 1):
        lo, hi = ring_ids[r], ring_ids[r + 1]
        for i in range(segments):
            j = (i + 1) % segments
            add([lo[i], lo[j], hi[j], hi[i]])
    for i in range(segments):
        add([end_pole, last[i], last[(i + 1) % segments]])


def humanoid_tpose(pose="T", segments=14, ring_step=0.04):
    """Procedural humanoid, ~H=1.8 units tall, feet at y=0, facing +Z, left = +X.

    Returns ``(vertices, polygons, labels)`` where ``labels`` are ground-truth part names:
    head, neck, torso, {l,r}_upper_arm/forearm/hand, {l,r}_thigh/shin/foot.
    ``pose="A"`` drops the arms 35 degrees below horizontal. ~3-5k faces at the defaults.
    """
    vertices, faces, labels = [], [], []
    shell = lambda *args, **kw: _capsule_shell(vertices, faces, labels, *args, segments=segments,
                                               ring_step=ring_step, **kw)
    shell("torso", (0.0, 0.80, 0.0), (0.0, 1.52, 0.0), 0.17, 0.11)
    shell("neck", (0.0, 1.46, 0.0), (0.0, 1.66, 0.01), 0.045, 0.045)
    shell("head", (0.0, 1.58, 0.015), (0.0, 1.80, 0.015), 0.085, 0.10)
    drop = math.radians(35.0) if str(pose).upper() == "A" else 0.0
    for side, sign, tag in (("l", 1.0, "l"), ("r", -1.0, "r")):
        shoulder = (sign * 0.14, 1.43, 0.0)

        def along(dist):
            return (shoulder[0] + sign * dist * math.cos(drop), shoulder[1] - dist * math.sin(drop), 0.0)
        shell(tag + "_upper_arm", along(0.0), along(0.40), 0.05, 0.05)
        shell(tag + "_forearm", along(0.38), along(0.68), 0.04, 0.04)
        shell(tag + "_hand", along(0.66), along(0.80), 0.016, 0.045)
        x = sign * 0.12
        shell(tag + "_thigh", (x, 0.95, 0.0), (x, 0.50, 0.0), 0.07, 0.07)
        shell(tag + "_shin", (x, 0.52, 0.0), (x, 0.10, 0.0), 0.055, 0.055)
        shell(tag + "_foot", (x, 0.045, -0.04), (x, 0.045, 0.20), 0.045, 0.05)
    return vertices, faces, labels


def sphere_mesh(radius=1.0, segments=24, rings=16):
    """UV sphere (non-humanoid negative control)."""
    vertices, faces = [(0.0, radius, 0.0)], []
    for r in range(1, rings):
        theta = math.pi * r / rings
        for s in range(segments):
            phi = 2 * math.pi * s / segments
            vertices.append((radius * math.sin(theta) * math.cos(phi), radius * math.cos(theta),
                             radius * math.sin(theta) * math.sin(phi)))
    vertices.append((0.0, -radius, 0.0))
    top, bottom = 0, len(vertices) - 1
    for s in range(segments):
        faces.append([top, 1 + s, 1 + (s + 1) % segments])
    for r in range(rings - 2):
        for s in range(segments):
            a, b = 1 + r * segments + s, 1 + r * segments + (s + 1) % segments
            faces.append([a, b, b + segments, a + segments])
    last = 1 + (rings - 2) * segments
    for s in range(segments):
        faces.append([bottom, last + (s + 1) % segments, last + s])
    return vertices, faces
