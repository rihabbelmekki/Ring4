"""Figures and numbers of the Ring4 report.

Reads the result files copied into data/ (see SOURCES.md for where each one
comes from in the repository) and writes:
  figures/*.pdf and *.png   the figures of report.tex
  tables/*.tex              the tables of report.tex that hold measured numbers
  numbers.txt               every number quoted in the report, with its file

Usage (from this folder):  python3 make_report.py
"""
import csv
import re
import statistics as st
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FixedLocator, NullLocator

HERE = Path(__file__).resolve().parent
DATA, FIG = HERE / "data", HERE / "figures"
TAB = HERE / "tables"
FIG.mkdir(exist_ok=True)
TAB.mkdir(exist_ok=True)
plt.rcParams.update({"font.size": 8, "axes.unicode_minus": False, "figure.dpi": 150,
                     "legend.fontsize": 7, "axes.titlesize": 8.5, "lines.markersize": 4})
COL, WIDE = 3.35, 7.0                      # inches: one column, two columns
APPS = ("memcached", "pagerank", "stream")
NAME = {"memcached": "memcached", "pagerank": "PageRank", "stream": "STREAM"}
POLICIES = ("swap", "psi", "combined")
COLOR = {"memcached": "C0", "pagerank": "C1", "stream": "C2"}
MARK = {"memcached": "o", "pagerank": "s", "stream": "^"}
FACTS = []


def fact(label, value, source):
    FACTS.append((label, value, source))
    return value


def save(fig, name):
    fig.savefig(FIG / f"{name}.pdf")
    fig.savefig(FIG / f"{name}.png", dpi=200)
    plt.close(fig)


def table(name, colspec, header, rows):
    """Write tables/NAME.tex: a booktabs tabular. A row equal to None is a rule."""
    lines = [rf"\begin{{tabular}}{{{colspec}}}", r"\toprule"] + header + [r"\midrule"]
    lines += [r"\midrule" if r is None else " & ".join(r) + r" \\" for r in rows]
    (TAB / f"{name}.tex").write_text("\n".join(lines + [r"\bottomrule", r"\end{tabular}"]) + "\n")


def times_axis(axis, ticks):
    axis.set_major_locator(FixedLocator(ticks))
    axis.set_minor_locator(NullLocator())
    axis.set_ticklabels([f"{t:g}x" for t in ticks])


# ---- fixed limits, each workload alone (night of 12 December, 12-CPU VM) ----------
def summary(app):
    """{threads: [(limit MiB or None, row dict)]}, largest limit first."""
    out = defaultdict(list)
    for line in (DATA / f"night-{app}-summary.txt").read_text().splitlines()[2:]:
        c = line.split()
        if len(c) != 14:
            continue
        limit = None if c[1] == "none" else float(c[1])
        out[int(c[0])].append((limit, {"speed": float(c[3]), "slow": float(c[6]), "psi": float(c[8]),
                                       "zswpin": float(c[9]), "mem": float(c[11]),
                                       "comp99": c[12], "decomp99": c[13]}))
    return out


SUM = {app: summary(app) for app in APPS}
FULL = {app: SUM[app][1][0][1]["mem"] for app in APPS}           # no-limit memory, 1 thread


def signals():
    rows, corr = defaultdict(dict), defaultdict(dict)
    app = threads = None
    for raw in (DATA / "night-signals.txt").read_text().splitlines():
        m = re.match(r"(\w+), (\d+) threads", raw)
        if m:
            app, threads = m[1], int(m[2])
            rows[app][threads] = []
        elif "rank correlation" in raw:
            corr[app][threads] = {k: float(v) for k, v in
                                  re.findall(r"(PSI|zswpin/s|zswap time|comp us|decomp us) ([+-][\d.]+)", raw)}
        else:
            c = raw.split()
            if len(c) == 8 and c[0][0].isdigit():
                rows[app][threads].append({"limit": c[0], "slow": float(c[1]), "psi": float(c[2]),
                                           "zswpin": float(c[3]), "ztime": float(c[4]),
                                           "comp": float(c[6]), "decomp": float(c[7])})
    return rows, corr


SIG, CORR = signals()


def fig_alone():
    fig, axes = plt.subplots(1, 3, figsize=(WIDE, 2.2), constrained_layout=True)
    for ax, app in zip(axes, APPS):
        labels = ["none"] + [f"{lim:g}" for lim, _ in SUM[app][1][1:]]
        ys = [max(1.0, 1 + row["slow"] / 100) for _, row in SUM[app][1]]
        ax.plot(range(len(ys)), ys, marker=MARK[app], color=COLOR[app], markersize=5)
        ax.set_xticks(range(len(labels)))
        ax.set_xticklabels(labels, rotation=45, ha="right", rotation_mode="anchor")
        ax.set_xlabel("limit (MiB)")
        ax.set_title(NAME[app])
        ax.grid(axis="y", alpha=0.3)
        if app == "memcached":
            ax.set_ylim(0.8, 5.2)
            ax.set_yticks([1, 2, 3, 4, 5])
            ax.set_yticklabels(["1x", "2x", "3x", "4x", "5x"])
        else:
            ax.set_yscale("log")
            top = 20 if app == "pagerank" else 200
            ax.set_ylim(0.8, top * 1.3)
            times_axis(ax.yaxis, [t for t in (1, 2, 5, 10, 20, 50, 100, 200) if t <= top])
    axes[0].set_ylabel("times slower than no limit")
    save(fig, "alone")
    rows = []
    for app, lim in (("memcached", 894), ("pagerank", 557), ("pagerank", 556), ("stream", 508)):
        cells = [f"{1 + dict(SUM[app][t])[lim]['slow'] / 100:.2f}" for t in (1, 2, 4, 8)]
        rows.append([NAME[app], f"{lim}"] + cells)
    table("threads", "@{}lrrrrr@{}",
          [r" & Limit & \multicolumn{4}{c}{Threads} \\", r"Workload & (MiB) & 1 & 2 & 4 & 8 \\"], rows)
    src = "data/night-{0}-summary.txt (results/{0}/fixed-limits.txt)"
    for app in APPS:
        fact(f"{app} full memory use, 1 thread (MiB)", FULL[app], src.format(app))
        for threads in (1, 2, 4, 8):
            for lim, row in SUM[app][threads][1:]:
                fact(f"{app} {threads} thr, {lim:g} MiB ({100 * lim / FULL[app]:.1f}%): slowdown % / times slower",
                     f"{row['slow']:.0f} / {1 + row['slow'] / 100:.2f}", src.format(app))


def fig_signals():
    fig, axes = plt.subplots(1, 2, figsize=(WIDE, 2.2), constrained_layout=True)
    keys = (("zswpin", "swap-ins per second (thousands)"), ("psi", "PSI full (%)"))
    for ax, (key, label) in zip(axes, keys):
        for app in APPS:
            pts = sorted((max(1.0, 1 + r["slow"] / 100), r[key] / (1000 if key == "zswpin" else 1))
                         for r in SIG[app][1] if r["zswpin"] > 100)
            ax.plot([p[0] for p in pts], [p[1] for p in pts], marker=MARK[app], color=COLOR[app],
                    markersize=5, label=NAME[app])
        ax.set_xscale("log")
        times_axis(ax.xaxis, [1, 2, 5, 10, 20, 50, 100])
        ax.set_xlim(0.9, 180)
        ax.set_xlabel("times slower than no limit")
        ax.set_ylabel(label)
        ax.set_ylim(0, None)
        ax.grid(alpha=0.3)
    axes[1].set_ylim(0, 100)
    axes[0].legend(loc="upper left")
    save(fig, "signals")
    def span(values):
        lo, hi = min(values), max(values)
        return f"{lo:.1f}" if lo == hi else f"{lo:.1f}-{hi:.1f}"
    rows = []
    for app in APPS:
        r = [x for x in SIG[app][1] if x["zswpin"] > 100]
        p99 = [row for _, row in SUM[app][1][1:] if row["zswpin"] > 100]
        rows.append([NAME[app], span([x["comp"] for x in r]), span([float(x["comp99"]) for x in p99]),
                     span([x["decomp"] for x in r]), span([float(x["decomp99"]) for x in p99]),
                     f"{CORR[app][1]['zswpin/s']:.2f}", f"{CORR[app][1]['PSI']:.2f}"])
    table("perpage", "@{}l@{\\hspace{3pt}}r@{\\hspace{3pt}}r@{\\hspace{5pt}}r@{\\hspace{3pt}}r@{\\hspace{5pt}}r@{\\hspace{3pt}}r@{}",
          [r" & \multicolumn{2}{c}{Compress (\us)} & \multicolumn{2}{c}{Decompress (\us)} & \multicolumn{2}{c}{Rank corr.} \\",
           r"Workload & mean & p99 & mean & p99 & swap-ins & PSI full \\"], rows)
    src = "data/night-signals.txt (results/signals.txt)"
    for app in APPS:
        rows = [r for r in SIG[app][1] if r["zswpin"] > 100]
        fact(f"{app} 1 thr: mean compress us, min-max over limits", f"{min(r['comp'] for r in rows)}-{max(r['comp'] for r in rows)}", src)
        fact(f"{app} 1 thr: mean decompress us, min-max over limits", f"{min(r['decomp'] for r in rows)}-{max(r['decomp'] for r in rows)}", src)
        fact(f"{app} 1 thr: time in zswap, % of run, min-max", f"{min(r['ztime'] for r in rows)}-{max(r['ztime'] for r in rows)}", src)
        fact(f"{app} 1 thr: PSI full %, min-max", f"{min(r['psi'] for r in rows)}-{max(r['psi'] for r in rows)}", src)
        fact(f"{app} 1 thr: swap-ins/s, min-max", f"{min(r['zswpin'] for r in rows):.0f}-{max(r['zswpin'] for r in rows):.0f}", src)
        fact(f"{app} 1 thr: rank correlation with slowdown", str(CORR[app][1]), src)
        p99 = [(row["comp99"], row["decomp99"]) for _, row in SUM[app][1][1:] if row["zswpin"] > 100]
        fact(f"{app} 1 thr: p99 compress / decompress us over limits", str(sorted(set(p99))),
             f"data/night-{app}-summary.txt")


# ---- the three together -----------------------------------------------------------------
def fig_together():
    rows = []
    for raw in (DATA / "night-together.txt").read_text().splitlines()[1:]:
        c = raw.split()
        rows.append((c[1], [None if c[i] == "-" else float(c[i]) for i in (2, 10, 6)]))   # memcached, pagerank, stream
    alone = [st.mean(v[i] for lim, v in rows if lim == "none" and v[i] is not None and sum(x is not None for x in v) == 1)
             for i in range(3)]
    settings = (("no limit", "none"), ("shared limit\n1855 MiB", "1855M"), ("shared limit\n1649 MiB", "1649M"))
    fig, ax = plt.subplots(figsize=(COL, 2.3), constrained_layout=True)
    width = 0.26
    src = "data/night-together.txt (results/together/runs.txt)"
    for i, app in enumerate(APPS):
        for j, (label, key) in enumerate(settings):
            vals = [100 * v[i] / alone[i] for lim, v in rows if lim == key and all(x is not None for x in v)]
            x = j + (i - 1) * width
            ax.bar(x, st.mean(vals), width * 0.92, color=f"C{i}", label=NAME[app] if j == 0 else None)
            ax.plot([x] * len(vals), vals, "o", color="black", markersize=2.5, label="one run" if (i, j) == (2, 0) else None)
            fact(f"together, {label.replace(chr(10), ' ')}: {app} speed, % of alone (mean; runs)",
                 f"{st.mean(vals):.0f}; {[round(v) for v in vals]}", src)
    ax.axhline(100, color="gray", linewidth=0.8, linestyle="--")
    ax.set_xticks(range(3))
    ax.set_xticklabels([s for s, _ in settings])
    ax.set_ylabel("speed (% of running alone)")
    ax.set_ylim(0, 135)
    ax.set_yticks([0, 25, 50, 75, 100])
    ax.legend(ncol=4, loc="upper center", columnspacing=0.8, handlelength=1.0, handletextpad=0.4, borderaxespad=0.3)
    save(fig, "together")
    fact("together: speed alone (memcached req/s, pagerank trials/s, stream rounds/s)",
         f"{alone[0]:.0f}, {alone[1]:.3f}, {alone[2]:.2f}", src)
    fact("together: sum of memory with no limit (MiB), from which 90% and 80% are taken", "2062",
         "results/together/README.md")


# ---- controller runs --------------------------------------------------------------------
def sweep(name):
    """{config: [(slowdown %, mean RAM MiB or None)]}, paired with the no-limit run of the same repeat."""
    rows = list(csv.DictReader(open(DATA / name)))
    base = defaultdict(list)
    for r in rows:
        if r["config"] == "infinity":
            base[r["repeat"]].append(float(r["req_per_s"]))
    base = {k: st.mean(v) for k, v in base.items()}
    fallback = st.mean(base.values())
    out = defaultdict(list)
    for r in rows:
        if r["config"] != "infinity":
            out[r["config"]].append((100 * (base.get(r["repeat"], fallback) / float(r["req_per_s"]) - 1),
                                     float(r["mean_ram_mib"]) if r.get("mean_ram_mib") else None))
    return out


def mean_point(runs):
    return st.mean(s for s, _ in runs), (st.mean(m for _, m in runs) if runs[0][1] is not None else None)


def targets_of(data, policy):
    return sorted(int(re.fullmatch(rf"ctrl-{policy}-t(\d+)", c)[1]) for c in data if re.fullmatch(rf"ctrl-{policy}-t\d+", c))


MC = sweep("memcached-ctrl.csv")
MC_FULL = 993.0


def fig_ctrl_memcached():
    fig, b = plt.subplots(figsize=(COL, 2.4), constrained_layout=True)
    src = "data/memcached-ctrl.csv (results/memcached/controller-1t.csv)"
    cells = defaultdict(list)
    for policy, mark in zip(POLICIES, "o^v"):
        ts = targets_of(MC, policy)
        pts = [mean_point(MC[f"ctrl-{policy}-t{t}"]) for t in ts]
        b.plot([100 * (1 - p[1] / MC_FULL) for p in pts], [p[0] for p in pts], marker=mark, label=f"controller, {policy}")
        for t, (slow, ram) in zip(ts, pts):
            cells[t].append(f"{slow:.0f} / {100 * (1 - ram / MC_FULL):.1f}")
            fact(f"memcached controller {policy}, target {t}%: slowdown % / mean RAM MiB / RAM saved %",
                 f"{slow:.0f} / {ram:.0f} / {100 * (1 - ram / MC_FULL):.1f}", src)
    fixed = sorted((float(c[:-1]), mean_point(runs)[0]) for c, runs in MC.items() if c.endswith("M"))
    b.plot([100 * (1 - lim / MC_FULL) for lim, _ in fixed], [s for _, s in fixed], "ks", markerfacecolor="none",
           markersize=6, label="fixed limit")
    for lim, slow in fixed:
        fact(f"memcached fixed limit {lim:g} MiB: slowdown % / RAM saved %", f"{slow:.0f} / {100 * (1 - lim / MC_FULL):.1f}", src)
    for policy in ("swap",):
        for t in (10, 30, 100, 200):
            slow, ram = mean_point(MC[f"ctrl-{policy}-t{t}-cold"])
            fact(f"memcached controller swap from full memory use (no start limit), target {t}%: slowdown % / RAM saved %",
                 f"{slow:.0f} / {100 * (1 - ram / MC_FULL):.1f}", src)
    table("memcached_ctrl", "@{}lrrr@{}",
          [r"Target & \emph{swap} & \emph{psi} & \emph{combined} \\"],
          [[rf"{t}\%"] + c for t, c in sorted(cells.items())])
    table("memcached_fixed", "@{}lrrrr@{}",
          [r"Fixed limit (MiB) & " + " & ".join(f"{lim:g}" for lim, _ in reversed(fixed)) + r" \\"],
          [[r"Slowdown (\%)"] + [f"{s:.0f}" for _, s in reversed(fixed)],
           [r"RAM saved (\%)"] + [f"{100 * (1 - lim / MC_FULL):.1f}" for lim, _ in reversed(fixed)]])
    b.set_xlabel("RAM saved (% of full memory use)")
    b.set_ylabel("slowdown (%)")
    b.set_ylim(0, 215)
    b.set_xlim(0, 54)
    b.legend(loc="upper left")
    b.grid(alpha=0.3)
    save(fig, "ctrl_memcached")


ST = {v: sweep(f"stream-ctrl-{v}.csv") for v in ("v1", "v2", "v3")}
PR = {v: sweep(f"pagerank-ctrl-{v}.csv") for v in ("v1", "v3")}
ST_FULL, PR_FULL = 512.2, 556.1          # mean memory of the no-limit runs, measured like the controller runs


def fig_ctrl_abrupt():
    groups = [("STREAM v1", ST["v1"], ST_FULL, "data/stream-ctrl-v1.csv"),
              ("STREAM v2", ST["v2"], ST_FULL, "data/stream-ctrl-v2.csv"),
              ("STREAM v3", ST["v3"], ST_FULL, "data/stream-ctrl-v3.csv"),
              ("PageRank v1", PR["v1"], PR_FULL, "data/pagerank-ctrl-v1.csv"),
              ("PageRank v2", PR["v3"], PR_FULL, "data/pagerank-ctrl-v3.csv")]
    fig, ax = plt.subplots(figsize=(COL, 2.3), constrained_layout=True)
    width = 0.27
    for i, policy in enumerate(POLICIES):
        for j, (label, data, full, src) in enumerate(groups):
            ts = targets_of(data, policy)
            means = [mean_point(data[f"ctrl-{policy}-t{t}"]) for t in ts]
            slows = [m[0] for m in means]
            if label.startswith("STREAM"):
                x = j + (i - 1) * width
                ax.bar(x, st.mean(slows), width * 0.92, color=f"C{i}", label=policy if j == 0 else None)
                ax.text(x, st.mean(slows) + 0.6, f"{st.mean(slows):.0f}", ha="center", va="bottom", fontsize=7)
            fact(f"{label.replace(chr(10), ' ')}, {policy}: slowdown % mean over targets {ts} (min to max) / mean RAM MiB / RAM saved %",
                 f"{st.mean(slows):.1f} ({min(slows):.1f} to {max(slows):.1f}) / {st.mean(m[1] for m in means):.1f} / "
                 f"{100 * (1 - st.mean(m[1] for m in means) / full):.2f}", src)
    ax.set_xticks(range(3))
    ax.set_xticklabels(["v1", "v2", "v3"])
    ax.set_xlabel("controller version")
    ax.set_ylabel("slowdown of STREAM (%)")
    ax.set_ylim(0, 38)
    ax.grid(axis="y", alpha=0.3)
    ax.legend(title="policy", loc="upper right", title_fontsize=7)
    save(fig, "ctrl_stream")


# ---- cost ---------------------------------------------------------------------------------
WEIGHTS = [0, 0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.6, 0.8, 1]     # plotted
FACT_WEIGHTS = (0.01, 0.1, 0.2, 0.25, 0.3, 0.4, 0.5)                    # written to numbers.txt


def cost(ram_share, slow, w):
    return (1 - w) * ram_share + w * max(slow, 0)


def cheapest(points, w):
    """(cost minus the cost of no limit, in points; setting) of the cheapest setting at weight w."""
    return min((100 * (cost(r, s, w) - (1 - w)), c) for c, (r, s) in points.items())


def fig_cost():
    """cost = (1 - w) RAM / full memory use + w slowdown; shown as cost minus the cost of no limit."""
    stream_fixed = {c: [(s, None) for s, _ in runs] for c, runs in sweep("stream-calib-sweep.csv").items()}
    pr_fixed = {c: runs for c, runs in PR["v1"].items() if c.endswith("M")}
    cases = (("memcached", MC, MC, MC_FULL, "data/memcached-ctrl.csv"),
             ("pagerank", pr_fixed, PR["v3"], PR_FULL, "data/pagerank-ctrl-v1.csv (fixed), data/pagerank-ctrl-v3.csv"),
             ("stream", stream_fixed, ST["v3"], ST_FULL, "data/stream-calib-sweep.csv (fixed), data/stream-ctrl-v3.csv"))
    both = {}
    for app, fixed_data, ctrl_data, full, src in cases:
        fixed = {c: (float(c[:-1]) / full, mean_point(runs)[0] / 100) for c, runs in fixed_data.items() if c.endswith("M")}
        fixed = {c: v for c, v in fixed.items() if v[0] < 1}
        ctrl = {}
        for policy in POLICIES:
            pts = {f"{policy} t{t}": (mean_point(ctrl_data[f"ctrl-{policy}-t{t}"])[1] / full,
                                      mean_point(ctrl_data[f"ctrl-{policy}-t{t}"])[0] / 100)
                   for t in targets_of(ctrl_data, policy)}
            ctrl.update(pts)
            for w in FACT_WEIGHTS:
                fact(f"cost, {app}, w={w}: controller, {policy}: cost minus no-limit cost (points), cheapest setting",
                     "{:+.1f}, {}".format(*cheapest(pts, w)), src)
        both[app] = (fixed, ctrl)
        for w in FACT_WEIGHTS:
            fact(f"cost, {app}, w={w}: best fixed limit: cost minus no-limit cost (points), cheapest setting",
                 "{:+.1f}, {}".format(*cheapest(fixed, w)), src)
            fact(f"cost, {app}, w={w}: best controller setting over the 3 policies: cost minus no-limit cost (points), setting",
                 "{:+.1f}, {}".format(*cheapest(ctrl, w)), src)
    fig, ax = plt.subplots(figsize=(COL, 2.3), constrained_layout=True)
    fixed, ctrl = both["memcached"]
    ax.plot(WEIGHTS, [cheapest(fixed, w)[0] for w in WEIGHTS], marker="s", label="best fixed limit")
    ax.plot(WEIGHTS, [cheapest(ctrl, w)[0] for w in WEIGHTS], marker="o", label="best controller setting")
    ax.axhline(0, color="gray", linewidth=0.8, linestyle="--", label="no limit")
    ax.set_xlabel("w, weight of the slowdown")
    ax.set_ylabel("cost - cost of no limit (points)")
    ax.set_xticks([0, 0.2, 0.4, 0.6, 0.8, 1])
    ax.grid(alpha=0.3)
    ax.legend(loc="lower right")
    save(fig, "cost")
    rows = []
    for w in (0.01, 0.1, 0.5):
        rows.append([f"{w:g}"] + ["{:+,.1f}".format(cheapest(both[app][k], w)[0]).replace("-0.0", "0.0").replace("+0.0", "0.0")
                                  for app in ("pagerank", "stream") for k in (0, 1)])
    table("cost_abrupt", "@{}lrrrr@{}",
          [r" & \multicolumn{2}{c}{PageRank} & \multicolumn{2}{c}{STREAM} \\",
           r"$w$ & fixed & controller & fixed & controller \\"], rows)


def other_facts():
    src = "data/stream-fine-sweep.csv (results/stream/calibration-fine-runs-1t.csv)"
    rows = list(csv.DictReader(open(DATA / "stream-fine-sweep.csv")))
    base = next(float(r["req_per_s"]) for r in rows if r["config"] == "infinity")
    for r in rows:
        if r["config"] != "infinity":
            fact(f"STREAM 1 thr, 200 rounds, {r['config']}: times slower / PSI some % / swap-ins per s",
                 f"{base / float(r['req_per_s']):.1f} / {float(r['psi_some']):.0f} / {float(r['zswpin']) / float(r['seconds']):.0f}", src)
    for app, name in (("stream", "stream-calib.csv"), ("pagerank", "pagerank-calib.csv"), ("memcached", "memcached-calib.csv")):
        for r in csv.DictReader(open(DATA / name)):
            fact(f"{app} calibration, {float(r['limit_mib']):g} MiB: slowdown % / swap-ins per s / PSI some %",
                 f"{float(r['slowdown_pct']):.0f} / {float(r['swap_rate']):.0f} / {float(r['psi_some_pct']):.1f}", f"data/{name}")
    fact("no-limit mean memory used for RAM saved (MiB): memcached / pagerank / stream", f"{MC_FULL} / {PR_FULL} / {ST_FULL}",
         "memcached: full memory use; pagerank: results/pagerank/raw/controller/ctrl-baseline-1t-v3.json; "
         "stream: results/stream/raw/controller/night-baseline-1t.json.gz")


# ---- tracer data that the summaries do not hold (extract_night.py) -------------------------
def tracer_data():
    src = "data/night-tracer.csv (made by extract_night.py from the raw files of the fixed-limit runs)"
    runs = list(csv.DictReader(open(DATA / "night-tracer.csv")))
    for app in APPS:
        alone = [r for r in runs if r["app"] == app and r["setting"] == "alone"]
        fact(f"{app} alone, all thread counts: smallest share of compressions done by its own threads (%)",
             min(float(r["own_task_pct"]) for r in alone), src)
        others = sorted({t.split(":")[0].split("/")[0] for r in alone for t in r["other_tasks_pct"].split(";") if t})
        fact(f"{app} alone: other tasks that compressed its pages", ", ".join(others) or "none", src)
    # working-set swap-ins (the ones PSI counts as a stall), 1 thread, median over the runs
    for app in ("pagerank", "stream"):
        by_limit = defaultdict(list)
        for r in runs:
            if r["app"] == app and r["setting"] == "alone" and r["threads"] == "1" and int(r["zswpin"]) > 1000:
                by_limit[float(r["limit_mib"])].append(100 * int(r["workingset_restore"]) / int(r["zswpin"]))
        for lim in sorted(by_limit, reverse=True):
            fact(f"{app} 1 thr, {lim:g} MiB: swap-ins of working-set pages, % of swap-ins (median)",
                 f"{st.median(by_limit[lim]):.0f}", src)
    # memcached alone and together, 1 thread: median and p99 per page, medians over the runs
    def med(rows, key):
        return st.median(float(r[key]) for r in rows)
    keys = ("comp_p50_us", "comp_p99_us", "decomp_p50_us", "decomp_p99_us")
    alone = defaultdict(list)
    for r in runs:
        if r["app"] == "memcached" and r["setting"] == "alone" and r["threads"] == "1":
            alone[r["limit_mib"]].append(r)
    per_limit = {lim: [med(rows, k) for k in keys] for lim, rows in alone.items()}
    def span(values, fmt="{:g}"):
        lo, hi = min(values), max(values)
        return fmt.format(lo) if lo == hi else fmt.format(lo) + "-" + fmt.format(hi)
    cells = [r"alone, 8 limits"] + [span([v[i] for v in per_limit.values()]) for i in range(4)] + \
            [span([float(r["own_task_pct"]) for rows in alone.values() for r in rows], "{:.1f}")]
    table_rows = [cells]
    for parent in ("1855", "1649"):
        rows = [r for r in runs if r["app"] == "memcached" and r["setting"] == "together" and r["parent_limit_mib"] == parent]
        own = [float(r["own_task_pct"]) for r in rows]
        table_rows.append([f"together, {int(parent):,} MiB"] + [f"{med(rows, k):g}" for k in keys] +
                          [span(own, "{:.0f}") if max(own) - min(own) >= 1 else f"{st.median(own):.1f}"])
        for r in rows:
            fact(f"memcached together, parent {parent} MiB, run {r['run']}: own threads % / other tasks %",
                 f"{r['own_task_pct']} / {r['other_tasks_pct']}", src)
        fact(f"memcached together, parent {parent} MiB: compress p50 / p99, decompress p50 / p99 (us, median of runs)",
             " / ".join(f"{med(rows, k):g}" for k in keys), src)
    for lim, v in sorted(per_limit.items(), key=lambda x: -int(x[0])):
        fact(f"memcached alone 1 thr, {lim} MiB: compress p50 / p99, decompress p50 / p99 (us, median of runs)",
             " / ".join(f"{x:g}" for x in v), src)
    table("together_latency", "@{}l@{\\hspace{4pt}}r@{\\hspace{4pt}}r@{\\hspace{6pt}}r@{\\hspace{4pt}}r@{\\hspace{6pt}}r@{}",
          [r" & \multicolumn{2}{c}{Compress (\us)} & \multicolumn{2}{c}{Decompress (\us)} & Own \\",
           r"memcached & p50 & p99 & p50 & p99 & threads (\%) \\"], table_rows)
    # PSI against the time inside zswap at the smallest limits (both from the same runs)
    srcs = "data/night-signals.txt (results/signals.txt)"
    for app in APPS:
        for r in SIG[app][1]:
            if r["zswpin"] > 100:
                fact(f"{app} 1 thr, limit {r['limit']}: PSI full % / time in zswap % of run", f"{r['psi']} / {r['ztime']}", srcs)


if __name__ == "__main__":
    fig_alone()
    fig_signals()
    fig_together()
    fig_ctrl_memcached()
    fig_ctrl_abrupt()
    fig_cost()
    other_facts()
    tracer_data()
    with open(HERE / "numbers.txt", "w") as out:
        out.write("Every number of report.tex, with the file it comes from.\n\n")
        for label, value, source in FACTS:
            out.write(f"{label}\n    {value}\n    source: {source}\n")
    print(f"{len(FACTS)} numbers written to numbers.txt; figures in {FIG}")
