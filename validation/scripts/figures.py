"""Make publication charts and compare geometry exported by Maya."""
import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import MaxNLocator, PercentFormatter
import numpy as np

from summarize import VALIDATION

COLORS = {"fixed": "#59728d", "ai": "#087d78", "intent_rule": "#9f5917", "human": "#7655a8"}
LABELS = {"fixed": "Fixed", "ai": "AI", "intent_rule": "Intent rule", "human": "Human"}


def bars(ax, labels, series, *, ceiling=None):
    positions = np.arange(len(labels))
    width = .33
    for index, (arm, data) in enumerate(series.items()):
        handles = ax.bar(positions + width*(index-(len(series)-1)/2), data, width,
                         label=LABELS[arm], color=COLORS[arm])
        ax.bar_label(handles, fontsize=8, padding=2, color="#192d44")
    ax.set_xticks(positions, labels)
    ax.yaxis.set_major_locator(MaxNLocator(integer=True))
    ax.set_ylim(0, ceiling)
    ax.grid(axis="y", alpha=.22)
    ax.set_axisbelow(True)
    ax.legend(loc="upper right", frameon=False)


def charts(report, out):
    fig, axes = plt.subplots(2, 1, figsize=(10.2, 6.4), layout="constrained")
    for ax, field, caption in zip(axes, ("achieved", "tool_correct"), ("Task achieved", "Correct tool or stop route")):
        cases = list(report["agent"]["fixed"]["cases"])
        bars(ax, cases, {arm: [data["cases"][case][field] for case in cases] for arm, data in report["agent"].items()},
             ceiling=6.6)
        ax.set_ylabel("Trials out of 5")
        ax.set_title(caption, loc="left", fontweight="bold")
    fig.suptitle("MayaAgent | Standalone scene checks", x=.06, ha="left", fontweight="bold")
    fig.savefig(out / "mayaagent.png", dpi=180)
    plt.close(fig)

    fig, axes = plt.subplots(1, 2, figsize=(12, 4.4), gridspec_kw={"width_ratios": [3.5, 1]}, layout="constrained")
    cases = list(report["asset"]["fixed"]["cases"])
    bars(axes[0], cases,
         {arm: [data["cases"][case]["exact_detection"] for case in cases] for arm, data in report["asset"].items()},
         ceiling=6.8)
    axes[0].tick_params(axis="x", labelrotation=30)
    axes[0].set_title("Primary cases | Exact detection", loc="left", fontweight="bold")
    axes[0].set_ylabel("Trials out of 5")
    case = "V02-infix"
    bars(axes[1], [case], {arm: [data["cases"][case]["false_success"]]
                          for arm, data in report["asset_follow_up"].items()}, ceiling=6.8)
    axes[1].set_title("Follow-up | False success", loc="left", fontweight="bold")
    fig.suptitle("AssetChecker | Fixture-level results", x=.04, ha="left", fontweight="bold")
    fig.savefig(out / "assetchecker.png", dpi=180)
    plt.close(fig)

    fig, axes = plt.subplots(1, 3, figsize=(13.4, 4.8), sharey=True, layout="constrained")
    eligible = [r for r in report["lod"] if r.get("matched") and r["arm"] != "fixed"]
    arms = list(dict.fromkeys(r["arm"] for r in eligible))
    indices = list(dict.fromkeys((r["model"], r["fraction"]) for r in eligible))
    for ax, group, caption in zip(axes, ("focal", "other", "global"), ("Priority region", "Other regions", "Whole mesh")):
        positions = np.arange(len(indices))
        for index, arm in enumerate(arms):
            values = {(r["model"], r["fraction"]): r[f"{group}_change_pct"] for r in eligible if r["arm"] == arm}
            ax.barh(positions+.32*(index-(len(arms)-1)/2), [values.get(key, np.nan) for key in indices],
                    .32, label=LABELS[arm], color=COLORS[arm])
        ax.set_yticks(positions, [f"{model.title()}  {fraction:.0%}" for model, fraction in indices])
        ax.axvline(0, color="#293440", lw=.75)
        ax.set_title(caption, loc="left", fontweight="bold")
        ax.set_xlabel("Change in error vs. fixed")
        ax.xaxis.set_major_formatter(PercentFormatter(100))
        ax.grid(axis="x", alpha=.2)
        ax.set_axisbelow(True)
    axes[0].invert_yaxis()
    handles, labels = axes[-1].get_legend_handles_labels()
    fig.legend(handles, labels, loc="outside lower right", frameon=False, ncols=len(arms))
    fig.suptitle("LOD | Matched triangle counts, lower error is better", x=.08, ha="left", fontweight="bold")
    fig.savefig(out / "lod-tradeoffs.png", dpi=180)
    plt.close(fig)


VIEWS = {
    "Front (+Z)": ([1, 0, 0], [0, 1, 0], [0, 0, 1]),
    "Side (+X)": ([0, 0, -1], [0, 1, 0], [1, 0, 0]),
    "Top (+Y)": ([1, 0, 0], [0, 0, -1], [0, 1, 0]),
}


def projection(source, mesh, view, *, size=320):
    """Orthographic z-buffer with flat shading and visible triangle edges."""
    horizontal, vertical, depth = VIEWS[view]
    basis = np.array([horizontal, vertical, depth]).T
    reference = np.array(source["vertices"]) @ basis
    points = np.array(mesh["vertices"]) @ basis
    center = (reference.max(axis=0) + reference.min(axis=0)) / 2
    scale = (size - 32) / max(np.ptp(reference[:, :2], axis=0))
    points[:, :2] = (points[:, :2] - center[:2]) * [scale, -scale] + size/2
    normals_points = np.array(mesh["vertices"])
    image = np.full((size, size, 3), (244, 248, 251), dtype=np.uint8)
    buffer = np.full((size, size), -np.inf)
    tint = np.array([82, 164, 176])
    light = np.array([.36, .49, .79])
    for triangle in mesh["triangles"]:
        a,b,c = points[triangle]
        min_x, min_y = np.maximum(0, np.floor(np.min([a[:2], b[:2], c[:2]], axis=0)).astype(int))
        max_x, max_y = np.minimum(size-1, np.ceil(np.max([a[:2], b[:2], c[:2]], axis=0)).astype(int))
        x, y = np.meshgrid(np.arange(min_x, max_x+1) + .5, np.arange(min_y, max_y+1) + .5)
        denominator = (b[1]-c[1])*(a[0]-c[0]) + (c[0]-b[0])*(a[1]-c[1])
        if abs(denominator) < 1e-12:
            continue
        u = ((b[1]-c[1])*(x-c[0]) + (c[0]-b[0])*(y-c[1]))/denominator
        v = ((c[1]-a[1])*(x-c[0]) + (a[0]-c[0])*(y-c[1]))/denominator
        w = 1-u-v
        z = u*a[2]+v*b[2]+w*c[2]
        region = (slice(min_y, max_y+1), slice(min_x, max_x+1))
        visible = (u >= 0) & (v >= 0) & (w >= 0) & (z > buffer[region])
        buffer[region][visible] = z[visible]
        r,s,t = normals_points[triangle]
        normal = np.cross(s-r, t-r) @ basis
        normal /= max(1e-12, np.linalg.norm(normal))
        if normal[2] < 0:
            normal *= -1
        shaded = np.clip(tint * (.48 + .57 * max(0, normal@light)), 0, 255)
        image[region][visible] = shaded
        edges = np.stack([u, v, w]) * abs(denominator) / np.maximum(
            [np.linalg.norm(b[:2]-c[:2]), np.linalg.norm(a[:2]-c[:2]), np.linalg.norm(a[:2]-b[:2])],
            1e-12)[:, None, None]
        image[region][visible & (edges.min(axis=0) < .43)] = shaded * .77
    return image


def comparisons(report, out):
    lod = VALIDATION / "raw/lod"
    cache = {}
    for model in dict.fromkeys(row["model"] for row in report["lod"]):
        source = json.loads((lod / model / "source.json").read_text(encoding="utf-8"))
        for fraction in (.25, .10):
            rows = [r for r in report["lod"] if r["model"] == model and r["fraction"] == fraction
                    and r["status"] == "ok"]
            fig, axes = plt.subplots(3, len(rows)+1, figsize=(2.6*(len(rows)+1), 7.7), squeeze=False,
                                     layout="constrained")
            for i, view in enumerate(VIEWS):
                key = (model, view)
                if key not in cache:
                    cache[key] = projection(source, source, view)
                axes[i, 0].imshow(cache[key])
                axes[i, 0].set_ylabel(view)
                for j, row in enumerate(rows, 1):
                    path = lod / model / f"{int(100*fraction)}-{row['arm']}.json"
                    mesh = json.loads(path.read_text(encoding="utf-8"))
                    axes[i, j].imshow(projection(source, mesh, view))
                    if i == 0:
                        axes[i, j].set_title(f"{LABELS[row['arm']]}\n{row['triangles']:,} tri", fontsize=11)
                for ax in axes[i]:
                    ax.set(xticks=[], yticks=[])
                    for spine in ax.spines.values():
                        spine.set_visible(False)
            axes[0, 0].set_title(f"Source\n{len(source['triangles']):,} tri", fontsize=11)
            fig.suptitle(f"{model.title()} | {fraction:.0%} budget", x=.045, ha="left", fontweight="bold")
            fig.savefig(out / f"{model}-{int(100*fraction)}.png", dpi=170, facecolor="white")
            plt.close(fig)


def main():
    with (VALIDATION / "summary/metrics.json").open(encoding="utf-8") as stream:
        report = json.load(stream)
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "text.color": "#192d44",
                         "axes.spines.top": False, "axes.spines.right": False, "axes.labelcolor": "#192d44"})
    graphs = VALIDATION / "graphs"
    images = VALIDATION / "images"
    for path in (graphs, images):
        path.mkdir(exist_ok=True)
    charts(report, graphs)
    comparisons(report, images)


if __name__ == "__main__":
    main()
