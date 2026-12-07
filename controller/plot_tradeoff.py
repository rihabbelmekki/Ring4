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

BASELINE_MIB = 145   # memory.current of the unlimited run
TARGET = 10          # slowdown target of the controller, in percent
FIXED, CTRL = "#257de0", "#f47230"   # categorical slots 1 and 2
TEXT, MUTED, GRID = "#1f1f1f", "#6b6b6b", "#e3e3e3"


def load(path):
    rows = list(csv.DictReader(open(path)))
    base = {r["repeat"]: float(r["req_per_s"]) for r in rows if r["config"] == "infinity"}
    points = {}
    for r in rows:
        cfg = r["config"]
        slow = (base[r["repeat"]] / float(r["req_per_s"]) - 1) * 100
        if cfg == "infinity":
            ram = BASELINE_MIB
        elif cfg.startswith("ctrl"):
            ram = float(r["mean_ram_mib"])
        else:
            ram = float(cfg.rstrip("M"))
        points.setdefault(cfg, []).append((ram, slow))
    return points


def summary(runs):
    rams, slows = zip(*runs)
    m = st.mean(slows)
    return st.mean(rams), m, m - min(slows), max(slows) - m


def main(src, out):
    points = load(src)
    fixed = sorted((summary(v) for k, v in points.items() if not k.startswith("ctrl")))
    ctrl = [summary(v) for k, v in points.items() if k.startswith("ctrl")]

    fig, ax = plt.subplots(figsize=(7, 4.4), dpi=200)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRID)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(colors=MUTED, labelsize=9)

    ax.axhline(TARGET, color=MUTED, linewidth=1, linestyle=(0, (4, 3)))
    ax.text(0.99, TARGET + 0.8, f"{TARGET}% slowdown target", color=MUTED,
            fontsize=8.5, ha="right", transform=ax.get_yaxis_transform())

    xs, ys, lo, hi = zip(*fixed)
    ax.plot(xs, ys, color=FIXED, linewidth=2, zorder=2)
    ax.errorbar(xs, ys, yerr=[lo, hi], fmt="o", color=FIXED, markersize=7, capsize=3,
                markeredgecolor="white", markeredgewidth=2, elinewidth=1.2, zorder=3,
                label="Fixed memory.high")
    for x, y in zip(xs, ys):
        name = "no limit" if x == BASELINE_MIB else f"{x:.0f} MiB"
        ax.annotate(name, (x, y), textcoords="offset points", xytext=(8, -14),
                    fontsize=8.5, color=TEXT)

    for x, y, l, h in ctrl:
        ax.errorbar([x], [y], yerr=[[l], [h]], fmt="D", color=CTRL, markersize=8, capsize=3,
                    markeredgecolor="white", markeredgewidth=2, elinewidth=1.2, zorder=4,
                    label="P3 controller (swap policy)")
        ax.annotate(f"controller\n{x:.0f} MiB avg", (x, y), textcoords="offset points",
                    xytext=(-10, 10), ha="right", fontsize=8.5, color=TEXT)

    ax.set_xlabel("Mean DRAM used by memcached (MiB)", color=TEXT, fontsize=9.5)
    ax.set_ylabel("Slowdown vs. no limit (%)", color=TEXT, fontsize=9.5)
    ax.set_title("memcached: DRAM vs. slowdown (zswap, zstd; mean of 3 runs, bars = min-max)",
                 color=TEXT, fontsize=10, loc="left")
    ax.invert_xaxis()   # less DRAM to the right = more savings
    ax.legend(frameon=False, fontsize=8.5, loc="upper left", labelcolor=TEXT)
    fig.tight_layout()
    fig.savefig(out)
    print(f"saved {out}")
    for x, y, l, h in fixed + ctrl:
        print(f"  {x:6.1f} MiB  slowdown {y:5.1f}%  (min {y - l:.1f}, max {y + h:.1f})")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "tradeoff.png")
