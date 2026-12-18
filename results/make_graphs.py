#!/usr/bin/env python3
"""make_graphs.py - draw every graph of results/, and write results/cost.csv.

Usage, from anywhere:  python3 results/make_graphs.py [NAME ...]
NAME is a function below without "graph_", for example: slowdown cost.

It reads only the tables and raw files of this folder. The slowdown is always
"times slower": time / time without a limit, or speed without a limit / speed.
For PageRank it is the total time of the trials, as for the two others.
"""
import csv
import glob
import gzip
import json
import re
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
from matplotlib.ticker import FixedLocator, NullLocator

HERE = Path(__file__).resolve().parent
APPS = ("memcached", "pagerank", "stream")
NAME = {"memcached": "memcached", "pagerank": "PageRank", "stream": "STREAM"}
COLOR = {"memcached": "C0", "pagerank": "C1", "stream": "C2"}
POLICIES = ("swap", "psi", "combined")
PCOLOR = dict(zip(POLICIES, ("C0", "C1", "C2")))
THREADS = (1, 2, 4, 8)
FULL = {"memcached": 993, "pagerank": 558.1, "stream": 513}          # memory without a limit, 12-CPU VM (MiB)
CTRL_FULL = {"memcached": 993.0, "pagerank": 556.1, "stream": 512.2}  # mean memory of the no-limit runs, controller VMs

plt.rcParams.update({"font.size": 13, "axes.titlesize": 15, "axes.labelsize": 13.5, "legend.fontsize": 13,
                     "lines.linewidth": 2.2, "lines.markersize": 7, "axes.axisbelow": True,
                     "grid.color": "0.8", "grid.linestyle": "--", "axes.unicode_minus": False,
                     "figure.constrained_layout.use": True})


# ---- data ------------------------------------------------------------------------
def fixed_limits(app):
    """{threads: [row]} of fixed-limits.txt, no limit first, then the largest limit."""
    out = defaultdict(list)
    for line in (HERE / app / "fixed-limits.txt").read_text().splitlines()[2:]:
        c = line.split()
        num = lambda x: None if x == "-" else float(x)
        out[int(c[0])].append({"limit": num(c[1].replace("none", "-")), "slow": 1 + float(c[6]) / 100, "psi": float(c[8]),
                               "zswpin": float(c[9]), "comp99": num(c[12]), "decomp99": num(c[13])})
    return out


def signals():
    """{(app, threads): [row]} of signals.txt: the mean time of one zswap operation."""
    out, key = defaultdict(list), None
    for line in (HERE / "signals.txt").read_text().splitlines():
        if m := re.match(r"(\w+), (\d+) threads", line):
            key = m[1], int(m[2])
        elif re.match(r"\d", line):
            c = line.split()
            out[key].append({"limit": c[0], "comp": float(c[6]), "decomp": float(c[7])})
    return out


def sweep(path):
    """{config: (mean slowdown as a fraction, mean RAM in MiB or None)} of a table of runs.
    Each run is compared with the no-limit run of the same repeat, or with their mean."""
    rows = list(csv.DictReader(open(HERE / path)))
    base, out = defaultdict(list), defaultdict(list)
    for r in rows:
        if r["config"] == "infinity":
            base[r["repeat"]].append(float(r["req_per_s"]))
    base = {k: st.mean(v) for k, v in base.items()}
    for r in rows:
        if r["config"] != "infinity":
            slow = base.get(r["repeat"], st.mean(base.values())) / float(r["req_per_s"]) - 1
            out[r["config"]].append((slow, float(r["mean_ram_mib"]) if r.get("mean_ram_mib") else None))
    return {c: (st.mean(s for s, _ in v), st.mean(m for _, m in v) if v[0][1] else None) for c, v in out.items()}


def controller(path, policy):
    """[(target in %, slowdown, RAM)] of one policy, smallest target first."""
    found = ((re.fullmatch(rf"ctrl-{policy}-t(\d+)", c), v) for c, v in sweep(path).items())
    return sorted((int(m[1]), *v) for m, v in found if m)


def fixed(*paths):
    """[(limit in MiB, slowdown)] of the fixed limits of one or more tables, largest first."""
    return sorted(((float(c[:-1]), v[0]) for p in paths for c, v in sweep(p).items() if c.endswith("M")), reverse=True)


FINAL = {app: f"{app}/controller-1t.csv" for app in APPS} | {"pagerank": "pagerank/controller-mean-1t.csv"}
CTRL_FIXED = {"memcached": ["memcached/controller-1t.csv"], "pagerank": ["pagerank/calibration-runs-mean-1t.csv"],
              "stream": ["stream/calibration-fine-runs-1t.csv", "stream/calibration-runs-1t.csv"]}


def decisions(path):
    """Samples of one controller run: seconds since the start, limit, memory, swap-ins/s, phase."""
    rows = list(csv.DictReader(open(path)))
    t0 = datetime.fromisoformat(rows[0]["timestamp"])
    return [{"t": (datetime.fromisoformat(r["timestamp"]) - t0).total_seconds(), "limit": float(r["new_limit_mib"]),
             "memory": float(r["memory_current_mib"]), "phase": r["phase"],
             "rate": None if r["swap_rate"] == "n/a" else float(r["swap_rate"])} for r in rows]


# ---- drawing ---------------------------------------------------------------------
def save(fig, path):
    out = HERE / path
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=160, metadata={"Software": None})
    plt.close(fig)
    print("saved", out.relative_to(HERE.parent))


def times(axis, ticks, power=False):
    axis.set_major_locator(FixedLocator(ticks))
    axis.set_minor_locator(NullLocator())
    axis.set_ticklabels([f"{t:g}×" for t in ticks])


def percent(axis):
    axis.set_major_formatter(lambda v, _: f"{v:g}%")


def top_legend(fig, handles, labels=None, ncol=None):
    labels = labels or [h.get_label() for h in handles]
    fig.legend(handles, labels, loc="outside upper center", ncol=ncol or len(handles), borderpad=0.5, columnspacing=1.6)


def bar_labels(ax, xs, ys, texts, size=13):
    for x, y, t in zip(xs, ys, texts):
        ax.annotate(t, (x, max(y, 0)), (0, 3), textcoords="offset points", ha="center", va="bottom", fontsize=size)


def graph_slowdown():
    """Each workload alone, all limits and thread counts."""
    fig, axes = plt.subplots(1, 3, figsize=(11, 5), sharey=True)
    for ax, app in zip(axes, APPS):
        data, shades = fixed_limits(app), plt.get_cmap({"memcached": "Blues", "pagerank": "Oranges", "stream": "Greens"}[app])
        for t, shade in zip(THREADS, (0.42, 0.6, 0.78, 0.98)):
            ax.plot([100 * (r["limit"] or FULL[app]) / FULL[app] for r in data[t]], [max(r["slow"], 1) for r in data[t]],
                    "o-", color=shades(shade))
        ax.set_yscale("log")
        ax.set_ylim(0.85, 260)
        times(ax.yaxis, [1, 2, 5, 10, 20, 50, 100, 200])
        ax.invert_xaxis()
        percent(ax.xaxis)
        ax.set_title(NAME[app])
        ax.grid()
    axes[1].set_xticks([100, 98, 96])
    axes[1].set_xlabel("memory limit (% of full memory use)")
    axes[0].set_ylabel("slowdown")
    top_legend(fig, [plt.Line2D([], [], color=str(g), marker="o") for g in (0.7, 0.5, 0.3, 0.05)], ["1 thread", "2", "4", "8"])
    save(fig, "graphs/slowdown.png")


def graph_signals():
    """Which signal follows the slowdown: PSI or the swap-in rate."""
    fig, axes = plt.subplots(1, 2, figsize=(11, 5))
    for app in APPS:
        rows = fixed_limits(app)[1]
        rows = [rows[0]] + sorted((r for r in rows[1:] if r["zswpin"] > 100), key=lambda r: r["slow"])
        for ax, key, scale in zip(axes, ("psi", "zswpin"), (1, 1000)):
            ax.plot([max(r["slow"], 1) for r in rows], [r[key] / scale for r in rows], "o-", color=COLOR[app], label=NAME[app])
    for ax, title in zip(axes, ("PSI full", "Swap-ins per second")):
        ax.set_xscale("log")
        times(ax.xaxis, [1, 2, 5, 10, 20, 50, 100])
        ax.set_title(title)
        ax.set_xlabel("slowdown")
        ax.grid()
    axes[0].set_ylim(0, 100)
    percent(axes[0].yaxis)
    axes[1].set_ylim(0, 60)
    axes[1].yaxis.set_major_formatter(lambda v, _: f"{v:g}k" if v else "0")
    top_legend(fig, axes[0].get_lines())
    save(fig, "graphs/signals.png")


NEAR_95 = {"memcached": ("934M", 934), "pagerank": ("95", 530), "stream": ("489M", 489)}


def stored_ratio(app):
    """Bytes of the pages sent to zswap / bytes of their compressed copies, near 95%, 1 thread."""
    if app == "memcached":
        runs = [json.load(open(f)) for f in glob.glob(str(HERE / "memcached/raw/fixed-limits/*.json"))]
        maps = [d["trace_run"] for d in runs
                if d["settings"]["server_threads"] == 1 and d["settings"]["memory.high"] == 934 * 2**20]
    elif app == "pagerank":
        runs = json.load(open(HERE / "pagerank/raw/fixed-limits/pagerank-1t.json"))["runs"]
        maps = [r["trace"]["maps"] for r in runs if str(r["budget"]) == "95"]
    else:
        groups = json.load(gzip.open(HERE / "stream/raw/fixed-limits/stream-1t.json.gz"))["configurations"]
        maps = [t["zswap_trace"]["raw_maps"] for g in groups if g["memory_high_mib"] == 489 for t in g["trials"]]
    total = lambda name: sum(sum(m[name].values()) if isinstance(m[name], dict) else m[name] for m in maps)
    return 4096 * total("@comp_pages") / total("@comp_bytes")


def graph_tracer():
    """What differs between the workloads at about the same limit."""
    sig, rows = signals(), {}
    for app in APPS:
        label, limit = NEAR_95[app]
        row = next(r for r in fixed_limits(app)[1] if r["limit"] == limit)
        rows[app] = row | next(r for r in sig[app, 1] if r["limit"] == label) | {"saved": 100 * (1 - 1 / stored_ratio(app))}
    fig, axes = plt.subplots(1, 4, figsize=(14, 3.9), sharey=True)
    ys = [2, 1, 0]
    panels = (("Slowdown", "slow", "times slower", lambda v: f"{v:.1f}×" if v < 2 else f"{v:.0f}×"),
              ("Swap-ins per second", "zswpin", "swap-ins per second", lambda v: f"{round(v, -2):,.0f}"),
              ("Latency per page", None, "microseconds (µs)", None),
              ("Space saved per page", "saved", "% of a 4 KiB page", lambda v: f"{v:.0f}%"))
    for ax, (title, key, label, text) in zip(axes, panels):
        for y, app in zip(ys, APPS):
            bars = [(y, rows[app][key], 0.6, 1, text)] if key else [
                (y + 0.17, rows[app]["comp"], 0.34, 1, "{:.1f}".format),
                (y - 0.17, rows[app]["decomp"], 0.34, 0.45, "{:.1f}".format)]
            for yy, v, h, alpha, fmt in bars:
                ax.barh(yy, v, h, color=COLOR[app], alpha=alpha)
                ax.annotate(fmt(v), (v, yy), (4, 0), textcoords="offset points", va="center",
                            fontsize=12.5)
        ax.set_title(title)
        ax.set_xlabel(label)
        ax.set_xlim(0, ax.get_xlim()[1] * 1.28)
    axes[1].xaxis.set_major_formatter(lambda v, _: f"{v:,.0f}")
    axes[1].set_xticks([0, 25000, 50000])
    axes[0].set_yticks(ys, [NAME[a] for a in APPS], fontsize=15)
    axes[2].legend([Patch(color="0.5"), Patch(color="0.5", alpha=0.45)], ["compress", "decompress"],
                   fontsize=10.5, loc="lower right")
    fig.suptitle("1 thread, limit at about 95% of full memory use", fontsize=13)
    save(fig, "graphs/tracer.png")


def graph_overview():
    """The graph of the main README: the best compression is not the smallest slowdown."""
    apps = ("stream", "memcached", "pagerank")          # best compression first
    ratio = [stored_ratio(app) for app in apps]
    slow = [next(r["slow"] for r in fixed_limits(app)[1] if r["limit"] == NEAR_95[app][1]) for app in apps]
    fig, axes = plt.subplots(1, 2, figsize=(11, 3.1), sharey=True)
    fig.get_layout_engine().set(wspace=0.08)
    panels = (("Compression", ratio), ("Slowdown with about 5% less RAM", slow))
    for ax, (title, vals) in zip(axes, panels):
        ax.barh([2, 1, 0], vals, 0.56, color=[COLOR[a] for a in apps])
        for y, v in zip((2, 1, 0), vals):
            ax.annotate(f"{v:.1f}×" if v < 10 else f"{v:.0f}×", (v, y), (6, 0), textcoords="offset points",
                        va="center", fontsize=15)
        ax.set_title(title, loc="left", pad=10)
        ax.set_xlim(0, max(vals) * 1.16)
        ax.set_xticks([])
        ax.spines[["top", "right", "bottom"]].set_visible(False)
        ax.tick_params(left=False)
    axes[0].set_yticks([2, 1, 0], [NAME[a] for a in apps], fontsize=15)
    save(fig, "graphs/overview.png")


def graph_latency():
    """Time of one zswap operation for each thread count."""
    sig = signals()
    fig, axes = plt.subplots(1, 3, figsize=(11, 4.8), sharey=True)
    for ax, app in zip(axes, APPS):
        label, limit = NEAR_95[app]
        for i, (key, alpha) in enumerate((("comp", 1), ("decomp", 0.45))):
            xs = [j + (i - 0.5) * 0.38 for j in range(4)]
            mean = [next(r for r in sig[app, t] if r["limit"] == label)[key] for t in THREADS]
            p99 = [next(r for r in fixed_limits(app)[t] if r["limit"] == limit)[key + "99"] for t in THREADS]
            ax.bar(xs, mean, 0.36, color=COLOR[app], alpha=alpha)
            bar_labels(ax, xs, mean, [f"{v:.0f}" for v in mean], 11.5)
            ax.plot(xs, p99, "_", color="black", markersize=15, markeredgewidth=2.2)
        ax.set_xticks(range(4), THREADS)
        ax.set_title(NAME[app])
        ax.grid(axis="y")
    axes[0].set_ylabel("time per page (µs)")
    axes[1].set_xlabel("threads")
    top_legend(fig, [Patch(color="0.4"), Patch(color="0.4", alpha=0.45),
                     plt.Line2D([], [], color="black", marker="_", ls="", ms=15, mew=2.2)],
               ["compress, mean", "decompress, mean", "99% of the operations are faster"])
    save(fig, "graphs/latency.png")


def graph_tradeoff():
    """RAM saved against slowdown: the controller and the fixed limits, on the same VM."""
    fig, axes = plt.subplots(1, 3, figsize=(12, 5))
    for ax, app in zip(axes, APPS):
        full = CTRL_FULL[app]
        pts = [(0, 1.0)] + [(100 * (1 - lim / full), 1 + s) for lim, s in fixed(*CTRL_FIXED[app]) if lim < full]
        pts = [p for p in pts if p[0] < {"memcached": 100, "pagerank": 2, "stream": 1}[app]]
        ax.plot(*zip(*pts), "s-", color="0.25", markerfacecolor="white", markersize=8, linewidth=1.4,
                label="fixed limit", zorder=2)
        for policy in POLICIES:
            c = controller(FINAL[app], policy)
            ax.plot([100 * (1 - ram / full) for _, _, ram in c], [1 + s for _, s, _ in c], "o", color=PCOLOR[policy],
                    label=f"controller, {policy}", zorder=3, alpha=0.9)
        ax.set_title(NAME[app])
        percent(ax.xaxis)
        ax.grid()
    axes[0].set_ylim(0.9, 3.1)
    times(axes[0].yaxis, [1, 1.5, 2, 2.5, 3])
    axes[1].set_yscale("log")
    axes[1].set_ylim(0.85, 24)
    times(axes[1].yaxis, [1, 2, 5, 10, 20])
    axes[2].set_yscale("log")
    axes[2].set_ylim(0.8, 130)
    times(axes[2].yaxis, [1, 2, 5, 10, 20, 50, 100])
    axes[0].set_ylabel("slowdown")
    axes[1].set_xlabel("RAM saved (% of full memory use)")
    top_legend(fig, axes[0].get_lines())
    save(fig, "graphs/tradeoff.png")


def cost_points(app):
    """The fixed limits, then the controller: two {setting: (RAM, slowdown)}, both
    as fractions (RAM of the full memory use)."""
    full = CTRL_FULL[app]
    fix = {f"{lim:g} MiB": (lim / full, max(s, 0)) for lim, s in fixed(*CTRL_FIXED[app]) if lim < full}
    ctrl = {f"{p}, {t}% target": (ram / full, max(s, 0)) for p in POLICIES for t, s, ram in controller(FINAL[app], p)}
    return fix, ctrl


def extra_cost(point, a):
    """a x RAM + b x slowdown, minus the cost of no limit (a), with b = 1 - a."""
    return a * point[0] + (1 - a) * point[1] - a


def graph_cost():
    """cost = a x RAM + b x slowdown, a + b = 1, against no limit. Also writes cost.csv."""
    xs = [i / 400 for i in range(401)]
    fig, axes = plt.subplots(1, 3, figsize=(12, 5.4), sharey=True)
    for ax, app in zip(axes, APPS):
        for points, color in zip(cost_points(app), ("C1", "C0")):
            lo = [min(extra_cost(p, a) for p in points.values()) for a in xs]
            hi = [max(extra_cost(p, a) for p in points.values()) for a in xs]
            ax.fill_between(xs, lo, hi, color=color, alpha=0.4, linewidth=0)
            ax.plot(xs, lo, color=color, linewidth=1.4)
            ax.plot(xs, hi, color=color, linewidth=1.4)
        ax.axhline(0, color="black", linewidth=2.4)
        ax.set_yscale("symlog", linthresh=2, linscale=1.6)
        ax.set_ylim(-0.7, 500)
        ax.yaxis.set_major_locator(FixedLocator([-0.5, 0, 0.5, 1, 1.5, 2, 10, 100]))
        ax.yaxis.set_minor_locator(NullLocator())
        ax.set_yticklabels(["0.5 cheaper", "same as\nno limit", "0.5 more", "1 more", "1.5 more", "2 more",
                            "10 more", "100 more"])
        ax.set_xlim(0, 1)
        ticks = (0, 0.25, 0.5, 0.75, 1)
        first = app == "memcached"
        names = ("a = ", "b = ") if first else ("", "")      # only once, on the first tick
        ax.set_xticks(ticks, [f"{'' if t else names[0]}{t:g}\n{'' if t else names[1]}{1 - t:g}" for t in ticks])
        ax.set_title(NAME[app])
        ax.grid()
    axes[0].set_ylabel("cost minus cost of no limit")
    axes[1].set_xlabel("Top row: a, the weight of RAM.   Bottom row: b, the weight of slowdown.")
    top_legend(fig, [plt.Line2D([], [], color="black"), Patch(color="C1", alpha=0.4), Patch(color="C0", alpha=0.4)],
               ["no limit", "all our fixed limits", "all our controller targets"])
    save(fig, "graphs/cost.png")
    with open(HERE / "cost.csv", "w", newline="") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(["workload", "a", "b", "cost_no_limit", "cheapest_fixed_limit", "fixed_cost",
                      "cheapest_controller", "controller_cost"])
        for app in APPS:
            for a in (0, 0.25, 0.5, 0.7, 0.75, 0.8, 0.9, 0.95, 0.99, 1):
                row = [app, a, round(1 - a, 2), a]
                for points in cost_points(app):
                    best = min(points, key=lambda c: extra_cost(points[c], a))
                    row += [best, f"{extra_cost(points[best], a) + a:.4f}"]
                out.writerow(row)


def graph_together():
    """The three at the same time, under a limit on their parent cgroup."""
    runs = []
    for line in (HERE / "together/runs.txt").read_text().splitlines()[1:]:
        c = line.split()
        speeds = [None if c[i] == "-" else float(c[i]) for i in (2, 6, 10)]
        runs.append((c[1], dict(zip(("memcached", "stream", "pagerank"), speeds))))
    is_alone = lambda v: sum(x is not None for x in v.values()) == 1
    alone = {a: st.mean(v[a] for _, v in runs if v[a] and is_alone(v)) for a in APPS}
    fig, ax = plt.subplots(figsize=(10, 5.6))
    ticks, labels = [], []
    for j, (key, _) in enumerate((("none", 0), ("1855M", 90), ("1649M", 80))):
        for i, app in enumerate(APPS):
            vals = [100 * v[app] / alone[app] for lim, v in runs if lim == key and None not in v.values()]
            x = j + (i - 1) * 0.28
            ax.bar(x, st.mean(vals), 0.26, color=COLOR[app])
            ax.plot([x] * len(vals), vals, "o", color="black", markerfacecolor="white", markersize=6.5,
                    markeredgewidth=1.6)
            ticks.append(x)
            labels.append(f"{st.mean(vals):.0f}%")
    ax.axhline(100, color="0.2", linestyle="--", linewidth=1.3)
    ax.text(2.4, 102, "alone", ha="right", color="0.2")
    ax.set_xticks(ticks, labels)
    for j, text in enumerate(("no limit", "90% of their memory", "80% of their memory")):
        ax.text(j, -0.15, text, transform=ax.get_xaxis_transform(), ha="center")
    ax.set_xlabel(" ", labelpad=14)
    ax.set_ylim(0, 112)
    percent(ax.yaxis)
    ax.set_title("Speed when the three run together")
    ax.grid(axis="y")
    top_legend(fig, [plt.Line2D([], [], color="black", marker="o", markerfacecolor="white", ls="", mew=1.6)]
               + [Patch(color=COLOR[a]) for a in APPS], ["one run"] + [NAME[a] for a in APPS])
    save(fig, "together/graphs/together.png")


def limit_bars(app, points, title, path, ymax):
    fig, ax = plt.subplots(figsize=(9, 5.2))
    ys = [1 + s for _, s in points]
    ax.bar(range(len(ys)), ys, 0.6, color=COLOR[app])
    bar_labels(ax, range(len(ys)), ys, [f"{y:.1f}×" if y < 9.95 else f"{y:.0f}×" for y in ys], 14)
    ax.set_xticks(range(len(ys)), [f"{lim:g}" for lim, _ in points])
    ax.set_ylim(0, ymax)
    ax.set_xlabel("memory.high (MiB)")
    ax.set_ylabel("time / time with no limit")
    ax.set_title(title)
    ax.grid(axis="y")
    save(fig, path)


def graph_limits():
    """The limits of each workload where its slowdown starts, 1 thread."""
    rows = fixed_limits("memcached")[1][1:]
    limit_bars("memcached", [(r["limit"], r["slow"] - 1) for r in rows], "memcached, 1 thread",
               "memcached/graphs/limits.png", 5.4)
    pts = [p for p in fixed(*CTRL_FIXED["pagerank"]) if p[0] > 550]
    limit_bars("pagerank", pts, "PageRank, 1 thread (calibration runs)", "pagerank/graphs/limits.png", 6.2)
    pts = (fixed("stream/calibration-fine-runs-1t.csv")
           + [p for p in fixed("stream/calibration-runs-1t.csv") if p[0] == 512])
    limit_bars("stream", pts, "STREAM, 1 thread (calibration runs)", "stream/graphs/limits.png", 54)


def graph_memcached_controller():
    """Does memcached stay under the target, and how much RAM does it save."""
    fig, (a, b) = plt.subplots(1, 2, figsize=(11, 5.2))
    for policy in POLICIES:
        c = controller(FINAL["memcached"], policy)
        a.plot([t for t, _, _ in c], [100 * s for _, s, _ in c], "o-", color=PCOLOR[policy], label=policy)
        b.plot([100 * (1 - ram / 993) for _, _, ram in c], [100 * s for _, s, _ in c], "o-", color=PCOLOR[policy])
    f = fixed(*CTRL_FIXED["memcached"])
    b.plot([100 * (1 - lim / 993) for lim, _ in f], [100 * s for _, s in f], "s", color="0.2", markerfacecolor="white",
           markersize=10, markeredgewidth=2, label="fixed limit")
    a.plot([0, 215], [0, 215], "--", color="0.2", linewidth=1.3)
    a.text(118, 128, "target", rotation=41, ha="center", va="center", color="0.2")
    a.set_xlim(0, 215)
    a.set_xticks([10, 30, 100, 200])
    a.set_xlabel("slowdown target (%)")
    a.set_title("Measured slowdown")
    b.set_xlabel("RAM saved")
    b.set_title("Slowdown for RAM saved")
    b.set_xlim(-2, 54)
    percent(b.xaxis)
    for ax in (a, b):
        ax.set_ylim(0, 215)
        ax.set_yticks(range(0, 201, 50))
        percent(ax.yaxis)
        ax.grid()
    top_legend(fig, a.get_lines()[:3] + b.get_lines()[3:])
    save(fig, "memcached/graphs/controller.png")


def graph_memcached_trace():
    """One controller run of memcached over time."""
    path = next(r["decisions"] for r in csv.DictReader(open(HERE / "memcached/controller-1t.csv"))
                if r["config"] == "ctrl-swap-t100" and r["repeat"] == "1")
    d = decisions(HERE.parent / path)
    fig, (a, b) = plt.subplots(2, 1, figsize=(10, 6.6), sharex=True, height_ratios=(3, 2))
    ts = [r["t"] for r in d]
    a.step(ts, [r["limit"] for r in d], where="post", color="C0", label="memory.high, set by the controller")
    a.plot(ts, [r["memory"] for r in d], "--", color="0.3", linewidth=1.6, label="memory used")
    known = [r for r in d if r["rate"] is not None]
    b.plot([r["t"] for r in known], [r["rate"] / 1000 for r in known], color="C0")
    for phase, color, text in (("warmup", "C1", "warm-up"), ("settle", "C2", "settling"), ("measure", "C0", "measured")):
        inside = [r["t"] for r in d if r["phase"] == phase]
        later = [t for t in ts if t > inside[-1]]
        end = later[0] if later else inside[-1]
        for ax in (a, b):
            ax.axvspan(inside[0], end, color=color, alpha=0.08, linewidth=0)
        a.text((inside[0] + end) / 2, 0.95, text, transform=a.get_xaxis_transform(), ha="center", va="top")
    top = max(r["limit"] for r in d)
    low = min(r["limit"] for r in d)
    a.set_ylim(low - 60, top + 70)
    a.set_ylabel("MiB")
    b.set_ylabel("swap-ins per second")
    b.yaxis.set_major_formatter(lambda v, _: f"{v:g}k" if v else "0")
    b.set_ylim(0, None)
    b.set_xlabel("seconds since the controller started")
    a.set_title("memcached, swap policy, 100% target, one run")
    for ax in (a, b):
        ax.grid()
    top_legend(fig, a.get_lines())
    save(fig, "memcached/graphs/controller-trace.png")


def graph_stream_controller():
    """STREAM with the three versions of the controller."""
    groups = (("first controller\n(waits 12 s)", "stream/old/controller-v1/controller-1t.csv"),
              ("cliff mode\n(reacts after 6 s)", "stream/old/controller-v2/controller-1t.csv"),
              ("cliff mode,\nstarts at 513.25 MiB", "stream/controller-1t.csv"))
    fig, ax = plt.subplots(figsize=(10, 5.6))
    for i, policy in enumerate(POLICIES):
        ys = [100 * st.mean(s for _, s, _ in controller(p, policy)) for _, p in groups]
        xs = [j + (i - 1) * 0.28 for j in range(3)]
        ax.bar(xs, ys, 0.26, color=PCOLOR[policy], label=policy)
        bar_labels(ax, xs, ys, [f"{y:.0f}%" for y in ys], 14)
    ax.set_xticks(range(3), [g[0] for g in groups])
    ax.set_ylim(0, 40)
    percent(ax.yaxis)
    ax.set_ylabel("slowdown")
    ax.set_title("STREAM with the controller (no RAM saved)")
    ax.grid(axis="y")
    top_legend(fig, ax.containers, POLICIES)
    save(fig, "stream/graphs/controller.png")


def graph_stream_trace():
    """What each version of the controller does to STREAM's limit."""
    fig, ax = plt.subplots(figsize=(10, 5.2))
    versions = (("first controller", "old/controller-v1/raw", "1t-t1-513M", "C3"),
                ("cliff mode", "old/controller-v2/raw", "1t-v2-t1-513M", "C1"),
                ("cliff mode, starts at 513.25 MiB", "raw/controller", "1t-v3-t1-513.25M", "C2"))
    for label, folder, tail, color in versions:
        d = decisions(HERE / f"stream/{folder}/ctrl-swap-t100-{tail}-r1.decisions.csv")
        ax.step([r["t"] for r in d], [r["limit"] for r in d], "o-", where="post", color=color, label=label, markersize=5)
    ax.axhline(513.25, color="0.2", linestyle="--", linewidth=1.3)
    ax.set_ylim(502, 612)
    ax.text(0.99, 511.5, "513.25 MiB: no slowdown in the calibration", transform=ax.get_yaxis_transform(),
            ha="right", va="top", fontsize=12, color="0.2")
    ax.set_xlabel("seconds since the controller started")
    ax.set_ylabel("memory.high (MiB)")
    ax.set_title("STREAM, swap policy, 100% target, first repeat")
    ax.grid()
    top_legend(fig, ax.get_lines()[:3])
    save(fig, "stream/graphs/controller-trace.png")


def graph_stream_disk():
    """Zswap against a swap file on disk (first runs)."""
    raw = HERE / "stream/old/first-runs/raw"
    disk = json.load(gzip.open(raw / "stream-disk.json.gz"))["configurations"]
    fig, axes = plt.subplots(1, 2, figsize=(11, 5), sharey=True)
    for ax, t in zip(axes, (1, 8)):
        zswap = json.load(gzip.open(raw / f"stream-zstd-{t}t.json.gz"))["configurations"]
        for i, (label, groups, color) in enumerate((("zswap", zswap, "C2"), ("swap file on disk", disk, "0.45"))):
            good = lambda r: r["tracer"] == "off" and r["status"] == "completed"
            time = {g["memory_high_mib"]: st.median(r["process_seconds"] for r in g["trials"] if good(r))
                    for g in groups if g["threads"] == t}
            limits = sorted((k for k in time if k), reverse=True)
            ys = [time[k] / time[None] for k in limits]
            xs = [j + (i - 0.5) * 0.42 for j in range(len(limits))]
            ax.bar(xs, ys, 0.4, color=color, label=label)
            bar_labels(ax, xs, ys, [f"{y:.0f}" for y in ys], 10.5)
        ax.set_xticks(range(len(limits)), [f"{k:g}" for k in limits])
        ax.set_title(f"{t} thread" + "s" * (t > 1))
        ax.set_xlabel("memory.high (MiB)")
        ax.set_ylim(0, 310)
        ax.yaxis.set_major_formatter(lambda v, _: f"{v:g}×")
        ax.grid(axis="y")
    axes[0].set_ylabel("slowdown of the whole job")
    top_legend(fig, axes[0].containers, ["zswap", "swap file on disk"])
    save(fig, "stream/graphs/zswap-vs-disk.png")


def graph_pagerank_controller():
    """PageRank with the controller: the typical trial and the total time."""
    fig, axes = plt.subplots(1, 2, figsize=(11, 5.2), sharey=True)
    for ax, title, path in zip(axes, ("Median trial", "Total time of the 40 trials"), ("controller-1t", "controller-mean-1t")):
        for i, policy in enumerate(POLICIES):
            c = controller(f"pagerank/{path}.csv", policy)
            xs = [j + (i - 1) * 0.28 for j in range(len(c))]
            ys = [100 * s for _, s, _ in c]
            ax.bar(xs, ys, 0.26, color=PCOLOR[policy], label=policy)
            bar_labels(ax, xs, ys, [f"{y:.0f}".replace("-0", "0") for y in ys], 11.5)
        ax.axhline(0, color="black", linewidth=1)
        ax.set_xticks(range(len(c)), [f"{t}%" for t, _, _ in c])
        ax.set_xlabel("slowdown target")
        ax.set_ylim(-9, 46)
        ax.set_title(title)
        percent(ax.yaxis)
        ax.grid(axis="y")
    axes[0].set_ylabel("slowdown")
    top_legend(fig, axes[0].containers, POLICIES)
    save(fig, "pagerank/graphs/controller.png")


if __name__ == "__main__":
    every = {n[6:]: f for n, f in list(globals().items()) if n.startswith("graph_")}
    for name in sys.argv[1:] or every:
        every[name]()
