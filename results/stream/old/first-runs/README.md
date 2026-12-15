# STREAM: first runs (2 to 10 December)

> These runs were done again on 12 December with more limits: see [the STREAM results](../../README.md).
> We keep them for disk swap (Table 4), the tracer overhead (Table 2) and the limit at 10%.

STREAM running alone. The six benchmark files are in [raw/](raw/). The [full summary](summary.txt)
has the repeat ranges, runtimes, and memory usage behind the tables below. P99 and the zswap
memory savings are not in the summary. They are computed from the raw files.

Every table has one row per thread count and DRAM limit, and uses the same names throughout:

| Table | Runs used | Columns |
| --- | --- | --- |
| [1](#table-1-performance-slowdown-psi-and-dram-savings) | Zstd, tracer off | Performance, slowdown, PSI, DRAM savings |
| [2](#table-2-zswap-operations-ratios-and-memory-savings) | Zstd, tracer on | Compressions and decompressions per second, compression and decompression ratio, zswap memory savings, tracer overhead |
| [3](#table-3-compression-and-decompression-latency) | Zstd, tracer on | Compression and decompression latency, time in zswap |
| [4](#table-4-disk-swap-instead-of-zswap) | Disk swap, tracer off | Performance, slowdown, PSI, runtime against Zstd |

## Setup

- VM with Linux `7.1.0`, 8 vCPUs on an AMD Ryzen AI 7 350, and 4 KiB pages. STREAM runs in
  its own cgroup. A process outside that cgroup samples memory every 50 ms.
- Stock STREAM 5.10, built with `-O2 -fopenmp`. Three arrays of 22369621 doubles each, 512 MiB
  total. The stock initialization fills them with 1, 2, and 0. We used 1, 2, 4, and 8 OpenMP threads
  with `OMP_DYNAMIC=FALSE` and checked the thread count reported by STREAM.
- All elements of one array hold the same value at any time, so every page is highly compressible.
  STREAM is the easy case for Zstd. Its compression ratios and zswap latencies are close to the
  best case.
- Each trial runs 10 rounds of Copy, Scale, Add, and Triad with a one-hour watchdog. All the
  measurements cover the full job, including initialization, the first round, and the final
  correctness check.
- **DRAM limit**: the cgroup's `memory.high`. STREAM used 514.5 MiB at its peak with 8 threads and
  no limit. The limits are 95%, 90%, 70%, 50%, 30%, and 10% of that peak, rounded to whole MiB:
  489, 463, 360, 257, 154, and 51 MiB. `max` means no limit.
- Zswap on runs used Zstd with a VM-wide pool limit of 20%. The STREAM cgroup had
  `memory.zswap.max=max` and `memory.zswap.writeback=0`. The VM had a 4 GiB swap file. The disk
  sweep disabled zswap and used that file for swap.
- `vm.page-cluster=0` throughout. The runner's `prepare` command sets this value and sets the user
  service's `ManagedOOMMemoryPressure` to `auto`. `restore` puts back the values saved by `prepare`.
- Three trials per setting. The main sweep ran each setting with the tracer off and on
  ([1](raw/stream-zstd-1t.json.gz), [2](raw/stream-zstd-2t.json.gz), [4](raw/stream-zstd-4t.json.gz),
  [8](raw/stream-zstd-8t.json.gz) threads, 168 trials). The [disk sweep](raw/stream-disk.json.gz) has
  84 trials and the [calibration](raw/calibration.json.gz) 28. All 280 trials completed and passed
  STREAM's correctness check.

## Definitions

The tables use medians across the three trials. The baseline of a row is `max` with the same
thread count, swap mode, and tracer setting.

- **Performance (MiB/s)** = `bytes read and written by the 10 rounds / (runtime × 2^20)`. The
  runtime runs from launch to process exit. Copy and Scale each read or write two arrays, Add and
  Triad three.
- **Slowdown (×)** = `runtime / baseline runtime`, which equals `baseline performance /
  performance`. 57.4 means the job took 57.4 times as long. As a percentage it is
  `100 × (slowdown - 1)`.
- **PSI (%)** = `100 × stall time / measurement time`: the share of the run in which all of
  STREAM's running threads waited for memory at once, so no work was done. It is the `full` line of
  the cgroup's `memory.pressure`. The `some` line, which counts the time with at least one thread
  waiting, was within 0.2 points of it at every setting, so the tables show one value.
- **DRAM savings (%)** = `100 × (baseline peak memory - peak memory) / baseline peak memory`, from
  the cgroup's `memory.peak`. Peak memory includes the zswap pool charged to the cgroup. We use the
  peak because the unrestricted run lasts under a second, and array initialization pulls its average
  well below the memory it needs.
- **Compressions/s** and **Decompressions/s** = `timed zswap calls / runtime`.
- **Compression ratio** = `pages compressed × 4096 / compressed bytes stored`.
  **Decompression ratio** = `pages read back × 4096 / compressed bytes read`. Both count successful
  calls only.
- **Zswap memory savings (MiB)** = `(zswapped - zswap) / 2^20` from `memory.stat`: the size of the
  pages held in zswap minus the memory their compressed copies use. It is taken from the memory
  sample where `zswapped` was highest.
- **Tracer overhead (%)** = `100 × (traced runtime / untraced runtime - 1)` for a pair of runs with
  the same setting, repeat number, and VM boot. The table shows the median of the valid pairs.
- **Compression latency** and **Decompression latency (µs)**: time inside `zswap_compress()` and
  `zswap_decompress()`. The mean is `sum of latencies / calls`. P50, P95, and P99 are the middle of
  the histogram bin that holds that percentile. A bin is about 1 µs wide below 16 µs, 2 µs below
  32 µs, 4 µs below 64 µs, and 8 µs below 128 µs.
- **Time in zswap (% of added time)** = `100 × (compression time + decompression time) /
  (threads × (traced runtime - traced baseline runtime))`. It is the part of the time added by the
  limit that was spent inside the two functions.
- **Runtime vs Zstd (%)** = `100 × (disk runtime / untraced Zstd runtime - 1)` at the same thread
  count and limit.

## Table 1: performance, slowdown, PSI, and DRAM savings

Zstd, tracer off. The DRAM limit shows the percentage of the 514.5 MiB peak in parentheses.

| Threads | DRAM limit (MiB) | Performance (MiB/s) | Slowdown (×) | PSI (%) | DRAM savings (%) |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | max | 26106 | 1.0 | 0.0 | 0.0 |
| 1 | 489 (95%) | 455 | 57.4 | 81.2 | 4.7 |
| 1 | 463 (90%) | 277 | 94.1 | 79.2 | 9.7 |
| 1 | 360 (70%) | 163 | 160.6 | 59.1 | 29.8 |
| 1 | 257 (50%) | 147 | 177.4 | 56.4 | 49.8 |
| 1 | 154 (30%) | 121 | 214.9 | 56.0 | 69.9 |
| 1 | 51 (10%) | 121 | 215.8 | 56.5 | 90.0 |
| 2 | max | 37376 | 1.0 | 0.0 | 0.0 |
| 2 | 489 (95%) | 658 | 56.8 | 80.8 | 4.7 |
| 2 | 463 (90%) | 443 | 84.4 | 77.8 | 9.7 |
| 2 | 360 (70%) | 264 | 141.8 | 62.2 | 29.8 |
| 2 | 257 (50%) | 266 | 140.4 | 58.8 | 49.9 |
| 2 | 154 (30%) | 219 | 170.9 | 58.8 | 69.9 |
| 2 | 51 (10%) | 212 | 176.3 | 59.1 | 90.0 |
| 4 | max | 39025 | 1.0 | 0.0 | 0.0 |
| 4 | 489 (95%) | 922 | 42.3 | 78.6 | 4.7 |
| 4 | 463 (90%) | 701 | 55.7 | 75.2 | 9.7 |
| 4 | 360 (70%) | 440 | 88.8 | 61.6 | 29.8 |
| 4 | 257 (50%) | 400 | 97.5 | 59.3 | 49.8 |
| 4 | 154 (30%) | 363 | 107.4 | 59.9 | 69.8 |
| 4 | 51 (10%) | 370 | 105.6 | 60.4 | 89.9 |
| 8 | max | 25949 | 1.0 | 0.0 | 0.0 |
| 8 | 489 (95%) | 1056 | 24.6 | 75.1 | 4.6 |
| 8 | 463 (90%) | 784 | 33.1 | 73.3 | 9.7 |
| 8 | 360 (70%) | 498 | 52.1 | 61.9 | 29.7 |
| 8 | 257 (50%) | 417 | 62.2 | 60.1 | 49.7 |
| 8 | 154 (30%) | 425 | 61.1 | 59.1 | 69.7 |
| 8 | 51 (10%) | 432 | 60.0 | 59.7 | 89.7 |

## Table 2: zswap operations, ratios, and memory savings

Zstd, tracer on. At `max`, STREAM did no zswap work and the tracer overhead shows how much the
unrestricted runtimes varied.

| Threads | DRAM limit (MiB) | Compressions/s | Decompressions/s | Compression ratio | Decompression ratio | Zswap memory savings (MiB) | Tracer overhead (%) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | max | 0 | 0 | - | - | 0.0 | -7.2 |
| 1 | 489 (95%) | 26965 | 26788 | 159.4 | 159.4 | 25.9 | +6.9 |
| 1 | 463 (90%) | 28141 | 27920 | 158.9 | 158.9 | 51.9 | +7.4 |
| 1 | 360 (70%) | 29620 | 29265 | 159.0 | 159.0 | 155.3 | +8.9 |
| 1 | 257 (50%) | 29374 | 28840 | 159.2 | 159.1 | 258.2 | +2.8 |
| 1 | 154 (30%) | 29930 | 29324 | 159.0 | 158.9 | 360.8 | +7.4 |
| 1 | 51 (10%) | 29757 | 28986 | 159.0 | 158.9 | 464.3 | +8.5 |
| 2 | max | 0 | 0 | - | - | 0.0 | -0.8 |
| 2 | 489 (95%) | 31817 | 31610 | 158.7 | 158.7 | 25.9 | +17.7 |
| 2 | 463 (90%) | 33083 | 32771 | 159.6 | 159.6 | 52.3 | +9.6 |
| 2 | 360 (70%) | 46274 | 45708 | 159.1 | 159.0 | 154.9 | +3.7 |
| 2 | 257 (50%) | 50278 | 49333 | 159.2 | 159.1 | 257.9 | +12.2 |
| 2 | 154 (30%) | 52673 | 51611 | 159.1 | 159.0 | 360.6 | +8.8 |
| 2 | 51 (10%) | 53507 | 52124 | 159.2 | 159.1 | 463.9 | +8.2 |
| 4 | max | 0 | 0 | - | - | 0.0 | -0.2 |
| 4 | 489 (95%) | 46433 | 46086 | 159.4 | 159.4 | 26.0 | +1.2 |
| 4 | 463 (90%) | 48024 | 47519 | 159.0 | 159.0 | 51.8 | +0.3 |
| 4 | 360 (70%) | 77757 | 76799 | 159.0 | 159.0 | 155.4 | +7.6 |
| 4 | 257 (50%) | 89845 | 88232 | 159.3 | 159.2 | 258.1 | +5.4 |
| 4 | 154 (30%) | 90935 | 89097 | 159.2 | 159.1 | 361.1 | +7.4 |
| 4 | 51 (10%) | 91148 | 88792 | 159.2 | 159.0 | 464.3 | +9.4 |
| 8 | max | 0 | 0 | - | - | 0.0 | -4.7 |
| 8 | 489 (95%) | 46239 | 45833 | 159.2 | 159.2 | 26.9 | +0.2 |
| 8 | 463 (90%) | 53208 | 52580 | 159.3 | 159.2 | 53.2 | +2.8 |
| 8 | 360 (70%) | 73860 | 72833 | 159.0 | 159.0 | 156.5 | +13.0 |
| 8 | 257 (50%) | 83243 | 81781 | 159.1 | 159.0 | 259.7 | +11.2 |
| 8 | 154 (30%) | 91768 | 89810 | 159.0 | 158.9 | 362.1 | +21.9 |
| 8 | 51 (10%) | 88269 | 85984 | 159.1 | 159.0 | 465.7 | +18.7 |

The trace check compares the tracer's successful page counts with `zswpout`, `zswpin`, and
`zswpwb` from the kernel. At 8 threads, one trace at 257 MiB and one at 154 MiB failed this check.
Those two rows use the two valid traces. The tracer overhead uses two pairs in those rows and in
three others, where a pair crossed a reboot (1 thread at 154 MiB, 2 threads at 489 and 360 MiB).

## Table 3: compression and decompression latency

Zstd, tracer on, same runs as Table 2. The raw JSONs contain the full histograms.

| Threads | DRAM limit (MiB) | Compression latency: mean / P50 / P95 / P99 (µs) | Decompression latency: mean / P50 / P95 / P99 (µs) | Time in zswap (% of added time) |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 489 (95%) | 12.6 / 11.8 / 13.8 / 25.6 | 9.4 / 8.7 / 9.7 / 19.5 | 60.4 |
| 1 | 463 (90%) | 12.5 / 11.8 / 12.8 / 21.5 | 9.4 / 8.7 / 9.7 / 17.4 | 62.1 |
| 1 | 360 (70%) | 12.4 / 11.8 / 12.8 / 21.5 | 9.3 / 8.7 / 9.7 / 17.4 | 64.4 |
| 1 | 257 (50%) | 12.7 / 11.8 / 13.8 / 27.6 | 9.5 / 8.7 / 9.7 / 21.5 | 65.0 |
| 1 | 154 (30%) | 12.5 / 11.8 / 13.8 / 23.6 | 9.4 / 8.7 / 9.7 / 17.4 | 65.4 |
| 1 | 51 (10%) | 12.7 / 11.8 / 13.8 / 25.6 | 9.5 / 8.7 / 10.8 / 19.5 | 65.6 |
| 2 | 489 (95%) | 13.4 / 11.8 / 17.4 / 27.6 | 9.9 / 8.7 / 12.8 / 21.5 | 39.1 |
| 2 | 463 (90%) | 13.8 / 11.8 / 17.4 / 43.0 | 10.0 / 8.7 / 12.8 / 31.7 | 38.1 |
| 2 | 360 (70%) | 13.7 / 12.8 / 17.4 / 27.6 | 10.0 / 8.7 / 12.8 / 21.5 | 55.1 |
| 2 | 257 (50%) | 13.5 / 11.8 / 15.9 / 31.7 | 9.8 / 8.7 / 12.8 / 23.6 | 58.5 |
| 2 | 154 (30%) | 13.4 / 12.8 / 17.4 / 23.6 | 9.8 / 8.7 / 12.8 / 19.5 | 60.9 |
| 2 | 51 (10%) | 13.4 / 12.8 / 15.9 / 25.6 | 9.7 / 8.7 / 11.8 / 19.5 | 61.3 |
| 4 | 489 (95%) | 14.0 / 12.8 / 17.4 / 29.7 | 10.1 / 8.7 / 12.8 / 21.5 | 28.7 |
| 4 | 463 (90%) | 14.0 / 12.8 / 17.4 / 27.6 | 10.1 / 8.7 / 12.8 / 21.5 | 29.8 |
| 4 | 360 (70%) | 14.5 / 12.8 / 19.5 / 43.0 | 10.3 / 8.7 / 13.8 / 23.6 | 48.3 |
| 4 | 257 (50%) | 14.6 / 12.8 / 19.5 / 38.9 | 10.0 / 8.7 / 12.8 / 19.5 | 54.7 |
| 4 | 154 (30%) | 14.5 / 13.8 / 19.5 / 27.6 | 10.0 / 8.7 / 12.8 / 19.5 | 56.3 |
| 4 | 51 (10%) | 14.5 / 13.8 / 19.5 / 29.7 | 10.0 / 8.7 / 12.8 / 21.5 | 55.5 |
| 8 | 489 (95%) | 18.5 / 12.8 / 63.5 / 102.4 | 13.2 / 9.7 / 43.0 / 69.6 | 18.8 |
| 8 | 463 (90%) | 19.0 / 12.8 / 63.5 / 102.4 | 13.6 / 9.7 / 43.0 / 69.6 | 22.1 |
| 8 | 360 (70%) | 20.8 / 13.8 / 69.6 / 102.4 | 14.6 / 9.7 / 47.1 / 69.6 | 32.8 |
| 8 | 257 (50%) | 20.7 / 13.3 / 66.6 / 102.4 | 14.5 / 9.7 / 45.1 / 69.6 | 36.8 |
| 8 | 154 (30%) | 20.7 / 14.3 / 58.4 / 94.2 | 14.5 / 10.2 / 39.4 / 64.5 | 40.4 |
| 8 | 51 (10%) | 21.4 / 13.8 / 69.6 / 94.2 | 14.9 / 9.7 / 47.1 / 69.6 | 40.2 |

A task of the STREAM cgroup made every timed call in all 70 valid traces at finite limits. STREAM
reclaims its own pages when it crosses `memory.high`, and `memory.zswap.writeback=0` rules out
writeback. These runs contain no background kernel work.

## Table 4: disk swap instead of zswap

Zswap off, tracer off, swapping to the VM's swap file. Same thread counts and DRAM limits. The
slowdown baseline is the unrestricted disk run. The DRAM savings are the same as in Table 1 to
within 0.1 points, because the limits are the same.

| Threads | DRAM limit (MiB) | Performance (MiB/s) | Slowdown (×) | PSI (%) | Runtime vs Zstd (%) |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | max | 26816 | 1.0 | 0.0 | -2.6 |
| 1 | 489 (95%) | 385 | 69.7 | 54.9 | +18.3 |
| 1 | 463 (90%) | 240 | 111.7 | 49.1 | +15.6 |
| 1 | 360 (70%) | 133 | 201.8 | 10.4 | +22.3 |
| 1 | 257 (50%) | 123 | 217.5 | 5.4 | +19.4 |
| 1 | 154 (30%) | 94 | 284.0 | 4.7 | +28.6 |
| 1 | 51 (10%) | 96 | 279.9 | 4.0 | +26.2 |
| 2 | max | 33938 | 1.0 | 0.0 | +10.1 |
| 2 | 489 (95%) | 451 | 75.3 | 59.2 | +45.9 |
| 2 | 463 (90%) | 321 | 105.8 | 52.0 | +38.1 |
| 2 | 360 (70%) | 199 | 170.3 | 16.2 | +32.3 |
| 2 | 257 (50%) | 186 | 182.9 | 10.2 | +43.4 |
| 2 | 154 (30%) | 161 | 211.2 | 9.8 | +36.1 |
| 2 | 51 (10%) | 155 | 219.6 | 9.1 | +37.2 |
| 4 | max | 30755 | 1.0 | 0.0 | +26.9 |
| 4 | 489 (95%) | 606 | 50.7 | 60.9 | +52.1 |
| 4 | 463 (90%) | 453 | 67.9 | 53.6 | +54.8 |
| 4 | 360 (70%) | 370 | 83.2 | 22.1 | +18.9 |
| 4 | 257 (50%) | 340 | 90.4 | 15.3 | +17.7 |
| 4 | 154 (30%) | 303 | 101.6 | 16.0 | +20.0 |
| 4 | 51 (10%) | 299 | 103.0 | 16.0 | +23.8 |
| 8 | max | 31765 | 1.0 | 0.0 | -18.3 |
| 8 | 489 (95%) | 886 | 35.9 | 64.7 | +19.2 |
| 8 | 463 (90%) | 742 | 42.8 | 57.9 | +5.7 |
| 8 | 360 (70%) | 487 | 65.2 | 22.9 | +2.1 |
| 8 | 257 (50%) | 435 | 73.0 | 16.0 | -4.1 |
| 8 | 154 (30%) | 375 | 84.6 | 15.9 | +13.2 |
| 8 | 51 (10%) | 375 | 84.7 | 16.1 | +15.4 |

## Observations

- With Zstd, 8 threads gave the highest performance at all six finite limits, for example 432
  against 121 MiB/s at 51 MiB. At `max`, the 4- and 8-thread ranges overlapped.
- The slowdown was large at every limit: from 57.4 to 215.8 at 1 thread and from 24.6 to 62.2 at
  8 threads. STREAM reads and writes all of its memory in every round, so no page stays unused.
- The slowdown stopped growing below 154 MiB. At 1 thread it was 214.9 at 154 MiB and 215.8 at
  51 MiB, while the DRAM savings went from 69.9% to 90.0%.
- PSI fell as the limit tightened, from 81.2% at 489 MiB to 56.5% at 51 MiB at 1 thread,
  while the slowdown grew. PSI alone does not rank these settings by slowdown.
- The compression and decompression ratios were about 159 at every setting. The zswap memory
  savings followed the limit: 25.9 MiB at 489 MiB and 464.3 MiB at 51 MiB at 1 thread.
- At 51 MiB, decompressions rose from 28986 per second at 1 thread to 85984 at 8 threads. The mean
  compression latency rose from 12.7 to 21.4 µs, and its P95 from 13.8 to 69.6 µs.
- Zswap latency explains part of the slowdown. At 1 thread, the time in zswap was 60-66% of the
  added time at every limit. It fell with more threads, to 19-40% at 8 threads.
- The tracer overhead was between 0.2% and 21.9% at finite limits, with three pairs or fewer per
  setting.
- The unrestricted runs lasted 0.44-0.66 s and varied. At 8 threads with tracing off, their
  performance ran from 24770 to 37457 MiB/s. Every slowdown divides by this baseline, so the
  slowdowns are approximate. The smallest one was 24.6, which is far above that variation.
- Disk swap took longer than Zstd at 23 of the 24 finite settings. The one reversal, at 8 threads
  and 257 MiB, had overlapping runtime ranges. At 1 thread and 51 MiB the slowdown was 279.9 with
  disk against 215.8 with Zstd, while PSI was 4.0% against 56.5%.

## Reproduce

Run these commands from the repository root. New runs go to `runs/stream`, which Git ignores. `main`
resumes the JSON for that thread count. Move the corresponding JSON aside before starting a fresh sweep.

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

Regenerate [summary.txt](summary.txt) with
`RESULTS_DIR=results/stream/old/first-runs ./workloads/stream/run_stream.sh summary`.
