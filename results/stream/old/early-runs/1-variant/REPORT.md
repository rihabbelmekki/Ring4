# STREAM results

All measurements in this report were collected with the [Ring4 STREAM variant](stream-variant.c). The [original STREAM source](../../../../../workloads/stream/stream.c) is available separately. This report contains measurements of the variant only.

## 1. Objective

Evaluate STREAM's performance under different levels of memory pressure, the impact of zswap, and the amount of RAM saved through compression. STREAM runs alone for these experiments, without memcached or PageRank.

Measured metrics:

- **Throughput (MiB/s):** logical amount of data read and written by STREAM per second.
- **Memory PSI:** time spent stalled due to memory pressure. PSI `some` measures the time during which at least one task is stalled on memory.
- **Zswap-in/out:** number of pages retrieved from/stored in zswap.
- **Compression/decompression latency:** measured using the project's existing bpftrace tracer (`zswaplat.bt`).
- **Compression ratio and estimated RAM savings.**

## 2. Setup

- VM architecture: x86-64.
- Kernel: Linux `7.1.0-ring4-02`.
- Memory PSI enabled.
- Zswap enabled with Zstd and a swap file by default.
- Two OpenMP threads by default.
- Three arrays of doubles totalling 536,870,904 bytes (512 MiB).

The arrays are initialized with a repeating, nonzero pattern to keep the data compressible across iterations. Each iteration executes Copy, Scale, Add, and Triad.

Throughput is calculated as the total logical data transferred by the four kernels divided by the elapsed wall-clock time.

Memory pressure is controlled through the systemd service's `MemoryHigh` setting, which triggers memory reclaim and throttling rather than imposing a hard memory limit.

The runner reads the cgroup counters before releasing STREAM's `READY` gate and after STREAM exits, so the counter differences exclude initialization and warmup.

PSI is calculated as the change in the `some` stall total divided by STREAM's elapsed time. The `full` total increased by essentially the same amount in the short trials.

`memory.current` includes STREAM's arrays, the runner, compressed zswap memory, and other memory charges in the cgroup.

## 3. Full-length reference and mild pressure

Establish unrestricted STREAM throughput and measure the impact of mild memory pressure over a sustained execution.

Each run uses 3 warmup iterations and 30 measured iterations.

| Condition | Throughput per run (MiB/s) | Median (MiB/s) | PSI stall time (ms/run) | Zswap-in/out (pages/run) |
| --- | ---: | ---: | ---: | ---: |
| Unrestricted | 43,766 / 44,015 / 44,215 | 44,015 | 0 | 0 / 0 |
| 518 MiB | 43,671 / 43,222 / 43,750 | 43,671 | 0.66–5.07 | 52–70 / 133–255 |

At 518 MiB, median throughput decreased by 0.8%. All three runs recorded zswap activity, but the throughput difference was small compared to run-to-run variation.

Sampled peak cgroup memory:

- Unrestricted: 522.2–522.6 MiB.
- 518 MiB: 518.0–518.2 MiB.

An earlier set of three runs on the same kernel gave 41,021, 41,993, and 43,111 MiB/s, with no stalls or zswap activity. These runs were kept separate because they used a shared cgroup with a peak memory charge of around 806–808 MiB.

The initial baseline before rebuilding the kernel had a median throughput of 43,927 MiB/s, with zswap disabled and PSI unavailable.

## 4. Pressure calibration

Identify two memory thresholds that produce mild and strong memory pressure while allowing STREAM to finish.

Although the arrays occupy 512 MiB, unrestricted short trials showed around 520 MiB of total cgroup memory usage. Thresholds above 512 MiB can therefore still introduce memory pressure.

Preliminary tests used 0 warmup iterations and 1 measured iteration.

| Threshold (MiB) | Throughput (MiB/s) | Elapsed (s) | PSI stalled (%) | Zswap-in/out (pages) |
| ---: | ---: | ---: | ---: | ---: |
| 480 | Killed | — | — | — |
| 510 | 231 | 7.388 | 79.0 | 119,500 / 119,451 |
| 516 | 257 | 6.648 | 76.5 | 95,442 / 95,398 |
| 518 | 29,354 | 0.058 | 0.0 | 59 / 0 |
| 520 | 30,102 | 0.057 | 0.0 | 2 / 0 |

The 480 MiB run was killed by `systemd-oomd`. At 520 MiB, there was almost no swap activity during measurement, while the 510 MiB run experienced significant stalls and finished close to the time limit.

Selected thresholds:

- **518 MiB (mild pressure):** some swapping, relatively high throughput.
- **516 MiB (strong pressure):** heavy swapping, high PSI, and a large drop in throughput.

Both thresholds allowed STREAM to finish during calibration.

## 5. Matched pressure comparison

Compare unrestricted, mild, and strong memory pressure under identical conditions to measure STREAM's sensitivity to its memory budget.

All 9 trials used 0 warmup iterations, 1 measured iteration, and a 10-second service time limit. The project's bpftrace tracer ran throughout the batch to collect zswap latency measurements.

These results should be compared within this batch, since the full-length experiments use different warmup and iteration counts.

| Condition | Throughput per run (MiB/s) | Median (MiB/s) | PSI stalled (%) | Zswap-in/out (pages/run) | Sampled peak (MiB) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Unrestricted | 36,459 / 36,749 / 39,762 | 36,749 | 0 | 0 / 0 | 520.3–520.5 |
| 518 MiB | 29,724 / 32,047 / 28,995 | 29,724 | 0–7.1 | 52–72 / 0–121 | 517.9–518.0 |
| 516 MiB | 230 / 222 / 227 | 227 | 81.1–81.6 | 111,407–124,416 / 111,326–124,465 | 516.4 |

![STREAM throughput and memory stall time by pressure level.](solo-throughput.svg)

*Figure 1. Median of three trials per pressure level. Left: STREAM throughput. Right: percentage of the timed execution stalled on memory (PSI some).*

**At 518 MiB:** median throughput decreased by 19%. One run recorded 60 zswap-ins but no stalls or zswap-outs. All three mild-pressure trials already had pages stored in zswap before the timed execution.

**At 516 MiB:** median throughput decreased by 99.4%, with around 81% of the execution stalled on memory.

Per-kernel throughput under strong pressure:

- Scale, Add, and Triad: below 300 MiB/s in all three trials.
- Copy: 3,244–7,044 MiB/s.

Copy may start with more of its required pages already resident in memory, while the following kernels encounter repeated eviction and reload. The cgroup counters cover the entire iteration, so swap activity cannot be attributed to individual kernels.

## 6. Zswap latency

Measure compression/decompression latency and event counts to determine whether the slowdown under strong pressure comes from slower individual operations or more frequent swapping.

Measurements were collected using `tracer/bpftrace/zswaplat.bt`. The tracer records latency histograms for zswap-related kernel functions.

Self-compression and swap-in decompression were recorded for all six pressure-trial cgroups. Unrestricted trials had no matching latency histograms or zswap counter changes. No completed trial recorded zswap writeback.

The tracer covers initialization, execution, and cleanup, while throughput and cgroup counter differences cover the shorter timed execution.

| Condition | Most frequent compression bin | Most frequent swap-in decompression bin | Pages compressed per trial, whole trace |
| --- | ---: | ---: | ---: |
| 518 MiB | 33–66 µs | 33–66 µs | 991–1,178 |
| 516 MiB | 33–66 µs | 16–33 µs | 113,071–126,099 |

The most frequent compression latency bin remained unchanged, but the number of compression events increased by roughly two orders of magnitude. This suggests that the slowdown is more closely related to repeated reclaim and swap-in than to individual compression operations becoming slower.

## 7. Zswap on and off

Measure the impact of enabling zswap at a fixed `MemoryHigh` threshold.

Three on/off pairs were run at 518 MiB and three at 516 MiB, using the thresholds selected during calibration.

Configuration:

- Fresh STREAM process per trial.
- 512 MiB working set.
- 2 threads.
- 0 warmup iterations, 1 measured iteration.
- 10-second service time limit.
- Zswap-on trial first in each pair.
- Swap file active in both configurations.

All 12 trials completed.

| Threshold | Zswap | Throughput per run (MiB/s) | Median (MiB/s) | PSI stall time (ms/run) |
| --- | --- | ---: | ---: | ---: |
| 518 MiB | On | 26,799 / 27,267 / 27,410 | 27,267 | 0–2.72 |
| 518 MiB | Off | 27,903 / 28,008 / 27,637 | 27,903 | 0–0.87 |
| 516 MiB | On | 224 / 236 / 245 | 236 | 5,607–6,009 |
| 516 MiB | Off | 26,815 / 15,206 / 18,414 | 18,414 | 0.04–44.08 |

![Median STREAM throughput with zswap on and off.](zswap-on-off-throughput.svg)

*Figure 2. Median throughput of three trials with zswap enabled and disabled at each threshold.*

### At 518 MiB

Median throughput was 2.3% lower with zswap enabled. Both configurations had little memory stall time.

| Zswap | Swap activity during measurement |
| --- | --- |
| On | 57–71 zswap-ins, 0–67 zswap-outs |
| Off | 42–49 pages read from swap file, 0–89 written |

### At 516 MiB

Median throughput was 78 times higher with zswap disabled, although throughput varied between the off trials.

| Zswap | Swap activity during measurement |
| --- | --- |
| On | Around 89,000–122,000 zswap-ins and a similar number of zswap-outs per trial; no writeback |
| Off | No zswap operations; 104–1,092 pages read from swap file, 0–1,058 written |

Peak cgroup memory was around 516 MiB in both configurations.

| Metric | Zswap on | Zswap off |
| --- | ---: | ---: |
| Peak swap charge | 322–391 MiB | 5.6–11.3 MiB |

Swap charge includes pages stored in zswap and represents the amount of memory swapped at a given point in time, not cumulative swap activity.

The higher swap counts and stall times with zswap enabled are consistent with repeated reclaim and swap-in. These results measure the overall impact of enabling zswap at this threshold, not the latency of an individual disk read compared to a zswap read.

The reason for the difference in reclaim activity still needs to be investigated.

## 8. Compressor comparison

Compare Zstd, LZ4, and LZO to measure how the choice of compressor affects STREAM throughput and memory stalls.

Each compressor was tested three times per threshold, with zswap enabled. The active compressor was verified before each trial, and the order was rotated between rounds.

Configuration: fresh STREAM process, 512 MiB working set, 2 threads, 0 warmup iterations, 1 measured iteration, active swap file, and a 10-second service time limit.

All 18 trials completed. The VM was restored to Zstd after each batch.

| Threshold | Compressor | Throughput per run (MiB/s) | Median (MiB/s) | PSI stalled (%) | Zswap-in/out (pages/run) |
| --- | --- | ---: | ---: | ---: | ---: |
| 518 MiB | Zstd | 27,491 / 29,609 / 26,692 | 27,491 | 0.7–12.6 | 57–60 / 67–126 |
| 518 MiB | LZ4 | 30,020 / 30,565 / 30,228 | 30,228 | 0.1–1.2 | 65–77 / 60–132 |
| 518 MiB | LZO | 29,501 / 29,684 / 31,121 | 29,684 | 0–3.4 | 67–71 / 0–167 |
| 516 MiB | Zstd | 253 / 250 / 231 | 250 | 80.5–81.8 | 80,306–122,064 / 80,167–122,032 |
| 516 MiB | LZ4 | 651 / 644 / 637 | 644 | 81.5–83.6 | 121,005–125,478 / 120,999–125,395 |
| 516 MiB | LZO | 559 / 686 / 539 | 559 | 73.4–78.4 | 106,004–121,448 / 106,044–121,396 |

### At 518 MiB

LZ4 had the highest median throughput, around 10% higher than Zstd and 2% higher than LZO. LZO had the fastest individual run.

The timed iterations lasted only 55–64 ms, so the difference between LZ4 and LZO is small relative to run-to-run variation.

### At 516 MiB

LZ4 had a median throughput 2.6 times that of Zstd, with consistent results across the three trials. LZO had the fastest individual run, but its other two runs were slower than all three LZ4 runs.

LZ4 still recorded over 120,000 page movements in each direction per trial. Its PSI percentage was higher than Zstd's, but its total stall time was lower due to the shorter execution time.

| Compressor | Total stall time |
| --- | ---: |
| Zstd | 5.4–5.9 s |
| LZ4 | 2.1–2.2 s |

No compressor trial recorded disk swap I/O or zswap writeback during measurement.

LZ4 gave the highest median throughput at both thresholds. The earlier latency histograms were collected with Zstd only, so these results do not provide a direct per-page compression/decompression latency comparison between compressors.

## 9. Thread count and tracer overhead

Measure the impact of thread count on STREAM performance and swapping behaviour, and check whether the tracer itself affects throughput.

Configuration common to all trials:

- 512 MiB working set.
- Zstd.
- 64 MiB compressed zswap budget per cgroup (`MemoryZSwapMax`).
- 0 warmup iterations, 1 measured iteration.
- 10-second service time limit.

Two batches were run:

- **4-vCPU VM:** 1, 2, and 4 OpenMP threads, with three trials per setting with the tracer off and three with it on.
- **8-vCPU VM:** 4 and 8 OpenMP threads, with three trials per setting and the tracer off. Four threads were retested to compare both thread counts under the same CPU allocation.

For traced trials, latency histograms cover the entire workload lifetime, including events outside the timed iteration.

| VM vCPUs | Threads | MemoryHigh | Tracer off (MiB/s) | Tracer on (MiB/s) | PSI stalled, off/on (%) | Slowdown, tracer off |
| ---: | ---: | --- | ---: | ---: | ---: | ---: |
| 4 | 1 | Unrestricted | 27,056 | 28,092 | 0 / 0 | 0% |
| 4 | 1 | 518 MiB | 18,456 | 17,356 | 1.1 / 0.7 | 31.8% |
| 4 | 1 | 516 MiB | 0/3 finished | 0/3 finished | — | — |
| 4 | 2 | Unrestricted | 40,568 | 39,335 | 0 / 0 | 0% |
| 4 | 2 | 518 MiB | 28,741 | 29,093 | 1.8 / 1.1 | 29.2% |
| 4 | 2 | 516 MiB | 246 | 231 | 80.6 / 80.8 | 99.4% |
| 4 | 4 | Unrestricted | 40,565 | 42,821 | 0 / 0 | 0% |
| 4 | 4 | 518 MiB | 32,124 | 33,529 | 5.6 / 6.2 | 20.8% |
| 4 | 4 | 516 MiB | 402 | 397 | 77.8 / 77.8 | 99.0% |
| 8 | 4 | Unrestricted | 35,574 | — | 0 / — | 0% |
| 8 | 4 | 518 MiB | 32,293 | — | 1.2 / — | 9.2% |
| 8 | 4 | 516 MiB | 366 | — | 78.5 / — | 99.0% |
| 8 | 8 | Unrestricted | 33,986 | — | 0 / — | 0% |
| 8 | 8 | 518 MiB | 32,264 | — | 2.2 / — | 5.1% |
| 8 | 8 | 516 MiB | 567 | — | 75.8 / — | 98.3% |

Throughput and PSI values are medians. Slowdown is calculated relative to the unrestricted median for the same thread count and VM CPU allocation. The eight-vCPU batch has tracer-off results only.

All 18 trials on the eight-vCPU VM completed. On the four-vCPU VM, all trials completed except the single-thread runs at 516 MiB, which timed out in both trace modes.

### Impact of thread count

**4-vCPU VM (tracer off):**

Increasing from two to four threads had almost no impact without memory pressure but improved throughput at both pressure thresholds.

At 516 MiB, median zswap-ins decreased from around 117,000 with two threads to around 61,000 with four threads. The counters show fewer page reloads but do not explain why.

The single-thread configuration timed out at 516 MiB.

**8-vCPU VM (tracer off):**

At 518 MiB, four and eight threads gave almost identical median throughput.

Unrestricted eight-thread throughput ranged from 26,743 to 37,885 MiB/s, making it difficult to separate the lower median from run-to-run variation.

At 516 MiB, eight threads were faster in all three trials, with a 55% increase in median throughput. Median zswap-ins decreased from 88,084 to 59,117. Memory stalls still accounted for around three-quarters of the timed execution.

### Tracer overhead

The tracer executes additional code on entry and exit of monitored kernel functions, which may affect workload performance.

Across completed configurations, median throughput with the tracer enabled ranged from 6.3% lower to 5.6% higher than with it disabled.

No consistent tracer penalty was observed. With three repetitions per configuration, this remains a rough overhead estimate.

### One thread at 517 MiB

All six single-thread trials at 516 MiB timed out. The same configuration was retested at 517 MiB to check whether an additional 1 MiB would allow STREAM to finish.

All six trials completed.

| Tracer | Throughput per run (MiB/s) | Median (MiB/s) | PSI stalled per run (%) |
| --- | ---: | ---: | ---: |
| Off | 18,718 / 2,776 / 2,417 | 2,776 | 6.8 / 45.6 / 54.4 |
| On | 18,211 / 2,777 / 18,202 | 18,202 | 1.7 / 49.1 / 0.5 |

Two behaviours were observed:

- Three fast runs: 99–172 zswap-ins each.
- Three slow runs: 6,364–7,885 zswap-ins each.

Both behaviours occurred with and without tracing. The difference between medians mainly reflects the number of fast runs in each group rather than a clear tracer effect.

The two-thread and four-thread results at 516 MiB remain the direct strong-pressure comparison, since they use the same threshold.

### Compression and RAM savings

Estimate the physical RAM saved through zswap compression for the budget-allocation experiments.

For each completed trial, memory samples taken before releasing STREAM and during the timed execution were used. At the sample with the largest amount of original data stored in zswap, the following cgroup counters were compared:

- `memory.stat:zswapped`: original, uncompressed size of pages stored in zswap.
- `memory.stat:zswap`: physical memory charged to the cgroup for compressed storage.

```
Compression ratio = zswapped / zswap
RAM saved = zswapped - zswap
```

Ranges across the medians for different thread counts and trace modes:

| MemoryHigh | Original/compressed | Estimated RAM saved |
| --- | ---: | ---: |
| Unrestricted | — | 0 MiB |
| 518 MiB | 3.73–3.76× | 2.27–2.76 MiB |
| 517 MiB, one thread | 3.65–3.88× | 3.32–3.70 MiB |
| 516 MiB, two and four threads | 4.96–5.39× | 5.13–5.28 MiB |

These are estimates from cgroup samples. Short trials may finish between samples, and the savings only cover pages stored in zswap at a given point in time, not the entire working set or cumulative compressed data.

Controller-level DRAM savings still require a comparison at a common slowdown target.

## 10. Memory pressure sweep

Sweep `MemoryHigh` from 500 to 540 MiB to identify where memory stalls begin and how this changes with the thread count and compressor.

Configuration:

- 8-vCPU VM.
- 10 memory thresholds: 500, 510, 512, 516, 517, 518, 519, 520, 524, and 540 MiB.
- 4 thread counts: 1, 2, 4, and 8.
- 3 compressors: Zstd, LZ4, and LZO.
- 3 repeats per setting.
- STREAM running alone.
- Tracer disabled.
- 512 MiB working set.
- 64 MiB zswap budget.
- 0 warmup iterations, 1 measured iteration.
- 10-second service time limit, including setup.

For this sweep, PSI is calculated as the change in the cgroup's `some` counter divided by the elapsed time between the two counter readings.

![MemoryHigh versus memory PSI for 1, 2, 4, and 8 threads under Zstd, LZ4, and LZO.](memory-high-psi.svg)

*Figure 3. Median PSI for completed runs. One-thread Zstd points at 500–517 MiB use the completed 15-second retries. All other points use the 10-second sweep. The 500 MiB retry point has one completed run and the 512 MiB point has two.*

Of the 360 trials, 345 completed. All 15 timeouts occurred with one thread and Zstd at 500, 510, 512, 516, and 517 MiB. Partial PSI for these runs ranged from 61% to 75%.

Across completed configurations:

- At 517 MiB, median PSI ranged from 54.5% to 78.2%.
- At 518 MiB, median PSI dropped to 0–3.6%.
- At 524 and 540 MiB, all configurations had zero median PSI.


## 12. Main takeaways

- **Memory pressure:** STREAM is highly sensitive to small changes in `MemoryHigh` near its working-set size. A 2 MiB reduction caused a large throughput drop.
- **Mild pressure:** full-length throughput remained close to the unrestricted baseline.
- **Zswap latency:** the most frequent compression latency bin remained unchanged under strong pressure, but compression event counts increased significantly.
- **Zswap on/off:** little difference at 518 MiB, but considerably lower throughput with zswap enabled at 516 MiB. The difference in reclaim activity still needs investigation.
- **Compressors:** LZ4 gave the highest median throughput at both thresholds, with the largest improvement over Zstd under strong pressure.
- **Thread count:** increasing from two to four threads on the four-vCPU VM and from four to eight on the eight-vCPU VM improved throughput under strong pressure. Thresholds that work with multiple threads can cause timeouts with one thread.
- **Tracer overhead:** no consistent performance penalty observed; more repetitions are needed for a precise estimate.
- **Pressure sweep:** a sharp drop in PSI was observed between 517 and 518 MiB.
