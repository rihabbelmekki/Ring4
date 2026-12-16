#!/usr/bin/env python3
"""together.py - one line per run in together/raw/.

Each line says which applications ran, the limit on their parent cgroup, and
for each application its speed, average memory, PSI full and the pages read
back per second.

Usage: python3 results/together.py > results/together/runs.txt
"""
import glob
import json
import os

RAW = os.path.dirname(os.path.abspath(__file__)) + "/together/raw/"
MIB = 2**20
SPEED = {"memcached": "requests_per_second", "stream": "rounds_per_second", "pagerank": "trials_per_second"}

titles = " ".join(f"{app + ': speed':>17} {'MiB':>5} {'PSI %':>5} {'zswpin/s':>8}" for app in SPEED)
print(f"{'run':<18} {'parent limit':<12} {titles}")
for path in sorted(glob.glob(RAW + "*.json")):
    d = json.load(open(path))
    limit = f"{d['total']['memory.high'] // MIB}M" if "total" in d else "none"
    line = f"{d['id']:<18} {limit:<12} "
    for app, speed in SPEED.items():
        if app in d:
            r = d[app]
            line += (f"{r[speed]:>17.3f} {r['memory_average'] // MIB:>5} "
                     f"{r['psi_full_percent']:>5.1f} {r['zswpin_per_second']:>8.0f} ")
        else:
            line += f"{'-':>17} {'-':>5} {'-':>5} {'-':>8} "
    print(line)
