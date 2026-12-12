#!/usr/bin/env python3
"""Run one fixed-limit PageRank trial, optionally alongside two workloads."""
import argparse
import json
import os
from pathlib import Path
import platform
import signal
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]


def snapshot(group):
    result = {}
    for name in ('memory.current', 'memory.peak', 'memory.swap.current',
                 'memory.zswap.current', 'memory.stat', 'memory.events',
                 'memory.pressure', 'cpu.stat'):
        path = group / name
        if path.exists():
            result[name] = path.read_text()
    return result


def stop(proc):
    if proc and proc.poll() is None:
        os.killpg(proc.pid, signal.SIGTERM)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pagerank', required=True, help='PageRank shell command; use absolute paths')
    parser.add_argument('--memcached', help='Foreground memcached command (mixed mode)')
    parser.add_argument('--stream', help='STREAM command lasting throughout PageRank (mixed mode)')
    parser.add_argument('--load', help='Memcached load-generator command (mixed mode)')
    parser.add_argument('--memory-max', required=True, help='PageRank memory.max in bytes, or max for baseline')
    parser.add_argument('--peer-memory-max', help='Each peer memory.max in bytes; required for mixed mode')
    parser.add_argument('--swap-max', required=True, help='Per-workload memory.swap.max in bytes')
    parser.add_argument('--cgroup-parent', default='/sys/fs/cgroup')
    parser.add_argument('--warmup', type=float, default=5)
    parser.add_argument('--timeout', type=float, default=1800)
    parser.add_argument('--output', required=True, help='New directory for this trial')
    args = parser.parse_args()
    mixed = any((args.memcached, args.stream, args.load))
    if mixed and not all((args.memcached, args.stream, args.load, args.peer_memory_max)):
        parser.error('mixed mode needs --memcached, --stream, --load, and --peer-memory-max')
    if args.warmup < 0 or args.timeout <= 0:
        parser.error('warmup must be nonnegative and timeout positive')
    for value in (args.memory_max, args.swap_max, args.peer_memory_max):
        if value is not None and value != 'max' and (not value.isdecimal() or int(value) <= 0):
            parser.error('memory limits must be positive byte counts or max')
    if platform.system() != 'Linux' or os.geteuid() != 0:
        parser.error('run as root inside the Ring4 Linux VM')
    parent = Path(args.cgroup_parent)
    if 'memory' not in (parent / 'cgroup.subtree_control').read_text().split():
        parser.error('the cgroup parent must already delegate the memory controller')
    enabled = Path('/sys/module/zswap/parameters/enabled')
    if not enabled.exists() or enabled.read_text().strip().lower() not in ('y', '1'):
        parser.error('zswap is not enabled')
    if len(Path('/proc/swaps').read_text().splitlines()) < 2:
        parser.error('no active swap device')

    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    groups, processes, handles = {}, [], []
    tracer = None
    report = {'config': vars(args), 'kernel': platform.release(), 'status': 'starting',
              'zswap': {p.name: p.read_text().strip() for p in enabled.parent.iterdir() if p.is_file()},
              'swap': Path('/proc/swaps').read_text(), 'cgroups': {}}

    def launch(name, command, group):
        log = open(output / f'{name}.log', 'w')
        handles.append(log)
        # The shell moves itself before executing the workload, so its children
        # inherit the same cgroup. Run only trusted user-specified commands.
        proc = subprocess.Popen(['bash', '-c', 'echo $$ > "$1/cgroup.procs"; shift; exec bash -c "$1"',
                                 'ring4', str(group), command], stdout=log, stderr=subprocess.STDOUT,
                                start_new_session=True,
                                env={**os.environ, 'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1'})
        processes.append(proc)
        return proc

    try:
        for name in (['pagerank', 'memcached', 'stream', 'load'] if mixed else ['pagerank']):
            group = parent / f'ring4-{os.getpid()}-{name}'
            group.mkdir()
            groups[name] = group
            limit = args.memory_max if name == 'pagerank' else args.peer_memory_max
            (group / 'memory.max').write_text(limit)
            (group / 'memory.swap.max').write_text(args.swap_max)
            report['cgroups'][name] = {'id': group.stat().st_ino, 'path': str(group)}
        trace_log = open(output / 'trace.log', 'w')
        handles.append(trace_log)
        tracer = subprocess.Popen(['bpftrace', '-B', 'line', str(ROOT / 'tracer/bpftrace/zswaplat.bt')],
                                  stdout=trace_log, stderr=subprocess.STDOUT, start_new_session=True)
        deadline = time.monotonic() + 30
        while 'Attached' not in (output / 'trace.log').read_text():
            if tracer.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError('tracer did not attach; see trace.log')
            time.sleep(.2)
        peers = []
        if mixed:
            peers.append(launch('memcached', args.memcached, groups['memcached']))
            time.sleep(1)
            peers.append(launch('stream', args.stream, groups['stream']))
            peers.append(launch('load', args.load, groups['load']))
            time.sleep(args.warmup)
            if any(p.poll() is not None for p in peers):
                raise RuntimeError('a peer exited during warmup; see workload logs')
        report['before'] = {n: snapshot(g) for n, g in groups.items()}
        started = time.monotonic()
        workload = launch('pagerank', args.pagerank, groups['pagerank'])
        with open(output / 'samples.jsonl', 'w') as samples:
            while workload.poll() is None:
                elapsed = time.monotonic() - started
                samples.write(json.dumps({'elapsed_s': elapsed, 'groups': {n: snapshot(g) for n, g in groups.items()}}) + '\n')
                samples.flush()
                if tracer.poll() is not None:
                    raise RuntimeError('tracer exited during measurement')
                if any(p.poll() is not None for p in peers):
                    raise RuntimeError('a peer exited before PageRank completed')
                if elapsed > args.timeout:
                    raise RuntimeError('PageRank timed out')
                time.sleep(.1)
        report['elapsed_s'] = time.monotonic() - started
        report['returncode'] = workload.returncode
        report['after'] = {n: snapshot(g) for n, g in groups.items()}
        if workload.returncode:
            raise RuntimeError(f'PageRank exited with status {workload.returncode}')
        report['status'] = 'completed'
    except BaseException as exc:
        report['status'] = 'failed'
        report['error'] = str(exc)
        raise
    finally:
        for proc in reversed(processes):
            stop(proc)
        if tracer and tracer.poll() is None:
            os.killpg(tracer.pid, signal.SIGINT)
            try:
                tracer.wait(timeout=20)
            except subprocess.TimeoutExpired:
                stop(tracer)
                report['status'] = 'failed'
                report['error'] = 'tracer did not flush its maps'
        for name, group in reversed(list(groups.items())):
            # cgroup.kill also catches descendants that created another session.
            kill_file = group / 'cgroup.kill'
            if kill_file.exists():
                kill_file.write_text('1')
            for _ in range(50):
                try:
                    group.rmdir()
                    break
                except OSError:
                    time.sleep(.1)
            else:
                report.setdefault('cleanup_errors', []).append(str(group))
        for handle in handles:
            handle.close()
        (output / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
    if report['status'] != 'completed':
        raise SystemExit(1)


if __name__ == '__main__':
    main()
