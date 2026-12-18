#!/usr/bin/env python3
"""Print one line per memcached run, then the average of each group of runs.

Usage: summary.py RUN.json...
Runs with the same settings except the limit are compared with the runs
without a limit that have the same settings: slowdown is requests/s without a
limit / requests/s with it - 1, and savings is 1 - average memory.current with
the limit / without. "zswap time %" is the tracer's total compress and
decompress time during run, as a share of the run's duration. "ratio" is the
compression ratio of the pages stored at the end of run (memory.stat), and
"read-back ratio" the one of the pages decompressed during run (tracer).
"""
import json
import sys
from collections import defaultdict


def delta(d, name, counter):
    return d["after_run"][name][counter] - d["before_run"][name][counter]


def run_values(d):
    r, seconds = d["run"], d["run"]["seconds"]
    pressure = lambda kind: (d["after_run"]["memory.pressure"][kind]["total"]
                             - d["before_run"]["memory.pressure"][kind]["total"]) / (seconds * 1e4)
    stat = d["after_run"]["memory.stat"]
    values = {
        "requests/s": r["requests_per_second"],
        "p99 us": r["get_us"]["p99"],
        "memory MiB": d["memory_during_run"]["average"] / 2**20,
        "PSI full %": pressure("full"),
        "zswpin/s": delta(d, "memory.stat", "zswpin") / seconds,
        "ratio": stat["zswapped"] / stat["zswap"] if stat["zswap"] else 0,
    }
    trace = d.get("trace_run", {})
    busy = sum(t["total"] for kind in ("@comp_time", "@decomp_time")
               for t in trace.get(kind, {}).values())
    values["zswap time %"] = 100 * busy / (seconds * 1e9) if trace else None
    # compression ratio of the pages read back during run (wb=0)
    pages, size = trace.get("@decomp_n", {}).get("0"), trace.get("@decomp_bytes", {}).get("0")
    values["read-back ratio"] = 4096 * pages / size if pages and size else None
    return values


def checks(d):
    r, m0, m1 = d["run"], d["memcached_stats_before_run"], d["memcached_stats"]
    stat = d["after_run"]["memory.stat"]
    problems = []
    if r["misses"] or m1["evictions"]:
        problems.append("misses or evictions")
    if r["hits"] + r["sets"] != (m1["get_hits"] - m0["get_hits"]) + (m1["cmd_set"] - m0["cmd_set"]):
        problems.append("request counts differ")
    if m1["hash_is_expanding"]:
        problems.append("hash table growing")
    if m0.get("crawler_items_checked") != m1.get("crawler_items_checked"):
        problems.append("crawler scan during run")
    if stat["pswpout"] or stat["zswpwb"]:
        problems.append("disk swap")
    if d["system"]["vm.page-cluster"] != 0:
        problems.append("page-cluster is not 0")
    if d["system"]["git_uncommitted_changes"] is not False:
        problems.append("uncommitted changes")
    return ", ".join(problems) or "ok"


runs = [json.load(open(f)) for f in sys.argv[1:]]
if not runs:
    sys.exit("no runs")


def group_key(d):
    """The same for runs that differ only by their limit."""
    s = dict(d["settings"])
    s.pop("memory.high", None)
    return json.dumps(s, sort_keys=True)


def limit_of(d):
    high = d["settings"]["memory.high"]
    return "none" if high == "max" else f"{high / 2**20:.0f}M"


def limit_order(limit):
    return float("-inf") if limit == "none" else -int(limit[:-1])


names = ["requests/s", "p99 us", "memory MiB", "PSI full %", "zswpin/s", "ratio",
         "read-back ratio", "zswap time %"]

print("run                limit  " + "  ".join(f"{n:>12}" for n in names) + "  checks")
for d in runs:
    v = run_values(d)
    cells = "  ".join(f"{'-' if v[n] is None else round(v[n], 1):>12}" for n in names)
    print(f"{d['id']:<18} {limit_of(d):<6} {cells}  {checks(d)}")

groups = defaultdict(lambda: defaultdict(list))
for d in runs:
    groups[group_key(d)][limit_of(d)].append(run_values(d))

for key, by_limit in groups.items():
    s = json.loads(key)
    print(f"\n{s['server_threads']} server threads, {s['keys']} keys, {s['value_mode']}, "
          f"{s['client_threads']} client threads on CPUs {s['client_cpus']}, {s['duration']} s, "
          f"trace {s['trace']}")
    base = by_limit.get("none")
    if base:
        base_rps = sum(v["requests/s"] for v in base) / len(base)
        base_mem = sum(v["memory MiB"] for v in base) / len(base)
    print("limit        runs  requests/s (min-max)        slowdown  savings  p99 us  PSI full %")
    for limit in sorted(by_limit, key=limit_order):
        vs = by_limit[limit]
        rps = [v["requests/s"] for v in vs]
        avg = lambda n: sum(v[n] for v in vs) / len(vs)
        line = f"{str(limit):<12} {len(vs):>4}  {avg('requests/s'):>9.0f} ({min(rps)}-{max(rps)})"
        if base:
            line += f"  {100 * (base_rps / avg('requests/s') - 1):>7.0f}%  {100 * (1 - avg('memory MiB') / base_mem):>6.1f}%"
        else:
            line += "        -        -"
        line += f"  {avg('p99 us'):>6.0f}  {avg('PSI full %'):>9.1f}"
        print(line)
