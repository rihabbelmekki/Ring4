# STREAM results

STREAM running alone. The six benchmark files are in [raw/](raw/). The [full summary](summary.txt)
includes traced and untraced throughput, repeat ranges, memory usage, and tracer statistics.

## Setup

- VM with Linux `7.1.0`, 8 vCPUs on an AMD Ryzen AI 7 350, and 4 KiB pages. STREAM runs in
  its own cgroup. A process outside that cgroup samples memory every 50 ms.
- Stock STREAM 5.10, built with `-O2 -fopenmp`. Three arrays of 22,369,621 doubles each, 512 MiB
  total. The stock initialization fills them with 1, 2, and 0. We used 1, 2, 4, and 8 OpenMP threads
  with `OMP_DYNAMIC=FALSE` and checked the thread count reported by STREAM.
- All elements of one array hold the same value at any time, so every page is highly compressible.
  STREAM is the easy case for Zstd. Its compression ratios and zswap latencies are close to the
  best case.
- Each trial runs 10 rounds of Copy, Scale, Add, and Triad with a one-hour watchdog. STREAM's
  per-operation bandwidth uses rounds 2-10. The runtime, memory PSI, and zswap counters cover the
  full job, including initialization, the first round, and the final correctness check.
- Zswap on runs used Zstd with a VM-wide pool limit of 20%. The STREAM cgroup had
  `memory.zswap.max=max` and `memory.zswap.writeback=0`. The VM had a 4 GiB swap file. The disk
  sweep disabled zswap and used that file for swap.
- `vm.page-cluster=0` throughout. The runner's `prepare` command sets this value and sets the user
  service's `ManagedOOMMemoryPressure` to `auto`. `restore` puts back the values saved by `prepare`.

The 8-thread runs at `max` show how much memory STREAM used with no limit. The budget
column uses that peak memory use as 100%. `memory.high` is the reclaim threshold,
rounded to whole MiB. [Saved runs](raw/stream-zstd-8t.json)

| Budget | `memory.high` |
| --- | ---: |
| Unrestricted | `max` |
| 95% | 489 MiB |
| 90% | 463 MiB |
| 70% | 360 MiB |
| 50% | 257 MiB |
| 30% | 154 MiB |
| 10% | 51 MiB |

| Sweep | Zswap | Tracer | Completed trials |
| --- | --- | --- | ---: |
| [Calibration](raw/calibration.json) | Zstd | Off | 28 (one per setting) |
| Main ([1](raw/stream-zstd-1t.json), [2](raw/stream-zstd-2t.json), [4](raw/stream-zstd-4t.json), [8](raw/stream-zstd-8t.json) threads) | Zstd | Off and on | 168 (three per setting per tracer mode) |
| [Disk swap](raw/stream-disk.json) | Off | Off | 84 (three per setting) |

All 280 saved trials completed and passed STREAM's correctness check. The two trace validation
failures are listed below.

## Formulas

The baseline for slowdown and DRAM savings is `max` with the same thread count, swap mode, and
tracer setting. The tables use medians across runs. The throughput ranges in `summary.txt` show the
smallest and largest readings.

### Runtime and throughput

- **Runtime (s)** = time at process exit - time at launch. It includes initialization and validation.
- **Whole-job throughput (MiB/s)** = `(array elements × 8 × (2 + 2 + 3 + 3) × 10) / (runtime × 2^20)`.
  Copy and Scale each read or write two arrays in total. Add and Triad each read or write three.
- **Stock STREAM best bandwidth (MB/s)** = `bytes read and written by one kernel pass /
  (fastest pass in seconds × 10^6)`, using rounds 2-10. The JSON also records the average, minimum,
  and maximum pass times over those rounds.
- **Slowdown (%)** = `100 × (median runtime / median baseline runtime - 1)`. With fixed work, this
  is equivalent to `100 × (median baseline throughput / median throughput - 1)` for these runs.
  For example, at 8 threads and 51 MiB, about 39.46 s versus 0.66 s is roughly 60 times as long,
  or a 5,900% runtime increase. The calculation uses unrounded times.
- **Disk runtime change (%)** = `100 × (median disk runtime / median untraced Zstd runtime - 1)`
  at the same thread count and limit.

### Memory and PSI

- **Memory threshold (MiB)** = `round(peak baseline MiB × budget percentage / 100)` for the budget
  comparison in the setup table.
- **PSI some / full (%)** = `100 × (change in the corresponding stall counter in µs) /
  (measurement window in seconds × 10^6)`. The window runs from the first cgroup snapshot to the
  last. `some` counts stalls affecting at least one task. `full` counts stalls affecting all
  non-idle tasks at once.
- **Full stall time (s)** = `change in the full counter in µs / 10^6`.
- **Average cgroup memory (MiB)** = `sum of (memory.current in bytes × seconds until next reading) /
  (runtime in seconds × 2^20)`. **Peak cgroup memory (MiB)** = `memory.peak / 2^20`.
- **DRAM saved (MiB)** = `median baseline peak memory - median peak memory`.
  **DRAM saved (%)** = `100 × (DRAM saved in MiB / median baseline peak memory in MiB)`. Peak memory
  includes the zswap pool charged to the cgroup. We use the peak because the unrestricted run lasts
  under a second, and array initialization pulls its average well below the memory it needs.
- **Swap page counts** = `final memory.stat counter - initial counter` for `zswpout`, `zswpin`,
  `zswpwb`, `pswpout`, and `pswpin`.

### Zswap tracing

- **Compression or decompression rate (calls/s)** = `timed calls / observed STREAM runtime in seconds`.
  **Mean latency (µs)** = `sum of recorded latencies in ns / (timed calls × 1,000)`.
- **Store ratio** = `successful pages compressed × 4,096 / compressed bytes stored`.
  **Read ratio** = `successful swap-in pages decompressed × 4,096 / compressed bytes read`.
- **P50, P95, and P99 latency** come from the first histogram bin whose cumulative count reaches
  `ceil(percentile × total calls / 100)`. The tables show P50 and P95, from the lowest lower bound
  to the highest upper bound across valid repeats. Dividing nanoseconds by 1,000 gives microseconds.
- **Zswap pool ratio** = `zswapped / zswap`. **Pool memory saved (MiB)** =
  `(zswapped - zswap) / 2^20`. Both use the same sample, taken where `zswapped` was highest.
- **Compression or decompression time (s)** = `sum of recorded latencies in ns / 10^9`. With several
  threads this is thread time, so it can exceed the runtime.
- **Extra runtime (s)** = `traced runtime - median traced baseline runtime` at the same thread count.
- **Zswap share (%)** = `100 × (compression time + decompression time) / (threads × extra runtime)`.
  It is the part of the extra thread time spent inside `zswap_compress()` and `zswap_decompress()`.
- **Own-cgroup share (%)** = `100 × timed calls made by a task of the STREAM cgroup / timed calls`.
  The rest would be background kernel work on STREAM's pages.
- **Paired tracer overhead (%)** is the median of `100 × (traced runtime / untraced runtime - 1)`
  across valid pairs at the same setting, repeat number, and VM boot.

## Zstd with tracing off

Medians of three untraced trials.

| Threads | Limit (MiB) | Runtime (s) | Throughput (MiB/s) | Slowdown (%) | PSI some / full (%) | Full stall (s) | Avg / peak (MiB) | DRAM saved (%) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | max | 0.65 | 26,106 | 0 | 0.0 / 0.0 | 0.0 | 444.3 / 513.2 | 0.0 |
| 1 | 489 | 37.49 | 455 | 5,635 | 81.2 / 81.2 | 30.4 | 488.0 / 489.3 | 4.7 |
| 1 | 463 | 61.52 | 277 | 9,311 | 79.2 / 79.2 | 48.9 | 462.3 / 463.3 | 9.7 |
| 1 | 360 | 105.01 | 163 | 15,964 | 59.1 / 59.1 | 62.8 | 359.6 / 360.4 | 29.8 |
| 1 | 257 | 115.98 | 147 | 17,641 | 56.4 / 56.4 | 64.9 | 256.7 / 257.4 | 49.8 |
| 1 | 154 | 140.49 | 121 | 21,390 | 56.0 / 56.0 | 78.9 | 153.8 / 154.4 | 69.9 |
| 1 | 51 | 141.08 | 121 | 21,480 | 56.5 / 56.5 | 79.7 | 50.9 / 51.3 | 90.0 |
| 2 | max | 0.46 | 37,376 | 0 | 0.0 / 0.0 | 0.0 | 442.8 / 513.5 | 0.0 |
| 2 | 489 | 25.94 | 658 | 5,580 | 80.8 / 80.8 | 21.0 | 487.8 / 489.5 | 4.7 |
| 2 | 463 | 38.53 | 443 | 8,337 | 77.8 / 77.8 | 30.0 | 462.2 / 463.5 | 9.7 |
| 2 | 360 | 64.75 | 264 | 14,080 | 62.2 / 62.2 | 40.3 | 359.6 / 360.5 | 29.8 |
| 2 | 257 | 64.12 | 266 | 13,942 | 58.8 / 58.8 | 37.7 | 256.7 / 257.5 | 49.9 |
| 2 | 154 | 78.05 | 219 | 16,993 | 58.8 / 58.8 | 46.0 | 153.8 / 154.5 | 69.9 |
| 2 | 51 | 80.52 | 212 | 17,534 | 59.1 / 59.1 | 47.7 | 50.8 / 51.5 | 90.0 |
| 4 | max | 0.44 | 39,025 | 0 | 0.0 / 0.0 | 0.0 | 453.5 / 514.0 | 0.0 |
| 4 | 489 | 18.51 | 922 | 4,132 | 78.6 / 78.6 | 14.5 | 487.6 / 489.9 | 4.7 |
| 4 | 463 | 24.35 | 701 | 5,468 | 75.2 / 75.2 | 18.3 | 461.9 / 464.0 | 9.7 |
| 4 | 360 | 38.83 | 440 | 8,779 | 61.6 / 61.6 | 23.9 | 359.5 / 361.0 | 29.8 |
| 4 | 257 | 42.62 | 400 | 9,646 | 59.3 / 59.3 | 25.8 | 256.7 / 258.0 | 49.8 |
| 4 | 154 | 46.99 | 363 | 10,645 | 59.9 / 59.9 | 27.9 | 153.8 / 155.0 | 69.8 |
| 4 | 51 | 46.16 | 370 | 10,456 | 60.4 / 60.4 | 27.9 | 50.9 / 52.0 | 89.9 |
| 8 | max | 0.66 | 25,949 | 0 | 0.0 / 0.0 | 0.0 | 445.4 / 514.5 | 0.0 |
| 8 | 489 | 16.17 | 1,056 | 2,358 | 75.2 / 75.1 | 12.1 | 487.0 / 490.8 | 4.6 |
| 8 | 463 | 21.76 | 784 | 3,208 | 73.4 / 73.3 | 15.9 | 461.7 / 464.7 | 9.7 |
| 8 | 360 | 34.29 | 498 | 5,114 | 61.9 / 61.9 | 21.2 | 359.5 / 361.8 | 29.7 |
| 8 | 257 | 40.89 | 417 | 6,118 | 60.1 / 60.1 | 24.6 | 256.6 / 259.0 | 49.7 |
| 8 | 154 | 40.16 | 425 | 6,007 | 59.3 / 59.1 | 23.7 | 153.8 / 156.0 | 69.7 |
| 8 | 51 | 39.46 | 432 | 5,900 | 59.7 / 59.7 | 23.5 | 50.9 / 53.0 | 89.7 |

## Zswap tracing

The traced runs measure zswap operation rates, compression ratios, and latency. The table uses
valid traces, and the raw JSONs contain the full histograms.

| Threads | Limit (MiB) | Valid traces | Comp / decomp (calls/s) | Store / read ratio | Comp / decomp P50 (µs) | Comp / decomp P95 (µs) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | max | 3/3 | 0 / 0 | - | - | - |
| 1 | 489 | 3/3 | 26,965 / 26,788 | 159.39 / 159.39 | 11.26-12.29 / 8.19-9.21 | 13.31-14.34 / 9.22-11.26 |
| 1 | 463 | 3/3 | 28,141 / 27,920 | 158.90 / 158.88 | 11.26-12.29 / 8.19-9.21 | 12.29-14.34 / 9.22-10.24 |
| 1 | 360 | 3/3 | 29,620 / 29,265 | 159.03 / 158.98 | 11.26-12.29 / 8.19-9.21 | 12.29-14.34 / 9.22-10.24 |
| 1 | 257 | 3/3 | 29,374 / 28,840 | 159.20 / 159.12 | 11.26-12.29 / 8.19-9.21 | 12.29-14.34 / 9.22-11.26 |
| 1 | 154 | 3/3 | 29,930 / 29,324 | 158.99 / 158.90 | 11.26-12.29 / 8.19-9.21 | 12.29-14.34 / 9.22-10.24 |
| 1 | 51 | 3/3 | 29,757 / 28,986 | 159.00 / 158.89 | 11.26-12.29 / 8.19-9.21 | 12.29-14.34 / 9.22-11.26 |
| 2 | max | 3/3 | 0 / 0 | - | - | - |
| 2 | 489 | 3/3 | 31,817 / 31,610 | 158.73 / 158.73 | 11.26-13.31 / 8.19-10.24 | 15.36-18.43 / 12.29-13.31 |
| 2 | 463 | 3/3 | 33,083 / 32,771 | 159.61 / 159.59 | 11.26-12.29 / 8.19-9.21 | 15.36-20.48 / 12.29-13.31 |
| 2 | 360 | 3/3 | 46,274 / 45,708 | 159.07 / 159.03 | 11.26-13.31 / 8.19-10.24 | 15.36-18.43 / 12.29-13.31 |
| 2 | 257 | 3/3 | 50,278 / 49,333 | 159.22 / 159.14 | 11.26-13.31 / 8.19-10.24 | 15.36-20.48 / 11.26-14.34 |
| 2 | 154 | 3/3 | 52,673 / 51,611 | 159.07 / 158.97 | 12.29-13.31 / 8.19-10.24 | 15.36-18.43 / 12.29-13.31 |
| 2 | 51 | 3/3 | 53,507 / 52,124 | 159.25 / 159.13 | 12.29-13.31 / 8.19-10.24 | 15.36-18.43 / 11.26-13.31 |
| 4 | max | 3/3 | 0 / 0 | - | - | - |
| 4 | 489 | 3/3 | 46,433 / 46,086 | 159.37 / 159.37 | 11.26-13.31 / 8.19-10.24 | 16.38-36.86 / 12.29-22.53 |
| 4 | 463 | 3/3 | 48,024 / 47,519 | 158.99 / 158.96 | 12.29-13.31 / 8.19-9.21 | 16.38-26.62 / 12.29-18.43 |
| 4 | 360 | 3/3 | 77,757 / 76,799 | 159.05 / 159.00 | 12.29-13.31 / 8.19-9.21 | 18.43-20.48 / 13.31-14.34 |
| 4 | 257 | 3/3 | 89,845 / 88,232 | 159.30 / 159.23 | 12.29-14.34 / 8.19-9.21 | 18.43-20.48 / 12.29-13.31 |
| 4 | 154 | 3/3 | 90,935 / 89,097 | 159.19 / 159.10 | 13.31-14.34 / 8.19-9.21 | 18.43-20.48 / 12.29-13.31 |
| 4 | 51 | 3/3 | 91,148 / 88,792 | 159.16 / 159.04 | 13.31-14.34 / 8.19-9.21 | 18.43-20.48 / 12.29-13.31 |
| 8 | max | 3/3 | 0 / 0 | - | - | - |
| 8 | 489 | 3/3 | 46,239 / 45,833 | 159.18 / 159.17 | 12.29-13.31 / 9.22-10.24 | 61.44-73.73 / 32.77-49.15 |
| 8 | 463 | 3/3 | 53,208 / 52,580 | 159.27 / 159.24 | 12.29-14.34 / 9.22-10.24 | 61.44-73.73 / 36.86-45.05 |
| 8 | 360 | 3/3 | 73,860 / 72,833 | 159.04 / 158.99 | 13.31-14.34 / 9.22-10.24 | 61.44-73.73 / 40.96-49.15 |
| 8 | 257 | 2/3 | 83,243 / 81,781 | 159.11 / 159.04 | 12.29-14.34 / 9.22-10.24 | 61.44-73.73 / 40.96-49.15 |
| 8 | 154 | 2/3 | 91,768 / 89,810 | 159.00 / 158.90 | 13.31-15.36 / 9.22-11.26 | 45.06-73.73 / 30.72-49.15 |
| 8 | 51 | 3/3 | 88,269 / 85,984 | 159.08 / 158.96 | 13.31-16.38 / 9.22-11.26 | 40.96-73.73 / 28.67-49.15 |

The trace check compares the tracer's successful page counts with `zswpout`, `zswpin`, and
`zswpwb` from the kernel. At 8 threads, one trace at 257 MiB and one at 154 MiB failed this check.
Each of those settings has two valid traces.

## Zswap time and slowdown

This compares the time spent compressing and decompressing with the runtime that the memory limit
added. It uses the traced runs with matching counters. Each column is a median across those runs,
so the columns of one row can come from different runs.

For example, at **1 thread and 489 MiB**, the traced job took **39.4 s** longer than the traced
baseline. It spent **13.5 s** compressing and **10.0 s** decompressing, which is **60.4%** of the
extra runtime. The rest is time outside these two functions, such as page-fault handling, reclaim
scanning, and the tracer itself.

| Threads | Limit (MiB) | Valid traces | Extra runtime (s) | Comp / decomp time (s) | Zswap share (%) | Comp / decomp mean (µs) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 489 | 3/3 | 39.4 | 13.5 / 10.0 | 60.4 | 12.6 / 9.4 |
| 1 | 463 | 3/3 | 65.0 | 23.5 / 17.5 | 62.0 | 12.4 / 9.3 |
| 1 | 360 | 3/3 | 111.8 | 41.4 / 30.6 | 64.4 | 12.4 / 9.3 |
| 1 | 257 | 3/3 | 118.5 | 44.6 / 33.0 | 65.0 | 12.7 / 9.5 |
| 1 | 154 | 3/3 | 152.6 | 57.5 / 42.3 | 65.4 | 12.5 / 9.4 |
| 1 | 51 | 3/3 | 153.9 | 58.3 / 42.7 | 65.6 | 12.7 / 9.5 |
| 2 | 489 | 3/3 | 29.7 | 12.9 / 9.4 | 39.1 | 13.4 / 9.9 |
| 2 | 463 | 3/3 | 45.0 | 19.7 / 14.2 | 38.1 | 13.8 / 10.0 |
| 2 | 360 | 3/3 | 69.9 | 44.6 / 32.1 | 55.1 | 13.7 / 10.0 |
| 2 | 257 | 3/3 | 73.8 | 50.1 / 35.9 | 58.5 | 13.5 / 9.8 |
| 2 | 154 | 3/3 | 86.7 | 61.7 / 43.9 | 60.9 | 13.4 / 9.8 |
| 2 | 51 | 3/3 | 85.9 | 62.0 / 43.6 | 61.3 | 13.4 / 9.7 |
| 4 | 489 | 3/3 | 17.9 | 11.5 / 8.2 | 28.7 | 14.0 / 10.1 |
| 4 | 463 | 3/3 | 25.8 | 18.0 / 12.9 | 29.8 | 14.0 / 10.1 |
| 4 | 360 | 3/3 | 41.3 | 46.5 / 33.0 | 48.3 | 14.5 / 10.3 |
| 4 | 257 | 3/3 | 40.6 | 53.8 / 36.2 | 54.7 | 14.6 / 10.0 |
| 4 | 154 | 3/3 | 50.0 | 66.4 / 44.9 | 56.3 | 14.5 / 10.0 |
| 4 | 51 | 3/3 | 50.2 | 66.9 / 44.9 | 55.5 | 14.5 / 10.0 |
| 8 | 489 | 3/3 | 15.2 | 13.9 / 9.8 | 18.8 | 18.5 / 13.2 |
| 8 | 463 | 3/3 | 21.6 | 22.4 / 15.8 | 22.1 | 19.0 / 13.6 |
| 8 | 360 | 3/3 | 39.6 | 59.3 / 41.2 | 32.8 | 20.8 / 14.6 |
| 8 | 257 | 2/3 | 44.9 | 78.1 / 53.9 | 36.8 | 20.7 / 14.5 |
| 8 | 154 | 2/3 | 47.1 | 90.0 / 61.6 | 40.4 | 20.7 / 14.5 |
| 8 | 51 | 3/3 | 51.8 | 98.6 / 66.9 | 40.2 | 21.4 / 14.9 |

A task of the STREAM cgroup made every timed call in all 70 valid traces at finite limits, so the
own-cgroup share is 100% for compression and decompression. STREAM reclaims its own pages when it
crosses `memory.high`, and `memory.zswap.writeback=0` rules out writeback. These runs contain no
background kernel work.

## Tracer overhead

This compares how long the same STREAM work took with the tracer **off** and **on**, with Zstd
enabled in both runs. A **pair** is one tracer-off run and one tracer-on run with the same thread
count, memory limit, repeat number, and VM boot. A failed trace is excluded along with its partner
from this comparison. Three other pairs crossed a reboot and were excluded.

The two runtime columns show the medians of the runs in the valid pairs. The overhead column
compares on and off within each pair first, then takes the median of those percentages. A
positive value means the job took longer with tracing enabled. At `max`, STREAM did no zswap work
and the small negative values show how much the unrestricted runtimes varied.

For example, at **4 threads and 360 MiB**, the median was **38.83 s off** and **41.76 s on**.
The three pairs took **12.41%**, **7.56%**, and **6.33%** longer with tracing. The median tracer
overhead was **+7.56%**. The [full summary](summary.txt) also shows throughput, PSI, and memory
use for both tracer modes.

| Threads | Limit (MiB) | Tracer off (s) | Tracer on (s) | Pairs used | Paired overhead (%) |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | max | 0.65 | 0.64 | 3 | -7.23 |
| 1 | 489 | 37.49 | 40.07 | 3 | +6.87 |
| 1 | 463 | 61.52 | 65.68 | 3 | +7.43 |
| 1 | 360 | 105.01 | 112.46 | 3 | +8.94 |
| 1 | 257 | 115.98 | 119.19 | 3 | +2.77 |
| 1 | 154 | 140.65 | 151.02 | 2 | +7.38 |
| 1 | 51 | 141.08 | 154.58 | 3 | +8.53 |
| 2 | max | 0.46 | 0.45 | 3 | -0.84 |
| 2 | 489 | 26.12 | 30.25 | 2 | +17.71 |
| 2 | 463 | 38.53 | 45.42 | 3 | +9.57 |
| 2 | 360 | 66.25 | 68.73 | 2 | +3.74 |
| 2 | 257 | 64.12 | 74.29 | 3 | +12.22 |
| 2 | 154 | 78.05 | 87.18 | 3 | +8.78 |
| 2 | 51 | 80.52 | 86.32 | 3 | +8.16 |
| 4 | max | 0.44 | 0.44 | 3 | -0.19 |
| 4 | 489 | 18.51 | 18.32 | 3 | +1.20 |
| 4 | 463 | 24.35 | 26.19 | 3 | +0.26 |
| 4 | 360 | 38.83 | 41.76 | 3 | +7.56 |
| 4 | 257 | 42.62 | 41.08 | 3 | +5.36 |
| 4 | 154 | 46.99 | 50.48 | 3 | +7.44 |
| 4 | 51 | 46.16 | 50.64 | 3 | +9.44 |
| 8 | max | 0.66 | 0.50 | 3 | -4.66 |
| 8 | 489 | 16.17 | 15.67 | 3 | +0.21 |
| 8 | 463 | 21.76 | 22.14 | 3 | +2.82 |
| 8 | 360 | 34.29 | 40.06 | 3 | +12.97 |
| 8 | 257 | 40.80 | 45.37 | 2 | +11.24 |
| 8 | 154 | 39.12 | 47.56 | 2 | +21.86 |
| 8 | 51 | 39.46 | 52.26 | 3 | +18.65 |

## Disk swap

The disk-swap sweep measures what changes when the VM swaps to its disk file with zswap off.
STREAM does the same work at the same thread counts and memory limits, with the tracer off in
both modes. **Disk runtime change** compares disk swap with untraced Zstd at the same setting.
**Slowdown** compares the disk run with the unrestricted disk baseline at the same thread count.
The table uses medians of three trials.

| Threads | Limit (MiB) | Runtime (s) | Throughput (MiB/s) | Slowdown (%) | PSI some / full (%) | Full stall (s) | DRAM saved (%) | Disk runtime change (%) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | max | 0.64 | 26,816 | 0 | 0.0 / 0.0 | 0.0 | 0.0 | -2.6 |
| 1 | 489 | 44.34 | 385 | 6,867 | 54.9 / 54.9 | 24.3 | 4.7 | 18.3 |
| 1 | 463 | 71.10 | 240 | 11,071 | 49.1 / 49.1 | 35.5 | 9.7 | 15.6 |
| 1 | 360 | 128.43 | 133 | 20,080 | 10.4 / 10.4 | 12.8 | 29.8 | 22.3 |
| 1 | 257 | 138.42 | 123 | 21,649 | 5.4 / 5.4 | 7.5 | 49.9 | 19.4 |
| 1 | 154 | 180.73 | 94 | 28,297 | 4.7 / 4.7 | 8.1 | 70.0 | 28.6 |
| 1 | 51 | 178.11 | 96 | 27,885 | 4.0 / 4.0 | 7.1 | 90.0 | 26.2 |
| 2 | max | 0.50 | 33,938 | 0 | 0.0 / 0.0 | 0.0 | 0.0 | 10.1 |
| 2 | 489 | 37.85 | 451 | 7,427 | 59.2 / 59.2 | 22.4 | 4.7 | 45.9 |
| 2 | 463 | 53.21 | 321 | 10,480 | 52.0 / 52.0 | 27.8 | 9.7 | 38.1 |
| 2 | 360 | 85.63 | 199 | 16,929 | 16.2 / 16.2 | 13.8 | 29.8 | 32.3 |
| 2 | 257 | 91.97 | 186 | 18,188 | 10.2 / 10.2 | 9.3 | 49.9 | 43.4 |
| 2 | 154 | 106.22 | 161 | 21,021 | 9.8 / 9.8 | 10.8 | 69.9 | 36.1 |
| 2 | 51 | 110.44 | 155 | 21,862 | 9.1 / 9.1 | 9.9 | 90.0 | 37.2 |
| 4 | max | 0.55 | 30,755 | 0 | 0.0 / 0.0 | 0.0 | 0.0 | 26.9 |
| 4 | 489 | 28.16 | 606 | 4,975 | 60.9 / 60.9 | 17.2 | 4.7 | 52.1 |
| 4 | 463 | 37.70 | 453 | 6,693 | 53.6 / 53.6 | 20.8 | 9.8 | 54.8 |
| 4 | 360 | 46.15 | 370 | 8,217 | 22.1 / 22.1 | 10.6 | 29.8 | 18.9 |
| 4 | 257 | 50.16 | 340 | 8,940 | 15.3 / 15.3 | 7.6 | 49.8 | 17.7 |
| 4 | 154 | 56.39 | 303 | 10,062 | 16.0 / 16.0 | 9.2 | 69.9 | 20.0 |
| 4 | 51 | 57.14 | 299 | 10,198 | 16.0 / 16.0 | 9.3 | 89.9 | 23.8 |
| 8 | max | 0.54 | 31,765 | 0 | 0.0 / 0.0 | 0.0 | 0.0 | -18.3 |
| 8 | 489 | 19.26 | 886 | 3,486 | 64.7 / 64.7 | 13.1 | 4.7 | 19.2 |
| 8 | 463 | 22.99 | 742 | 4,179 | 57.9 / 57.9 | 13.3 | 9.7 | 5.7 |
| 8 | 360 | 35.02 | 487 | 6,418 | 23.0 / 22.9 | 8.0 | 29.7 | 2.1 |
| 8 | 257 | 39.23 | 435 | 7,202 | 16.0 / 16.0 | 6.6 | 49.7 | -4.1 |
| 8 | 154 | 45.46 | 375 | 8,362 | 15.9 / 15.9 | 7.2 | 69.7 | 13.2 |
| 8 | 51 | 45.52 | 375 | 8,373 | 16.1 / 16.1 | 7.4 | 89.7 | 15.4 |

## Observations

- With Zstd and tracing off, the 8-thread median finished fastest at all six finite limits. At
  `max`, the 4- and 8-thread runtime ranges overlapped and the swap counters stayed at zero. The
  2-thread runs at 489 MiB also varied, from 21.7 to 30.5 s.
- At 2 threads, dropping from 489 to 51 MiB increased runtime from 26 to 81 s and full stall time
  from 21 to 48 s. The runtime grew faster than the stall total, so full PSI fell from 81% to 59%.
- The average cgroup memory sometimes rose at 489 or 463 MiB even though the peak fell. Those runs
  spent much longer near the threshold. The whole-job average also includes array initialization,
  when memory usage starts low.
- The stock arrays compressed to about 159:1, and the read-back ratio was similar. At 51 MiB, the
  traced decompression rate rose from about 29,000 calls/s at 1 thread to 86,000 at 8 threads. At
  489 MiB, compression P95 rose from about 13-14 µs at 1 thread to 61-74 µs at 8 threads.
- Zswap latency explains part of the slowdown. At 1 thread, compression and decompression took
  60-66% of the extra runtime at every limit. The share fell with more threads, to 19-40% at
  8 threads, while the mean compression latency rose from about 12.5 µs to 18.5-21.4 µs.
- STREAM did all of its own zswap work. No call came from a task outside its cgroup.
- The unrestricted Zstd runs had median runtimes of 0.44-0.66 s, and their throughput ranges were wide. At 8 threads with
  tracing off, it ran from 24,770 to 37,457 MiB/s. Every slowdown divides by this baseline, so the
  percentages are approximate. The smallest median slowdown was 2,358%, which is far above that
  variation.
- The Zstd runs recorded zero disk-swap reads or writes. Disk swap took longer at 23 of the 24
  finite settings by median runtime. The one reversal at 8 threads and 257 MiB had overlapping
  runtime ranges. At 1 thread and 51 MiB, disk took 178 s against 141 s with Zstd, while memory PSI
  `full` fell from 56.5% to 4.0%. Memory PSI alone gives a different ranking from runtime here.

## Reproduce

Run these commands from the repository root. `main` resumes the JSON for that thread count. Move the
corresponding JSON aside before starting a fresh sweep.

~~~bash
./workloads/stream/run_stream.sh prepare
./workloads/stream/run_stream.sh calibrate
./workloads/stream/run_stream.sh main 1
./workloads/stream/run_stream.sh main 2
./workloads/stream/run_stream.sh main 4
./workloads/stream/run_stream.sh main 8
./workloads/stream/run_stream.sh disk
./workloads/stream/run_stream.sh restore
~~~

Regenerate the text tables with `./workloads/stream/run_stream.sh summary`.
