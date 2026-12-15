# STREAM solo benchmarks

## 1. Experimental setup

STREAM ran alone on the project VM. Each trial ran Copy, Scale, Add, and Triad.

| Setting | Value |
| --- | --- |
| Benchmark | Original C/OpenMP [STREAM](../../../../../workloads/stream/stream.c) |
| Kernel and CPUs | Linux `7.1.0-ring4-02`, 8 vCPUs available |
| Array size | 22,369,621 doubles per array, 512 MiB across three arrays |
| Iterations | 10 per trial |
| Threads | 1, 2, 4, and 8 |
| Repetitions and timeout | 3 per setting, 60 s per trial |
| Pressure thresholds | `MemoryHigh` of 516, 517, 518, 520, 524, 528, and 540 MiB for the pressure tests |
| Swap | `/swap.img` active. Zstd and a 64 MiB per-cgroup budget for the zswap-enabled tests |
| Measurement | One cgroup per trial. Live memory samples every 50 ms. PSI and swap counts from cgroup counter differences |

Whole-run time covers process launch through validation. The kernel timing
columns use STREAM's average time per pass and best bandwidth. STREAM excludes
the first iteration from both statistics. Average memory is the time-weighted
average of live `memory.current` readings over the run. Peak memory comes from
`memory.peak`. Both describe the whole trial cgroup, including the runner.

## 2. Unrestricted baseline

The baseline ran with `MemoryHigh=max`, zswap off, and tracing off. Disk swap
stayed active. All 12 trials completed and passed STREAM's validation. The
tables give medians of three trials per thread count. [Baseline JSON](stream-baseline.json)

Each kernel cell shows average time in **ms** and best bandwidth in **MB/s**.

| Threads | Copy | Scale | Add | Triad | Whole run (s) |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 10.65 / 34,461 | 12.72 / 28,458 | 17.94 / 31,112 | 18.39 / 30,502 | 1.038 |
| 2 | 6.88 / 54,074 | 8.30 / 44,302 | 11.63 / 47,608 | 11.79 / 46,684 | 0.587 |
| 4 | 5.74 / 63,924 | 8.47 / 43,316 | 11.36 / 48,476 | 11.26 / 48,621 | 0.522 |
| 8 | 5.90 / 61,371 | 8.77 / 42,186 | 11.59 / 47,285 | 11.51 / 47,595 | 0.506 |

| Threads | Average memory (MiB) | Peak memory (MiB) | PSI some (%) | PSI full (%) | Disk pages in / out | Zswap pages in / out / writeback |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 438.8 | 523.6 | 0.32 | 0.32 | 0 / 0 | 0 / 0 / 0 |
| 2 | 441.8 | 523.1 | 0.12 | 0.12 | 0 / 0 | 0 / 0 / 0 |
| 4 | 459.4 | 523.6 | 0.04 | 0.04 | 0 / 0 | 0 / 0 / 0 |
| 8 | 471.4 | 523.6 | 0.00 | 0.00 | 0 / 0 | 0 / 0 / 0 |

The largest reduction in whole-run time came from moving from one to two
threads. Eight threads gave the shortest whole-run median. The best-bandwidth
medians for all four kernels were slightly lower at eight threads than at four.

The one-thread trials varied the most, taking 0.888–1.617 s. The slowest trial
also recorded one disk swap-in and 61 disk swap-outs, the only disk swap
activity in the batch. No trial recorded zswap activity.
