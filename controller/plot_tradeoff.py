"""Plot slowdown versus DRAM for fixed limits and the controller.

Reads a sweep CSV made by workloads/memcached/sweep.sh with an "infinity"
config. Slowdown is paired: each run is compared with the baseline of the
same repeat, so VM drift between repeats cancels out. Fixed limits use their
limit as DRAM (memory.current stays at memory.high); controller runs use the
mean memory.current over the controller's samples.
Usage: python3 controller/plot_tradeoff.py results/controller/sweep_X.csv out.png
"""
import csv
import statistics as st
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import argparse

BASELINE_MIB = 145   # default; set with --baseline-mib
TARGET = None        # draw a target line only with --target-line
FIXED, CTRL = "#257de0", "#f47230"   # categorical slots 1 and 2
TEXT, MUTED, GRID = "#1f1f1f", "#6b6b6b", "#e3e3e3"


APP = None    # --app: only the rows of this application (co-located runs)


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

    xs, ys, lo, hi, _ = zip(*fixed)
    ax.plot(xs, ys, color=FIXED, linewidth=2, zorder=2)
    ax.errorbar(xs, ys, yerr=[lo, hi], fmt="o", color=FIXED, markersize=7, capsize=3,
                markeredgecolor="white", markeredgewidth=2, elinewidth=1.2, zorder=3,
                label="Fixed memory.high")
    for x, y in zip(xs, ys):
        name = "no limit" if x == BASELINE_MIB else f"{x:.0f} MiB"
        ax.annotate(name, (x, y), textcoords="offset points", xytext=(8, -14),
                    fontsize=8.5, color=TEXT)

    for i, (x, y, l, h, name) in enumerate(ctrl):
        ax.errorbar([x], [y], yerr=[[l], [h]], fmt="D", color=CTRL, markersize=8, capsize=3,
                    markeredgecolor="white", markeredgewidth=2, elinewidth=1.2, zorder=4,
                    label="P3 controller (swap policy)" if i == 0 else None)
        tag = name.split("-t")[-1] + "% target" if "-t" in name else "controller"
        ax.annotate(tag, (x, y), textcoords="offset points",
                    xytext=(-8, 8), ha="right", fontsize=8.5, color=TEXT)

    ax.set_xlabel("Mean DRAM used by memcached (MiB)", color=TEXT, fontsize=9.5)
    ax.set_ylabel("Slowdown vs. no limit (%)", color=TEXT, fontsize=9.5)
    ax.set_title("memcached: DRAM vs. slowdown (zswap, zstd; mean of runs, bars = min-max)",
                 color=TEXT, fontsize=10, loc="left")
    ax.invert_xaxis()   # less DRAM to the right = more savings
    ax.legend(frameon=False, fontsize=8.5, loc="upper left", labelcolor=TEXT)
    fig.tight_layout()
    fig.savefig(out)
    print(f"saved {out}")
    for x, y, l, h, name in fixed + ctrl:
        print(f"  {name:>14} {x:7.1f} MiB  slowdown {y:6.1f}%  (min {y - l:.1f}, max {y + h:.1f})")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("sweeps", nargs="+")
    ap.add_argument("--out", default="tradeoff.png")
    ap.add_argument("--baseline-mib", type=float, default=145)
    ap.add_argument("--target-line", type=float)
    ap.add_argument("--log-y", action="store_true")
    ap.add_argument("--app")
    a = ap.parse_args()
    BASELINE_MIB, TARGET, APP = a.baseline_mib, a.target_line, a.app
    main(a.sweeps, a.out, a.log_y)
