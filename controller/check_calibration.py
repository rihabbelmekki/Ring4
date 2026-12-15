#!/usr/bin/env python3
"""check_calibration.py - do the controller's runs fall on the calibration curve?

The controller turns a swap-in rate into a slowdown with the calibration table,
which comes from fixed-limit runs. This script puts the controller's own runs
on the same plot: for each run, the swap-in rate it measured during memcached's
measurement and the slowdown it really had (against the run without a limit of
the same repeat). If the points fall on the curve, the offline calibration is
enough; if they fall beside it, the table does not describe what the controller
sees, which is the case for updating the calibration with the controller's runs.

Usage:
  python3 controller/check_calibration.py --calibration runs/controller/calib_memcached.csv \
      --duration 60 --out calib_check.png runs/controller/sweep_A.csv [sweep_B.csv ...]
"""
import argparse
import csv
import statistics as st

from calibrate import baselines


def runs(paths, duration, how="repeat"):
    """(config, swap-in rate, slowdown %) of every run with a limit or a controller."""
    out = []
    for path in paths:
        rows = list(csv.DictReader(open(path)))
        base = baselines(rows, "config", how)
        for r in rows:
            if r["config"] == "infinity" or not r["req_per_s"] or r["repeat"] not in base:
                continue
            seconds = float(r["seconds"]) if r.get("seconds") else duration
            rate = (float(r["zswpin"] or 0) + float(r["pswpin"] or 0)) / seconds
            slowdown = (base[r["repeat"]] / float(r["req_per_s"]) - 1) * 100
            out.append((r["config"], rate, slowdown))
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("sweeps", nargs="+")
    p.add_argument("--calibration", required=True)
    p.add_argument("--duration", type=float, default=60, help="seconds of measurement per run")
    p.add_argument("--out", default="calib_check.png")
    p.add_argument("--baseline", choices=("repeat", "mean", "median"), default="repeat",
                   help="slowdown against the unlimited run of the same repeat, or against the "
                        "mean or median of all the unlimited runs of the same sweep file")
    a = p.parse_args()

    table = sorted((float(r["swap_rate"]), float(r["slowdown_pct"]), float(r["slowdown_min"] or 0),
                    float(r["slowdown_max"] or 0)) for r in csv.DictReader(open(a.calibration)))
    points = runs(a.sweeps, a.duration, a.baseline)
    ctrl = [pt for pt in points if pt[0].startswith("ctrl")]
    fixed = [pt for pt in points if not pt[0].startswith("ctrl")]

    # How far each controller run is from the curve, in slowdown points.
    def curve(rate):
        pts = [(0.0, 0.0)] + [(r, s) for r, s, _, _ in table]
        for (r0, s0), (r1, s1) in zip(pts, pts[1:]):
            if r0 <= rate <= r1 and r1 > r0:
                return s0 + (s1 - s0) * (rate - r0) / (r1 - r0)
        (r0, s0), (r1, s1) = pts[-2], pts[-1]
        return s1 + (s1 - s0) * (rate - r1) / (r1 - r0)

    print(f"{'run':<22} {'swap-in/s':>10} {'slowdown':>9} {'curve says':>11} {'gap':>7}")
    gaps = []
    for name, rate, slow in sorted(ctrl, key=lambda x: x[1]):
        expect = curve(rate)
        gaps.append(slow - expect)
        print(f"{name:<22} {rate:>10.0f} {slow:>8.1f}% {expect:>10.1f}% {slow - expect:>+6.1f}")
    if gaps:
        print(f"\ncontroller runs: {len(gaps)}, mean gap {st.mean(gaps):+.1f} points, "
              f"mean absolute gap {st.mean(abs(g) for g in gaps):.1f} points")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(8, 5))
    ax.grid(alpha=.25, lw=.6)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    xs = [0] + [r for r, *_ in table]
    ax.plot(xs, [0] + [s for _, s, _, _ in table], "-o", color="#6b6b6b", lw=2, ms=6,
            label="calibration table (fixed limits, mean)", zorder=2)
    ax.vlines([r for r, *_ in table], [lo for *_, lo, _ in table], [hi for *_, hi in table],
              color="#6b6b6b", alpha=.4, lw=2)
    if fixed:
        ax.scatter([r for _, r, _ in fixed], [s for *_, s in fixed], color="#6b6b6b", s=14, alpha=.5,
                   label="fixed-limit runs of these sweeps", zorder=2)
    colors = {"swap": "#2a6fdb", "psi": "#e07b18", "combined": "#7a4fbf"}
    for pol, color in colors.items():
        pts = [(r, s) for name, r, s in ctrl if name.startswith(f"ctrl-{pol}")]
        if pts:
            ax.scatter(*zip(*pts), color=color, s=40, edgecolor="white", lw=1.2, zorder=3,
                       label=f"controller runs, {pol} signal")
    ax.set_xlabel("swap-in rate during the measurement (pages/s)")
    ax.set_ylabel("slowdown (%)")
    ax.set_title("Do the controller's runs fall on the calibration curve?", loc="left", fontsize=11)
    top = max([s for *_, s in points] + [s for _, s, _, _ in table]) * 1.1
    right = max([r for _, r, _ in points] + xs) * 1.05
    ax.set_xlim(0, right)
    ax.set_ylim(min(-5, min([s for *_, s in points] + [0]) - 5), top)
    ax.legend(frameon=False, fontsize=8.5)
    fig.tight_layout()
    fig.savefig(a.out, dpi=150)
    print(f"saved {a.out}")


if __name__ == "__main__":
    main()
