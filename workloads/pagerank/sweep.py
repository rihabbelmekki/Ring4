#!/usr/bin/env python3
"""Repeated fixed-memory PageRank experiments. Run on the Ring4 Linux VM.

By default it runs gapbs's pr from $GAPBS_DIR (or ../gapbs next to this
repository) on graphs/kron20.sg, and saves the results in
runs/pagerank/sweep-<date>-<time>/. sudo drops GAPBS_DIR unless it is given
after sudo: sudo GAPBS_DIR=/path/to/gapbs python3 sweep.py, or use --binary.
"""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import re
import shutil
import statistics
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]
GAPBS_DIR = Path(os.environ.get('GAPBS_DIR') or ROOT.parent / 'gapbs')
NO_THP = ROOT / 'workloads' / 'pagerank' / 'pr_no_thp'

# This shell, not the Python coordinator, runs inside the measured cgroup.
WORKER = r'''#!/bin/bash
export LC_ALL=C OMP_NUM_THREADS=1 OMP_DYNAMIC=FALSE

# Arguments: output folder, graph, trials, then the PageRank command (the pr
# binary, or pr_no_thp followed by the pr binary).
out="$1"
graph="$2"
trials="$3"
shift 3

cg="/sys/fs/cgroup$(cut -d: -f3 /proc/self/cgroup)"

snapshot() {
    for name in memory.stat memory.events memory.pressure memory.peak memory.current memory.swap.current memory.zswap.current memory.max memory.swap.max memory.zswap.max; do
        if [ -r "$cg/$name" ]; then
            cat "$cg/$name" > "$out/$1.$name"
        fi
    done
}

stat -c %i "$cg" > "$out/cgroup-id.txt"
snapshot before

/usr/bin/time -v -o "$out/time.txt" \
    "$@" -f "$graph" -n "$trials"
rc=$?

snapshot after
exit "$rc"
'''


def read(path):
    return path.read_text() if path.exists() else ''


def counters(path):
    result = {}
    for line in read(path).splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].isdigit():
            result[parts[0]] = int(parts[1])
    return result


def delta(folder, file, key):
    before = counters(folder / ('before.' + file))
    after = counters(folder / ('after.' + file))
    if key in before and key in after:
        return after[key] - before[key]
    return None


def psi(folder, kind):
    values = []
    for phase in ('before', 'after'):
        match = re.search(r'^' + kind + r' .*total=(\d+)',
                          read(folder / (phase + '.memory.pressure')), re.M)
        if not match:
            return None
        values.append(int(match[1]))
    return (values[1] - values[0]) / 1000


def parse(folder, limit, repeat, rc, elapsed, expected):
    log = read(folder / 'run.log')
    trials = [float(x) for x in re.findall(r'^Trial Time:\s+([0-9.]+)', log, re.M)]
    status = 'ok' if rc == 0 and len(trials) == expected else 'error'
    if 'oom-kill' in log or (delta(folder, 'memory.events', 'oom_kill') or 0) > 0:
        status = 'oom'
    elif 'result: timeout' in log:
        status = 'timeout'
    row = dict(limit_mib=limit, repeat=repeat, status=status, exit_code=rc,
               coordinator_elapsed_s=round(elapsed, 6), trials_completed=len(trials),
               mean_trial_s=statistics.mean(trials) if status == 'ok' else None,
               first_trial_s=trials[0] if trials else None,
               mean_trials_2_on_s=statistics.mean(trials[1:]) if status == 'ok' and len(trials)>1 else None,
               zswpout=delta(folder, 'memory.stat', 'zswpout'),
               zswpin=delta(folder, 'memory.stat', 'zswpin'),
               zswpwb=delta(folder, 'memory.stat', 'zswpwb'),
               psi_some_ms=psi(folder, 'some'), psi_full_ms=psi(folder, 'full'),
               limit_events=delta(folder, 'memory.events', 'max'),
               memory_peak_bytes=read(folder / 'after.memory.peak').strip() or None)
    return row


def save(output, rows, baseline):
    with (output / 'runs.csv').open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    reference = [r['mean_trial_s'] for r in rows if r['limit_mib']==baseline and r['status']=='ok']
    reference_median = statistics.median(reference) if reference else None
    summaries = []
    for limit in sorted({r['limit_mib'] for r in rows}, reverse=True):
        subset = [r for r in rows if r['limit_mib']==limit]
        good = [r for r in subset if r['status']=='ok']
        times = [r['mean_trial_s'] for r in good]
        med = statistics.median(times) if times else None
        summaries.append(dict(limit_mib=limit, attempted=len(subset), successful=len(good),
            oom=sum(r['status']=='oom' for r in subset), timeout=sum(r['status']=='timeout' for r in subset),
            errors=sum(r['status']=='error' for r in subset), median_trial_s=med,
            min_run_mean_s=min(times) if times else None, max_run_mean_s=max(times) if times else None,
            slowdown_percent=(med/reference_median-1)*100 if med is not None and reference_median else None,
            runs_with_zswap=sum((r['zswpout'] or 0)>0 for r in good)))
    with (output / 'summary.csv').open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(summaries[0]))
        writer.writeheader()
        writer.writerows(summaries)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--binary', default=str(GAPBS_DIR / 'pr'),
                   help='gapbs pr binary (default: %(default)s)')
    p.add_argument('--graph', default=str(ROOT / 'graphs' / 'kron20.sg'),
                   help='graph file (default: %(default)s)')
    p.add_argument('--no-thp', action='store_true',
                   help='run pr through pr_no_thp, with transparent huge pages off (make pagerank)')
    p.add_argument('--limits', nargs='+', type=int, default=[256, 192, 176, 160, 144, 128])
    p.add_argument('--repeats', type=int, default=5)
    p.add_argument('--trials', type=int, default=10)
    p.add_argument('--timeout', type=int, default=120)
    p.add_argument('--seed', type=int, default=42)
    p.add_argument('--output', default=None)
    a = p.parse_args()
    if platform.system()!='Linux' or os.geteuid()!=0:
        p.error('run with sudo python3 inside the Linux VM')
    if min(a.limits + [a.repeats, a.trials, a.timeout]) <= 0 or len(a.limits)!=len(set(a.limits)):
        p.error('use positive values and unique memory limits')
    for name in ('systemd-run', 'systemctl', 'bash'):
        if not shutil.which(name):
            p.error('missing command: ' + name)
    if not os.access(a.binary, os.X_OK) or not Path(a.graph).is_file() or not Path('/usr/bin/time').exists():
        p.error('check the PageRank binary (--binary or GAPBS_DIR), graph (--graph), and /usr/bin/time paths')
    if a.no_thp and not os.access(NO_THP, os.X_OK):
        p.error('missing ' + str(NO_THP) + ': build it with make pagerank')
    enabled = Path('/sys/module/zswap/parameters/enabled')
    if read(enabled).strip().lower() not in ('y', '1'):
        p.error('zswap must be enabled')
    if len(read(Path('/proc/swaps')).splitlines())<2:
        p.error('an active swap device is required')
    a.binary, a.graph = str(Path(a.binary).resolve()), str(Path(a.graph).resolve())
    command = ([str(NO_THP)] if a.no_thp else []) + [a.binary]
    output = Path(a.output or ROOT / 'runs' / 'pagerank' / ('sweep-' + time.strftime('%Y%m%d-%H%M%S'))).resolve()
    output.mkdir(parents=True, exist_ok=False)
    worker = output / 'worker.sh'
    worker.write_text(WORKER)
    rng = random.Random(a.seed)
    schedule = []
    for repeat in range(1, a.repeats+1):
        limits = a.limits.copy()
        rng.shuffle(limits)
        schedule.extend((limit, repeat) for limit in limits)
    metadata = dict(arguments=vars(a), command=command, kernel=platform.release(), schedule=schedule,
                    graph_sha256=hashlib.sha256(Path(a.graph).read_bytes()).hexdigest(),
                    swaps=read(Path('/proc/swaps')), meminfo=read(Path('/proc/meminfo')),
                    zswap={x.name:read(x).strip() for x in enabled.parent.iterdir() if x.is_file()},
                    tracing=False, cache_policy='existing cache; no global cache dropping',
                    measurement='whole process counters; individual PageRank trial timings; one thread')
    (output / 'metadata.json').write_text(json.dumps(metadata, indent=2)+'\n')
    rows = []
    print('Results:', output, flush=True)
    try:
        for index, (limit, repeat) in enumerate(schedule, 1):
            folder = output / f'{index:03d}-{limit}M-r{repeat}'
            folder.mkdir()
            unit = f'ring4-sweep-{os.getpid()}-{index}'
            cmd = ['systemd-run', '--unit='+unit, '--wait', '--pipe', '--collect',
                   '-p', 'MemoryMax='+str(limit)+'M', '-p', 'MemorySwapMax=1G',
                   '-p', 'RuntimeMaxSec='+str(a.timeout), '-p', 'TimeoutStopSec=5s',
                   '/bin/bash', str(worker), str(folder), a.graph, str(a.trials), *command]
            print(f'[{index}/{len(schedule)}] {limit} MiB, repetition {repeat}', flush=True)
            started = time.monotonic()
            try:
                with (folder / 'run.log').open('w') as log:
                    proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
                    try:
                        rc = proc.wait(timeout=a.timeout+45)
                    except subprocess.TimeoutExpired:
                        subprocess.run(['systemctl','stop',unit], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                        proc.kill()
                        proc.wait()
                        raise RuntimeError('systemd-run did not return; stopping sweep, inspect '+str(folder))
            except KeyboardInterrupt:
                subprocess.run(['systemctl','stop',unit], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                raise
            row = parse(folder, limit, repeat, rc, time.monotonic()-started, a.trials)
            rows.append(row)
            save(output, rows, max(a.limits))
            print('  '+row['status']+', average trial: '+str(row['mean_trial_s']), flush=True)
            # Do not repeat a broken setup as though it were a memory boundary.
            if row['status']=='error':
                raise RuntimeError('unclassified failure; inspect '+str(folder / 'run.log'))
            time.sleep(2)
    finally:
        # Let the invoking user read/edit/copy all results after sudo exits.
        if 'SUDO_UID' in os.environ and 'SUDO_GID' in os.environ:
            uid, gid = int(os.environ['SUDO_UID']), int(os.environ['SUDO_GID'])
            for path in [output, *output.rglob('*')]:
                os.chown(path, uid, gid)
    print('Finished. Send summary.csv and runs.csv from', output)


if __name__=='__main__':
    main()
