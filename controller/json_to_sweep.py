"""Turn STREAM or PageRank result files into a sweep CSV like memcached's.

The CSV has the columns of workloads/memcached/sweep.sh, so that
controller/calibrate.py and results/make_graphs.py read every
application the same way, plus three columns that memcached's runs keep in
their own JSON: the measurement length (seconds) and PSI some/full (percent).

Performance is turned into a rate that is higher when the run is faster
(column req_per_s = 1 / time), so that slowdown = baseline / value - 1 is
time / baseline time - 1:
  - STREAM: the job time of the trial (process_seconds);
  - PageRank: the mean PageRank trial time (graph loading left out); the mean,
    not the median, because a few very slow trials (a controller falling into
    the cliff, the first trial under a tight limit) are a real cost. --time
    median gives the median trial time instead;
  - together (--app together --pick APP): APP's speed during memcached's
    measurement in a run of workloads/together/run_together.sh. Only the runs
    a calibration needs: the reference ("infinity") and the three together
    with a fixed limit on APP and none on the others. The reference is the
    three together without any limit (--reference together, the default), so
    that the slowdown is what APP's memory limit costs, not what sharing the
    CPUs and the memory bus costs: a controller cannot win that back by giving
    memory, so with APP alone as the reference (--reference alone) a low
    target would be out of reach. Use calibrate.py --baseline mean with them.
Swap counters and PSI cover the same window: the whole STREAM job, PageRank's
trial window.

Config labels: "infinity" for no limit, "<MiB>M" for a fixed memory.high, and
"ctrl-<policy>-t<target>" for controller runs (DRAM = mean memory.current).

The files can be compressed (.json.gz). Runs with the zswap tracer are left
out, unless --with-tracer.

Usage:
  python3 controller/json_to_sweep.py --app stream --out OUT.csv FILE.json [FILE.json ...]
  python3 controller/json_to_sweep.py --app together --pick memcached --out OUT.csv runs/together/*.json
"""
import argparse
import csv
import gzip
import json
import statistics as st

MIB = 2 ** 20
COLUMNS = ["config", "repeat", "req_per_s", "p50_us", "p95_us", "p99_us", "zswpin", "zswpout",
           "pswpin", "pswpout", "mean_ram_mib", "json", "decisions", "seconds",
           "psi_some", "psi_full", "threads", "peak_mib"]
WITH_TRACER = False    # --with-tracer: also keep the runs with the tracer on
TIME = st.mean         # --time: how PageRank's trial times make one number


def ctrl_label(info):
    target = info.get("target_percent", info.get("target"))   # PageRank's file-level key is "target"
    return f"ctrl-{info['policy']}" + (f"-t{target:g}" if target is not None else "")


def stream_rows(path, data):
    ctrl = data.get("controller")
    for group in data["configurations"]:
        mib = group["memory_high_mib"]
        for t in group["trials"]:
            if t.get("status") != "completed" or (t.get("tracer") != "off" and not WITH_TRACER):
                continue
            sw = t["swap_pages"]
            label = ctrl_label(ctrl) if ctrl else ("infinity" if mib is None else f"{mib:g}M")
            memory = t.get("cgroup_memory_bytes") or {}
            avg, peak = memory.get("average"), memory.get("peak")
            yield {
                "config": label, "repeat": t["repeat"], "threads": group["threads"],
                "req_per_s": 1 / t["process_seconds"],
                "zswpin": sw.get("zswpin") or 0, "zswpout": sw.get("zswpout") or 0,
                "pswpin": sw.get("pswpin") or 0, "pswpout": sw.get("pswpout") or 0,
                "seconds": t["psi_observation_seconds"],
                "psi_some": t["memory_psi_percent"]["some"], "psi_full": t["memory_psi_percent"]["full"],
                "mean_ram_mib": round(avg / MIB, 1) if (ctrl and avg) else "",
                "json": path, "decisions": t.get("controller_decisions") or "",
                "peak_mib": round(peak / MIB, 2) if peak else "",
            }


def pagerank_rows(path, data):
    ctrl = data.get("controller")
    for r in data["runs"]:
        if r.get("status") != "ok" or not r.get("trial_window") or (
                r.get("tracer") != "off" and not WITH_TRACER):
            continue
        start, end = r["trial_window"]["start"], r["trial_window"]["end"]
        seconds = end["t"] - start["t"]
        mib = r.get("limit_mib")
        label = ctrl_label(ctrl) if ctrl else ("infinity" if mib is None else f"{mib:g}M")
        avg = (r.get("memory") or {}).get("trial_avg_current")
        peak = (r.get("after") or {}).get("memory.peak")
        yield {
            "config": label, "repeat": r["repeat"], "threads": r["threads"],
            "req_per_s": 1 / TIME(r["trial_times_s"]),
            **{k: end.get(k, 0) - start.get(k, 0) for k in ("zswpin", "zswpout", "pswpin", "pswpout")},
            "seconds": seconds,
            "psi_some": (end["psi_some_us"] - start["psi_some_us"]) / (seconds * 1e4),
            "psi_full": (end["psi_full_us"] - start["psi_full_us"]) / (seconds * 1e4),
            "mean_ram_mib": round(avg / MIB, 1) if (ctrl and avg) else "",
            "json": path, "decisions": (r.get("controller") or {}).get("decisions", ""),
            "peak_mib": round(peak / MIB, 2) if peak else "",
        }


SPEED = {"memcached": "requests_per_second", "stream": "rounds_per_second",
         "pagerank": "trials_per_second"}


def together_rows(path, data, pick, reference):
    apps = data["applications"]
    if pick not in apps or "total" in data or "controller" in data:
        return
    d = data[pick]
    free = lambda a: data[a]["memory.high"] in (None, "max", "infinity")
    if len(apps) == 3 and isinstance(d["memory.high"], int) and all(free(a) for a in apps if a != pick):
        label = f"{d['memory.high'] / MIB:g}M"
    elif free(pick) and (apps == [pick] if reference == "alone" else
                         len(apps) == 3 and all(free(a) for a in apps)):
        label = "infinity"
    else:
        return
    seconds = data["measurement"]["seconds"]
    speed = d[SPEED[pick]]
    if speed == 0:
        # Not one round/trial in the measurement: count it as one, so the
        # slowdown is a lower bound and not a division by zero.
        print(f"{path}: {pick} finished nothing during the measurement, counted as 1 (lower bound)")
        speed = 1 / seconds
    yield {
        "config": label, "repeat": 1, "threads": 1, "req_per_s": speed,
        "zswpin": round(d["zswpin_per_second"] * seconds), "zswpout": round(d["zswpout_per_second"] * seconds),
        "pswpin": 0, "pswpout": 0, "seconds": seconds,
        "psi_some": d.get("psi_some_percent", ""), "psi_full": d.get("psi_full_percent", ""),
        "mean_ram_mib": "", "json": path, "decisions": "",
        "peak_mib": round(d["memory.peak"] / MIB, 2) if d.get("memory.peak") else "",
    }


def main():
    global WITH_TRACER, TIME
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--app", choices=("stream", "pagerank", "together"), required=True)
    p.add_argument("--pick", choices=("memcached", "stream", "pagerank"),
                   help="--app together: the application whose rows to write")
    p.add_argument("--reference", choices=("together", "alone"), default="together",
                   help="--app together: the runs without a limit that are the reference")
    p.add_argument("--with-tracer", action="store_true", help="keep the runs with the tracer on")
    p.add_argument("--time", choices=("mean", "median"), default="mean",
                   help="PageRank: mean trial time (default) or median")
    p.add_argument("--out", required=True)
    p.add_argument("files", nargs="+")
    args = p.parse_args()
    WITH_TRACER = args.with_tracer
    TIME = st.median if args.time == "median" else st.mean
    if args.app == "together" and not args.pick:
        p.error("--app together needs --pick")
    rows = []
    for path in args.files:
        data = json.load(gzip.open(path) if path.endswith(".gz") else open(path))
        if args.app == "together":
            rows += list(together_rows(path, data, args.pick, args.reference))
        else:
            rows += list((stream_rows if args.app == "stream" else pagerank_rows)(path, data))
    with open(args.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, restval="")
        w.writeheader()
        w.writerows(rows)
    print(f"saved {args.out}: {len(rows)} runs")


if __name__ == "__main__":
    main()
