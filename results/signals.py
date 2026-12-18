#!/usr/bin/env python3
"""signals.py - what rises with the slowdown, for each application alone.

For each fixed limit, print next to the slowdown: PSI full, the pages read back
per second, and what the tracer measured (time in zswap as a share of the run,
mean time of one compression and of one decompression). All are medians of the
runs of that limit.

Usage: python3 results/signals.py > results/signals.txt
"""
import glob
import gzip
import json
import os
from collections import defaultdict
from statistics import correlation, mean, median

ROOT = os.path.dirname(os.path.abspath(__file__)) + "/"
THREADS = (1, 2, 4, 8)
MIB = 2**20

# (application, threads, order of the limit, limit) -> one dict per run
rows = defaultdict(list)


def total(maps, name):
    """Total time (ns) and number of operations in one map of the tracer."""
    values = maps.get(name, {}).values()
    return sum(v["total"] for v in values), sum(v["count"] for v in values)


def add(app, threads, label, order, work, psi, zswpin, maps, window):
    """Keep one run. work is the time of one request, trial or round (s), and
    window is how long the tracer ran (s)."""
    comp_ns, comp_count = total(maps, "@comp_time")
    decomp_ns, decomp_count = total(maps, "@decomp_time")
    rows[app, threads, order, label].append({
        "work": work,
        "psi": psi,
        "zswpin": zswpin,
        "zswap_share": 100 * (comp_ns + decomp_ns) / 1e9 / window,
        "comp_us": comp_ns / comp_count / 1e3 if comp_count else 0,
        "decomp_us": decomp_ns / decomp_count / 1e3 if decomp_count else 0,
    })


def read_memcached():
    for path in sorted(glob.glob(ROOT + "memcached/raw/fixed-limits/*.json")):
        d = json.load(open(path))
        settings = d["settings"]
        if settings["client_cpus"] != "6-11":    # a run next to the other applications
            continue
        seconds = d["run"]["seconds"]
        after, before = d["after_run"], d["before_run"]
        limit = settings["memory.high"]
        stalled_us = (after["memory.pressure"]["full"]["total"]
                      - before["memory.pressure"]["full"]["total"])
        pages = after["memory.stat"]["zswpin"] - before["memory.stat"]["zswpin"]
        add("memcached", settings["server_threads"],
            "none" if limit == "max" else f"{limit // MIB}M", 0 if limit == "max" else -limit,
            work=1 / d["run"]["requests_per_second"], psi=stalled_us / seconds / 1e4,
            zswpin=pages / seconds, maps=d.get("trace_run") or {}, window=seconds)


def read_pagerank(threads):
    for run in json.load(open(ROOT + f"pagerank/raw/fixed-limits/pagerank-{threads}t.json"))["runs"]:
        start, end = run["trial_window"]["start"], run["trial_window"]["end"]
        seconds = end["t"] - start["t"]
        budget = run["budget"]
        add("pagerank", threads, str(budget), 0 if budget == "max" else -float(budget),
            work=mean(run["trial_times_s"]),
            psi=(end["psi_full_us"] - start["psi_full_us"]) / seconds / 1e4,
            zswpin=(end["zswpin"] - start["zswpin"]) / seconds,
            maps=run["trace"]["maps"], window=run["seconds"])


def read_stream(threads):
    path = ROOT + f"stream/raw/fixed-limits/stream-{threads}t.json.gz"
    for group in json.load(gzip.open(path))["configurations"]:
        limit = group["memory_high_mib"]
        for trial in group["trials"]:
            capture = trial["trace_capture"]
            add("stream", threads, "none" if limit is None else "%dM" % limit, 0 if limit is None else -limit,
                work=sum(trial["kernels"][k]["average_seconds"] for k in ("Copy", "Scale", "Add", "Triad")),
                psi=trial["memory_psi_percent"]["full"],
                zswpin=trial["swap_pages"]["zswpin"] / trial["psi_observation_seconds"],
                maps=trial["zswap_trace"]["raw_maps"],
                window=capture["stop_monotonic_seconds"] - capture["start_monotonic_seconds"])


def rank_correlation(xs, ys):
    """Spearman's correlation: 1 when ys always rises with xs."""
    ranks = lambda values: [sorted(values).index(v) for v in values]
    return correlation(ranks(xs), ranks(ys))


def print_table(app, threads):
    keys = sorted(k for k in rows if k[0] == app and k[1] == threads)
    # The run without a limit first, then from the smallest limit to the largest.
    keys = [k for k in keys if k[2] == 0] + [k for k in reversed(keys) if k[2] != 0]
    base = median(r["work"] for r in rows[keys[0]])
    print(f"\n{app}, {threads} threads")
    print("limit   slowdown %  PSI full %  zswpin/s  zswap time % of run  per thread %  comp us  decomp us")
    table = []
    for key in keys[1:]:
        v = {name: median(r[name] for r in rows[key]) for name in rows[key][0]}
        v["slowdown"] = 100 * (v["work"] / base - 1)
        table.append(v)
        print(f"{key[3]:<7} {v['slowdown']:>10.0f} {v['psi']:>11.1f} {v['zswpin']:>9.0f} "
              f"{v['zswap_share']:>20.1f} {v['zswap_share'] / threads:>13.1f} "
              f"{v['comp_us']:>8.1f} {v['decomp_us']:>10.1f}")

    swapping = [v for v in table if v["zswpin"] > 100]
    if len(swapping) > 2:
        slowdowns = [v["slowdown"] for v in swapping]
        signals = (("PSI", "psi"), ("zswpin/s", "zswpin"), ("zswap time", "zswap_share"),
                   ("comp us", "comp_us"), ("decomp us", "decomp_us"))
        print("  rank correlation with slowdown (1 = always rises with it), limits with swapping only:",
              ", ".join(f"{title} {rank_correlation([v[name] for v in swapping], slowdowns):+.2f}"
                        for title, name in signals))


read_memcached()
for threads in THREADS:
    read_pagerank(threads)
    read_stream(threads)
for app in ("memcached", "pagerank", "stream"):
    for threads in THREADS:
        print_table(app, threads)
