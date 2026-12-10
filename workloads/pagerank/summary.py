#!/usr/bin/env python3
"""Print one line per PageRank run, then a summary per memory limit.

Usage: summary.py SWEEP_DIR...
Each SWEEP_DIR is a folder made by sweep.py (runs.csv and metadata.json). Runs
of all the folders are grouped by PageRank binary and graph, then by limit.
The baseline of a group is its largest limit. "trial s" is the average time of
the 10 PageRank trials of one run, and the summary shows the median of the
runs (lowest-highest run). Slowdown is median trial time / baseline - 1.
Savings is 1 - median memory.peak / baseline. PSI full % and zswpin/s divide
by the run's wall time as the sweep measured it (graph loading included).
"""
import csv
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

MiB = 2 ** 20


def number(value):
    return float(value) if value not in ('', None) else None


def load(folder):
    folder = Path(folder)
    meta = json.loads((folder / 'metadata.json').read_text())
    args = meta['arguments']
    key = (Path(args['binary']).name, Path(args['graph']).name, args['trials'])
    with (folder / 'runs.csv').open() as f:
        for row in csv.DictReader(f):
            row = {k: (v if k == 'status' else number(v)) for k, v in row.items()}
            row['sweep'] = folder.name
            seconds = row['coordinator_elapsed_s']
            ok = row['status'] == 'ok'
            row['psi_full_pct'] = row['psi_full_ms'] / (seconds * 10) if ok else None
            row['zswpin_s'] = row['zswpin'] / seconds if ok else None
            row['peak_mib'] = row['memory_peak_bytes'] / MiB if ok else None
            yield key, row


def fmt(value, spec, missing='-'):
    if value is None:
        return missing
    if spec.endswith('%'):
        return format(value, spec[:-1]) + '%'
    return format(value, spec)


def median(values):
    values = [v for v in values if v is not None]
    return statistics.median(values) if values else None


def main(folders):
    groups = defaultdict(list)
    for folder in folders:
        for key, row in load(folder):
            groups[key].append(row)

    print(f'{"sweep":22} {"limit":>6} {"rep":>3} {"status":>7} {"trial s":>8} '
          f'{"peak MiB":>9} {"PSI full %":>10} {"zswpin/s":>9}')
    for rows in groups.values():
        for r in rows:
            print(f'{r["sweep"]:22} {int(r["limit_mib"]):>5}M {int(r["repeat"]):>3} '
                  f'{r["status"]:>7} {fmt(r["mean_trial_s"], ".3f"):>8} '
                  f'{fmt(r["peak_mib"], ".1f"):>9} {fmt(r["psi_full_pct"], ".1f"):>10} '
                  f'{fmt(r["zswpin_s"], ".0f"):>9}')

    for (binary, graph, trials), rows in groups.items():
        limits = sorted({r['limit_mib'] for r in rows}, reverse=True)
        ok = lambda limit: [r for r in rows if r['limit_mib'] == limit and r['status'] == 'ok']
        base_time = median(r['mean_trial_s'] for r in ok(limits[0]))
        base_peak = median(r['peak_mib'] for r in ok(limits[0]))
        print(f'\n{binary}, {graph}, {trials} trials per run, baseline {int(limits[0])}M')
        print(f'{"limit":>6} {"ok/runs":>7} {"oom":>4}  {"trial s (min-max)":<24}'
              f'{"slowdown":>9} {"peak MiB":>9} {"savings":>8} {"PSI full %":>10} {"zswpin/s":>9}')
        for limit in limits:
            subset = [r for r in rows if r['limit_mib'] == limit]
            good = ok(limit)
            times = [r['mean_trial_s'] for r in good]
            t = median(times)
            peak = median(r['peak_mib'] for r in good)
            spread = f'{t:.3f} ({min(times):.3f}-{max(times):.3f})' if times else '-'
            slowdown = (t / base_time - 1) * 100 if t and base_time else None
            savings = (1 - peak / base_peak) * 100 if peak and base_peak else None
            print(f'{int(limit):>5}M {len(good):>3}/{len(subset):<3} '
                  f'{sum(r["status"] == "oom" for r in subset):>4}  {spread:<24}'
                  f'{fmt(slowdown, ".0f%"):>9} {fmt(peak, ".1f"):>9} {fmt(savings, ".1f%"):>8} '
                  f'{fmt(median(r["psi_full_pct"] for r in good), ".1f"):>10} '
                  f'{fmt(median(r["zswpin_s"] for r in good), ".0f"):>9}')


if __name__ == '__main__':
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1:])
