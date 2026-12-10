#!/usr/bin/env python3
"""Turn the files that run_memcached.sh collects into one JSON file.

Usage: memcached_json.py WORK_DIR OUTPUT_FILE
The settings are read from the environment variables of run_memcached.sh.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

work = Path(sys.argv[1])
output = Path(sys.argv[2])


def number(text):
    """The text as a number if it is one, for example not for "max"."""
    for kind in (int, float):
        try:
            return kind(text)
        except ValueError:
            pass
    return text


def key_values(text):
    """Lines of "name value" or "name: value"."""
    pairs = (line.replace(":", " ", 1).split(None, 1) for line in text.splitlines())
    return {p[0]: number(p[1].strip()) for p in pairs if len(p) == 2}


def pressure(text):
    """Lines of "some avg10=0.00 ... total=0"."""
    result = {}
    for line in text.splitlines():
        kind, *fields = line.split()
        result[kind] = {k: number(v) for k, v in (f.split("=") for f in fields)}
    return result


def cgroup_files(name):
    d = work / name
    return {
        "memory.current": number((d / "memory.current").read_text().strip()),
        "memory.peak": number((d / "memory.peak").read_text().strip()),
        "memory.stat": key_values((d / "memory.stat").read_text()),
        "memory.pressure": pressure((d / "memory.pressure").read_text()),
    }


def memcached_stats(name):
    return key_values("\n".join(
        line for line in (work / name).read_text().splitlines()
        if line.startswith(("\t", " "))))


def fill_result(text):
    m = re.search(r"in ([\d.]+) s, (\d+) keys/s", text)
    return {"seconds": float(m[1]), "keys_per_second": int(m[2])}


def run_result(text):
    m = re.search(r"(\d+) hits, (\d+) misses, (\d+) sets in ([\d.]+) s", text)
    result = {
        "hits": int(m[1]),
        "misses": int(m[2]),
        "sets": int(m[3]),
        "seconds": float(m[4]),
        "requests_per_second": int(re.search(r"(\d+) requests/s", text)[1]),
    }
    for kind, *times in re.findall(
            r"(get|set) response time in us: p50 (\d+), p95 (\d+), p99 (\d+), max (\d+)", text):
        result[kind + "_us"] = dict(zip(("p50", "p95", "p99", "max"), map(int, times)))
    return result


def trace_result(path, cgroup):
    """The tracer's maps for one cgroup, without the cgroup id in the keys.

    bpftrace writes one JSON object per line, for example
    {"type": "map", "data": {"@decomp_n": {"22275,0": 25600}}}
    """
    result = {}
    for line in path.read_text().splitlines():
        if not line.startswith("{"):
            continue
        message = json.loads(line)
        if message["type"] == "lost_events":
            result["lost_events"] = result.get("lost_events", 0) + message["data"]["events"]
        if message["type"] not in ("map", "hist", "stats"):
            continue
        for name, values in message["data"].items():
            for key, value in values.items():
                owner, _, rest = key.partition(",")
                if owner != cgroup:
                    continue
                if rest:
                    result.setdefault(name, {})[rest] = value
                else:
                    result[name] = value
    return result


def print_trace(name, trace, start, end):
    """The tracer's page counts next to the kernel's, for one recording."""
    decompressed = trace.get("@decomp_n", {})
    print(f"-- tracer and kernel, {name}:")
    for counter, pages in (("zswpout", trace.get("@comp_pages", 0)),
                           ("zswpin", decompressed.get("0", 0)),
                           ("zswpwb", decompressed.get("1", 0))):
        kernel = end["memory.stat"][counter] - (start["memory.stat"][counter] if start else 0)
        print(f"{counter}: kernel {kernel}, tracer {pages}")
    for kind in ("@comp_time", "@decomp_time"):
        for key, t in trace.get(kind, {}).items():
            print(f"{kind}[{key}]: count {t['count']}, average {t['average']} ns, "
                  f"total {t['total'] / 1e6:.1f} ms")


def git(*args):
    """Output of a git command, or None outside a git repository."""
    p = subprocess.run(["git", "-C", os.environ["ROOT"], *args],
                       capture_output=True, text=True)
    return p.stdout.strip() if p.returncode == 0 else None


env = os.environ
changes = git("status", "--porcelain", "--untracked-files=no")
zswap = Path("/sys/module/zswap/parameters")

data = {
    "id": output.stem,
    "application": "memcached",
    "system": {
        "kernel": os.uname().release,
        "cpus": os.cpu_count(),
        "vm.page-cluster": number(Path("/proc/sys/vm/page-cluster").read_text().strip()),
        "zswap": {f.name: number(f.read_text().strip()) for f in sorted(zswap.iterdir())},
        "git_commit": git("rev-parse", "HEAD"),
        "git_uncommitted_changes": None if changes is None else bool(changes),
    },
    "settings": {
        "memory.high": number((work / "memory.high").read_text().strip()),
        "memory.zswap.writeback": number((work / "memory.zswap.writeback").read_text().strip()),
        "item_mb": number(env["ITEM_MB"]),
        "server_threads": number(env["THREADS"]),
        "hashpower": number(env["HASHPOWER"]),
        "server_cpus": env["SERVER_CPUS"],
        "client_cpus": env["CLIENT_CPUS"],
        "keys": number(env["KEYS"]),
        "key_size": number(env["KEY_SIZE"]),
        "value_size": number(env["VALUE_SIZE"]),
        "data_bytes": int(env["KEYS"]) * int(env["PAIR_SIZE"]),
        "value_mode": env["MODE"],
        "client_threads": number(env["CLIENT_THREADS"]),
        "set_percent": number(env["SET_PERCENT"]),
        "skew": number(env["SKEW"]),
        "duration": number(env["DURATION"]),
        "warmup": env["WARMUP"] == "1",
        "trace": env["TRACE"] == "1",
    },
    "fill": fill_result((work / "fill.txt").read_text()),
    "run": run_result((work / "run.txt").read_text()),
    "after_fill": cgroup_files("after_fill"),
    "before_run": cgroup_files("before_run"),
    "after_run": cgroup_files("after_run"),
    "memcached_stats_before_run": memcached_stats("memcstat_before.txt"),
    "memcached_stats": memcached_stats("memcstat.txt"),
}

samples = [int(line) for line in (work / "samples.txt").read_text().split()]
data["memory_during_run"] = {
    "average": round(sum(samples) / len(samples)),
    "samples": samples,
}
print(f"-- memory.current during run: average {data['memory_during_run']['average']} "
      f"({len(samples)} samples)")

if data["settings"]["warmup"]:
    data["warmup_seconds"] = int((work / "warmup_seconds").read_text())
scanned = [data[k]["crawler_items_checked"] for k in ("memcached_stats_before_run", "memcached_stats")]
print(f"-- items scanned by the crawler: {scanned[0]} before run, {scanned[1]} after")

if data["settings"]["trace"]:
    cgroup_id = (work / "cgroup_id").read_text().strip()
    data["trace_fill"] = trace_result(work / "trace_fill.json", cgroup_id)
    data["trace_run"] = trace_result(work / "trace_run.json", cgroup_id)
    print_trace("fill and settling", data["trace_fill"], None, data["after_fill"])
    print_trace("run", data["trace_run"], data["before_run"], data["after_run"])

output.parent.mkdir(parents=True, exist_ok=True)
output.write_text(json.dumps(data, indent=2) + "\n")
