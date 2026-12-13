#!/usr/bin/env python3
# summary.py - write memcached-summary.txt, pagerank-summary.txt and
# stream-summary.txt with the same columns: one line per thread count and limit,
# medians of the runs of that setting.
import glob, json, os
from collections import defaultdict
from statistics import mean, median
os.chdir(os.path.dirname(os.path.abspath(__file__)))
MIB = 2**20
COLUMNS = ("speed", "psi_some", "psi_full", "zswpin", "zswpout", "memory")

def memcached():
    rows = defaultdict(list)    # (threads, limit in MiB or None) -> one dict per run
    for f in sorted(glob.glob("memcached/*.json")):
        d = json.load(open(f)); s = d["settings"]
        if s["client_cpus"] != "6-11":    # a run next to the other applications
            continue
        sec = d["run"]["seconds"]; a, b = d["after_run"], d["before_run"]
        diff = lambda name: a["memory.stat"][name] - b["memory.stat"][name]
        psi = lambda kind: (a["memory.pressure"][kind]["total"] - b["memory.pressure"][kind]["total"]) / sec / 1e4
        limit = None if s["memory.high"] == "max" else s["memory.high"] // MIB
        rows[(s["server_threads"], limit)].append(dict(speed=d["run"]["requests_per_second"],
            psi_some=psi("some"), psi_full=psi("full"), zswpin=diff("zswpin") / sec,
            zswpout=diff("zswpout") / sec, memory=d["memory_during_run"]["average"] / MIB))
    return rows

def pagerank():
    rows = defaultdict(list)
    for t in (1, 2, 4, 8):
        for r in json.load(open(f"pagerank/pagerank-{t}t.json"))["runs"]:
            start, end = r["trial_window"]["start"], r["trial_window"]["end"]
            sec = end["t"] - start["t"]
            rate = lambda name, scale=1: (end[name] - start[name]) / sec / scale
            limit = None if r["budget"] == "max" else r["limit_mib"]
            rows[(t, limit)].append(dict(speed=1 / mean(r["trial_times_s"]),
                psi_some=rate("psi_some_us", 1e4), psi_full=rate("psi_full_us", 1e4), zswpin=rate("zswpin"),
                zswpout=rate("zswpout"), memory=r["memory"]["trial_avg_current"] / MIB))
    return rows

def stream():
    rows = defaultdict(list)
    for t in (1, 2, 4, 8):
        for c in json.load(open(f"stream/stream-{t}t.json"))["configurations"]:
            for r in c["trials"]:
                sec = r["psi_observation_seconds"]
                rows[(t, c["memory_high_mib"])].append(dict(
                    speed=1 / sum(k["average_seconds"] for k in r["kernels"].values()),
                    psi_some=r["memory_psi_percent"]["some"], psi_full=r["memory_psi_percent"]["full"],
                    zswpin=r["swap_pages"]["zswpin"] / sec, zswpout=r["swap_pages"]["zswpout"] / sec,
                    memory=r["cgroup_memory_bytes"]["average"] / MIB))
    return rows

def write(name, unit, digits, note, rows):
    with open(name + "-summary.txt", "w") as out:
        out.write(f"{name}: medians of the runs of each setting. Speed in {unit}. {note}\n")
        out.write(f"{'threads':>7} {'limit MiB':>9} {'runs':>4} {'speed':>10} {'min':>10} {'max':>10} {'slowdown %':>10} "
                  f"{'PSI some %':>10} {'PSI full %':>10} {'zswpin/s':>9} {'zswpout/s':>9} {'memory MiB':>10}\n")
        for t in (1, 2, 4, 8):
            base = median(r["speed"] for r in rows[(t, None)])
            limits = [None] + sorted((l for th, l in rows if th == t and l is not None), reverse=True)
            for limit in limits:
                runs = rows[(t, limit)]
                m = {c: median(r[c] for r in runs) for c in COLUMNS}
                speeds = [r["speed"] for r in runs]
                out.write(f"{t:>7} {'none' if limit is None else format(limit, '.0f'):>9} {len(runs):>4} "
                          f"{m['speed']:>10.{digits}f} {min(speeds):>10.{digits}f} {max(speeds):>10.{digits}f} "
                          f"{100 * (base / m['speed'] - 1):>10.0f} {m['psi_some']:>10.1f} {m['psi_full']:>10.1f} "
                          f"{m['zswpin']:>9.0f} {m['zswpout']:>9.0f} {m['memory']:>10.1f}\n")

write("memcached", "requests per second", 0, "PSI, swap rates and memory are over the 60 s of measurement.", memcached())
write("pagerank", "trials per second", 3, "PSI, swap rates and memory are over the trials only.", pagerank())
write("stream", "rounds per second", 3, "PSI, swap rates and memory are over the whole process.", stream())
