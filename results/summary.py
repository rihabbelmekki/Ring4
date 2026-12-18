#!/usr/bin/env python3
"""summary.py - write the tables of the fixed-limit runs.

It writes fixed-limits.txt in memcached/, pagerank/ and stream/, and
together/summary.txt, with the same columns: one line per setting (thread count
and limit, or application and way of running it), medians of the runs of that
setting. The two p99 columns come from the tracer's histograms of the time of
one zswap compression or decompression.

Usage: python3 results/summary.py
"""
import glob
import gzip
import json
import os
from collections import defaultdict
from statistics import mean, median

os.chdir(os.path.dirname(os.path.abspath(__file__)))
MIB = 2**20
COLUMNS = ("speed", "psi_some", "psi_full", "zswpin", "zswpout", "memory", "comp_p99", "decomp_p99")


def p99(maps, name):
    """The histogram has buckets {min, max, count} in ns. Return the middle, in us,
    of the bucket that holds the operation at 99% of the sorted times."""
    buckets = sorted((b for group in (maps or {}).get(name, {}).values() for b in group), key=lambda b: b["min"])
    left = 0.99 * sum(b["count"] for b in buckets)
    for b in buckets:
        left -= b["count"]
        if left <= 0 and b["count"]:
            return (b["min"] + b["max"] + 1) / 2 / 1000
    return None


def memcached():
    rows = defaultdict(list)    # (threads, limit in MiB or None) -> one dict per run
    for f in sorted(glob.glob("memcached/raw/fixed-limits/*.json")):
        d = json.load(open(f))
        s = d["settings"]
        if s["client_cpus"] != "6-11":    # a run next to the other applications
            continue
        sec = d["run"]["seconds"]
        a, b = d["after_run"], d["before_run"]
        diff = lambda name: a["memory.stat"][name] - b["memory.stat"][name]
        psi = lambda kind: (a["memory.pressure"][kind]["total"] - b["memory.pressure"][kind]["total"]) / sec / 1e4
        limit = None if s["memory.high"] == "max" else s["memory.high"] // MIB
        rows[(s["server_threads"], limit)].append(dict(speed=d["run"]["requests_per_second"],
            psi_some=psi("some"), psi_full=psi("full"), zswpin=diff("zswpin") / sec,
            zswpout=diff("zswpout") / sec, memory=d["memory_during_run"]["average"] / MIB,
            comp_p99=p99(d.get("trace_run"), "@comp_ns"), decomp_p99=p99(d.get("trace_run"), "@decomp_ns")))
    return rows


def pagerank():
    rows = defaultdict(list)
    for t in (1, 2, 4, 8):
        for r in json.load(open(f"pagerank/raw/fixed-limits/pagerank-{t}t.json"))["runs"]:
            start, end = r["trial_window"]["start"], r["trial_window"]["end"]
            sec = end["t"] - start["t"]
            rate = lambda name, scale=1: (end[name] - start[name]) / sec / scale
            limit = None if r["budget"] == "max" else r["limit_mib"]
            rows[(t, limit)].append(dict(speed=1 / mean(r["trial_times_s"]),
                psi_some=rate("psi_some_us", 1e4), psi_full=rate("psi_full_us", 1e4), zswpin=rate("zswpin"),
                zswpout=rate("zswpout"), memory=r["memory"]["trial_avg_current"] / MIB,
                comp_p99=p99(r["trace"]["maps"], "@comp_ns"), decomp_p99=p99(r["trace"]["maps"], "@decomp_ns")))
    return rows


def stream():
    rows = defaultdict(list)
    for t in (1, 2, 4, 8):
        for c in json.load(gzip.open(f"stream/raw/fixed-limits/stream-{t}t.json.gz"))["configurations"]:
            for r in c["trials"]:
                sec = r["psi_observation_seconds"]
                rows[(t, c["memory_high_mib"])].append(dict(
                    speed=1 / sum(k["average_seconds"] for k in r["kernels"].values()),
                    psi_some=r["memory_psi_percent"]["some"], psi_full=r["memory_psi_percent"]["full"],
                    zswpin=r["swap_pages"]["zswpin"] / sec, zswpout=r["swap_pages"]["zswpout"] / sec,
                    memory=r["cgroup_memory_bytes"]["average"] / MIB,
                    comp_p99=p99(r["zswap_trace"]["raw_maps"], "@comp_ns"),
                    decomp_p99=p99(r["zswap_trace"]["raw_maps"], "@decomp_ns")))
    return rows


def together():
    """Rows are (application, setting): each alone, the three together without a
    limit, and the three together under each limit on the parent cgroup."""
    speed = {"memcached": "requests_per_second", "stream": "rounds_per_second", "pagerank": "trials_per_second"}
    rows = defaultdict(list)
    for f in sorted(glob.glob("together/raw/*.json")):
        d = json.load(open(f))
        if len(d["applications"]) == 1:
            setting = None
        elif "total" in d:
            setting = "parent %dM" % (d["total"]["memory.high"] // MIB)
        else:
            setting = "no limit"
        for app in d["applications"]:
            r = d[app]
            if app == "memcached":    # its trace is in its own run file
                trace = json.load(open(r["file"].replace("runs/memcached/", "together/raw/memcached/"))).get("trace_run")
            else:
                trace = r.get("trace_run")
            rows[(app, setting)].append(dict(speed=r[speed[app]], psi_some=r["psi_some_percent"],
                psi_full=r["psi_full_percent"], zswpin=r["zswpin_per_second"], zswpout=r["zswpout_per_second"],
                memory=r["memory_average"] / MIB, comp_p99=p99(trace, "@comp_ns"), decomp_p99=p99(trace, "@decomp_ns")))
    return rows


def write(name, note, rows, groups=(1, 2, 4, 8), titles=("threads", "limit MiB")):
    """Write one table. rows[(group, setting)] is the list of runs. The setting None is the
    baseline of its group (no limit, or the application alone) and is printed first."""
    with open("together/summary.txt" if name == "together" else name + "/fixed-limits.txt", "w") as out:
        out.write(f"{name}: medians of the runs of each setting. {note}\n")
        out.write(f"{titles[0]:>9} {titles[1]:>12} {'runs':>4} {'speed':>10} {'min':>10} {'max':>10} {'slowdown %':>10} "
                  f"{'PSI some %':>10} {'PSI full %':>10} {'zswpin/s':>9} {'zswpout/s':>9} {'memory MiB':>10} "
                  f"{'comp p99 us':>11} {'decomp p99 us':>13}\n")
        for g in groups:
            base = median(r["speed"] for r in rows[(g, None)])
            settings = [s for group, s in rows if group == g and s is not None]
            if not isinstance(settings[0], str):    # limits in MiB: largest first
                settings.sort(reverse=True)
            for setting in [None] + settings:
                runs = rows[(g, setting)]
                m = {}
                for c in COLUMNS:    # a run with too few operations has no p99
                    values = [r[c] for r in runs if r[c] is not None]
                    m[c] = median(values) if values else None
                us = lambda v: "-" if v is None else format(v, ".1f")
                speeds = [r["speed"] for r in runs]
                digits = 0 if base > 1000 else 3
                if setting is None:
                    label = "none" if titles[1].startswith("limit") else "alone"
                else:
                    label = setting if isinstance(setting, str) else format(setting, ".0f")
                out.write(f"{g:>9} {label:>12} {len(runs):>4} "
                          f"{m['speed']:>10.{digits}f} {min(speeds):>10.{digits}f} {max(speeds):>10.{digits}f} "
                          f"{100 * (base / m['speed'] - 1):>10.0f} {m['psi_some']:>10.1f} {m['psi_full']:>10.1f} "
                          f"{m['zswpin']:>9.0f} {m['zswpout']:>9.0f} {m['memory']:>10.1f} "
                          f"{us(m['comp_p99']):>11} {us(m['decomp_p99']):>13}\n")


write("memcached", "Speed in requests per second. PSI, swap rates and memory are over the 60 s of measurement.", memcached())
write("pagerank", "Speed in trials per second. PSI, swap rates and memory are over the trials only.", pagerank())
write("stream", "Speed in rounds per second. PSI, swap rates and memory are over the whole process.", stream())
write("together", "Speed in requests (memcached), rounds (stream) or trials (pagerank) per second. Slowdown against "
      "the application alone. PSI, swap rates and memory are over the 60 s of measurement.", together(),
      groups=("memcached", "stream", "pagerank"), titles=("app", "setting"))
