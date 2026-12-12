#!/usr/bin/env python3
"""together_json.py WORK OUTPUT - write the JSON file of one run_together.sh run.

WORK is the folder where run_together.sh collected its files. For each
application the file has: memory.high, speed, PSI some and full (percent of the
measurement), pages read back from and sent to zswap per second, average and
peak memory, and with the tracer its maps for that cgroup. All of them cover
the measurement only: memcached's DURATION seconds.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

work, output = Path(sys.argv[1]), Path(sys.argv[2])
env = os.environ
apps = env["APPS"].split()
start, end = map(float, (work / "window.txt").read_text().split())
seconds = end - start


def number(text):
    return text if text == "max" else int(text)


def git(*args):
    p = subprocess.run(["git", "-C", env["ROOT"], *args], capture_output=True, text=True)
    return p.stdout.strip() if p.returncode == 0 else None


def trace_result(path, cgroup):
    """The tracer's maps for one cgroup, without the cgroup id in the keys."""
    result = {}
    for line in path.read_text().splitlines():
        if not line.startswith("{"):
            continue
        message = json.loads(line)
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


def sample_result(name):
    """A cgroup's limit and its counter samples inside the measurement."""
    samples = [list(map(float, l.split())) for l in (work / f"{name}.samples").read_text().splitlines()
               if len(l.split()) == 6]
    inside = [s for s in samples if start <= s[0] <= end]
    first, last = inside[0], inside[-1]
    covered = last[0] - first[0]
    return {
        "memory.high": number((work / f"{name}.memory.high").read_text().strip()),
        "psi_some_percent": round((last[2] - first[2]) / (covered * 1e6) * 100, 2),
        "psi_full_percent": round((last[3] - first[3]) / (covered * 1e6) * 100, 2),
        "zswpin_per_second": round((last[4] - first[4]) / covered, 1),
        "zswpout_per_second": round((last[5] - first[5]) / covered, 1),
        "memory_average": round(sum(s[1] for s in inside) / len(inside)),
    }


def loop_result(name, line_text, unit):
    """STREAM or PageRank: its lines inside the measurement, and its counters."""
    lines = [l.split(None, 1) for l in (work / f"{name}.txt").read_text().splitlines()]
    done = sum(1 for l in lines if len(l) == 2 and start <= float(l[0]) <= end and re.match(line_text, l[1]))
    cgroup_id = (work / f"{name}.cgroup_id").read_text().strip()
    result = {
        "cgroup_id": int(cgroup_id),
        unit: done,
        unit + "_per_second": round(done / seconds, 4),
        **sample_result(name),
        "memory.peak": int((work / f"{name}.memory.peak").read_text()),
    }
    if (work / "trace_run.json").exists():
        result["trace_run"] = trace_result(work / "trace_run.json", cgroup_id)
    return result


changes = git("status", "--porcelain", "--untracked-files=no")
data = {
    "id": output.stem,
    "applications": apps,
    "system": {
        "kernel": os.uname().release,
        "cpus": os.cpu_count(),
        "vm.page-cluster": int(Path("/proc/sys/vm/page-cluster").read_text()),
        "git_commit": git("rev-parse", "HEAD"),
        "git_uncommitted_changes": None if changes is None else bool(changes),
    },
    "settings": {
        "duration": int(env["DURATION"]),
        "trace": env["TRACE"] == "1" and "memcached" in apps,
        "server_cpus": env["SERVER_CPUS"], "client_cpus": env["CLIENT_CPUS"],
        "stream_cpus": env["STREAM_CPUS"], "pagerank_cpus": env["PAGERANK_CPUS"],
        "graph": env["GRAPH"],
    },
    "measurement": {"start": start, "end": end, "seconds": round(seconds, 3)},
}

if (work / "total.samples").exists():
    data["total"] = sample_result("total")

if "memcached" in apps:
    # memcached's own file has everything; keep its main numbers here too.
    saved = re.search(r"^== saved: (.*)$", (work / "memcached.txt").read_text(), re.M)[1]
    m = json.loads(Path(saved).read_text())
    before, after = m["before_run"], m["after_run"]
    data["memcached"] = {
        "file": os.path.relpath(saved, env["ROOT"]),
        "memory.high": m["settings"]["memory.high"],
        "requests_per_second": m["run"]["requests_per_second"],
        "get_us": m["run"].get("get_us"),
        **{f"psi_{kind}_percent": round(
            (after["memory.pressure"][kind]["total"] - before["memory.pressure"][kind]["total"])
            / (m["run"]["seconds"] * 1e6) * 100, 2) for kind in ("some", "full")},
        **{f"{c}_per_second": round(
            (after["memory.stat"][c] - before["memory.stat"][c]) / m["run"]["seconds"], 1)
            for c in ("zswpin", "zswpout")},
        "memory_average": m["memory_during_run"]["average"],
        "memory.peak": after["memory.peak"],
    }
if "stream" in apps:
    data["stream"] = loop_result("stream", r"round \d+", "rounds")
if "pagerank" in apps:
    data["pagerank"] = loop_result("pagerank", r"Trial Time", "trials")

output.parent.mkdir(parents=True, exist_ok=True)
output.write_text(json.dumps(data, indent=2) + "\n")

print(f"-- measurement: {seconds:.1f} s")
print(f"{'application':<12} {'memory.high':>12} {'speed':>22} {'PSI full %':>10} {'zswpin/s':>9} {'memory MiB':>10}")
if "total" in data:
    d = data["total"]
    print(f"{'total':<12} {str(d['memory.high']):>12} {'':>22} "
          f"{d['psi_full_percent']:>10} {d['zswpin_per_second']:>9} {d['memory_average'] / 2**20:>10.1f}")
for app, unit in (("memcached", "requests"), ("stream", "rounds"), ("pagerank", "trials")):
    if app in data:
        d = data[app]
        print(f"{app:<12} {str(d['memory.high']):>12} {d[unit + '_per_second']:>13} {unit + '/s':<8} "
              f"{d['psi_full_percent']:>10} {d['zswpin_per_second']:>9} {d['memory_average'] / 2**20:>10.1f}")
