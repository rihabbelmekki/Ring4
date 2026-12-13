#!/usr/bin/env python3
"""PageRank (gapbs pr) under memory.high budgets, with the zswap tracer.

Run as root on the Ring4 VM: sudo python3 workloads/pagerank/sweep.py ...
(or through workloads/pagerank/run_pagerank.sh, which has the settings of the
report). All the runs of one sweep go into one JSON file, saved after every run.

Each run is a transient systemd service (its own cgroup) with
  memory.high = budget% of the footprint (or max), memory.zswap.writeback = 0,
  OMP_NUM_THREADS = threads, and the whole worker (bash, /usr/bin/time, stdbuf
  and PageRank) started through pr_no_thp, so no process of the cgroup gets
  transparent huge pages and the summary's THP check sees only real ones.
The sweep samples memory.current, zswap and zswapped every --interval seconds
from outside the cgroup, and timestamps every line PageRank prints, with
memory.pressure and memory.stat read at that moment. This gives the trial
window: from "Graph has ..." (graph loaded) to the last "Trial Time". The file
keeps one short record per run (see shorten): the window's two ends, the
average memory over it, and the cgroup's files before and after, not the
samples themselves.

With the tracer on, tracer/bpftrace/zswaplat.bt runs around each run, and the
run keeps the tracer's maps of the run's cgroup: compress/decompress latency
histograms and stats, page counts, compressed bytes, and which task did the
work. summary.py turns them into operation rates, percentiles, store and
read-back ratios, and compares the page counts with the kernel's.

The footprint is the memory.peak of a calibration run (no limit, the highest
thread count, no tracer), unless --footprint gives it. Use the same footprint
for every sweep that should be compared (run_pagerank.sh does this).
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
# gapbs's source is in workloads/pagerank/gapbs (make pagerank builds it there).
GAPBS_DIR = Path(os.environ.get('GAPBS_DIR') or ROOT / 'workloads' / 'pagerank' / 'gapbs')
NO_THP = ROOT / 'workloads' / 'pagerank' / 'pr_no_thp'
TRACER = ROOT / 'tracer' / 'bpftrace' / 'zswaplat.bt'
MIB = 2 ** 20
SWAP_COUNTERS = ('zswpout', 'zswpin', 'zswpwb', 'pswpout', 'pswpin')
LINE_STATS = SWAP_COUNTERS + ('zswap', 'zswapped', 'pgmajfault')
SAMPLE_STATS = ('anon', 'file', 'zswap', 'zswapped')
# memory.stat comes last, so that any page the worker shell decompresses while
# it reads the other files is in both the kernel's counters and the tracer's
# (the worker then reads it once more; see the end of WORKER).
CGROUP_FILES = ('memory.events', 'memory.pressure', 'memory.peak',
                'memory.current', 'memory.swap.current', 'memory.zswap.current',
                'memory.high', 'memory.max', 'memory.zswap.writeback', 'memory.stat')

# This shell, not the Python coordinator, runs inside the measured cgroup. It
# waits for the coordinator to start sampling, and takes the cgroup snapshots
# itself, because the cgroup is removed as soon as it exits.
WORKER = r'''#!/bin/bash
# Arguments: work folder, graph, trials, then the PageRank command.
work="$1"
graph="$2"
trials="$3"
shift 3

cg="/sys/fs/cgroup$(cut -d: -f3 /proc/self/cgroup)"
echo "$cg" > "$work/cgroup.tmp" && mv "$work/cgroup.tmp" "$work/cgroup"
for i in $(seq 1000); do
    [ -e "$work/go" ] && break
    sleep 0.01
done

snapshot() {
    for name in ''' + ' '.join(CGROUP_FILES) + r'''; do
        if [ -r "$cg/$name" ]; then
            cat "$cg/$name" > "$work/$1.$name"
        fi
    done
}

snapshot before
/usr/bin/time -v -o "$work/time.txt" stdbuf -oL "$@" -f "$graph" -n "$trials"
rc=$?
# memory.stat can lag behind the events by each CPU's pending updates; the
# kernel adds them all in every 2 s, so wait for that before the last snapshot.
sleep 2.5
snapshot after
# Under a tight budget this shell's own idle pages go to zswap during the run.
# Its exit code frees its heap and decompresses some of them (7 in the 80%
# smoke runs) after memory.stat was read but before the tracer stops, so the
# tracer counted more zswpin than the kernel. Read memory.stat once more from a
# new program that replaces this shell (exec): the shell's exit code never
# runs, and the new program's pages have never been in zswap.
exec /bin/sh -c 'cat "$1" > "$2"; exit "$3"' sh "$cg/memory.stat" "$work/after.memory.stat" "$rc"
'''


def read(path):
    try:
        return Path(path).read_text()
    except OSError:
        return ''


def number(text):
    text = text.strip()
    for kind in (int, float):
        try:
            return kind(text)
        except ValueError:
            pass
    return text


def key_values(text):
    pairs = (line.split(None, 1) for line in text.splitlines())
    return {p[0]: number(p[1]) for p in pairs if len(p) == 2}


def pressure(text):
    result = {}
    for line in text.splitlines():
        kind, *fields = line.split()
        result[kind] = {k: number(v) for k, v in (f.split('=') for f in fields)}
    return result


def cgroup_snapshot(work, phase):
    """The cgroup files the worker saved, parsed."""
    result = {}
    for name in CGROUP_FILES:
        text = read(work / f'{phase}.{name}')
        if not text:
            continue
        if name in ('memory.stat', 'memory.events'):
            result[name] = key_values(text)
        elif name == 'memory.pressure':
            result[name] = pressure(text)
        else:
            result[name] = number(text)
    return result


def quick_state(cgroup):
    """memory.pressure totals and a few memory.stat counters, read now."""
    stat = key_values(read(cgroup / 'memory.stat'))
    psi = pressure(read(cgroup / 'memory.pressure'))
    if not stat or not psi:
        return None
    return {'psi_some_us': psi['some']['total'], 'psi_full_us': psi['full']['total'],
            **{k: stat[k] for k in LINE_STATS if k in stat}}


def git(*args):
    p = subprocess.run(['git', '-C', str(ROOT), *args], capture_output=True, text=True)
    return p.stdout.strip() if p.returncode == 0 else None


def to_json(x, indent=0):
    """JSON with one line per memory.stat, trace map or histogram: an object
    or list that holds only numbers and strings stays on one line, and so does
    a list of such objects (a histogram's buckets)."""
    def flat(v):
        items = v.values() if isinstance(v, dict) else v if isinstance(v, list) else ()
        return not any(isinstance(i, (dict, list)) for i in items)
    if flat(x) or (isinstance(x, list) and all(flat(v) for v in x)):
        return json.dumps(x)
    pad = ' ' * (indent + 1)
    if isinstance(x, dict):
        items = [pad + json.dumps(k) + ': ' + to_json(v, indent + 1) for k, v in x.items()]
        return '{\n' + ',\n'.join(items) + '\n' + ' ' * indent + '}'
    return '[\n' + ',\n'.join(pad + to_json(v, indent + 1) for v in x) + '\n' + ' ' * indent + ']'


def job_seconds(time_v):
    """PageRank's wall time from /usr/bin/time -v (graph loading included)."""
    for line in (time_v or '').splitlines():
        if 'Elapsed (wall clock)' in line:
            seconds = 0.0
            for part in line.rsplit(' ', 1)[1].split(':'):
                seconds = seconds * 60 + float(part)
            return seconds
    return None


def shorten(run):
    """The record of a run kept in the file, like memcached's: what the run
    measured, not every sample. From PageRank's timestamped lines it keeps the
    trial window, from "Graph has" (graph loaded) to the last "Trial Time",
    with memory.pressure and memory.stat read at both ends; from the 0.1 s
    samples, the time-weighted average memory.current over that window, the
    sample with the most zswapped, and the most threads in the cgroup."""
    if 'samples' not in run:
        return run    # already short
    lines, samples = run['lines'], run['samples']
    fields = run['sample_fields']
    trials = [i for i, line in enumerate(lines) if line['text'].startswith('Trial Time:')]
    starts = [i for i, line in enumerate(lines) if line['text'].startswith('Graph has')]
    window = trial_avg = None
    if trials and starts and starts[0] < trials[0]:
        start, end = lines[starts[0]], lines[trials[-1]]
        if start['state'] and end['state'] and end['t'] > start['t']:
            window = {'start': {'t': start['t'], **start['state']},
                      'end': {'t': end['t'], **end['state']}}
            total = covered = 0.0    # memory.current as a step function
            for i, sample in enumerate(samples):
                left = max(sample[0], start['t'])
                right = min(samples[i + 1][0] if i + 1 < len(samples) else end['t'], end['t'])
                if right > left:
                    total += sample[1] * (right - left)
                    covered += right - left
            trial_avg = round(total / covered) if covered else None
    zs, zsd, th = fields.index('zswap'), fields.index('zswapped'), fields.index('cgroup.threads')
    top = max(samples, key=lambda s: s[zsd], default=None)
    keep = ('threads', 'budget', 'limit_mib', 'memory_high', 'tracer', 'repeat', 'status',
            'exit_code', 'cgroup_id', 'seconds', 'read_time_s', 'trial_times_s', 'controller')
    short = {k: run[k] for k in keep if k in run}
    short['job_s'] = job_seconds(run.get('time_v'))
    short['trial_window'] = window
    short['memory'] = {
        'samples': len(samples),
        'trial_avg_current': trial_avg,
        'at_most_zswapped': {'t': top[0], 'zswap': top[zs], 'zswapped': top[zsd]} if top else None,
        'most_cgroup_threads': max((s[th] for s in samples), default=None),
    }
    short['output'] = [line['text'] for line in lines if not line['text'].startswith('Running as unit')]
    short['before'], short['after'] = run['before'], run['after']
    short['trace'] = run.get('trace')
    return short


def save(path, data):
    """Write the JSON file atomically, so that an interrupted sweep keeps its runs."""
    with tempfile.NamedTemporaryFile('w', dir=path.parent, delete=False) as f:
        f.write(to_json(data))
        f.write('\n')
        f.flush()
        os.fsync(f.fileno())
    os.chmod(f.name, 0o644)  # NamedTemporaryFile makes it 0600
    os.replace(f.name, path)


def warm_graph(graph):
    """Read the graph file from outside the measured cgroup, so that its page
    cache is charged to the coordinator, not to PageRank."""
    with open(graph, 'rb') as f:
        while f.read(8 * MIB):
            pass


# ---------------------------------------------------------------- tracer

class Tracer:
    """zswaplat.bt as a system service, like run_memcached.sh: stopping the
    service sends SIGINT, and bpftrace prints its maps before exiting."""

    def __init__(self, work, name):
        self.out = work / 'trace.json'
        self.err = work / 'trace.err'
        self.unit = name + '-trace.service'

    def start(self):
        self.out.write_text('')
        self.err.write_text('')
        subprocess.run(['systemd-run', '--quiet', '--collect', '--unit=' + self.unit,
                        '-p', 'KillSignal=SIGINT', '-p', 'TimeoutStopSec=60s',
                        '-p', 'StandardOutput=file:' + str(self.out),
                        '-p', 'StandardError=file:' + str(self.err),
                        'bpftrace', '-f', 'json', str(TRACER)], check=True)
        deadline = time.monotonic() + 60
        while '"attached_probes"' not in read(self.out):
            if time.monotonic() > deadline:
                self.stop()
                raise RuntimeError('the tracer did not attach:\n' + read(self.out) + read(self.err))
            time.sleep(0.1)

    def stop(self):
        """Stop the tracer; return whether it was still running."""
        alive = subprocess.run(['systemctl', 'is-active', '--quiet', self.unit]).returncode == 0
        subprocess.run(['systemctl', 'stop', self.unit], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
        return alive

    def result(self, cgroup_id, alive):
        """The maps of one cgroup, without the cgroup id in the keys, as in
        memcached_json.py: {"@decomp_n": {"0": 25600}, "@comp_pages": 123, ...}"""
        maps, lost, attached = {}, 0, 0
        for line in read(self.out).splitlines():
            if not line.startswith('{'):
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue
            kind = message.get('type')
            if kind == 'attached_probes':
                attached = message['data']['probes']
            elif kind == 'lost_events':
                lost += message['data']['events']
            elif kind in ('map', 'hist', 'stats'):
                for name, values in message['data'].items():
                    if not isinstance(values, dict):
                        continue
                    for key, value in values.items():
                        owner, _, rest = str(key).partition(',')
                        if owner != str(cgroup_id):
                            continue
                        if rest:
                            maps.setdefault(name, {})[rest] = value
                        else:
                            maps[name] = value
        return {'attached_probes': attached, 'alive_until_stop': alive, 'lost_events': lost,
                'stderr': read(self.err).strip(), 'maps': maps}


# ---------------------------------------------------------------- one run

# P3 controller settings, set by main() with --controller; None otherwise.
CONTROLLER = None
CONTROLLER_SCRIPT = ROOT / 'controller' / 'controller.py'


def start_controller(cg, name):
    """Start the P3 controller on PageRank's cgroup; it decides every 6 s (as TMO;
    an --interval in --ctrl-extra overrides it)."""
    if CONTROLLER is None:
        return None
    decisions = CONTROLLER['dir'] / f'{CONTROLLER["stem"]}-{name}.decisions.csv'
    command = [sys.executable, '-B', str(CONTROLLER_SCRIPT), '--cgroup', str(cg), '--apply',
               '--policy', CONTROLLER['policy'], '--iterations', '1000000', '--interval', '6',
               '--min-high', f'{CONTROLLER["min_mib"]:g}', '--max-high', f'{CONTROLLER["max_mib"]:g}',
               '--output', str(decisions)]
    if CONTROLLER['target'] is not None:
        command += ['--target', f'{CONTROLLER["target"]:g}', '--calibration', CONTROLLER['calibration']]
    command += CONTROLLER['extra']
    log = decisions.with_suffix('.log').open('w')
    return {'process': subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT),
            'decisions': str(decisions)}


def stop_controller(ctrl):
    if ctrl is None:
        return None
    ctrl['process'].terminate()
    try:
        ctrl['process'].wait(timeout=5)
    except subprocess.TimeoutExpired:
        ctrl['process'].kill()
        ctrl['process'].wait()
    return {'policy': CONTROLLER['policy'], 'target_percent': CONTROLLER['target'],
            'calibration': CONTROLLER['calibration'], 'decisions': ctrl['decisions']}


def launcher(a):
    """What starts the worker: pr_no_thp, unless --thp. PR_SET_THP_DISABLE is
    inherited by every child, so the shell, /usr/bin/time, stdbuf and PageRank
    all run without huge pages."""
    return [] if a.thp else [str(NO_THP)]


def run_once(a, work, worker, command, threads, budget, limit_bytes, tracer_on, name):
    """Run PageRank once in its own cgroup and return the record of the run."""
    for f in work.iterdir():
        f.unlink()
    warm_graph(a.graph)
    tracer = Tracer(work, name) if tracer_on else None
    if tracer:
        tracer.start()

    high = 'infinity' if limit_bytes is None else str(limit_bytes)
    unit = name + '.service'
    cmd = ['systemd-run', '--unit=' + unit, '--wait', '--pipe', '--collect',
           '-p', 'MemoryHigh=' + high, '-p', 'MemoryZSwapWriteback=no',
           '-p', 'ManagedOOMMemoryPressure=auto', '-p', 'ManagedOOMSwap=auto',
           '-p', f'RuntimeMaxSec={a.timeout}', '-p', 'TimeoutStopSec=5s',
           f'--setenv=OMP_NUM_THREADS={threads}', '--setenv=OMP_DYNAMIC=FALSE',
           '--setenv=OMP_PROC_BIND=FALSE', '--setenv=LC_ALL=C',
           *launcher(a), '/bin/bash', str(worker), str(work), a.graph, str(a.trials), *command]

    lines, samples, state = [], [], {'cgroup': None}

    def reader(stream):
        for text in stream:
            t = time.monotonic()
            cg = state['cgroup']
            lines.append({'t': t, 'text': text.rstrip('\n'),
                          'state': quick_state(cg) if cg else None})

    wall_start = time.time()
    t0 = time.monotonic()
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, bufsize=1)
    thread = threading.Thread(target=reader, args=(proc.stdout,), daemon=True)
    thread.start()
    cgroup_id = None
    ctrl = None
    try:
        while not (work / 'cgroup').exists() and proc.poll() is None:
            if time.monotonic() - t0 > 30:
                raise RuntimeError('the worker did not start')
            time.sleep(0.01)
        if (work / 'cgroup').exists():
            cg = Path(read(work / 'cgroup').strip())
            cgroup_id = cg.stat().st_ino
            state['cgroup'] = cg
            started = time.monotonic()
            ctrl = start_controller(cg, name)
            (work / 'go').write_text('')
            next_sample = started
            while proc.poll() is None:
                now = time.monotonic()
                if now - started > a.timeout + 60:
                    subprocess.run(['systemctl', 'stop', unit], stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL)
                    raise RuntimeError('systemd-run did not return; inspect ' + str(work))
                if now >= next_sample:
                    try:
                        stat = key_values((cg / 'memory.stat').read_text())
                        current = int((cg / 'memory.current').read_text())
                        nthreads = len((cg / 'cgroup.threads').read_text().split())
                    except (OSError, ValueError):
                        break    # the cgroup is gone: the run has ended
                    samples.append([round(now - started, 4), current,
                                    *(stat.get(k, 0) for k in SAMPLE_STATS), nthreads])
                    next_sample = now + a.interval
                time.sleep(min(a.interval, max(0.0, next_sample - time.monotonic())))
        else:
            started = time.monotonic()
        rc = proc.wait()
    except BaseException:
        stop_controller(ctrl)
        subprocess.run(['systemctl', 'stop', unit], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
        if tracer:
            tracer.stop()
        raise
    finished = time.monotonic()
    controller = stop_controller(ctrl)
    thread.join(timeout=10)
    trace = None
    if tracer:
        alive = tracer.stop()
        trace = tracer.result(cgroup_id, alive)

    before = cgroup_snapshot(work, 'before')
    after = cgroup_snapshot(work, 'after')
    for line in lines:
        line['t'] = round(line['t'] - started, 4)
    output = '\n'.join(line['text'] for line in lines)
    trial_times = [float(x) for x in re.findall(r'^Trial Time:\s+([0-9.]+)', output, re.M)]
    read_time = re.search(r'^Read Time:\s+([0-9.]+)', output, re.M)
    oom = (after.get('memory.events', {}).get('oom_kill', 0)
           - before.get('memory.events', {}).get('oom_kill', 0)) > 0 or 'oom-kill' in output
    if rc == 0 and len(trial_times) == a.trials:
        status = 'ok'
    elif oom:
        status = 'oom'
    elif 'result: timeout' in output or finished - started >= a.timeout:
        status = 'timeout'
    else:
        status = 'error'
    return {
        'threads': threads, 'budget': budget,
        'limit_mib': None if limit_bytes is None else limit_bytes / MIB,
        'memory_high': 'max' if limit_bytes is None else limit_bytes,
        'tracer': 'on' if tracer_on else 'off',
        'status': status, 'exit_code': rc, 'unit': unit,
        'cgroup': str(state['cgroup']), 'cgroup_id': cgroup_id,
        'wall_start': wall_start, 'seconds': round(finished - started, 4),
        'read_time_s': float(read_time[1]) if read_time else None,
        'trial_times_s': trial_times,
        'before': before, 'after': after,
        'lines': lines,
        'sample_fields': ['t', 'memory.current', *SAMPLE_STATS, 'cgroup.threads'],
        'samples': samples,
        'time_v': read(work / 'time.txt'),
        'trace': trace,
        'controller': controller,
    }


# ---------------------------------------------------------------- the sweep

def parse_budget(text):
    if text == 'max':
        return text
    value = float(text)
    if not 0 < value < 100:
        raise argparse.ArgumentTypeError('a budget is max or a percentage between 0 and 100')
    return int(value) if value.is_integer() else value


def limit_of(footprint_mib, budget):
    """memory.high in bytes for a budget, rounded to whole MiB like STREAM's."""
    if budget == 'max':
        return None
    return round(footprint_mib * budget / 100) * MIB


def slot(run):
    return (run['threads'], run['budget'], run['repeat'], run['tracer'])


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--binary', default=str(GAPBS_DIR / 'pr'),
                   help='gapbs pr binary (default: %(default)s)')
    p.add_argument('--graph', default=str(ROOT / 'graphs' / 'kron22.sg'),
                   help='graph file (default: %(default)s)')
    p.add_argument('--threads', nargs='+', type=int, default=[1, 2, 4, 8])
    p.add_argument('--budgets', nargs='+', type=parse_budget,
                   default=['max', 95, 90, 85, 80],
                   help='max, or a percentage of the footprint (default: the budgets above the '
                        'point where the compressed pool no longer fits; see the README)')
    p.add_argument('--footprint', type=float, default=None,
                   help='footprint in MiB; default: measure it with a calibration run')
    p.add_argument('--repeats', type=int, default=3)
    p.add_argument('--trials', type=int, default=5, help='PageRank trials per run (-n)')
    p.add_argument('--tracer', choices=('on', 'off', 'both'), default='on',
                   help='both: one run with and one without the tracer per setting, '
                        'for the tracer overhead')
    p.add_argument('--timeout', type=int, default=3600, help='seconds per run')
    p.add_argument('--interval', type=float, default=0.1, help='memory sampling interval (s)')
    p.add_argument('--pause', type=float, default=5, help='seconds between runs')
    p.add_argument('--thp', action='store_true',
                   help='let PageRank use transparent huge pages (default: run through pr_no_thp)')
    p.add_argument('--seed', type=int, default=42)
    p.add_argument('--output', type=Path, default=None,
                   help='JSON file (default: runs/pagerank/sweep-<date>-<time>.json)')
    p.add_argument('--controller', choices=('swap', 'psi', 'combined'),
                   help='run the P3 controller during each run, starting from the budget')
    p.add_argument('--target', type=float, help='controller slowdown target in percent')
    p.add_argument('--calibration', type=Path,
                   help='controller calibration CSV for PageRank on this machine')
    p.add_argument('--ctrl-min-budget', type=float, default=80,
                   help='lowest memory.high the controller may set, in %% of the footprint '
                        '(default 80: below about 78%% PageRank stalls)')
    p.add_argument('--ctrl-extra', default='',
                   help='more controller options, e.g. --ctrl-extra="--step-down 2"')
    p.add_argument('--resume', action='store_true',
                   help='keep the finished runs of --output and do the missing ones')
    a = p.parse_args()

    if platform.system() != 'Linux' or os.geteuid() != 0:
        p.error('run with sudo python3 inside the Linux VM')
    if min(a.threads) < 1 or a.repeats < 1 or a.trials < 1 or a.timeout < 1:
        p.error('use positive thread counts, repeats, trials and timeout')
    if len(set(a.threads)) != len(a.threads) or len(set(a.budgets)) != len(a.budgets):
        p.error('list each thread count and budget once')
    if max(a.threads) > os.cpu_count():
        p.error(f'the VM has {os.cpu_count()} CPUs')
    for name in ('systemd-run', 'systemctl', 'bash', 'stdbuf'):
        if not shutil.which(name):
            p.error('missing command: ' + name)
    # A max start works only when the controller writes its own start limit
    # (--target with "--start-limit calib" in --ctrl-extra, the default of run_pagerank.sh).
    if a.controller and (a.tracer != 'off' or ('max' in a.budgets
                                                and '--start-limit' not in (a.ctrl_extra or ''))):
        p.error('with --controller, use --tracer off, and a finite budget unless --ctrl-extra '
                'has --start-limit')
    if (a.target is None) != (a.calibration is None):
        p.error('--target and --calibration go together')
    if a.tracer != 'off' and not shutil.which('bpftrace'):
        p.error('missing command: bpftrace')
    if not os.access(a.binary, os.X_OK) or not Path(a.graph).is_file() or not Path('/usr/bin/time').exists():
        p.error('check the PageRank binary (--binary or GAPBS_DIR), the graph (--graph) and /usr/bin/time')
    if not a.thp and not os.access(NO_THP, os.X_OK):
        p.error(f'missing {NO_THP}: build it with make pagerank')
    zswap_dir = Path('/sys/module/zswap/parameters')
    if read(zswap_dir / 'enabled').strip().upper() not in ('Y', '1'):
        p.error('zswap must be enabled')
    if len(read('/proc/swaps').splitlines()) < 2:
        p.error('an active swap device is required')
    page_cluster = int(read('/proc/sys/vm/page-cluster'))
    if page_cluster != 0:
        p.error('swap readahead is on: sudo sysctl -w vm.page-cluster=0 (or run_pagerank.sh prepare)')

    a.binary, a.graph = str(Path(a.binary).resolve()), str(Path(a.graph).resolve())
    command = [a.binary]
    output = (a.output or ROOT / 'runs' / 'pagerank' / ('sweep-' + time.strftime('%Y%m%d-%H%M%S') + '.json')).resolve()
    if output.exists() and not a.resume:
        p.error(f'{output} exists: use --resume or another --output')
    output.parent.mkdir(parents=True, exist_ok=True)

    graph_hash = hashlib.sha256()
    with open(a.graph, 'rb') as f:
        while chunk := f.read(8 * MIB):
            graph_hash.update(chunk)
    settings = {
        'binary': a.binary, 'graph': a.graph, 'graph_bytes': Path(a.graph).stat().st_size,
        'graph_sha256': graph_hash.hexdigest(), 'launcher': launcher(a), 'command': command, 'no_thp': not a.thp,
        'trials': a.trials, 'timeout_s': a.timeout, 'sample_interval_s': a.interval,
        'memory.zswap.writeback': 0,
    }
    changes = git('status', '--porcelain', '--untracked-files=no')
    system = {
        'kernel': platform.release(), 'cpus': os.cpu_count(),
        'mem_total_kib': int(re.search(r'^MemTotal:\s+(\d+)', read('/proc/meminfo'), re.M)[1]),
        'vm.page-cluster': page_cluster,
        'thp_enabled': read('/sys/kernel/mm/transparent_hugepage/enabled').strip() or 'not built',
        'thp_defrag': read('/sys/kernel/mm/transparent_hugepage/defrag').strip() or 'not built',
        'zswap': {f.name: number(read(f)) for f in sorted(zswap_dir.iterdir()) if f.is_file()},
        'swaps': read('/proc/swaps'),
        'git_commit': git('rev-parse', 'HEAD'),
        'git_uncommitted_changes': None if changes is None else bool(changes),
    }

    if a.resume and output.exists():
        data = json.loads(output.read_text())
        changed = [k for k, v in settings.items() if data['settings'].get(k) != v]
        if changed:
            p.error('the settings differ from the saved sweep: ' + ', '.join(changed))
        if a.footprint is not None and a.footprint != data['footprint_mib']:
            p.error(f'the saved sweep used a footprint of {data["footprint_mib"]} MiB')
        a.footprint = data['footprint_mib']
        # Keep the finished runs; a run that failed for another reason is redone.
        data['runs'] = [r for r in data['runs'] if r['status'] in ('ok', 'oom', 'timeout')]
        data.setdefault('resumed', []).append({'time': time.time(), 'system': system})
    else:
        data = {'schema': 1, 'application': 'pagerank', 'system': system, 'settings': settings,
                'footprint_mib': a.footprint, 'footprint_source': 'argument' if a.footprint else None,
                'calibration': None, 'runs': []}

    work = Path(tempfile.mkdtemp(prefix='ring4-pagerank-'))
    worker = work.parent / (work.name + '-worker.sh')
    worker.write_text(WORKER)
    print('Results:', output, flush=True)
    try:
        if a.footprint is None:
            print(f'calibration: {max(a.threads)} threads, no limit, no tracer', flush=True)
            run = run_once(a, work, worker, command, max(a.threads), 'max', None, False,
                           f'ring4-pagerank-{os.getpid()}-calibration')
            if run['status'] != 'ok':
                raise RuntimeError('the calibration run failed: ' + run['status'] + '\n'
                                   + '\n'.join(line['text'] for line in run['lines'][-20:]))
            a.footprint = round(run['after']['memory.peak'] / MIB, 1)
            data.update(footprint_mib=a.footprint, footprint_source='calibration run (memory.peak)',
                        calibration=shorten(run))
            save(output, data)
            print(f'footprint: {a.footprint} MiB', flush=True)
        data['footprint_mib'] = a.footprint
        if a.controller:
            global CONTROLLER
            CONTROLLER = {'policy': a.controller, 'target': a.target,
                          'calibration': None if a.calibration is None else str(a.calibration.resolve()),
                          'min_mib': round(a.footprint * a.ctrl_min_budget / 100),
                          'max_mib': round(a.footprint * 2),
                          'extra': a.ctrl_extra.split(),
                          'dir': output.parent, 'stem': output.stem}
            data['controller'] = {k: v for k, v in CONTROLLER.items() if k not in ('dir', 'stem')}
        data['plan'] = {'threads': a.threads, 'budgets': a.budgets, 'repeats': a.repeats,
                        'tracer': a.tracer, 'seed': a.seed,
                        'limits_mib': {str(b): None if b == 'max' else limit_of(a.footprint, b) / MIB
                                       for b in a.budgets}}

        # Each repetition runs every (threads, budget) in a shuffled order. With
        # --tracer both, the order of on and off alternates between repetitions.
        rng = random.Random(a.seed)
        schedule = []
        for repeat in range(1, a.repeats + 1):
            combos = [(t, b) for t in a.threads for b in a.budgets]
            rng.shuffle(combos)
            modes = {'on': ['on'], 'off': ['off'],
                     'both': ['off', 'on'] if repeat % 2 else ['on', 'off']}[a.tracer]
            schedule += [(t, b, repeat, m) for t, b in combos for m in modes]
        done = {slot(r) for r in data['runs']}
        todo = [s for s in schedule if s not in done]
        print(f'{len(schedule) - len(todo)} runs already done, {len(todo)} to do', flush=True)

        for index, (threads, budget, repeat, mode) in enumerate(todo, 1):
            limit = limit_of(a.footprint, budget)
            label = 'max' if limit is None else f'{limit // MIB}M ({budget}%)'
            print(f'[{index}/{len(todo)}] {time.strftime("%H:%M:%S")} {threads} threads, {label}, '
                  f'repeat {repeat}, tracer {mode}', flush=True)
            run = run_once(a, work, worker, command, threads, budget, limit, mode == 'on',
                           f'ring4-pagerank-{os.getpid()}-{index}')
            run['repeat'] = repeat
            data['runs'].append(shorten(run))
            save(output, data)
            trials = run['trial_times_s']
            mean = f'{sum(trials) / len(trials):.3f} s per trial' if trials else 'no trial'
            print(f'  {run["status"]}, {mean}, {run["seconds"]:.1f} s in all', flush=True)
            if run['status'] == 'error':
                print('\n'.join(line['text'] for line in run['lines'][-15:]))
                raise RuntimeError('unclassified failure, see the run in ' + str(output))
            time.sleep(a.pause)
    finally:
        shutil.rmtree(work, ignore_errors=True)
        worker.unlink(missing_ok=True)
        # Let the user who ran sudo read and move the results.
        # The output file wherever it is (smoke writes to /tmp), and its
        # folders inside the repository.
        if 'SUDO_UID' in os.environ:
            owner = int(os.environ['SUDO_UID']), int(os.environ['SUDO_GID'])
            if output.exists():
                os.chown(output, *owner)
            for path in output.parents:
                if path == ROOT or ROOT not in path.parents:
                    break
                if path.exists():
                    os.chown(path, *owner)
    print('Finished:', output)


if __name__ == '__main__':
    try:
        main()
    except RuntimeError as error:
        sys.exit(str(error))
