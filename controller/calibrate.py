"""Build a calibration table from sweep CSVs: swap-in rate vs slowdown.

This is the offline analysis step. For every fixed memory.high in the sweeps,
it computes the mean slowdown (paired: each run against the unlimited run of
the same repeat in the same sweep) and the mean swap-in rate (zswpin + pswpin
per second during the measurement). The controller reads this table to turn a
slowdown target into swap-rate thresholds (--target).

Usage:
  python3 controller/calibrate.py --duration 60 --out controller/calib_memcached.csv \
      results/controller/sweep_A.csv results/controller/sweep_B.csv
"""
import argparse
import csv
import statistics as st
from collections import defaultdict


def load(path, duration):
    rows = list(csv.DictReader(open(path)))
    key = "config" if "config" in rows[0] else "limit"
    base = {r["repeat"]: float(r["req_per_s"]) for r in rows if r[key] == "infinity"}
    points = []
    for r in rows:
        cfg = r[key]
        if cfg == "infinity" or cfg.startswith("ctrl") or r["repeat"] not in base:
            continue
        slow = (base[r["repeat"]] / float(r["req_per_s"]) - 1) * 100
        rate = (float(r["zswpin"]) + float(r["pswpin"])) / duration
        points.append((cfg, slow, rate))
    return points


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("sweeps", nargs="+")
    p.add_argument("--duration", type=float, required=True,
                   help="measurement length of the runs, in seconds")
    p.add_argument("--out", required=True)
    args = p.parse_args()

    by_limit = defaultdict(list)
    for path in args.sweeps:
        for cfg, slow, rate in load(path, args.duration):
            by_limit[cfg].append((slow, rate))

    table = []
    for cfg, runs in by_limit.items():
        slows, rates = zip(*runs)
        table.append((int(cfg.rstrip("M")), st.mean(rates), st.mean(slows),
                      min(slows), max(slows), len(runs)))
    table.sort(key=lambda t: -t[0])   # most memory first

    with open(args.out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["limit_mib", "swap_rate", "slowdown_pct", "slowdown_min", "slowdown_max", "runs"])
        for t in table:
            w.writerow([t[0], round(t[1], 1), round(t[2], 2), round(t[3], 2), round(t[4], 2), t[5]])
    print(f"saved {args.out}")
    print(f"{'limit':>7} {'swap-in/s':>10} {'slowdown':>9}  (min-max)  runs")
    for t in table:
        print(f"{t[0]:>6}M {t[1]:>10.0f} {t[2]:>8.1f}%  ({t[3]:.1f}-{t[4]:.1f})  {t[5]}")


if __name__ == "__main__":
    main()
