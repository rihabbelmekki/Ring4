# memcached results

Main runs for the report. `summary.txt` has one line per run and the averages,
made by `summary.py`. `2026-12-02_log_1_and_2_threads.txt` is everything the runs
printed.

## Setup

- Code: commit `b10d383` (branch `memcached-eval`), run with
  `workloads/memcached/run_series.sh` on 2026-12-02 from 19:49 to 20:47.
- VM: Linux 7.1, 12 CPUs, zswap with zstd, writeback off, `vm.page-cluster` 0,
  laptop on the charger.
- memcached: 720 MiB of keys and values (3,282,498 keys, 30-byte keys, 200-byte
  values, `medium` compressibility), hash table of 2^22 buckets, on CPUs 2-5.
  Footprint without a limit (`memory.peak`): 993.4 MiB.
- Client: 16 threads on CPUs 6-11, only gets, Zipfian keys (skew 0.99).
- Each run: fill, warm-up until memcached's crawler has scanned the data once, then
  60 s of measurement with the tracer.
- Limits (`memory.high`): none, 894M, 695M and 497M (90%, 70% and 50% of the
  footprint). Three runs for each limit and thread count.

## Results, 1 and 2 server threads

Averages of the three runs. The three runs of a setting are within 2% of each
other.

| Threads | Limit | Requests/s | Slowdown | DRAM savings | p99 | PSI full | Time in zswap |
|---|---|---|---|---|---|---|---|
| 1 | none | 185,483 | 0% | 0% | 165 us | 0% | 0% |
| 1 | 894M | 129,767 | 43% | 10% | 979 us | 21% | 19% |
| 1 | 695M | 71,889 | 158% | 30% | 2,742 us | 38% | 41% |
| 1 | 497M | 40,935 | 353% | 50% | 3,059 us | 46% | 54% |
| 2 | none | 363,389 | 0% | 0% | 85 us | 0% | 0% |
| 2 | 894M | 237,180 | 53% | 10% | 132 us | 23% | 48% |
| 2 | 695M | 133,100 | 173% | 30% | 2,400 us | 39% | 82% |
| 2 | 497M | 72,184 | 403% | 50% | 2,990 us | 49% | 109% |

- Slowdown: requests/s without a limit / requests/s with the limit - 1, for the
  same number of threads.
- DRAM savings: 1 - average `memory.current` during the run with the limit /
  without.
- PSI full: share of the run during which all of memcached's tasks waited for
  memory (`memory.pressure`).
- Time in zswap: the tracer's total compression and decompression time during the
  run, as a share of the 60 s. It adds up all threads, so it can go above 100% with
  2 threads: per thread it is about 24%, 41% and 55%.

## Observations

- Two threads were almost twice as fast as one without a limit, and slowed down a
  bit more under each limit (403% against 353% at 497M).
- The DRAM savings equal the cut: memcached's memory stays at the limit.
- The compression ratio was about 2.4:1 at every limit, both for the pages stored
  in zswap (`memory.stat`) and for the pages read back during the run (tracer).
- memcached's request threads (`mc-worker`) did about 98% of the compressions,
  except with 2 threads at 894M, where they did about 80%. Not explained yet.
- The tracer's page counts matched the kernel's (`zswpout`, `zswpin`) in every run,
  and nothing was written to disk swap.

## Still to do

- Runs with 4 and 8 server threads.
- Runs without the tracer, to measure its overhead.
