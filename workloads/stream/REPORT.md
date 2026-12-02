# STREAM solo benchmarks

## Experimental setup

STREAM was run alone in a VM with Linux `7.1.0-ring4-02` with 8 vCPUs. The total size of the arrays was 512 MiB. Each trial consisted of 10 iterations with a timeout of 60 s. Memory was sampled using Python from outside STREAM's cgroup. [STREAM source](stream.c)

Each combination of thread count, DRAM limit and swap/tracing configuration was tested three times. If all three runs complete, the median runtime is the middle value, which reduces the effect of an unusually fast or slow run. Running each configuration multiple times also helps identify settings where some runs time out or get killed.

Disk swap was enabled for all runs. The per-application DRAM limit was controlled using `memory.high` (the threshold at which reclaim is triggered). For the Zstd runs, the zswap budget was fixed at 64 MiB per cgroup.

| DRAM-limit sweep mode | Zswap | Tracing | Purpose and data |
| --- | --- | --- | --- |
| Untraced Zstd | On | Off | Measure performance, slowdown, and memory pressure with zswap. [JSON](../../results/stream/stream-zswap-untraced.json) |
| Traced Zstd | On | On | Measure zswap operations and estimate tracing overhead. [JSON](../../results/stream/stream-zswap-traced.json) · [Tracer log](../../results/stream/tracing/stream-zswap-traced.log) |
| Disk swap | Off | Off | Measure the effect of disabling zswap at matched settings. [JSON](../../results/stream/stream-zswap-off.json) |

### Metric definitions

- **Runtime** is measured from launch until the end of validation. **Best bandwidth** is taken from the fastest pass, excluding the first iteration. Bandwidth values are listed in the following order: Copy, Scale, Add, Triad.
- **Slowdown (%)** = `100 × (median runtime ÷ same-thread baseline median runtime - 1)`.
- **Memory PSI some / full (%)** is the percentage of the observation window during which at least one task / all non-idle tasks are stalled on memory, respectively.
- **DRAM savings (MiB)** = `same-thread baseline cgroup memory - measured cgroup memory`. The average is computed using time-weighted `memory.current`, while the peak is taken from `memory.peak`. A negative value means that more memory was used than in the baseline.
- **Tracing overhead (%)** = `100 × (traced Zstd median runtime ÷ untraced Zstd median runtime - 1)`.
- **Disk runtime change (%)** = `100 × (disk-swap median runtime ÷ untraced Zstd median runtime - 1)`.
- **Compression ratio** = `(pages compressed × 4096) ÷ compressed bytes written`. **Decompression expansion ratio** = `(pages decompressed × 4096) ÷ compressed bytes read`. Both ratios are computed using successful operations only. They can differ since only some of the compressed pages are read back.
- **Page-count ratio** = `pages compressed ÷ pages decompressed`. **Operation frequency** = `traced operation count ÷ observed runtime`.
- **Mean latency** = `total traced duration ÷ operation count`. P50 and P95 are reported as histogram bins. For counts and rates, the median across trials is used. For latencies, calls from all completed trials of a given configuration are pooled together.
- **Pool compression ratio** = `zswapped ÷ zswap`. **Pool RAM saved (MiB)** = `(zswapped - zswap) ÷ 1,048,576`. `zswapped` is the original size (in bytes) of the pages stored in the pool, while `zswap` is the amount of RAM used to store them. Both values are taken from the sample with the highest `zswapped` value.

## Unrestricted baseline

For the baseline, no DRAM limit was set and both zswap and tracing were disabled. All trials passed validation and no swap activity was recorded. The values below are medians of three trials for each thread count. [Baseline JSON](../../results/stream/stream-baseline.json)

| Threads | Copy (MB/s) | Scale (MB/s) | Add (MB/s) | Triad (MB/s) | Runtime (s) | Memory PSI some / full (%) | Cgroup memory avg / peak (MiB) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 37,770 | 28,764 | 32,750 | 32,046 | 0.905 | 0.14 / 0.14 | 433.08 / 513.25 |
| 2 | 56,498 | 44,013 | 47,879 | 46,933 | 0.571 | 0.08 / 0.08 | 432.31 / 513.49 |
| 4 | 63,190 | 42,947 | 48,128 | 47,914 | 0.555 | 0.07 / 0.07 | 448.85 / 514.24 |
| 8 | 60,386 | 39,888 | 45,355 | 46,954 | 0.639 | 0.00 / 0.00 | 450.81 / 514.49 |

With 1 thread, the runtime varied between 0.855 and 2.679 s.

## Results by DRAM limit

For each DRAM limit, results are split into three tables: untraced Zstd, traced Zstd and disk swap (expand the corresponding section). A trial is considered completed only if STREAM finishes and passes validation. Metrics are computed using completed trials only. Tracing overhead and disk runtime change are reported only when all three trials of both configurations being compared completed. A `-` indicates that the metric is not available.

<details>
<summary>DRAM limit 500 MiB</summary>

**Untraced Zstd**

| Measurement | 1 thread | 2 threads | 4 threads | 8 threads |
| --- | ---: | ---: | ---: | ---: |
| Trials completed | 0 of 3 | 1 of 3 | 3 of 3 | 3 of 3 |
| Median runtime (s) | - | 51.981 | 38.546 | 25.980 |
| Slowdown (%) | - | 9010.8 | 6847.7 | 3968.0 |
| Best bandwidth (MB/s) | - | 2,005 / 520 / 1,104 / 344 | 3,585 / 812 / 684 / 704 | 4,259 / 1,013 / 1,042 / 842 |
| PSI some / full (%) | - | 84.6 / 84.6 | 81.4 / 81.4 | 76.8 / 76.8 |
| DRAM savings avg / peak (MiB) | - | -66.45 / 12.86 | -50.04 / 13.25 | -47.60 / 12.76 |

**Traced Zstd**

| Measurement | 1 thread | 2 threads | 4 threads | 8 threads |
| --- | ---: | ---: | ---: | ---: |
| Trials completed | 0 of 3 | 2 of 3 | 3 of 3 | 3 of 3 |
| Median runtime (s) | - | 57.076 | 40.079 | 29.187 |
| Slowdown (%) | - | 9903.8 | 7123.9 | 4470.1 |
| Best bandwidth (MB/s) | - | 10,498 / 433 / 573 / 405 | 3,271 / 713 / 580 / 571 | 2,944 / 905 / 813 / 804 |
| PSI some / full (%) | - | 84.9 / 84.9 | 82.2 / 82.2 | 78.4 / 78.4 |
| DRAM savings avg / peak (MiB) | - | -66.48 / 12.88 | -50.05 / 13.29 | -47.66 / 12.81 |
| Pages compressed / decompressed | - | 714,748 / 711,012 | 659,180 / 655,467 | 603,315 / 599,625 |
| Compression / decompression ratios (×) | - | 158.8 / 158.7 | 159.1 / 159.1 | 159.2 / 159.1 |
| Compression / decompression frequency (ops/s) | - | 12,539 / 12,474 | 16,435 / 16,347 | 20,490 / 20,356 |
| Compression / decompression mean latency (µs) | - | 34.9 / 25.8 | 36.7 / 26.6 | 41.6 / 29.6 |
| Compression / decompression P50 latency bins (µs) | - | 28.7-30.7 / 22.5-24.6 | 30.7-32.8 / 22.5-24.6 | 32.8-36.9 / 22.5-24.6 |
| Compression / decompression P95 latency bins (µs) | - | 53.2-57.3 / 36.9-41.0 | 53.2-57.3 / 41.0-45.1 | 65.5-73.7 / 49.2-53.2 |
| Pool compression ratio (×) | - | 156.9 | 147.0 | 146.9 |
| Pool RAM saved (MiB) | - | 14.83 | 15.49 | 16.19 |
| Tracing overhead (%) | - | - | +4.0 | +12.3 |

**Disk swap**

| Measurement | 1 thread | 2 threads | 4 threads | 8 threads |
| --- | ---: | ---: | ---: | ---: |
| Trials completed | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 |
| Median runtime (s) | 42.639 | 28.328 | 31.019 | 27.523 |
| Slowdown (%) | 4609.7 | 4865.0 | 5491.0 | 4209.5 |
| Best bandwidth (MB/s) | 16,215 / 935 / 1,447 / 1,256 | 26,576 / 1,150 / 1,063 / 832 | 26,756 / 689 / 1,067 / 835 | 4,579 / 998 / 1,016 / 1,165 |
| PSI some / full (%) | 63.1 / 63.1 | 63.0 / 63.0 | 63.9 / 63.9 | 64.3 / 64.2 |
| DRAM savings avg / peak (MiB) | -63.29 / 13.00 | -65.90 / 12.99 | -49.62 / 13.31 | -47.26 / 12.86 |
| Disk swap pages in / out | 819,196 / 799,245 | 701,201 / 677,951 | 606,837 / 597,880 | 571,186 / 557,173 |
| Disk runtime change (%) | - | - | -19.5 | +5.9 |

</details>

<details>
<summary>DRAM limit 508 MiB</summary>

**Untraced Zstd**

| Measurement | 1 thread | 2 threads | 4 threads | 8 threads |
| --- | ---: | ---: | ---: | ---: |
| Trials completed | 3 of 3 | 2 of 3 | 3 of 3 | 3 of 3 |
| Median runtime (s) | 55.132 | 33.375 | 28.657 | 20.187 |
| Slowdown (%) | 5989.6 | 5749.6 | 5065.3 | 3060.8 |
| Best bandwidth (MB/s) | 16,144 / 509 / 809 / 511 | 14,572 / 892 / 1,403 / 931 | 5,944 / 1,014 / 922 / 1,283 | 8,479 / 1,915 / 1,355 / 2,205 |
| PSI some / full (%) | 85.8 / 85.8 | 82.0 / 82.0 | 79.7 / 79.7 | 75.3 / 75.3 |
| DRAM savings avg / peak (MiB) | -73.52 / 4.91 | -73.84 / 4.95 | -57.89 / 5.30 | -54.77 / 4.70 |

**Traced Zstd**

| Measurement | 1 thread | 2 threads | 4 threads | 8 threads |
| --- | ---: | ---: | ---: | ---: |
| Trials completed | 0 of 3 | 3 of 3 | 3 of 3 | 3 of 3 |
| Median runtime (s) | - | 40.564 | 29.968 | 21.673 |
| Slowdown (%) | - | 7009.7 | 5301.5 | 3293.5 |
| Best bandwidth (MB/s) | - | 9,418 / 829 / 899 / 752 | 9,309 / 1,365 / 1,166 / 1,146 | 6,693 / 1,406 / 1,422 / 1,132 |
| PSI some / full (%) | - | 84.2 / 84.2 | 81.0 / 81.0 | 76.2 / 76.2 |
| DRAM savings avg / peak (MiB) | - | -74.32 / 4.99 | -57.87 / 5.32 | -55.27 / 4.85 |
| Pages compressed / decompressed | - | 481,509 / 479,991 | 435,236 / 433,398 | 363,671 / 361,918 |
| Compression / decompression ratios (×) | - | 158.9 / 158.9 | 158.9 / 158.9 | 158.9 / 158.9 |
| Compression / decompression frequency (ops/s) | - | 12,054 / 12,013 | 15,174 / 15,119 | 17,098 / 17,016 |
| Compression / decompression mean latency (µs) | - | 34.6 / 25.3 | 35.8 / 25.9 | 40.1 / 28.8 |
| Compression / decompression P50 latency bins (µs) | - | 28.7-30.7 / 22.5-24.6 | 30.7-32.8 / 22.5-24.6 | 32.8-36.9 / 22.5-24.6 |
| Compression / decompression P95 latency bins (µs) | - | 49.2-53.2 / 36.9-41.0 | 53.2-57.3 / 36.9-41.0 | 65.5-73.7 / 45.1-49.2 |
| Pool compression ratio (×) | - | 155.4 | 133.6 | 133.5 |
| Pool RAM saved (MiB) | - | 6.88 | 7.38 | 7.93 |
| Tracing overhead (%) | - | - | +4.6 | +7.4 |

**Disk swap**

| Measurement | 1 thread | 2 threads | 4 threads | 8 threads |
| --- | ---: | ---: | ---: | ---: |
| Trials completed | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 |
| Median runtime (s) | 18.213 | 20.068 | 19.570 | 17.039 |
| Slowdown (%) | 1911.7 | 3417.4 | 3427.4 | 2567.9 |
| Best bandwidth (MB/s) | 17,901 / 2,052 / 3,321 / 1,986 | 11,559 / 1,865 / 2,052 / 1,946 | 9,596 / 2,139 / 1,626 / 1,944 | 49,864 / 1,353 / 2,635 / 1,782 |
| PSI some / full (%) | 54.1 / 54.1 | 56.0 / 56.0 | 61.0 / 61.0 | 59.4 / 59.4 |
| DRAM savings avg / peak (MiB) | -70.70 / 5.00 | -73.07 / 4.99 | -56.73 / 5.30 | -54.27 / 4.80 |
| Disk swap pages in / out | 468,335 / 504,563 | 471,994 / 445,336 | 407,414 / 392,157 | 349,803 / 347,661 |
| Disk runtime change (%) | -67.0 | - | -31.7 | -15.6 |

</details>

<details>
<summary>DRAM limit 512 MiB</summary>

**Untraced Zstd**

| Measurement | 1 thread | 2 threads | 4 threads | 8 threads |
| --- | ---: | ---: | ---: | ---: |
| Trials completed | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 |
| Median runtime (s) | 37.896 | 25.721 | 16.364 | 13.575 |
| Slowdown (%) | 4085.9 | 4408.2 | 2849.6 | 2025.5 |
| Best bandwidth (MB/s) | 13,462 / 1,156 / 2,254 / 1,270 | 11,862 / 1,568 / 1,650 / 2,313 | 26,780 / 2,157 / 2,282 / 3,202 | 17,309 / 3,606 / 2,450 / 3,137 |
| PSI some / full (%) | 83.2 / 83.2 | 80.0 / 80.0 | 75.6 / 75.6 | 70.7 / 70.7 |
| DRAM savings avg / peak (MiB) | -76.84 / 0.78 | -76.99 / 0.84 | -60.54 / 1.29 | -58.02 / 0.89 |

**Traced Zstd**

| Measurement | 1 thread | 2 threads | 4 threads | 8 threads |
| --- | ---: | ---: | ---: | ---: |
| Trials completed | 0 of 3 | 3 of 3 | 3 of 3 | 3 of 3 |
| Median runtime (s) | - | 33.158 | 16.335 | 15.183 |
| Slowdown (%) | - | 5711.7 | 2844.3 | 2277.4 |
| Best bandwidth (MB/s) | - | 13,468 / 1,314 / 1,876 / 1,390 | 11,300 / 2,217 / 2,356 / 2,270 | 9,655 / 2,875 / 2,638 / 2,445 |
| PSI some / full (%) | - | 82.4 / 82.4 | 76.8 / 76.8 | 72.5 / 72.5 |
| DRAM savings avg / peak (MiB) | - | -78.09 / 1.00 | -60.78 / 1.30 | -58.14 / 0.88 |
| Pages compressed / decompressed | - | 357,053 / 356,484 | 234,539 / 233,969 | 211,726 / 211,123 |
| Compression / decompression ratios (×) | - | 157.9 / 158.0 | 159.1 / 159.1 | 158.4 / 158.4 |
| Compression / decompression frequency (ops/s) | - | 10,853 / 10,836 | 13,984 / 13,944 | 14,128 / 14,089 |
| Compression / decompression mean latency (µs) | - | 33.4 / 24.6 | 35.3 / 25.4 | 38.2 / 27.4 |
| Compression / decompression P50 latency bins (µs) | - | 28.7-30.7 / 22.5-24.6 | 30.7-32.8 / 22.5-24.6 | 30.7-32.8 / 22.5-24.6 |
| Compression / decompression P95 latency bins (µs) | - | 45.1-49.2 / 32.8-36.9 | 49.2-53.2 / 36.9-41.0 | 61.4-65.5 / 45.1-49.2 |
| Pool compression ratio (×) | - | 118.1 | 112.8 | 115.1 |
| Pool RAM saved (MiB) | - | 3.24 | 3.46 | 3.71 |
| Tracing overhead (%) | - | +28.9 | -0.2 | +11.9 |

**Disk swap**

| Measurement | 1 thread | 2 threads | 4 threads | 8 threads |
| --- | ---: | ---: | ---: | ---: |
| Trials completed | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 |
| Median runtime (s) | 13.467 | 15.042 | 11.303 | 10.463 |
| Slowdown (%) | 1387.6 | 2536.5 | 1937.3 | 1538.4 |
| Best bandwidth (MB/s) | 21,235 / 3,559 / 5,371 / 3,085 | 25,922 / 3,766 / 4,014 / 3,037 | 28,365 / 3,016 / 4,565 / 3,609 | 14,387 / 3,180 / 3,438 / 3,003 |
| PSI some / full (%) | 52.7 / 52.7 | 55.2 / 55.2 | 55.1 / 55.1 | 53.8 / 53.6 |
| DRAM savings avg / peak (MiB) | -71.54 / 1.00 | -76.23 / 0.99 | -59.33 / 1.43 | -56.68 / 1.16 |
| Disk swap pages in / out | 325,282 / 354,126 | 323,225 / 331,144 | 228,389 / 235,119 | 190,958 / 194,000 |
| Disk runtime change (%) | -64.5 | -41.5 | -30.9 | -22.9 |

</details>

<details>
<summary>DRAM limit 513 MiB</summary>

**Untraced Zstd**

| Measurement | 1 thread | 2 threads | 4 threads | 8 threads |
| --- | ---: | ---: | ---: | ---: |
| Trials completed | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 |
| Median runtime (s) | 31.524 | 21.871 | 13.925 | 10.980 |
| Slowdown (%) | 3382.1 | 3733.4 | 2410.0 | 1619.3 |
| Best bandwidth (MB/s) | 23,850 / 1,394 / 3,346 / 1,672 | 21,650 / 2,159 / 3,121 / 3,911 | 13,305 / 3,546 / 2,885 / 2,871 | 19,609 / 3,699 / 3,742 / 3,749 |
| PSI some / full (%) | 82.5 / 82.5 | 79.1 / 79.1 | 73.9 / 73.9 | 68.4 / 68.4 |
| DRAM savings avg / peak (MiB) | -77.53 / -0.18 | -78.46 / 0.00 | -61.38 / 0.33 | -58.02 / 0.00 |

**Traced Zstd**

| Measurement | 1 thread | 2 threads | 4 threads | 8 threads |
| --- | ---: | ---: | ---: | ---: |
| Trials completed | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 |
| Median runtime (s) | 37.493 | 26.339 | 14.108 | 11.917 |
| Slowdown (%) | 4041.3 | 4516.5 | 2442.9 | 1765.9 |
| Best bandwidth (MB/s) | 17,246 / 1,443 / 2,233 / 1,620 | 21,896 / 1,731 / 3,065 / 2,823 | 16,038 / 1,970 / 4,102 / 2,620 | 16,340 / 3,880 / 3,198 / 3,491 |
| PSI some / full (%) | 83.4 / 83.4 | 80.8 / 80.8 | 73.9 / 73.9 | 68.8 / 68.8 |
| DRAM savings avg / peak (MiB) | -77.82 / -0.17 | -78.75 / 0.00 | -61.27 / 0.34 | -58.34 / 0.04 |
| Pages compressed / decompressed | 374,401 / 374,034 | 267,334 / 267,084 | 174,682 / 174,241 | 153,369 / 153,076 |
| Compression / decompression ratios (×) | 158.2 / 158.2 | 159.1 / 159.2 | 159.2 / 159.2 | 157.6 / 157.7 |
| Compression / decompression frequency (ops/s) | 9,962 / 9,957 | 10,150 / 10,140 | 12,382 / 12,350 | 13,070 / 13,048 |
| Compression / decompression mean latency (µs) | 32.3 / 24.1 | 32.8 / 24.3 | 34.9 / 25.2 | 38.3 / 27.4 |
| Compression / decompression P50 latency bins (µs) | 28.7-30.7 / 22.5-24.6 | 28.7-30.7 / 22.5-24.6 | 28.7-30.7 / 22.5-24.6 | 30.7-32.8 / 22.5-24.6 |
| Compression / decompression P95 latency bins (µs) | 45.1-49.2 / 32.8-36.9 | 45.1-49.2 / 32.8-36.9 | 49.2-53.2 / 36.9-41.0 | 61.4-65.5 / 45.1-49.2 |
| Pool compression ratio (×) | 116.0 | 92.3 | 99.6 | 103.9 |
| Pool RAM saved (MiB) | 1.75 | 1.93 | 2.07 | 2.60 |
| Tracing overhead (%) | +18.9 | +20.4 | +1.3 | +8.5 |

**Disk swap**

| Measurement | 1 thread | 2 threads | 4 threads | 8 threads |
| --- | ---: | ---: | ---: | ---: |
| Trials completed | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 |
| Median runtime (s) | 11.518 | 10.250 | 9.440 | 8.495 |
| Slowdown (%) | 1172.3 | 1696.6 | 1601.6 | 1230.2 |
| Best bandwidth (MB/s) | 22,918 / 2,761 / 4,181 / 6,086 | 25,786 / 2,519 / 5,044 / 4,453 | 24,734 / 3,016 / 4,371 / 5,914 | 17,116 / 4,368 / 6,040 / 4,939 |
| PSI some / full (%) | 51.1 / 51.1 | 53.2 / 53.2 | 53.6 / 53.6 | 49.8 / 49.8 |
| DRAM savings avg / peak (MiB) | -73.04 / -0.00 | -75.96 / 0.01 | -60.16 / 0.53 | -56.70 / 0.31 |
| Disk swap pages in / out | 341,197 / 368,362 | 243,859 / 262,146 | 166,766 / 180,869 | 147,854 / 153,952 |
| Disk runtime change (%) | -63.5 | -53.1 | -32.2 | -22.6 |

</details>

<details>
<summary>DRAM limit 514 MiB</summary>

**Untraced Zstd**

| Measurement | 1 thread | 2 threads | 4 threads | 8 threads |
| --- | ---: | ---: | ---: | ---: |
| Trials completed | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 |
| Median runtime (s) | 1.039 | 0.570 | 0.588 | 0.664 |
| Slowdown (%) | 14.8 | -0.1 | 6.0 | 4.0 |
| Best bandwidth (MB/s) | 35,845 / 27,975 / 30,934 / 30,337 | 56,866 / 44,401 / 48,616 / 46,909 | 64,396 / 43,873 / 48,971 / 49,096 | 62,991 / 42,443 / 47,883 / 47,828 |
| PSI some / full (%) | 0.0 / 0.0 | 0.0 / 0.0 | 3.1 / 3.1 | 5.1 / 5.1 |
| DRAM savings avg / peak (MiB) | -13.09 / 0.00 | -0.36 / -0.00 | -8.06 / 0.00 | -2.12 / 0.24 |

**Traced Zstd**

| Measurement | 1 thread | 2 threads | 4 threads | 8 threads |
| --- | ---: | ---: | ---: | ---: |
| Trials completed | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 |
| Median runtime (s) | 0.856 | 0.562 | 0.606 | 0.706 |
| Slowdown (%) | -5.5 | -1.4 | 9.3 | 10.5 |
| Best bandwidth (MB/s) | 35,892 / 28,526 / 32,344 / 31,890 | 55,586 / 44,324 / 48,472 / 47,058 | 65,145 / 43,632 / 48,927 / 49,299 | 62,959 / 42,172 / 47,502 / 47,426 |
| PSI some / full (%) | 0.0 / 0.0 | 0.0 / 0.0 | 2.8 / 2.8 | 11.5 / 11.5 |
| DRAM savings avg / peak (MiB) | -1.14 / -0.00 | 1.85 / 0.00 | -9.46 / 0.00 | -11.83 / 0.14 |
| Pages compressed / decompressed | 0 / 0 | 0 / 0 | 75 / 74 | 477 / 395 |
| Compression / decompression ratios (×) | - | - | 14.7 / 14.7 | 55.9 / 53.1 |
| Compression / decompression frequency (ops/s) | 0 / 0 | 0 / 0 | 130 / 128 | 676 / 560 |
| Compression / decompression mean latency (µs) | - | - | 42.8 / 31.1 | 34.9 / 25.9 |
| Compression / decompression P50 latency bins (µs) | - | - | 30.7-32.8 / 26.6-28.7 | 28.7-30.7 / 22.5-24.6 |
| Compression / decompression P95 latency bins (µs) | - | - | 73.7-81.9 / 49.2-53.2 | 53.2-57.3 / 41.0-45.1 |
| Pool compression ratio (×) | - | - | 8.8 | 17.6 |
| Pool RAM saved (MiB) | 0.00 | 0.00 | 0.04 | 0.22 |
| Tracing overhead (%) | -17.6 | -1.3 | +3.1 | +6.3 |

**Disk swap**

| Measurement | 1 thread | 2 threads | 4 threads | 8 threads |
| --- | ---: | ---: | ---: | ---: |
| Trials completed | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 |
| Median runtime (s) | 0.938 | 0.586 | 0.589 | 0.675 |
| Slowdown (%) | 3.6 | 2.7 | 6.1 | 5.8 |
| Best bandwidth (MB/s) | 36,959 / 28,825 / 32,937 / 31,277 | 54,919 / 44,286 / 47,637 / 46,652 | 64,363 / 43,362 / 48,682 / 48,481 | 62,074 / 42,003 / 46,974 / 47,164 |
| PSI some / full (%) | 0.0 / 0.0 | 0.0 / 0.0 | 3.3 / 3.3 | 10.1 / 10.1 |
| DRAM savings avg / peak (MiB) | -0.23 / -0.25 | 1.08 / -0.00 | -0.05 / 0.01 | -3.09 / -0.13 |
| Disk swap pages in / out | 0 / 0 | 0 / 0 | 64 / 3,669 | 371 / 2,359 |
| Disk runtime change (%) | -9.7 | +2.8 | +0.1 | +1.7 |

</details>

<details>
<summary>DRAM limit 515 MiB</summary>

**Untraced Zstd**

| Measurement | 1 thread | 2 threads | 4 threads | 8 threads |
| --- | ---: | ---: | ---: | ---: |
| Trials completed | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 |
| Median runtime (s) | 0.923 | 0.571 | 0.521 | 0.561 |
| Slowdown (%) | 2.0 | 0.0 | -6.0 | -12.2 |
| Best bandwidth (MB/s) | 36,022 / 27,905 / 31,037 / 30,793 | 56,713 / 44,444 / 48,249 / 47,293 | 64,487 / 43,702 / 49,151 / 49,088 | 63,155 / 42,574 / 47,902 / 47,981 |
| PSI some / full (%) | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 |
| DRAM savings avg / peak (MiB) | 4.66 / -0.00 | -3.69 / -0.00 | -3.09 / 0.00 | 8.98 / 0.00 |

**Traced Zstd**

| Measurement | 1 thread | 2 threads | 4 threads | 8 threads |
| --- | ---: | ---: | ---: | ---: |
| Trials completed | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 |
| Median runtime (s) | 0.855 | 0.562 | 0.555 | 0.560 |
| Slowdown (%) | -5.6 | -1.4 | 0.1 | -12.3 |
| Best bandwidth (MB/s) | 37,811 / 28,739 / 33,022 / 32,324 | 56,178 / 44,379 / 48,320 / 47,045 | 65,335 / 43,829 / 49,509 / 49,359 | 62,914 / 41,676 / 47,363 / 47,181 |
| PSI some / full (%) | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 |
| DRAM savings avg / peak (MiB) | -1.41 / 0.00 | -4.11 / -0.01 | 3.48 / 0.00 | 4.45 / 0.01 |
| Pages compressed / decompressed | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| Compression / decompression ratios (×) | - | - | - | - |
| Compression / decompression frequency (ops/s) | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| Compression / decompression mean latency (µs) | - | - | - | - |
| Compression / decompression P50 latency bins (µs) | - | - | - | - |
| Compression / decompression P95 latency bins (µs) | - | - | - | - |
| Pool compression ratio (×) | - | - | - | - |
| Pool RAM saved (MiB) | 0.00 | 0.00 | 0.00 | 0.00 |
| Tracing overhead (%) | -7.4 | -1.5 | +6.5 | -0.2 |

**Disk swap**

| Measurement | 1 thread | 2 threads | 4 threads | 8 threads |
| --- | ---: | ---: | ---: | ---: |
| Trials completed | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 |
| Median runtime (s) | 0.872 | 0.604 | 0.539 | 0.573 |
| Slowdown (%) | -3.7 | 5.9 | -2.9 | -10.3 |
| Best bandwidth (MB/s) | 36,403 / 28,908 / 33,152 / 31,183 | 54,419 / 43,824 / 47,832 / 47,177 | 64,618 / 43,405 / 48,981 / 48,865 | 62,485 / 42,112 / 47,582 / 47,650 |
| PSI some / full (%) | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 |
| DRAM savings avg / peak (MiB) | -3.45 / 0.00 | 3.77 / -0.01 | 3.82 / -0.00 | 7.29 / 0.00 |
| Disk swap pages in / out | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| Disk runtime change (%) | -5.5 | +5.9 | +3.3 | +2.2 |

</details>

<details>
<summary>DRAM limit 530 MiB</summary>

**Untraced Zstd**

| Measurement | 1 thread | 2 threads | 4 threads | 8 threads |
| --- | ---: | ---: | ---: | ---: |
| Trials completed | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 |
| Median runtime (s) | 0.915 | 0.587 | 0.505 | 0.561 |
| Slowdown (%) | 1.1 | 2.8 | -9.0 | -12.1 |
| Best bandwidth (MB/s) | 35,571 / 28,688 / 32,227 / 31,894 | 57,597 / 44,159 / 48,314 / 46,832 | 64,050 / 43,834 / 48,842 / 48,914 | 62,780 / 42,443 / 47,658 / 47,951 |
| PSI some / full (%) | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 |
| DRAM savings avg / peak (MiB) | -3.45 / -0.25 | -2.30 / -0.00 | 1.64 / 0.00 | 9.60 / 0.00 |

**Traced Zstd**

| Measurement | 1 thread | 2 threads | 4 threads | 8 threads |
| --- | ---: | ---: | ---: | ---: |
| Trials completed | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 |
| Median runtime (s) | 0.856 | 0.554 | 0.539 | 0.538 |
| Slowdown (%) | -5.5 | -2.8 | -2.8 | -15.7 |
| Best bandwidth (MB/s) | 37,655 / 28,803 / 33,251 / 31,919 | 56,356 / 44,269 / 48,167 / 46,897 | 64,760 / 44,067 / 49,285 / 49,205 | 62,978 / 42,306 / 47,570 / 47,883 |
| PSI some / full (%) | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 |
| DRAM savings avg / peak (MiB) | -2.28 / -0.00 | -4.58 / 0.00 | 3.63 / 0.00 | 2.87 / 0.01 |
| Pages compressed / decompressed | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| Compression / decompression ratios (×) | - | - | - | - |
| Compression / decompression frequency (ops/s) | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| Compression / decompression mean latency (µs) | - | - | - | - |
| Compression / decompression P50 latency bins (µs) | - | - | - | - |
| Compression / decompression P95 latency bins (µs) | - | - | - | - |
| Pool compression ratio (×) | - | - | - | - |
| Pool RAM saved (MiB) | 0.00 | 0.00 | 0.00 | 0.00 |
| Tracing overhead (%) | -6.5 | -5.5 | +6.8 | -4.1 |

**Disk swap**

| Measurement | 1 thread | 2 threads | 4 threads | 8 threads |
| --- | ---: | ---: | ---: | ---: |
| Trials completed | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 |
| Median runtime (s) | 0.938 | 0.587 | 0.521 | 0.563 |
| Slowdown (%) | 3.7 | 2.8 | -6.0 | -11.8 |
| Best bandwidth (MB/s) | 37,271 / 28,560 / 32,200 / 31,148 | 55,013 / 43,804 / 47,904 / 46,538 | 64,176 / 43,189 / 48,533 / 48,432 | 62,236 / 42,186 / 47,468 / 47,616 |
| PSI some / full (%) | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 |
| DRAM savings avg / peak (MiB) | 13.51 / -0.25 | -3.20 / -0.00 | 0.38 / 0.00 | 12.65 / 0.00 |
| Disk swap pages in / out | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| Disk runtime change (%) | +2.5 | +0.0 | +3.2 | +0.3 |

</details>

## Interpretation

With 8 threads, the peak memory usage of the baseline was slightly above both the 514 MiB and 513 MiB limits. The cgroup accounts for both the arrays and the rest of the memory used by STREAM. In the traced runs, STREAM entered reclaim 3-69 times at 514 MiB, compared to 1,629-1,659 times at 513 MiB. Since STREAM goes through the same arrays multiple times, a page moved to zswap by Linux is needed again in a later pass. At 513 MiB, this happens much more often, which explains the large increase in runtime even though the latency of individual zswap operations remained similar. [Traced runs](../../results/stream/stream-zswap-traced.json)

- For traced Zstd, 74 out of 84 trials passed validation (4 timeouts and 6 runs killed by `systemd-oomd`). Without tracing, 78 trials passed validation (3 timeouts and 3 kills). All disk-swap trials passed validation.
- 54 trials with zswap activity were traced, including the 10 that ended early. No lost events were reported, but there was one discrepancy in the swap-in count. Partial trials are still included in the JSON. No disk swap I/O or zswap writeback was recorded during the Zstd runs.
- With 8 threads, runtime was higher with tracing enabled for the configurations with zswap activity. For short runs without zswap activity, runtime could be either higher or lower with tracing.
- For the DRAM limits with disk swap across all thread counts, the disk-swap runs were faster in 12 out of the 13 fully matched configurations. The only exception was the 8-thread configuration at the smallest DRAM limit.
- STREAM's pages are highly compressible due to the repeated values in its arrays. [Array initialization](stream.c#L268)

## Project 5 metrics at two pressure levels

The results below are for STREAM running alone with 8 threads. Two DRAM limits were used: 514 MiB for lighter memory pressure and 513 MiB for stronger memory pressure. The DRAM limit corresponds to the cgroup reclaim threshold `memory.high`. Performance, PSI, slowdown and DRAM savings are taken from the untraced Zstd runs. Compression and decompression metrics are taken from the corresponding traced runs.

| Metric | Lighter pressure | Stronger pressure |
| ---: | ---: | ---: |
| Per-application DRAM limit (MiB) | 514 | 513 |
| Performance - median runtime (s) | 0.664 | 10.980 |
| Performance - Copy / Scale / Add / Triad (MB/s) | 62,991 / 42,443 / 47,883 / 47,828 | 19,609 / 3,699 / 3,742 / 3,749 |
| Slowdown (%) | 4.0 | 1619.3 |
| PSI some / full (%) | 5.1 / 5.1 | 68.4 / 68.4 |
| DRAM savings - average / peak (MiB) | -2.12 / 0.24 | -58.02 / 0.00 |
| Compression / decompression ratios (×) | 55.9 / 53.1 | 157.6 / 157.7 |
| Compression / decompression frequency (ops/s) | 676 / 560 | 13,070 / 13,048 |
| Compression / decompression P95 latency bins (µs) | 53.2-57.3 / 41.0-45.1 | 61.4-65.5 / 45.1-49.2 |
| Zswap pool memory saved (MiB) | 0.22 | 2.60 |