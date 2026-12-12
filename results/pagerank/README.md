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

Two runs at 50% (279 MiB) stalled while loading the graph, and both were
stopped by hand. No file was kept for either; the numbers below were read from
the cgroup while they ran.

- Smoke test (2026-12-10, 4 threads, commit `15ea445`), stopped after 6
  minutes: about 121,000 of PageRank's 142,000 pages touched, 3 s of CPU in 6
  minutes, PageRank waiting in the kernel (state D). `anon` was 0, zswap held
  439 MiB of PageRank's data (`zswapped`) in a 340 MiB pool (`zswap`), and
  `memory.current` was 341 MiB, above the 279 MiB `memory.high`. PSI full was
  93% over the last minute.
- 8 threads, tracer on, 2-hour timeout (2026-12-10), stopped after 1 h 20 min
  with 13 s of CPU used (systemd's log). At 1 h 20 min: still one thread
  (graph loading, before the OpenMP trials), `anon` 0, 397 MiB in a 305 MiB
  pool, `memory.current` 307 MiB above 279 MiB, PSI full 96%, and no page read
  back (`zswpin` unchanged) over 10 s.

The zswap pool is charged to the cgroup, PageRank's arrays compress only
about 1.29:1 (439 / 340), and with writeback off the pool cannot go to the
swap file. Even with every page compressed, 557.1 MiB needs about 432 MiB of
pool, plus a few MiB of the cgroup's other kernel memory (page tables, slab):
about 78% of the footprint. Below that the cgroup stays above `memory.high`
whatever reclaim does, and the kernel throttles PageRank on every fault, so it
never finishes.

The main sweeps show how close 80% is. Room left for uncompressed pages =
`memory.high` - pool (`zswap`), at the end of the trial window, medians at 1, 4
and 8 threads:

| Budget | `memory.high` | Pool ratio (`zswapped / zswap`) | PageRank data in the pool | Room for uncompressed pages |
|---|---|---|---|---|
| 95% | 529 MiB | 1.22-1.25 | 138-147 MiB | 409-418 MiB |
| 90% | 501 MiB | 1.22-1.23 | 296-301 MiB | 255-260 MiB |
| 85% | 474 MiB | 1.23-1.25 | 403-438 MiB | 117-153 MiB |
| 80% | 446 MiB | 1.28 | 499-503 MiB | 53-56 MiB |
| 75% | 418 MiB | - | - | not run: below the 78% limit |

At 80%, 90% of PageRank's 557 MiB is already compressed. The pool ratio rises
from about 1.22 to 1.28 as the budget shrinks, probably because the more
compressible arrays (offsets, scores) end up in zswap too.

So zswap without writeback can save at most about 22% of PageRank's memory
(1 - 1/1.29). The same bound is about 58% for memcached (2.4:1) and over 99%
for STREAM (159:1); their tightest budgets, 50% and 10%, were well inside
it. `smoke` runs 80%, the tightest budget, to check that it finishes before
the main sweeps.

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

80 runs in 5 sweeps (2026-12-10), plus the 4-run calibration: 1, 2, 4 and 8
threads, no limit and 95/90/85/80% of 557.1 MiB, 3 repeats with the tracer.
At 4 threads there is also the overhead sweep: the same budgets, 3 repeats with
the tracer off and 3 with it on. Every run finished: no OOM kill, no timeout,
nothing written back (`zswpwb` = 0) or sent to the swap file. The tables are
medians from `results.txt`. Min-max, PSI some, zswpout/s and the histograms
are there too.

### Performance and memory (tracer on)

Slowdown is per PageRank trial, relative to the same thread count without a
limit (1.801 / 0.857 / 0.454 / 0.344 s per trial at 1 / 2 / 4 / 8 threads).

| Threads | Budget | `memory.high` | Trial s | Slowdown | Job slowdown | DRAM savings | PSI full | zswpin/s | Pool ratio |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 95% | 529M | 30.18 | 1576% | 1551% | 4.9% | 61.0% | 25,669 | 1.21 |
| 1 | 90% | 501M | 29.64 | 1546% | 1532% | 9.9% | 62.5% | 26,574 | 1.21 |
| 1 | 85% | 474M | 31.07 | 1625% | 1620% | 14.8% | 61.6% | 25,771 | 1.21 |
| 1 | 80% | 446M | 31.65 | 1658% | 1659% | 19.8% | 62.3% | 26,322 | 1.27 |
| 2 | 95% | 529M | 14.14 | 1551% | 1479% | 4.8% | 64.2% | 54,707 | 1.21 |
| 2 | 90% | 501M | 14.71 | 1617% | 1553% | 9.8% | 63.7% | 53,485 | 1.21 |
| 2 | 85% | 474M | 14.79 | 1627% | 1580% | 14.7% | 64.1% | 54,417 | 1.21 |
| 2 | 80% | 446M | 15.20 | 1674% | 1636% | 19.7% | 64.2% | 54,785 | 1.27 |
| 4 | 95% | 529M | 6.89 | 1419% | 1307% | 4.7% | 63.8% | 105,760 | 1.21 |
| 4 | 90% | 501M | 7.14 | 1473% | 1369% | 9.7% | 63.5% | 104,925 | 1.21 |
| 4 | 85% | 474M | 7.01 | 1446% | 1393% | 14.6% | 64.0% | 105,387 | 1.21 |
| 4 | 80% | 446M | 7.40 | 1530% | 1481% | 19.6% | 64.7% | 108,371 | 1.27 |
| 8 | 95% | 529M | 3.90 | 1033% | 932% | 4.6% | 60.6% | 173,450 | 1.21 |
| 8 | 90% | 501M | 3.79 | 1000% | 921% | 9.6% | 60.6% | 172,717 | 1.21 |
| 8 | 85% | 474M | 3.94 | 1043% | 1006% | 14.5% | 61.1% | 174,403 | 1.21 |
| 8 | 80% | 446M | 4.18 | 1114% | 1099% | 19.6% | 61.5% | 172,594 | 1.27 |

Without the tracer (4 threads, overhead sweep), the slowdown is 1273 / 1290 /
1291 / 1377% at 95 / 90 / 85 / 80%.

### Zswap tracer

Medians over the valid traces (see "Caveats"). Latencies in µs. The
percentiles are the histogram bucket they fall in.

| Threads | Budget | Comp / decomp calls/s | Store / read ratio | Comp mean | Decomp mean | Comp P50 / P95 / P99 | Decomp P50 / P95 / P99 | Zswap share |
|---|---|---|---|---|---|---|---|---|
| 1 | 95% | 25,739 / 25,503 | 1.24 / 1.24 | 21.1 | 8.6 | 18-20 / 31-33 / 33-37 | 8-9 / 9-10 / 11-12 | 81% |
| 1 | 80% | 26,625 / 25,733 | 1.30 / 1.30 | 20.9 | 8.3 | 16-18 / 31-33 / 33-37 | 8 / 9-10 / 12-13 | 81% |
| 2 | 95% | 54,620 / 54,048 | 1.24 / 1.24 | 21.0 | 8.0 | 16-18 / 31-33 / 37-41 | 8 / 8-9 / 11-12 | 84% |
| 2 | 80% | 54,777 / 52,936 | 1.30 / 1.30 | 20.9 | 8.0 | 16-18 / 31-33 / 37-41 | 8 / 8-9 / 11-12 | 83% |
| 4 | 95% | 105,099 / 103,947 | 1.24 / 1.24 | 21.1 | 8.1 | 16-18 / 31-33 / 33-37 | 8 / 8-9 / 10-11 | 82% |
| 4 | 80% | 105,521 / 101,751 | 1.30 / 1.30 | 21.0 | 8.0 | 16-18 / 31-33 / 33-37 | 8 / 8-9 / 11-12 | 81% |
| 8 | 95% | 156,708 / 154,846 | 1.24 / 1.24 | 24.6 | 9.5 | 18-20 / 33-37 / 61-66 | 8-9 / 10-11 / 16-18 | 76% |
| 8 | 80% | 161,853 / 155,534 | 1.30 / 1.30 | 23.6 | 9.0 | 18-20 / 33-37 / 61-66 | 8-9 / 10-11 / 15-16 | 71% |

90% and 85% fall between 95% and 80% (`results.txt`). Every compression and
decompression of PageRank's pages ran in a `pr` thread: own % is 100,
so it was all direct reclaim and faults in PageRank's own threads, none in kswapd. No store was
rejected. Zswap share = (compress + decompress time) / (threads x extra job
time).

### Tracer overhead (4 threads, trial time, tracer on / off - 1)

| Budget | Off (3 runs) | On (6 runs) | Medians | Pairs (median of 3) |
|---|---|---|---|---|
| max | 0.481 s | 0.454 s | -5.7% | -3.3% |
| 95% | 6.605 s | 6.890 s | +4.3% | +0.8% |
| 90% | 6.688 s | 7.137 s | +6.7% | +3.5% |
| 85% | 6.695 s | 7.014 s | +4.8% | +6.5% |
| 80% | 7.105 s | 7.395 s | +4.1% | +7.3% |

The tracer adds about 4-7% under pressure, where it fires about 210,000 times
a second. Without a limit it never fires, and the difference is noise (runs of
under half a second).

### Observations

- **Slowdown does not depend on the budget.** At every thread count, 95% and
  80% differ by under 10 points, against a 15-17x slowdown. A small cut costs
  as much as a large one. Each Gauss-Seidel iteration streams the whole graph
  in the same order, so with LRU the page evicted is always one needed soon.
  Once the working set does not fit, every page is read back once per
  iteration, whatever the size of the cut. zswpin/s does not change with the
  budget either. Only the DRAM saved changes.
- **DRAM savings ≈ the cut**, 4.6-19.8%, because `memory.current` stays at
  `memory.high` the whole time. At most about 22% is possible with writeback
  off (see "Why the budgets stop at 80%").
- **Low compressibility: 1.24-1.30 per store** (1.21-1.27 in the pool,
  with zsmalloc's overhead). 94% of the 521 MiB graph file is the neighbor
  array: random 22-bit vertex IDs in 32-bit integers, about 26 bits after zstd.
  The same file compressed offline page by page with zstd gives 1.28 overall
  (offsets 8.61, neighbors 1.21). Delta-encoding the sorted neighbor lists
  first only reaches 1.63. Web-graph formats get 2-3 bits per link from the
  locality of real web graphs, which a Kronecker graph does not have, and
  zswap cannot use them. The ratio rises to 1.27-1.30 at 80% probably
  because more of the compressible offsets and score arrays end up in zswap.
- **Zswap explains most of the slowdown.** Compression and decompression take
  71-84% of the extra CPU time. The rest is fault handling, reclaim and
  throttling. Compression costs 2.6 times as much per page as decompression
  (21 vs 8 µs), and every page read back is compressed again (zswpout ≈ zswpin),
  so compression is about 70% of the zswap time.
- **Threads.** zswap traffic scales with threads (26k / 54k / 105k / 173k pages
  read back per second): each thread faults and reclaims for itself. Without a
  limit, PageRank gains little from 4 to 8 threads (0.454 → 0.344 s, memory
  bandwidth), while the zswap work keeps scaling. So the relative slowdown is lower at 8
  threads (1000-1114% against 1419-1530% at 4). At 8 threads the latencies
  rise (comp mean 23-25 µs, P99 61-66 µs instead of 33-41) and the zswap
  share drops to 71-76%, a sign of contention on 8 vCPUs.
- **PSI full is about 61-65%** at every budget and thread count: all of
  PageRank's threads wait on memory most of the time.

### Caveats

- **Three 8-thread traces are not valid**: 95% repeat 2 and 85% repeats 1 and
  2. The tracer counted 150-455 events fewer than the kernel's counters (about
  0.01%) and reported none lost. These are likely BPF programs skipped on
  recursion; STREAM had 2 similar runs at 8 threads. Their performance numbers
  are kept; the tracer table leaves their traces out (2/3 and 1/3 valid).
- **Two builds of `pr`**: the calibration and the 4-thread sweep used a gapbs
  checkout outside the repository (`~/Desktop/gapbs`). The other sweeps used
  `workloads/pagerank/gapbs/`, the same commit (`941462c`). Without a limit
  they give the same times within noise: calibration (external build, tracer
  off) 1.774 / 0.844 / 0.313 s against 1.801 / 0.857 / 0.344 s in the in-repo
  sweeps (tracer on) at 1 / 2 / 8 threads.
- **Uncommitted changes**: the 1-thread, 2-thread and overhead sweeps ran at
  `da6a227` with uncommitted changes in the working tree, so the summary flags
  them. Their saved settings are the same as the clean 4-thread sweep's,
  apart from the binary path.
- **Pool ratio without a limit** (29-121) comes from a few pages stored by
  chance and means nothing.
- Only one compressor (zstd) and one graph (kron22). PageRank was run alone.
  Running it with memcached and STREAM is the next step.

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
