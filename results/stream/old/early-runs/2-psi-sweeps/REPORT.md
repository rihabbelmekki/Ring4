# STREAM results

## 1. Objective

Measure the impact of memory pressure, zswap, and thread count on the original STREAM benchmark, and relate per-kernel throughput to PSI, swap activity, and memory usage.

## 2. Setup

The experiments use the original McCalpin STREAM source in [stream.c](../../../../../workloads/stream/stream.c), with the original initialization, scale factor, kernels, validation, and timing rules.

Configuration:

- 8-vCPU VM.
- Linux 7.1 kernel.
- 22,369,621 doubles per array (approximately 512 MiB across all three arrays).
- Separate cgroup per trial.
- 64 MiB zswap budget per cgroup.
- Zstd for the main evaluation.

STREAM reports the best rate in decimal MB/s for each kernel, excluding the first iteration from its timing statistics.

Cgroup measurements cover the entire STREAM process, including initialization and validation.

The compressor and zswap on/off comparisons are separate experiments.

## 3. Pressure calibration

We used two threads, Zstd, and ten iterations to find where memory pressure
starts. The table shows the repeated calibration, with three trials per
threshold. Values are medians. For timeouts, PSI and page counts cover
the observed part of the run. [Calibration data](stream-calibration-complete.json)

| MemoryHigh | Result | PSI some (%) | Zswap-in / out (pages) | Best Triad rate (MB/s) |
| --- | --- | ---: | ---: | ---: |
| Unrestricted | completed | 1.0 | 0 / 0 | 45,684 |
| 516 MiB | timeout | 77.0 | 180,578 / 182,918 | — |
| 517 MiB | timeout | 74.6 | 139,847 / 142,119 | — |
| 518 MiB | completed | 49.5 | 44,482 / 46,223 | 45,425 |
| 520 MiB | completed | 13.6 | 55 / 1,099 | 47,060 |
| 524 MiB | completed | 0.7 | 0 / 0 | 46,370 |
| 528 MiB | completed | 0.3 | 0 / 0 | 46,872 |
| 540 MiB | completed | 0.0 | 0 / 0 | 45,672 |

520 MiB gave moderate stalls and used zswap in all three trials. At
524 MiB and above, there was no zswap activity. The unrestricted trials
had PSI of 0.2%, 1.0%, and 42.9%. We retained all three readings.

## 4. Full-length reference and mild pressure

Establish unrestricted STREAM performance and measure the impact of mild memory pressure over a longer execution.

Two threads and 30 STREAM iterations were used, with the mild pressure threshold selected during calibration.

Medians of three validated runs per setting. [Raw results](stream-full-length.json)

| Threads | MemoryHigh | Copy (MB/s) | Scale (MB/s) | Add (MB/s) | Triad (MB/s) | PSI some (%) | Process time (s) |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 2 | Unrestricted | 55,268 | 43,700 | 47,310 | 46,183 | 0.0 | 1.495 |
| 2 | 520 MiB | 55,559 | 44,512 | 47,705 | 47,119 | 6.4 | 1.685 |

At 520 MiB, the process took 1.685 s compared to 1.495 s without a threshold (about 13% longer), while the best kernel rates remained close to the unrestricted values.

PSI and process time cover the entire execution, whereas the best kernel rate only reflects the fastest measured iteration.

## 5. Matched pressure comparison

Compare unrestricted, mild pressure at 520 MiB, and high pressure at
517 MiB.

Configuration: 1, 2, 4, and 8 threads, with ten iterations per trial. Slowdown is calculated relative to each kernel's unrestricted median at the same thread count.

Medians use completed, validated runs. The last column gives the
number that finished out of three. [Main matrix](stream-solo.json) · [517 MiB sweep results](stream-psi-focused.json.gz)

| Threads | MemoryHigh | Copy (MB/s) | Scale (MB/s) | Add (MB/s) | Triad (MB/s) | PSI some (%) | Process time (s) | Finished |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | Unrestricted | 36,827 | 28,474 | 32,307 | 31,166 | 1.0 | 0.951 | 3/3 |
| 1 | 520 MiB | 36,363 | 28,725 | 32,385 | 31,623 | 9.9 | 1.129 | 3/3 |
| 1 | 517 MiB | 36,601 | 28,438 | 33,024 | 32,432 | 18.5 | 1.218 | 2/3 |
| 2 | Unrestricted | 53,731 | 43,776 | 46,856 | 46,211 | 0.3 | 0.648 | 3/3 |
| 2 | 520 MiB | 55,510 | 43,368 | 47,558 | 47,102 | 12.6 | 0.763 | 3/3 |
| 2 | 517 MiB | 55,130 | 41,532 | 45,931 | 45,182 | 33.8 | 1.914 | 2/3 |
| 4 | Unrestricted | 64,247 | 43,070 | 48,824 | 48,626 | 0.0 | 0.516 | 3/3 |
| 4 | 520 MiB | 64,212 | 43,311 | 48,815 | 48,285 | 15.8 | 0.675 | 3/3 |
| 4 | 517 MiB | 61,401 | 42,302 | 47,961 | 48,599 | 71.4 | 8.444 | 1/3 |
| 8 | Unrestricted | 61,341 | 41,258 | 46,302 | 46,494 | 0.0 | 0.620 | 3/3 |
| 8 | 520 MiB | 62,366 | 41,633 | 46,482 | 47,024 | 13.5 | 0.756 | 3/3 |
| 8 | 517 MiB | 20,543 | 2,782 | 3,527 | 2,560 | 66.0 | 12.209 | 3/3 |

![Median best Triad rate and memory stall time for eight-thread STREAM.](solo-throughput.svg)

*Figure 1. Medians of three eight-thread trials per setting.*

Whole-process PSI and time include setup and validation. Each best
kernel rate comes from its fastest measured iteration.

### High pressure at eight threads

At 517 MiB, all three eight-thread Zstd runs completed with PSI between
64.3% and 66.9%. This gives a mild-versus-high comparison at a fixed thread
count. Both batches used the same VM, working set, zswap budget, and
iteration count with the tracer off. Values below are medians of three
validated runs. [Main matrix](stream-solo.json) · [Sweep](stream-psi-focused.json.gz)

| MemoryHigh | PSI some (%) | Process time (s) | Best Triad rate (MB/s) | Zswap-in / out (pages) |
| --- | ---: | ---: | ---: | ---: |
| Unrestricted | 0.0 | 0.620 | 46,494 | 0 / 0 |
| 520 MiB | 13.5 | 0.756 | 47,024 | 27 / 1,165 |
| 517 MiB | 66.0 | 12.209 | 2,560 | 133,165 / 135,342 |

At 517 MiB, eight-thread STREAM took 16.1 times as long as at 520 MiB,
and the median best Triad rate fell by about 95%.

## 6. Zswap latency

Both histograms matched all three eight-thread STREAM cgroups at each
pressure threshold. The table pools their events. The tracer covered the
whole cgroup lifetime, including setup and validation.
[Mild traced results](stream-solo-traced.json) · [Mild trace](stream-trace.txt) ·
[High-pressure trace](stream-high-trace.txt) ·
[High-pressure trial results](stream-high-traced.json)

| MemoryHigh | Operation | Events | Median bin (µs) | 95th percentile bin (µs) |
| --- | --- | ---: | ---: | ---: |
| 520 MiB | Compression | 3,465 | 33–66 | 66–131 |
| 520 MiB | Swap-in decompression | 3,197 | 33–66 | 33–66 |
| 517 MiB | Compression | 323,926 | 16–33 | 33–66 |
| 517 MiB | Swap-in decompression | 322,007 | 16–33 | 33–66 |

At 517 MiB the trace recorded roughly 93 times as many compression events
and 101 times as many swap-in decompressions per batch. The median latency
bins were lower, so slower individual operations do not explain the
slowdown. The system performed far more operations over a longer run.
At 517 MiB, 2,142 compression events ran outside the owning cgroup.
Neither threshold recorded writeback decompressions for these cgroups.

## 7. Zswap on and off

We compared three validated eight-thread trials per setting, with the same
working set, thresholds, and iteration count. The tracer was off and the swap
file stayed active. Values are medians. Measured PSI can change when zswap is
turned off even though `MemoryHigh` stays fixed.
[Zswap-off results](stream-zswap-off-8t.json)

| MemoryHigh | Zswap | Copy (MB/s) | Scale (MB/s) | Add (MB/s) | Triad (MB/s) | PSI some (%) | Process time (s) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 520 MiB | On (Zstd) | 62,366 | 41,633 | 46,482 | 47,024 | 13.5 | 0.756 |
| 520 MiB | Off | 61,816 | 42,281 | 47,210 | 47,439 | 14.6 | 0.718 |
| 517 MiB | On (Zstd) | 20,543 | 2,782 | 3,527 | 2,560 | 66.0 | 12.209 |
| 517 MiB | Off | 61,401 | 42,317 | 46,819 | 47,294 | 10.7 | 0.784 |

![Median best Triad rate with zswap on and off at 520 and 517 MiB.](zswap-on-off-throughput.svg)

*Figure 2. Medians of three eight-thread trials per setting.*

At 520 MiB, both settings gave similar rates and process times. At 517 MiB,
turning zswap off reduced median process time from 12.209 s to 0.784 s and
raised the median best Triad rate from 2,560 to 47,294 MB/s. Median PSI fell
from 66.0% to 10.7%.

At 517 MiB, the Zstd runs recorded a median of 133,165 zswap-ins and 135,342
zswap-outs per run. With zswap off, the medians were 71 pages read from swap
and 2,211 written. The large change in page movement accompanied the
slowdown. This comparison measures the effect on STREAM under this budget.
It cannot establish the relative cost of a single disk read and a single
zswap read.

## 8. Compressor comparison

All three compressors completed three repeats at both 520 and 517 MiB
with eight threads. The table gives the median for each setting.
[Sweep results](stream-psi-focused.json.gz)

| MemoryHigh | Compressor | Copy (MB/s) | Scale (MB/s) | Add (MB/s) | Triad (MB/s) | PSI some (%) | Process time (s) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 520 MiB | Zstd | 62,366 | 41,633 | 46,482 | 47,024 | 13.5 | 0.756 |
| 520 MiB | LZ4 | 62,891 | 42,523 | 47,974 | 47,896 | 5.4 | 0.635 |
| 520 MiB | LZO | 62,485 | 42,573 | 47,633 | 47,764 | 5.1 | 0.603 |
| 517 MiB | Zstd | 20,543 | 2,782 | 3,527 | 2,560 | 66.0 | 12.209 |
| 517 MiB | LZ4 | 18,717 | 3,002 | 4,854 | 3,451 | 55.0 | 7.359 |
| 517 MiB | LZO | 20,757 | 3,546 | 3,970 | 4,618 | 53.3 | 7.164 |

At 517 MiB, the best Triad rates dropped sharply with all three
compressors. Whole-process time and PSI show how much each run was
affected by memory pressure. Each compressor ran in its own block, so
compressor choice and run order were not varied independently. Per-page
latency was traced with Zstd only.

## 9. Thread count and tracer overhead

Measure the impact of thread count on STREAM performance and check whether the tracer itself affects the benchmark results.

### Thread count

Four threads gave the highest best Triad rate without a threshold and at
520 MiB.

For example, without a memory threshold, the median best Triad rate was 48,626 MB/s with four threads and 46,494 MB/s with eight threads.

### Tracer overhead

The table shows the percentage change in median best Triad rate when tracing is enabled. Negative values indicate lower throughput with tracing.

| Threads | Unrestricted | 520 MiB |
| ---: | ---: | ---: |
| 1 | -0.9% | -1.1% |
| 2 | -0.1% | -3.3% |
| 4 | -3.9% | +0.3% |
| 8 | +1.6% | +0.6% |

The change crossed zero across the tested settings. At 517 MiB and eight
threads, the median whole-process time was 11.070 s with tracing and 12.209 s
without it. Best Triad rates were 3,363 and 2,560 MB/s, respectively. With
three repeats in each batch, these differences are a rough overhead check.

### Compression and RAM savings

Estimate how much physical RAM is saved by zswap compression for the budget-allocation experiments.

For each untraced Zstd trial, the sample containing the highest original byte count in zswap was used.

- Compression ratio = original bytes / compressed bytes.
- Estimated RAM saved = original bytes − compressed bytes.

Both calculations use values from the same sample.

The table covers the completed eight-thread Zstd runs.

| MemoryHigh | Median original / compressed | Median estimated RAM saved (MiB) |
| --- | ---: | ---: |
| 520 MiB | 3.73× | 3.33 |
| 517 MiB | 4.82× | 7.47 |

These estimates only cover pages stored in zswap at the sampled point. They do not measure DRAM saved by a budget controller at a fixed slowdown target.

## 10. Memory pressure sweep

Identify the memory thresholds at which significant stalls begin, and how these thresholds vary with the thread count and compressor.

Configuration:

- MemoryHigh: 516, 517, 518, 519, 520, 524, and 540 MiB.
- All combinations of compressor and thread count.
- Three repeats per setting.
- 15-second process time limit.

Of the 252 trial records, 237 completed and 15 timed out. The total includes 24 matching Zstd trials reused from the main matrix.

Timeouts:

- Zstd: 14 timeouts, all at 516 or 517 MiB.
- LZO: one timeout with one thread at 516 MiB.

![MemoryHigh versus memory PSI for 1, 2, 4, and 8 threads with Zstd, LZ4, and LZO.](memory-high-psi.svg)

*Figure 3. Median PSI of completed trials. Points are omitted when no trial finished. A setting with one or two completions uses only those trials.*

Median PSI across groups with completed trials:

- 516 MiB: 55.1–68.6%.
- 518 MiB: 7.4–49.5%.
- 524 and 540 MiB: all medians below 0.5%.

The largest drop in memory stalls occurred around 517–519 MiB, depending on the thread count and compressor.

## 11. Main takeaways

- **Memory pressure:** at eight threads, lowering the threshold from 520 to 517 MiB raised median PSI from 13.5% to 66.0% and made the process take 16 times as long.
- **Zswap latency:** at 517 MiB the trace recorded roughly 100 times as many zswap operations per batch as at 520 MiB, while the median latency bins moved lower.
- **Pressure sweep:** memory stalls increased sharply near the working-set size, with timeouts at the lowest memory thresholds.
- **Zswap on and off:** at 517 MiB with eight threads, turning zswap off reduced median process time from 12.209 s to 0.784 s. At 520 MiB, the difference was small.
- **Compressors:** the best-performing compressor depends on the thread count and memory threshold.

