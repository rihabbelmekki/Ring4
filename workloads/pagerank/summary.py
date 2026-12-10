#!/usr/bin/env python3
"""Summarize PageRank sweeps made by sweep.py.

Usage: summary.py SWEEP.json... > results/pagerank/results.txt

Runs of all the files are grouped by graph, binary, trials, THP and footprint,
then by thread count and memory.high. The baseline of a setting is the run
without a limit (max) with the same thread count and tracer mode.

Definitions (medians over the runs that finished, "ok"):
- Trial window: from PageRank's "Graph has ..." line (graph loaded) to its
  last "Trial Time" line. PSI, zswpin/s, zswpout/s and the average memory are
  over this window, so graph loading is left out (like memcached's fill).
- Trial s: the average of a run's PageRank trial times. Slowdown is per trial:
  median trial s / baseline - 1. (STREAM: whole job; memcached: requests/s.)
  Job s is PageRank's whole run (/usr/bin/time), graph loading included.
- Avg MiB: time-weighted average of memory.current over the trial window.
  DRAM savings: 1 - avg MiB / avg MiB of the baseline (like memcached).
- PSI some / full: share of the trial window with memory stalls.
- Pool ratio: zswapped / zswap at the sample where zswapped was highest.
- Tracer (whole run): calls/s = tracer calls / job s. Store ratio = 4096 x
  pages compressed / compressed bytes. Read ratio = 4096 x pages read back
  (zswpin) / their compressed bytes. P50/P95/P99: the histogram bucket (ns)
  where the cumulative count reaches the percentile, over the merged
  histograms of the valid traces. Own %: calls made by a task of PageRank's
  cgroup (the rest is background work, e.g. kswapd, on its pages).
- A trace is valid if the tracer ran the whole run, lost no events, and its
  page counts equal the kernel's (zswpout, zswpin, zswpwb in memory.stat).
- Zswap share: (compress + decompress time) / (threads x extra job time
  compared with the traced baseline).
- Tracer overhead: tracer on / off - 1 of the trial time, from the medians,
  and the median of the pairs (same file, thread count, budget, repeat).
"""
import json
import statistics
import sys
from collections import Counter, defaultdict

MIB = 2 ** 20
PAGE = 4096


# ---------------------------------------------------------------- helpers

def median(values):
    values = [v for v in values if v is not None]
    return statistics.median(values) if values else None


def fmt(value, spec='.1f', missing='-'):
    return missing if value is None else format(value, spec)


def table(header, rows):
    """A plain text table, right-aligned, with a separator line."""
    cells = [header] + [[str(c) for c in row] for row in rows]
    widths = [max(len(row[i]) for row in cells) for i in range(len(header))]
    lines = ['  '.join(c.rjust(w) for c, w in zip(row, widths)) for row in cells]
    lines.insert(1, '  '.join('-' * w for w in widths))
    return '\n'.join(lines)


def limit_label(run):
    return 'max' if run['budget'] == 'max' else f"{run['limit_mib']:.0f}M"


def budget_label(run):
    return 'max' if run['budget'] == 'max' else f"{run['budget']}%"


def budget_order(budget):
    return 101 if budget == 'max' else budget


# ---------------------------------------------------------------- one run

def window(run):
    """(start line, end line) of the trial window, or None."""
    lines = run['lines']
    trials = [i for i, line in enumerate(lines) if line['text'].startswith('Trial Time:')]
    starts = [i for i, line in enumerate(lines) if line['text'].startswith('Graph has')]
    if not trials or not starts or starts[0] > trials[0]:
        return None
    start, end = lines[starts[0]], lines[trials[-1]]
    if not start['state'] or not end['state'] or end['t'] <= start['t']:
        return None
    return start, end


def average_memory(run, t0, t1):
    """Time-weighted average of memory.current between t0 and t1 (step function)."""
    samples = run['samples']
    total = covered = 0.0
    for i, sample in enumerate(samples):
        left = max(sample[0], t0)
        right = min(samples[i + 1][0] if i + 1 < len(samples) else t1, t1)
        if right > left:
            total += sample[1] * (right - left)
            covered += right - left
    return total / covered if covered else None


def delta(run, name, key):
    before, after = run['before'].get(name, {}), run['after'].get(name, {})
    return after[key] - before[key] if key in before and key in after else None


def histogram(maps, name, rest=None):
    """Merged buckets {(min, max): count} of a histogram map, optionally only
    the keys whose first part is rest (wb=0 or 1 for decompression)."""
    buckets = Counter()
    for key, values in maps.get(name, {}).items():
        if rest is not None and key.split(',')[0] != rest:
            continue
        for b in values:
            buckets[(b.get('min', 0), b.get('max', b.get('min', 0)))] += b['count']
    return buckets


def stats(maps, name):
    """Sum of the count and total of a stats() map over its keys."""
    entries = maps.get(name, {}).values()
    return sum(e['count'] for e in entries), sum(e['total'] for e in entries)


def own_share(maps, name):
    """Share of calls made by a task of the owner's cgroup (last key part = self)."""
    entries = maps.get(name, {})
    total = sum(e['count'] for e in entries.values())
    # bpftrace -f json writes the self flag as true/false (older output: 1/0).
    own = sum(e['count'] for k, e in entries.items() if k.split(',')[-1] in ('1', 'true'))
    return 100 * own / total if total else None


def job_seconds(run):
    """PageRank's wall time from /usr/bin/time -v (graph loading included).
    The service runs longer: the worker waits 2.5 s after PageRank for the
    kernel's counters. Older files without time -v use the service's time."""
    for line in run.get('time_v', '').splitlines():
        if 'Elapsed (wall clock)' in line:
            seconds = 0.0
            for part in line.rsplit(' ', 1)[1].split(':'):
                seconds = seconds * 60 + float(part)
            return seconds
    return run['seconds']


def trace_values(run):
    trace = run.get('trace')
    if not trace:
        return None
    maps = trace['maps']
    decomp_n = maps.get('@decomp_n', {})
    traced = {'zswpout': maps.get('@comp_pages', 0) or 0,
              'zswpin': decomp_n.get('0', 0), 'zswpwb': decomp_n.get('1', 0)}
    kernel = {k: delta(run, 'memory.stat', k) for k in traced}
    comp_calls, comp_ns = stats(maps, '@comp_time')
    decomp_calls, decomp_ns = stats(maps, '@decomp_time')
    comp_hist, decomp_hist = histogram(maps, '@comp_ns'), histogram(maps, '@decomp_ns')
    if not trace['attached_probes'] or not trace['alive_until_stop']:
        status = 'tracer stopped'
    elif trace['lost_events']:
        status = 'lost events'
    elif any(kernel[k] is None or kernel[k] != traced[k] for k in traced):
        status = 'counts differ'
    elif sum(comp_hist.values()) != comp_calls or sum(decomp_hist.values()) != decomp_calls:
        status = 'histogram mismatch'
    else:
        status = 'valid'
    comp_bytes = maps.get('@comp_bytes', 0) or 0
    read_bytes = maps.get('@decomp_bytes', {}).get('0', 0)
    seconds = job_seconds(run)
    return {
        'status': status, 'traced': traced, 'kernel': kernel,
        'comp_calls': comp_calls, 'decomp_calls': decomp_calls,
        'comp_s': comp_ns / 1e9, 'decomp_s': decomp_ns / 1e9,
        'comp_per_s': comp_calls / seconds, 'decomp_per_s': decomp_calls / seconds,
        'comp_mean_us': comp_ns / comp_calls / 1e3 if comp_calls else None,
        'decomp_mean_us': decomp_ns / decomp_calls / 1e3 if decomp_calls else None,
        'store_ratio': PAGE * traced['zswpout'] / comp_bytes if comp_bytes else None,
        'read_ratio': PAGE * traced['zswpin'] / read_bytes if read_bytes else None,
        'comp_hist': comp_hist, 'decomp_hist': histogram(maps, '@decomp_ns', '0'),
        'comp_own': own_share(maps, '@comp_time'), 'decomp_own': own_share(maps, '@decomp_time'),
        'comp_fail': maps.get('@comp_fail', 0) or 0,
        'comp_by': maps.get('@comp_by', {}), 'decomp_by': maps.get('@decomp_by', {}),
    }


def run_values(run, system):
    v = {'trial_s': statistics.mean(run['trial_times_s']) if run['status'] == 'ok' else None,
         'job_s': job_seconds(run) if run['status'] == 'ok' else None,
         'peak_mib': run['after'].get('memory.peak', 0) / MIB or None}
    w = window(run) if run['status'] == 'ok' else None
    if w:
        start, end = w
        seconds = end['t'] - start['t']
        d = lambda k: end['state'][k] - start['state'][k]
        v.update(avg_mib=(average_memory(run, start['t'], end['t']) or 0) / MIB or None,
                 psi_some=d('psi_some_us') / (seconds * 1e4),
                 psi_full=d('psi_full_us') / (seconds * 1e4),
                 zswpin_s=d('zswpin') / seconds, zswpout_s=d('zswpout') / seconds,
                 majflt_per_zswpin=d('pgmajfault') / d('zswpin') if d('zswpin') else None)
    else:
        v.update(avg_mib=None, psi_some=None, psi_full=None, zswpin_s=None, zswpout_s=None,
                 majflt_per_zswpin=None)
    fields = run['sample_fields']
    zs, zsd = fields.index('zswap'), fields.index('zswapped')
    peak = max(run['samples'], key=lambda s: s[zsd], default=None)
    v['pool_ratio'] = peak[zsd] / peak[zs] if peak and peak[zs] else None
    v['pool_saved_mib'] = (peak[zsd] - peak[zs]) / MIB if peak and peak[zs] else None
    th = fields.index('cgroup.threads')
    # bash (the worker) and /usr/bin/time are also in the cgroup
    v['pr_threads'] = max((s[th] for s in run['samples']), default=2) - 2
    v['trace'] = trace_values(run)

    problems = []
    if run['status'] != 'ok':
        problems.append(run['status'])
    if (delta(run, 'memory.stat', 'pswpout') or 0) or (delta(run, 'memory.stat', 'zswpwb') or 0):
        problems.append('disk swap')
    if (delta(run, 'memory.stat', 'thp_fault_alloc') or 0) or run['after'].get('memory.stat', {}).get('anon_thp'):
        problems.append('huge pages')
    if run['status'] == 'ok' and v['pr_threads'] != run['threads']:
        problems.append(f"{v['pr_threads']} threads")
    if run['after'].get('memory.stat', {}).get('file', 0) > 16 * MIB:
        problems.append('page cache in cgroup')
    if system['vm.page-cluster'] != 0:
        problems.append('page-cluster is not 0')
    if system['git_uncommitted_changes'] is not False:
        problems.append('uncommitted changes')
    if v['trace'] and v['trace']['status'] != 'valid':
        problems.append('trace: ' + v['trace']['status'])
    v['checks'] = ', '.join(problems) or 'ok'
    return v


def percentile(buckets, percent):
    total = sum(buckets.values())
    if not total:
        return None
    rank = (total * percent + 99) // 100
    for (lo, hi), count in sorted(buckets.items()):
        rank -= count
        if rank <= 0:
            return lo, hi
    return None


def us_bucket(bucket):
    return '-' if bucket is None else f'{bucket[0] / 1e3:.2f}-{bucket[1] / 1e3:.2f}'


# ---------------------------------------------------------------- report

def main(paths):
    files = [json.load(open(p)) for p in paths]
    groups = defaultdict(list)    # group key -> runs (with their values)
    headers = {}
    for path, data in zip(paths, files):
        s = data['settings']
        key = (s['graph'].rsplit('/', 1)[-1], s['binary'].rsplit('/', 1)[-1], s['trials'],
               s['no_thp'], data['footprint_mib'])
        headers.setdefault(key, (data, []))[1].append(path)
        for i, run in enumerate(data['runs']):
            run = dict(run, file=path.rsplit('/', 1)[-1], values=run_values(run, data['system']))
            groups[key].append(run)

    for key, runs in groups.items():
        graph, binary, trials, no_thp, footprint = key
        data, paths_of = headers[key]
        sysinfo, s = data['system'], data['settings']
        print(f'PageRank: {binary} on {graph} ({s["graph_bytes"] / MIB:.0f} MiB file), '
              f'{trials} trials per run, THP {"off (pr_no_thp)" if no_thp else "allowed"}')
        print(f'Footprint: {footprint} MiB ({data["footprint_source"]}); '
              f'memory.high = budget x footprint, rounded to MiB; memory.zswap.writeback = 0')
        print(f'Kernel {sysinfo["kernel"]}, {sysinfo["cpus"]} CPUs, '
              f'{sysinfo["mem_total_kib"] / 2**20:.1f} GiB, vm.page-cluster {sysinfo["vm.page-cluster"]}, '
              f'THP {sysinfo["thp_enabled"]}, zswap {sysinfo["zswap"].get("compressor")} '
              f'pool {sysinfo["zswap"].get("max_pool_percent")}%, '
              f'shrinker {sysinfo["zswap"].get("shrinker_enabled")}')
        print('Files: ' + ', '.join(paths_of))

        # ---- every run
        print('\n== Runs\n')
        rows = []
        for r in sorted(runs, key=lambda r: (r['threads'], -budget_order(r['budget']), r['tracer'], r['repeat'])):
            v, t = r['values'], r['values']['trace']
            rows.append([r['file'], r['threads'], budget_label(r), limit_label(r), r['tracer'], r['repeat'],
                         fmt(v['trial_s'], '.3f'), fmt(v['job_s'], '.1f'), fmt(v['avg_mib']),
                         fmt(v['psi_full']), fmt(v['zswpin_s'], '.0f'), fmt(v['pool_ratio'], '.2f'),
                         fmt(t and t['read_ratio'], '.2f'), v['checks']])
        print(table(['file', 'thr', 'budget', 'limit', 'tracer', 'rep', 'trial s', 'job s', 'avg MiB',
                     'PSI full %', 'zswpin/s', 'pool ratio', 'read ratio', 'checks'], rows))

        by_setting = defaultdict(list)
        for r in runs:
            by_setting[(r['threads'], r['budget'], r['tracer'])].append(r)
        settings = sorted(by_setting, key=lambda k: (k[0], -budget_order(k[1]), k[2]))

        def ok(k):
            return [r for r in by_setting.get(k, []) if r['status'] == 'ok']

        def med(k, name):
            return median(r['values'][name] for r in ok(k))

        def baseline(threads, tracer, name):
            value = med((threads, 'max', tracer), name)
            if value is None:    # fall back to the other tracer mode
                value = med((threads, 'max', 'off' if tracer == 'on' else 'on'), name)
            return value

        # ---- performance, memory, PSI
        for mode in ('on', 'off'):
            keys = [k for k in settings if k[2] == mode]
            if not keys:
                continue
            print(f'\n== Performance and memory, tracer {mode}\n')
            rows = []
            for k in keys:
                threads, budget, _ = k
                runs_k, good = by_setting[k], ok(k)
                times = [r['values']['trial_s'] for r in good]
                t, base_t = med(k, 'trial_s'), baseline(threads, mode, 'trial_s')
                job, base_job = med(k, 'job_s'), baseline(threads, mode, 'job_s')
                mem, base_mem = med(k, 'avg_mib'), baseline(threads, mode, 'avg_mib')
                failed = Counter(r['status'] for r in runs_k if r['status'] != 'ok')
                rows.append([
                    threads, budget_label(runs_k[0]), limit_label(runs_k[0]),
                    f'{len(good)}/{len(runs_k)}' + ''.join(f' {n} {s}' for s, n in failed.items()),
                    f'{t:.3f} ({min(times):.3f}-{max(times):.3f})' if times else '-',
                    fmt(t and base_t and 100 * (t / base_t - 1), '.0f'),
                    fmt(job), fmt(job and base_job and 100 * (job / base_job - 1), '.0f'),
                    fmt(mem), fmt(med(k, 'peak_mib')),
                    fmt(mem and base_mem and 100 * (1 - mem / base_mem)),
                    f"{fmt(med(k, 'psi_some'))} / {fmt(med(k, 'psi_full'))}",
                    fmt(med(k, 'zswpin_s'), '.0f'), fmt(med(k, 'zswpout_s'), '.0f'),
                    fmt(med(k, 'pool_ratio'), '.2f'), fmt(med(k, 'pool_saved_mib')),
                    fmt(med(k, 'majflt_per_zswpin'), '.2f')])
            print(table(['thr', 'budget', 'limit', 'ok', 'trial s (min-max)', 'slowdown %', 'job s',
                         'job slowdown %', 'avg MiB', 'peak MiB', 'DRAM savings %', 'PSI some / full %',
                         'zswpin/s', 'zswpout/s', 'pool ratio', 'pool saved MiB', 'majflt/zswpin'], rows))

        # ---- tracer: rates, ratios, latency distributions
        keys = [k for k in settings if k[2] == 'on']
        if keys:
            print('\n== Zswap tracer (valid traces only; latencies in us)\n')
            rows, rows2 = [], []
            for k in keys:
                threads, budget, _ = k
                traced = [r for r in ok(k) if r['values']['trace']]
                valid = [r['values']['trace'] for r in traced if r['values']['trace']['status'] == 'valid']
                m = lambda name: median(t[name] for t in valid)
                comp = sum((t['comp_hist'] for t in valid), Counter())
                decomp = sum((t['decomp_hist'] for t in valid), Counter())
                label = [threads, budget_label(by_setting[k][0]), limit_label(by_setting[k][0])]
                rows.append(label + [
                    f'{len(valid)}/{len(traced)}',
                    f"{fmt(m('comp_per_s'), '.0f')} / {fmt(m('decomp_per_s'), '.0f')}",
                    f"{fmt(m('store_ratio'), '.2f')} / {fmt(m('read_ratio'), '.2f')}",
                    f"{fmt(m('comp_mean_us'), '.2f')} / {fmt(m('decomp_mean_us'), '.2f')}",
                    f'{us_bucket(percentile(comp, 50))} / {us_bucket(percentile(decomp, 50))}',
                    f'{us_bucket(percentile(comp, 95))} / {us_bucket(percentile(decomp, 95))}',
                    f'{us_bucket(percentile(comp, 99))} / {us_bucket(percentile(decomp, 99))}',
                    f"{fmt(m('comp_own'), '.0f')} / {fmt(m('decomp_own'), '.0f')}",
                    fmt(m('comp_fail'), '.0f')])
                # zswap time against the extra time of the run
                job, base = med(k, 'job_s'), baseline(threads, 'on', 'job_s')
                extra = job - base if job is not None and base is not None else None
                busy = m('comp_s') + m('decomp_s') if valid else None
                if budget != 'max':
                    rows2.append(label + [fmt(extra), f"{fmt(m('comp_s'))} / {fmt(m('decomp_s'))}",
                                          fmt(busy and extra and extra > 0 and 100 * busy / (threads * extra))])
            print(table(['thr', 'budget', 'limit', 'valid', 'comp / decomp calls/s', 'store / read ratio',
                         'comp / decomp mean', 'P50 comp / decomp', 'P95 comp / decomp',
                         'P99 comp / decomp', 'own % comp / decomp', 'rejected'], rows))
            print('\n== Zswap time and slowdown (traced runs)\n')
            print(table(['thr', 'budget', 'limit', 'extra job s', 'comp / decomp s', 'zswap share %'], rows2))

            # tasks that did the work, summed over the valid traces
            print('\nTasks that compressed / decompressed (share of calls, all valid traces):')
            for name in ('comp_by', 'decomp_by'):
                tasks = Counter()
                for r in runs:
                    t = r['values']['trace']
                    if t and t['status'] == 'valid':
                        tasks.update(t[name])
                total = sum(tasks.values())
                shares = ', '.join(f'{task} {100 * n / total:.1f}%' for task, n in tasks.most_common(6))
                print(f'  {name[:-3]}: {shares or "-"}')

            print('\nLatency histograms (merged valid traces, us: count):')
            for k in keys:
                if k[1] == 'max':
                    continue
                valid = [r['values']['trace'] for r in ok(k)
                         if r['values']['trace'] and r['values']['trace']['status'] == 'valid']
                for name in ('comp_hist', 'decomp_hist'):
                    buckets = sum((t[name] for t in valid), Counter())
                    if buckets:
                        cells = ', '.join(f'{lo / 1e3:g}-{hi / 1e3:g}: {n}'
                                          for (lo, hi), n in sorted(buckets.items()) if n)
                        print(f'  {k[0]} thr {budget_label(by_setting[k][0])} {name[:-5]}: {cells}')

        # ---- tracer overhead
        pairs = [k for k in settings if k[2] == 'on' and (k[0], k[1], 'off') in by_setting]
        if pairs:
            print('\n== Tracer overhead (trial time)\n')
            rows = []
            for k in pairs:
                off_k = (k[0], k[1], 'off')
                on_t, off_t = med(k, 'trial_s'), med(off_k, 'trial_s')
                off_by = {(r['file'], r['repeat']): r['values']['trial_s'] for r in ok(off_k)}
                paired = [100 * (r['values']['trial_s'] / off_by[(r['file'], r['repeat'])] - 1)
                          for r in ok(k) if (r['file'], r['repeat']) in off_by]
                times_on = [r['values']['trial_s'] for r in ok(k)]
                times_off = [r['values']['trial_s'] for r in ok(off_k)]
                rows.append([k[0], budget_label(by_setting[k][0]), limit_label(by_setting[k][0]),
                             f'{fmt(off_t, ".3f")} ({len(times_off)})', f'{fmt(on_t, ".3f")} ({len(times_on)})',
                             fmt(on_t and off_t and 100 * (on_t / off_t - 1), '+.1f'),
                             len(paired), fmt(median(paired), '+.1f')])
            print(table(['thr', 'budget', 'limit', 'off s (runs)', 'on s (runs)', 'on/off - 1 %',
                         'pairs', 'paired median %'], rows))
        print()


if __name__ == '__main__':
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1:])
