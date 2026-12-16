"""Build a calibration table from sweep CSVs: swap-in rate vs slowdown.

This is the offline analysis step. For every fixed memory.high in the sweeps,
it computes the mean slowdown (paired: each run against the unlimited run of
the same repeat in the same sweep), the mean swap-in rate (zswpin + pswpin
per second during the measurement) and the mean PSI (memory.pressure "some"
and "full", as a share of the measurement, from each run's JSON file). The
controller reads this table to turn a slowdown target into swap-in and PSI
thresholds (--target).

--baseline chooses the reference of the slowdown: "repeat" (default) is the
unlimited run of the same repeat; "mean" or "median" is the mean or median of
all the unlimited runs of the same sweep file, which is steadier when the
unlimited runs themselves vary a lot from one repeat to the next.

Usage:
  python3 controller/calibrate.py --duration 60 --out runs/controller/calib_memcached.csv \
      runs/controller/sweep_A.csv runs/controller/sweep_B.csv
  (STREAM and PageRank: first controller/json_to_sweep.py, then no --duration)
"""
import argparse
import csv
import json
import os
import statistics as st
from collections import defaultdict


def run_psi(json_path):
    """PSI some/full in percent over the measurement, or (None, None)."""
    candidates = [json_path]
    if "runs/" in json_path:    # same file, relative to the repository
        candidates.append("runs/" + json_path.split("runs/", 1)[1])
    for path in candidates:
        if path and os.path.exists(path):
            d = json.load(open(path))
            seconds = d["run"]["seconds"]
            out = []
            for kind in ("some", "full"):
                before = d["before_run"]["memory.pressure"][kind]["total"]
                after = d["after_run"]["memory.pressure"][kind]["total"]
                out.append((after - before) / (seconds * 1e6) * 100)
            return tuple(out)
    return None, None


def baselines(rows, key, how):
    """Reference speed of each repeat: its own unlimited run, or the mean or
    median of all the unlimited runs of these rows."""
    own = {r["repeat"]: float(r["req_per_s"]) for r in rows
           if r[key] == "infinity" and r["req_per_s"]}
    if how == "repeat" or not own:
        return own
    pooled = (st.mean if how == "mean" else st.median)(own.values())
    return {repeat: pooled for repeat in {r["repeat"] for r in rows}}


def load(path, duration, app=None, how="repeat"):
    rows = list(csv.DictReader(open(path)))
    if app is not None:
        rows = [r for r in rows if r.get("app") == app]
    key = "config" if "config" in rows[0] else "limit"
    base = baselines(rows, key, how)
    points = []
    for r in rows:
        cfg = r[key]
        if cfg == "infinity" or cfg.startswith("ctrl") or r["repeat"] not in base:
            continue
        slow = (base[r["repeat"]] / float(r["req_per_s"]) - 1) * 100
        seconds = float(r["seconds"]) if r.get("seconds") else duration
        if not seconds:
            raise SystemExit(f"{path}: no seconds column, give --duration")
        rate = (float(r["zswpin"]) + float(r["pswpin"])) / seconds
        if r.get("psi_some", "") != "":
            some, full = float(r["psi_some"]), float(r["psi_full"])
        else:
            some, full = run_psi(r.get("json", ""))
        points.append((cfg, slow, rate, some, full))
    return points


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("sweeps", nargs="+")
    p.add_argument("--duration", type=float,
                   help="measurement length of the runs in seconds, for sweeps without "
                        "a seconds column (memcached's)")
    p.add_argument("--out", required=True)
    p.add_argument("--app", help="only the rows of this application (co-located runs)")
    p.add_argument("--baseline", choices=("repeat", "mean", "median"), default="repeat",
                   help="reference of the slowdown (see above)")
    args = p.parse_args()

    by_limit = defaultdict(list)
    for path in args.sweeps:
        for cfg, slow, rate, some, full in load(path, args.duration, args.app, args.baseline):
            by_limit[cfg].append((slow, rate, some, full))

    table = []
    for cfg, runs in by_limit.items():
        slows, rates, somes, fulls = zip(*runs)
        somes = [x for x in somes if x is not None]
        fulls = [x for x in fulls if x is not None]
        table.append((float(cfg.rstrip("M")), st.mean(rates), st.mean(slows),
                      min(slows), max(slows), len(runs),
                      st.mean(somes) if somes else "", st.mean(fulls) if fulls else ""))
    table.sort(key=lambda t: -t[0])   # most memory first

    with open(args.out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["limit_mib", "swap_rate", "slowdown_pct", "slowdown_min", "slowdown_max",
                    "runs", "psi_some_pct", "psi_full_pct"])
        for t in table:
            psi = [round(x, 2) if x != "" else "" for x in t[6:]]
            w.writerow([f"{t[0]:g}", round(t[1], 1), round(t[2], 2), round(t[3], 2),
                        round(t[4], 2), t[5]] + psi)
    print(f"saved {args.out}")
    print(f"{'limit':>7} {'swap-in/s':>10} {'slowdown':>9}  {'(min-max)':>14} runs  PSI some  PSI full")
    for t in table:
        psi = "  ".join(f"{x:7.1f}%" if x != "" else "     n/a" for x in t[6:])
        print(f"{t[0]:>6g}M {t[1]:>10.0f} {t[2]:>8.1f}%  ({t[3]:.1f} to {t[4]:.1f})  {t[5]}  {psi}")


if __name__ == "__main__":
    main()
