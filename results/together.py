#!/usr/bin/env python3
# together.py - one line per run in together/raw/: which applications ran, the limit
# on the parent cgroup, and for each application its speed, average memory,
# PSI full and pages read back per second.
import glob, json, os
ROOT = os.path.dirname(os.path.abspath(__file__)) + "/together/raw/"
SPEED = {"memcached": "requests_per_second", "stream": "rounds_per_second", "pagerank": "trials_per_second"}

print(f"{'run':<18} {'parent limit':<12} " + " ".join(f"{a + ': speed':>17} {'MiB':>5} {'PSI %':>5} {'zswpin/s':>8}" for a in SPEED))
for f in sorted(glob.glob(ROOT + "*.json")):
    d = json.load(open(f))
    limit = "%dM" % (d["total"]["memory.high"] // 2**20) if "total" in d else "none"
    line = f"{d['id']:<18} {limit:<12} "
    for a in SPEED:
        if a in d:
            r = d[a]
            line += f"{r[SPEED[a]]:>17.3f} {r['memory_average'] // 2**20:>5} {r['psi_full_percent']:>5.1f} {r['zswpin_per_second']:>8.0f} "
        else:
            line += f"{'-':>17} {'-':>5} {'-':>5} {'-':>8} "
    print(line)
