# PageRank results

PageRank from the GAP benchmark suite (`gapbs`), in its own cgroup with a
`memory.high` budget, with the zswap tracer, like memcached and STREAM.
`results.txt` has all the tables, made by `workloads/pagerank/summary.py` from
the sweep files in `raw/` (one JSON file per sweep, with all its runs).

## Method

- Code: `workloads/pagerank/sweep.py` (runs), `summary.py` (tables),
  `run_pagerank.sh` (the commands below).
- PageRank: gapbs `pr` (source in `workloads/pagerank/gapbs/`), `-f graphs/kron22.sg` (Kronecker graph of 2^22 nodes,
  read from the file), 5 trials per run (`-n 5`), `OMP_NUM_THREADS` = 1, 2, 4
  or 8 with `OMP_DYNAMIC=FALSE`. The whole run (the worker shell,
  `/usr/bin/time`, `stdbuf` and PageRank) starts through `pr_no_thp`: no
  transparent huge pages, whatever the kernel's THP setting, so every kernel
  config gives 4 KiB pages. The summary flags a run whose cgroup has any
  (`thp_fault_alloc`, `anon_thp`).
- Each run is a transient system service: `MemoryHigh` = budget x footprint
  (rounded to MiB) or `infinity`, `MemoryZSwapWriteback=no`, systemd-oomd
  off for the unit. `memory.high` throttles and never OOM-kills, unlike the
  `memory.max` of the first sweeps.
- Budgets: 95, 90, 85 and 80% of the footprint, plus no limit. Not STREAM's
  95-10%: below about 78% PageRank stalls (next section). The footprint is
  the `memory.peak` of the calibration run (no limit, 8 threads, no tracer),
  the same for every thread count, like STREAM.
- `vm.page-cluster=0` (no swap readahead; the sweep refuses to run otherwise
  and saves it in the file), like memcached and STREAM.
- The graph file is read before each run from outside the cgroup, so its page
  cache is not charged to PageRank (the summary flags a run whose `file` is
  above 16 MiB).
- During a run the sweep samples `memory.current`, `zswap`, `zswapped` and the
  number of threads every 0.1 s from outside the cgroup, and timestamps each
  line PageRank prints, with `memory.pressure` and `memory.stat` read then.
  Like memcached's, the file keeps one short record per run, not the samples:
  the trial window's two ends (time, PSI and swap counters), the average
  `memory.current` over the window, the sample with the most `zswapped`, the
  most threads, PageRank's output, and the cgroup's files before and after.
- The tracer (`tracer/bpftrace/zswaplat.bt`) runs around each traced run; the
  file keeps its maps for the run's cgroup: latency histograms and stats,
  pages, compressed bytes, tasks.

## Why the budgets stop at 80%

The first smoke test (2026-12-10, 4 threads, 50% = 279 MiB, commit
`15ea445`) stalled; it was stopped by hand after 6 minutes and not saved.
Read from its cgroup at that point: PageRank had not finished loading the
graph (about 121,000 of its 142,000 pages touched), used 3 s of CPU in 6
minutes, and was waiting in the kernel (state D). `anon` was 0, zswap held
439 MiB of PageRank's data (`zswapped`) in a 340 MiB pool (`zswap`), and
`memory.current` was 341 MiB, above the 279 MiB `memory.high`. PSI full was
93% over the last minute.

The zswap pool is charged to the cgroup, PageRank's arrays compress only
about 1.3:1 (439 / 340), and with writeback off the pool cannot go to the
swap file. Even with every page compressed, 557.1 MiB needs about 432 MiB,
77.5% of the footprint. Below that the cgroup stays above `memory.high`
whatever reclaim does, and the kernel throttles PageRank on nearly every
fault until the timeout. Room left for uncompressed pages, at a 1.29:1 ratio:

| Budget | `memory.high` | Room for uncompressed pages |
|---|---|---|
| 95% | 529 MiB | about 430 MiB |
| 90% | 501 MiB | about 307 MiB |
| 85% | 474 MiB | about 186 MiB |
| 80% | 446 MiB | about 62 MiB |
| 75% | 418 MiB | none: stalls |

So zswap without writeback can save at most about 22% of PageRank's memory,
against 50% for memcached (2.4:1) and 90% for STREAM (159:1). `smoke` runs
80%, the tightest budget, to check that it finishes before the main sweeps.

## Definitions (also at the top of `summary.py`)

- Trial window: from "Graph has ..." (graph loaded) to the last "Trial Time".
  Graph loading is left out, like memcached's fill.
- Slowdown is per PageRank trial: median trial time / median trial time
  without a limit (same threads and tracer mode) - 1. STREAM's slowdown is
  over the whole job and memcached's over requests/s. The job slowdown (graph
  loading included) is in `results.txt` too.
- DRAM savings: 1 - average `memory.current` over the trial window / the same
  without a limit, like memcached.
- PSI some / full, zswpin/s, zswpout/s: over the trial window.
- Pool ratio: `zswapped / zswap` at the sample with the most `zswapped`.
- Tracer: calls/s over the whole run; store ratio = 4096 x pages compressed /
  compressed bytes; read ratio = 4096 x pages read back / their compressed
  bytes; P50/P95/P99 bucket of the merged histograms; own % = calls made by a
  PageRank task. A trace is valid if its page counts equal the kernel's
  `zswpout`, `zswpin` and `zswpwb` and no event was lost.
- Zswap share: (compress + decompress time) / (threads x extra job time).
- Tracer overhead: trial time with / without the tracer - 1, from the medians
  and from pairs of runs (same setting and repeat, back to back).

## Results

To do: run the commands below, then fill this section from `results.txt`.

## Reproduce

On the VM, with the kernel built with `make kernel`, zswap on, a swap device
and bpftrace. From the repository root, once per boot:

~~~bash
./workloads/pagerank/run_pagerank.sh prepare
~~~

Once: build PageRank and the converter from the gapbs source in
`workloads/pagerank/gapbs/` (commit `941462c`, unchanged), and `pr_no_thp`,
and make the graph (`SCALE=20` and `GRAPH=graphs/kron20.sg` for the small one;
`GAPBS_DIR` to use another gapbs build). It needs g++ with OpenMP:

~~~bash
./workloads/pagerank/run_pagerank.sh graph
./workloads/pagerank/run_pagerank.sh calibrate
./workloads/pagerank/run_pagerank.sh smoke
~~~

`calibrate` saves the footprint in `raw/calibration.json`; every later sweep
uses it. `smoke` checks the tracer on two runs in `/tmp`. Then the main sweeps,
one per thread count, with the tracer (each can be stopped and started again:
it resumes):

~~~bash
./workloads/pagerank/run_pagerank.sh main 1
./workloads/pagerank/run_pagerank.sh main 2
./workloads/pagerank/run_pagerank.sh main 4
./workloads/pagerank/run_pagerank.sh main 8
~~~

The tracer overhead: the same budgets with the tracer off and on, in pairs,
at 4 threads (like memcached):

~~~bash
./workloads/pagerank/run_pagerank.sh overhead 4
~~~

Each command updates `results.txt`; to make it again:

~~~bash
./workloads/pagerank/run_pagerank.sh summary
~~~

## First sweeps (2026-12-01)

The first sweeps used `memory.max`, one thread, THP on, swap readahead on and
no tracer. The OOM kills at 136M and 132M came from `memory.max`: the
kernel OOM-kills a cgroup that cannot reclaim below it, while `memory.high`
only throttles. Their folders are `raw/sweep-20261201-*` and their summary is
`summary.txt`, made by the `summary.py` of commit `b221fc4` (the current
`summary.py` reads only the new JSON files).

### Setup of the first sweeps

- Code: `workloads/pagerank/sweep.py`, not yet committed when the sweeps ran
  (2026-12-01, 16:01 to 16:46).
- VM: Linux `7.1.0-ring4+`, 5.3 GiB of RAM, zswap with zstd, pool limit 20%,
  shrinker off, a 4 GiB swap file. Transparent huge pages `always`.
- PageRank: gapbs `pr`, one OpenMP thread (`OMP_NUM_THREADS=1`), 10 trials per
  run (`-n 10`), on `graphs/kron20.sg`: a Kronecker graph of 2^20 nodes and
  15,699,691 undirected edges, read from the file (`-f`).
- Footprint without a limit: 138.9 MiB (`memory.peak`, median of the 256M runs).
- The graph file was already in the page cache and charged to another cgroup,
  so the runs' memory is PageRank's own memory only (`file` stays at 4 KiB in
  `memory.stat`).
- Each run: `systemd-run` with `MemoryMax=<limit>`, `MemorySwapMax=1G` and a
  120 s timeout. The order of the limits is shuffled in each repetition (seed 42).
- Two sweeps (`raw/sweep-20261201-160148` and `raw/sweep-20261201-161637`), five
  repetitions each, 60 runs in all. 256M and 144M ran in both, so they have ten.

### Results

Medians of the runs that finished. "Trial" is one PageRank computation on the
graph; the time is the average of the 10 trials of a run.

| Limit | Finished | OOM-killed | Trial time | Slowdown | Peak memory | DRAM savings | PSI full | zswpin/s |
|---|---|---|---|---|---|---|---|---|
| 256M | 10/10 | 0 | 0.326 s | 0% | 138.9 MiB | 0% | 0% | 0 |
| 192M | 5/5 | 0 | 0.327 s | 0% | 139.1 MiB | 0% | 0% | 0 |
| 176M | 5/5 | 0 | 0.327 s | 0% | 139.8 MiB | 0% | 0% | 0 |
| 160M | 5/5 | 0 | 0.327 s | 0% | 138.6 MiB | 0% | 0% | 0 |
| 144M | 10/10 | 0 | 0.327 s | 0% | 139.0 MiB | 0% | 0.1% | 0 |
| 140M | 5/5 | 0 | 0.328 s | 0% | 138.8 MiB | 0% | 0.1% | 0 |
| 136M | 0/5 | 5 | - | - | - | - | - | - |
| 132M | 3/5 | 2 | 10.140 s | 3,006% | 132.1 MiB | 4.9% | 66.4% | 24,123 |
| 128M | 10/10 | 0 | 10.159 s | 3,012% | 128.1 MiB | 7.8% | 66.5% | 23,944 |

- Slowdown: median trial time / median trial time at 256M - 1.
- DRAM savings: 1 - median `memory.peak` / median `memory.peak` at 256M.
- PSI full: share of the run during which PageRank waited for memory
  (`memory.pressure`), over the run's wall time including graph loading.
- zswpin/s: pages read back from zswap (`memory.stat`) per second of the run.

### Spread

- 140M to 256M: every run between 0.321 and 0.341 s per trial, the same range
  for every limit.
- 132M: 10.125 to 10.448 s (3%). 128M: 9.895 to 10.356 s (5%).

### Observations

- PageRank is all or nothing. Down to 140M, 1 MiB above its footprint, nothing
  goes to zswap (one 140M run stored 40 pages) and the time does not change. At
  132M and 128M, 5% and 8% below the footprint, each trial takes 31 times as long.
- Each PageRank iteration reads the whole score and graph arrays in the same
  order, so the least recently used page is always the next one needed. At 128M
  the runs read back about 245,000 pages (960 MiB) per trial from zswap, about 7
  times PageRank's whole footprint, to save 11 MiB of DRAM.
- All the swapped pages stayed in zswap: no writeback (`zswpwb` = 0) and nothing
  went to the swap file (`pswpout` = 0).
- The first trial is no slower than the others at 128M and 132M (10.15 s against
  10.17 s, median), so the cost is the steady state, not the initial reclaim.
- Not explained yet: 136M was OOM-killed in all 5 runs (after 3-7 s, before the
  first trial finished, with 125 MiB in swap), and 132M in 2 of 5 (after 20 s
  and 95 s), but 128M never.
  A third sweep (`raw/sweep-20261201-164615`) ran PageRank with transparent huge
  pages off (`pr_no_thp`) to check whether THP is the cause. 136M was OOM-killed
  there too, and the sweep was stopped after 3 runs (the 128M run did not finish),
  so it rules out THP for 136M only.

### Other files in `raw/`

- `sweep-20261201-155153`, `sweep-20261201-155705`: failed before PageRank started
  (a bug in the worker script, fixed before the other sweeps).
- `sweep-20261201-160137`: one run at 192M to test the fixed script.
- `manual/`: runs by hand before the sweep script. `pagerank-baseline-g20.log`
  generates the graph in memory (`-g 20`), which needs 281 MiB instead of 140 MiB;
  this is why the sweeps read it from `kron20.sg`. `pagerank-100M.log` was
  OOM-killed while loading the graph, and `pagerank-100M-trace.log` only has the
  tracer's start-up messages.
