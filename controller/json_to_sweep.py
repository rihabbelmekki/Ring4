"""Turn STREAM or PageRank result files into a sweep CSV like memcached's.

The CSV has the columns of workloads/memcached/sweep.sh, so that
controller/calibrate.py and controller/plot_tradeoff.py read every
application the same way, plus three columns that memcached's runs keep in
their own JSON: the measurement length (seconds) and PSI some/full (percent).

Performance is turned into a rate that is higher when the run is faster
(column req_per_s = 1 / time), so that slowdown = baseline / value - 1 is
time / baseline time - 1:
  - STREAM: the job time of the trial (process_seconds);
  - PageRank: the median PageRank trial time (graph loading left out), or with
    --time mean the mean, which counts every slow trial (the total time).
Swap counters and PSI cover the same window: the whole STREAM job, PageRank's
trial window.

Config labels: "infinity" for no limit, "<MiB>M" for a fixed memory.high, and
"ctrl-<policy>-t<target>" for controller runs (DRAM = mean memory.current).

Usage:
  python3 controller/json_to_sweep.py --app stream --out OUT.csv FILE.json [FILE.json ...]
"""
import argparse
import csv
import json
import statistics as st

MIB = 2 ** 20
COLUMNS = ["config", "repeat", "req_per_s", "p50_us", "p95_us", "p99_us", "zswpin", "zswpout",
           "pswpin", "pswpout", "mean_ram_mib", "json", "decisions", "seconds",
           "psi_some", "psi_full", "threads"]


def ctrl_label(info):
    target = info.get("target_percent", info.get("target"))   # PageRank's file-level key is "target"
    return f"ctrl-{info['policy']}" + (f"-t{target:g}" if target is not None else "")


def stream_rows(path, data):
    ctrl = data.get("controller")
    for group in data["configurations"]:
        mib = group["memory_high_mib"]
        for t in group["trials"]:
            if t.get("status") != "completed" or t.get("tracer") != "off":
                continue
            sw = t["swap_pages"]
            label = ctrl_label(ctrl) if ctrl else ("infinity" if mib is None else f"{mib:g}M")
            avg = (t.get("cgroup_memory_bytes") or {}).get("average")
            yield {
                "config": label, "repeat": t["repeat"], "threads": group["threads"],
                "req_per_s": 1 / t["process_seconds"],
                "zswpin": sw.get("zswpin") or 0, "zswpout": sw.get("zswpout") or 0,
                "pswpin": sw.get("pswpin") or 0, "pswpout": sw.get("pswpout") or 0,
                "seconds": t["psi_observation_seconds"],
                "psi_some": t["memory_psi_percent"]["some"], "psi_full": t["memory_psi_percent"]["full"],
                "mean_ram_mib": round(avg / MIB, 1) if (ctrl and avg) else "",
                "json": path, "decisions": t.get("controller_decisions") or "",
            }


TIME = st.median   # --time: how PageRank's trial times make one number


def pagerank_rows(path, data):
    ctrl = data.get("controller")
    for r in data["runs"]:
        if r.get("status") != "ok" or r.get("tracer") != "off" or not r.get("trial_window"):
            continue
        start, end = r["trial_window"]["start"], r["trial_window"]["end"]
        seconds = end["t"] - start["t"]
        mib = r.get("limit_mib")
        label = ctrl_label(ctrl) if ctrl else ("infinity" if mib is None else f"{mib:g}M")
        avg = (r.get("memory") or {}).get("trial_avg_current")
        yield {
            "config": label, "repeat": r["repeat"], "threads": r["threads"],
            "req_per_s": 1 / TIME(r["trial_times_s"]),
            **{k: end.get(k, 0) - start.get(k, 0) for k in ("zswpin", "zswpout", "pswpin", "pswpout")},
            "seconds": seconds,
            "psi_some": (end["psi_some_us"] - start["psi_some_us"]) / (seconds * 1e4),
            "psi_full": (end["psi_full_us"] - start["psi_full_us"]) / (seconds * 1e4),
            "mean_ram_mib": round(avg / MIB, 1) if (ctrl and avg) else "",
            "json": path, "decisions": (r.get("controller") or {}).get("decisions", ""),
        }


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--app", choices=("stream", "pagerank"), required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--time", choices=("median", "mean"), default="median",
                   help="PageRank: median trial time (default) or mean (total time)")
    p.add_argument("files", nargs="+")
    args = p.parse_args()
    global TIME
    TIME = st.mean if args.time == "mean" else st.median
    rows = []
    for path in args.files:
        data = json.load(open(path))
        rows += list((stream_rows if args.app == "stream" else pagerank_rows)(path, data))
    with open(args.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, restval="")
        w.writeheader()
        w.writerows(rows)
    print(f"saved {args.out}: {len(rows)} runs")


if __name__ == "__main__":
    main()
