"""Plot slowdown versus DRAM for fixed limits and the controller.

Reads a sweep CSV made by workloads/memcached/sweep.sh with an "infinity"
config. Slowdown is paired: each run is compared with the baseline of the
same repeat, so VM drift between repeats cancels out. Fixed limits use their
limit as DRAM (memory.current stays at memory.high); controller runs use the
mean memory.current over the controller's samples.
Usage: python3 controller/plot_tradeoff.py SWEEP.csv [--name pagerank] [--log-y] --out out.png
"""
import argparse
import csv
import statistics as st

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

# Set from the command line at the end of the file.
BASELINE_MIB = 145   # --baseline-mib: memory without a limit
TARGET = None        # --target-line: slowdown where a line is drawn, or None
APP = None           # --app: only the rows of this application (co-located runs)
NAME = "memcached"   # --name: the application in the title and axis label

FIXED = "#257de0"                                  # color of the fixed limits
POLICY_STYLE = [("#f47230", "D"), ("#2ca26a", "s"),   # one color and marker per policy
                ("#8a5cd1", "^"), ("#d1477a", "v")]
TEXT, MUTED, GRID = "#1f1f1f", "#6b6b6b", "#e3e3e3"


def load(path):
    rows = list(csv.DictReader(open(path)))
    if APP is not None:
        rows = [r for r in rows if r.get("app") == APP]
    key = "config" if "config" in rows[0] else "limit"
    base = {r["repeat"]: float(r["req_per_s"]) for r in rows if r[key] == "infinity"}
    points = {}
    for r in rows:
        cfg = r[key]
        if r["repeat"] not in base:
            continue
        slow = (base[r["repeat"]] / float(r["req_per_s"]) - 1) * 100
        if r.get("mean_ram_mib"):
            ram = float(r["mean_ram_mib"])
        elif cfg == "infinity":
            ram = BASELINE_MIB
        else:
            ram = float(cfg.rstrip("M"))
        points.setdefault(cfg, []).append((ram, slow))
    return points


def summary(runs, name=""):
    rams, slows = zip(*runs)
    m = st.mean(slows)
    return st.mean(rams), m, m - min(slows), max(slows) - m, name


def main(srcs, out, log_y=False):
    points = {}
    for src in srcs:
        for k, v in load(src).items():
            points.setdefault(k, []).extend(v)
    fixed = sorted((summary(v, k) for k, v in points.items() if not k.startswith("ctrl")))
    ctrl = sorted(summary(v, k) for k, v in points.items() if k.startswith("ctrl"))

    fig, ax = plt.subplots(figsize=(7, 4.4), dpi=200)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRID)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(colors=MUTED, labelsize=9)

    if TARGET is not None:
        ax.axhline(TARGET, color=MUTED, linewidth=1, linestyle=(0, (4, 3)))
        ax.text(0.99, TARGET, f"{TARGET:g}% target", color=MUTED,
                fontsize=8.5, ha="right", va="bottom", transform=ax.get_yaxis_transform())
    if log_y:
        ax.set_yscale("symlog", linthresh=10)

    # Controller runs that all land within a few MiB (PageRank) cannot be told
    # apart at full scale: draw them again in a zoomed inset, where marker size
    # stands for the target instead of a text label.
    cx = [c[0] for c in ctrl]
    all_x = [f[0] for f in fixed] + cx
    zoom = None
    if len(ctrl) >= 4 and max(cx) - min(cx) < 0.05 * (max(all_x) - min(all_x)):
        zoom = (min(cx) - 0.6, max(f[0] for f in fixed if f[0] >= min(cx) - 0.6) + 0.6)

    def draw_fixed(axis, points, label_all):
        xs, ys, lo, hi, _ = zip(*points)
        axis.plot(xs, ys, color=FIXED, linewidth=2, zorder=2)
        axis.errorbar(xs, ys, yerr=[lo, hi], fmt="o", color=FIXED, markersize=7, capsize=3,
                      markeredgecolor="white", markeredgewidth=2, elinewidth=1.2, zorder=3,
                      label="Fixed memory.high")
        for x, y in zip(xs, ys):
            if not label_all and zoom and zoom[0] <= x <= zoom[1]:
                continue
            base = x == BASELINE_MIB
            name = "no limit" if base else f"{x:.0f} MiB"
            axis.annotate(name, (x, y), textcoords="offset points",
                          xytext=(8, 8 if base else -14), annotation_clip=True,
                          fontsize=8 if label_all else 8.5, color=TEXT)

    # "ctrl-<policy>-t<target>", with "-cold" at the end when the controller did
    # not start from the calibrated limit: one color and marker per policy
    def policy_of(name):
        return name[len("ctrl-"):].split("-t")[0] if name.startswith("ctrl-") else "swap"

    def target_of(name):
        return float(name.removesuffix("-cold").split("-t")[-1]) if "-t" in name else None

    policies = list(dict.fromkeys(policy_of(c[4]) for c in ctrl))
    targets = sorted({target_of(c[4]) for c in ctrl if "-t" in c[4]})

    def draw_ctrl(axis, sized):
        seen = set()
        for x, y, l, h, name in ctrl:
            policy = policy_of(name)
            color, marker = POLICY_STYLE[policies.index(policy) % len(POLICY_STYLE)]
            size = 8
            if sized and "-t" in name and len(targets) > 1:
                size = 5 + 7 * targets.index(target_of(name)) / (len(targets) - 1)
            axis.errorbar([x], [y], yerr=[[l], [h]], fmt=marker, color=color, markersize=size,
                          capsize=3, markeredgecolor="white", markeredgewidth=1.5,
                          elinewidth=1.2, zorder=4, alpha=0.9,
                          label=None if policy in seen else f"Controller ({policy} policy)")
            seen.add(policy)
            if not zoom:
                tag = f"{target_of(name):g}% target" if "-t" in name else "controller"
                if name.endswith("-cold"):
                    tag += ", cold"
                axis.annotate(tag, (x, y), textcoords="offset points",
                              xytext=(-8, 8), ha="right", fontsize=8.5, color=color)

    draw_fixed(ax, fixed, label_all=False)
    draw_ctrl(ax, sized=False)
    if zoom:
        ins = ax.inset_axes([0.47, 0.08, 0.5, 0.5])
        near = [f for f in fixed if zoom[0] <= f[0] <= zoom[1]]
        draw_fixed(ins, near, label_all=True)
        draw_ctrl(ins, sized=True)
        ins.set_xlim(zoom[1], zoom[0])   # inverted, like the main axis
        # y range of the controller points (and their bars); steeper fixed points leave the frame
        ylo = min(c[1] - c[2] for c in ctrl)
        yhi = max(c[1] + c[3] for c in ctrl)
        pad = max(2.0, (yhi - ylo) * 0.6)
        ins.set_ylim(ylo - pad, yhi + pad)
        ins.grid(axis="y", color=GRID, linewidth=0.8)
        ins.tick_params(colors=MUTED, labelsize=7.5)
        for side in ins.spines.values():
            side.set_color(GRID)
        sizes = ", ".join(f"{t:g}" for t in targets)
        ins.set_title(f"zoom (linear); marker size = target: {sizes}%",
                      fontsize=7.5, color=MUTED, loc="left")
        ax.indicate_inset_zoom(ins, edgecolor=MUTED)

    ax.set_xlabel(f"Mean DRAM used by {NAME} (MiB)", color=TEXT, fontsize=9.5)
    ax.set_ylabel("Slowdown vs. no limit (%)", color=TEXT, fontsize=9.5)
    ax.set_title(f"{NAME}: DRAM vs. slowdown (zswap, zstd; mean of runs, bars = min-max)",
                 color=TEXT, fontsize=10, loc="left")
    ax.invert_xaxis()   # less DRAM to the right = more savings
    ax.legend(frameon=False, fontsize=8.5, loc="upper left", labelcolor=TEXT)
    fig.tight_layout()
    fig.savefig(out)
    print(f"saved {out}")
    for x, y, l, h, name in fixed + ctrl:
        print(f"  {name:>18} {x:7.1f} MiB  slowdown {y:6.1f}%  (min {y - l:.1f}, max {y + h:.1f})")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("sweeps", nargs="+")
    ap.add_argument("--out", default="tradeoff.png")
    ap.add_argument("--baseline-mib", type=float, default=145)
    ap.add_argument("--target-line", type=float)
    ap.add_argument("--log-y", action="store_true")
    ap.add_argument("--app", help="keep only the rows with this app column (co-located runs)")
    ap.add_argument("--name", help="application name for the title (default: --app, else memcached)")
    a = ap.parse_args()
    BASELINE_MIB, TARGET, APP = a.baseline_mib, a.target_line, a.app
    NAME = a.name or a.app or "memcached"
    main(a.sweeps, a.out, a.log_y)
