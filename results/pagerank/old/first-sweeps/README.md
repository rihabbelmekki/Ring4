# PageRank: first sweeps (2026-12-01)

> Runs with a hard limit (`memory.max`). The [first runs](../first-runs/README.md) use a larger graph, `memory.high`
> and more threads.

The first sweeps used `memory.max`, one thread, THP on, swap readahead on and
no tracer. The OOM kills at 136M and 132M came from `memory.max`: the
kernel OOM-kills a cgroup that cannot reclaim below it, while `memory.high`
only throttles. Their folders are `raw/sweep-20261201-*` and their summary is
`summary.txt`, made by the `summary.py` of commit `b221fc4` (the current
`summary.py` reads only the new JSON files).

## Setup of the first sweeps

- Code: `workloads/pagerank/sweep.py` (2026-12-01, 16:01 to 16:46).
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

## Results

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

## Spread

- 140M to 256M: every run between 0.321 and 0.341 s per trial, the same range
  for every limit.
- 132M: 10.125 to 10.448 s (3%). 128M: 9.895 to 10.356 s (5%).

## Observations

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
- 136M was OOM-killed in all 5 runs (after 3-7 s, before the
  first trial finished, with 125 MiB in swap), and 132M in 2 of 5 (after 20 s
  and 95 s), but 128M never.
  A third sweep (`raw/sweep-20261201-164615`) ran PageRank with transparent huge
  pages off (`pr_no_thp`) to check whether THP is the cause. 136M was OOM-killed
  there too, and the sweep was stopped after 3 runs (the 128M run did not finish),
  so it rules out THP for 136M only.

## Other files in `raw/`

- `sweep-20261201-155153`, `sweep-20261201-155705`: tests of the script, without a
  PageRank run.
- `sweep-20261201-160137`: one run at 192M to test the script.
- `manual/`: runs by hand before the sweep script. `pagerank-baseline-g20.log`
  generates the graph in memory (`-g 20`), which needs 281 MiB instead of 140 MiB;
  this is why the sweeps read it from `kron20.sg`. `pagerank-100M.log` was
  OOM-killed while loading the graph, and `pagerank-100M-trace.log` only has the
  tracer's start-up messages.
