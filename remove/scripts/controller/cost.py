"""Controller evaluation with a virtual cost: cost = a x DRAM + b x slowdown.

Reads sweep CSVs (workloads/memcached/sweep.sh, or controller/json_to_sweep.py
for STREAM and PageRank). Each CSV must hold its own "infinity" (no limit) runs:
the slowdown of a run is paired with the no-limit run of the same repeat (the
mean of the no-limit runs when that repeat has none), so that every CSV is
measured against a baseline of the same session.

Both terms are fractions, so the weights compare like with like:
  DRAM     = mean DRAM / footprint      (1 = no saving)
  slowdown = time / no-limit time - 1   (1 = twice as slow)
  cost     = (1 - w) x DRAM + w x max(slowdown, 0),   w = b / (a + b) in [0, 1]
w = 0 cares only about DRAM, w = 1 only about speed. A negative slowdown is
run-to-run noise (nothing runs faster than with no limit), so it counts as 0
(--keep-negative to count it). For each weight the script
picks the cheapest fixed limit and the cheapest target of each controller
policy (both with hindsight, from the measured runs), and compares them with no
limit (cost 1 - w). Results are given as the difference with no limit, in
points of cost (x 100): -0.3 means 0.3 points cheaper than no limit.

DRAM of a run: mean_ram_mib when the CSV has it (controller runs), else the
fixed limit (memory.current stays at or under memory.high), and the footprint
for no limit.

Several CSVs: give each one a name with PATH=NAME; its controller configs are
called "<config> (NAME)", so that two campaigns with the same targets stay apart.

Usage:
  python3 controller/cost.py --footprint 557.1 --name pagerank \\
      --out results/pagerank/cost-1t sweep_a.csv=first sweep_b.csv=final
Writes OUT.csv (cost of every config at every weight), OUT.png, and prints
which fixed limit and which target win at each weight.
"""
import argparse
import csv
import statistics as st

WEIGHTS = [0, 0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 0.8, 1]
CLAMP = True   # count a negative slowdown as 0; --keep-negative turns it off


def load(path, name, footprint):
    """{config: (mean DRAM fraction, mean slowdown fraction, runs)} of one CSV."""
    rows = list(csv.DictReader(open(path)))
    key = "config" if "config" in rows[0] else "limit"
    base = {}
    for r in rows:
        if r[key] == "infinity":
            base.setdefault(r["repeat"], []).append(float(r["req_per_s"]))
    if not base:
        raise SystemExit(f"{path}: no 'infinity' (no limit) runs to compare with")
    base = {k: st.mean(v) for k, v in base.items()}
    fallback = st.mean(base.values())
    points = {}
    for r in rows:
        cfg = r[key]
        if cfg == "infinity":
            continue
        slow = base.get(r["repeat"], fallback) / float(r["req_per_s"]) - 1
        if r.get("mean_ram_mib"):
            ram = float(r["mean_ram_mib"])
        else:
            ram = float(cfg.rstrip("M"))
        if cfg.startswith("ctrl") and name:
            cfg = f"{cfg} ({name})"
        points.setdefault(cfg, []).append((ram / footprint, slow))
    return {cfg: (st.mean(d for d, _ in v), st.mean(s for _, s in v), len(v))
            for cfg, v in points.items()}


def family(cfg):
    """'fixed', or the controller policy with the campaign name: 'psi (v3)'."""
    if not cfg.startswith("ctrl"):
        return "fixed"
    policy = cfg[len("ctrl-"):].split("-t")[0].split(" ")[0] if cfg.startswith("ctrl-") else "ctrl"
    campaign = cfg.split(" (")[1].rstrip(")") if " (" in cfg else ""
    return f"{policy} ({campaign})" if campaign else policy


def cost(dram, slow, w):
    return (1 - w) * dram + w * (max(slow, 0) if CLAMP else slow)


def gain(dram, slow, w):
    """Cost minus the cost of no limit, in points (x 100). Negative = better."""
    return (cost(dram, slow, w) - cost(1, 0, w)) * 100


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("sweeps", nargs="+", help="CSV, or CSV=NAME to label its controller runs")
    p.add_argument("--footprint", type=float, required=True, help="no-limit footprint in MiB")
    p.add_argument("--name", default="", help="application name for the plot title")
    p.add_argument("--weights", type=float, nargs="+", default=WEIGHTS,
                   help="w = b / (a + b) values, between 0 and 1")
    p.add_argument("--out", required=True, help="output prefix: writes OUT.csv and OUT.png")
    p.add_argument("--keep-negative", action="store_true",
                   help="count negative slowdowns (noise) as gains instead of 0")
    args = p.parse_args()
    global CLAMP
    CLAMP = not args.keep_negative

    configs = {}
    for spec in args.sweeps:
        path, _, name = spec.partition("=")
        for cfg, v in load(path, name, args.footprint).items():
            if cfg in configs and not cfg.startswith("ctrl"):
                old = configs[cfg]   # the same fixed limit in two CSVs: average them
                n = old[2] + v[2]
                v = ((old[0] * old[2] + v[0] * v[2]) / n, (old[1] * old[2] + v[1] * v[2]) / n, n)
            configs[cfg] = v
    families = sorted({family(c) for c in configs}, key=lambda f: (f != "fixed", f))

    print(f"{'config':>26} {'DRAM':>8} {'saved':>7} {'slowdown':>9} {'runs':>4}")
    for cfg, (d, s, n) in sorted(configs.items(), key=lambda kv: (family(kv[0]) != "fixed", -kv[1][0])):
        print(f"{cfg:>26} {d * args.footprint:7.1f}M {(1 - d) * 100:6.2f}% {s * 100:+8.1f}% {n:4d}")

    table = []
    print("\nCheapest choice at each weight w: cost minus no-limit cost, in points (lower is better)")
    for w in args.weights:
        line = {"w": w}
        parts = []
        for fam in families:
            best = min((c for c in configs if family(c) == fam),
                       key=lambda c: cost(*configs[c][:2], w))
            g = gain(*configs[best][:2], w)
            line[fam] = round(g, 4)
            line[fam + " config"] = best
            parts.append(f"{fam}: {best.split(' (')[0].removeprefix('ctrl-')} {g:+.2f}")
        table.append(line)
        print(f"  w={w:<6g} " + " | ".join(parts))

    with open(args.out + ".csv", "w", newline="") as f:
        cols = ["w"] + [x for fam in families for x in (fam, fam + " config")]
        wr = csv.DictWriter(f, fieldnames=cols)
        wr.writeheader()
        wr.writerows(table)

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    text, muted, grid = "#1f1f1f", "#6b6b6b", "#e3e3e3"
    colors = ["#257de0", "#f47230", "#2ca26a", "#8a5cd1", "#d1477a", "#c49a00", "#4fb3c8"]
    markers = ["o", "D", "s", "^", "v", "P", "X"]
    fig, ax = plt.subplots(figsize=(7, 4.4), dpi=200)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(grid)
    ax.grid(axis="y", color=grid, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(colors=muted, labelsize=9)
    xs = [max(t["w"], 1e-4) for t in table]   # w = 0 drawn at 1e-4 on the log axis
    ax.axhline(0, color=muted, linewidth=1, linestyle=(0, (4, 3)))
    ax.text(0.99, 0, "no limit", color=muted, fontsize=8.5, ha="right", va="bottom",
            transform=ax.get_yaxis_transform())
    for i, fam in enumerate(families):
        ys = [t[fam] for t in table]
        label = "best fixed limit" if fam == "fixed" else f"controller: {fam}, best target"
        ax.plot(xs, ys, color=colors[i % len(colors)], marker=markers[i % len(markers)],
                markersize=5, linewidth=1.8, label=label)
    ax.set_xscale("log")
    ax.set_yscale("symlog", linthresh=0.5)
    ax.set_xlabel("weight on slowdown  w = b / (a + b)   (left: DRAM matters, right: speed matters)",
                  color=text, fontsize=9)
    ax.set_ylabel("cost - no-limit cost (points)   lower = better", color=text, fontsize=9.5)
    title = f"{args.name}: " if args.name else ""
    ax.set_title(f"{title}cost = (1 - w) DRAM/footprint + w slowdown (with hindsight)",
                 color=text, fontsize=10, loc="left")
    ax.legend(frameon=False, fontsize=8, labelcolor=text, loc="upper left")
    fig.tight_layout()
    fig.savefig(args.out + ".png")
    print(f"\nsaved {args.out}.csv and {args.out}.png")


if __name__ == "__main__":
    main()
