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
    },
    "fill": fill_result((work / "fill.txt").read_text()),
    "run": run_result((work / "run.txt").read_text()),
    "before_run": cgroup_files("before_run"),
    "after_run": cgroup_files("after_run"),
    "memcached_stats": key_values("\n".join(
        line for line in (work / "memcstat.txt").read_text().splitlines()
        if line.startswith(("\t", " ")))),
}

output.parent.mkdir(parents=True, exist_ok=True)
output.write_text(json.dumps(data, indent=2) + "\n")
