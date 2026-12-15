# memcached results

memcached slows down gradually: 1.4 times slower with 90% of its memory, 4.7 times slower with 50%.
The controller stays under the target and saves up to 45% of its RAM.

| Section | Runs | Data |
| --- | --- | --- |
| [Fixed limits](#fixed-limits) | 12 December, 8 limits, 1, 2, 4 and 8 threads | [fixed-limits.txt](fixed-limits.txt), [raw/fixed-limits/](raw/fixed-limits/) |
| [Controller](#controller) | 13 December, 4 targets, 3 policies, 1 thread | [controller-1t.csv](controller-1t.csv), [calibration-1t.csv](calibration-1t.csv), [raw/controller/](raw/controller/) |
| [Older runs](#older-runs) | 1 to 12 December | [old/](old/) |

## Setup

- memcached 1.6.40 with 720 MiB of keys and values (30-byte keys, 200-byte values). Without a
  limit it uses 993 MiB.
- The client has 16 threads and only reads. Keys follow a Zipf distribution (skew 0.99): a few keys
  get most of the requests.
- Each run fills memcached, warms up, then measures 60 s of requests. Three runs per setting.
- **Fixed limits**: VM with 12 CPUs, memcached on CPUs 2-5, client on CPUs 6-11, tracer on.
- **Controller**: another VM with 6 CPUs, memcached on CPUs 1-2, client on CPUs 3-5, tracer off.
  The same limit gives a smaller slowdown there (1.21 against 1.42 times at 894 MiB), so it has its
  own fixed-limit runs. Do not compare numbers between the two sections.

## Fixed limits

![Slowdown of memcached at each limit](graphs/limits.png)

Medians of three runs. The columns are defined in [results/README.md](../README.md#definitions).

### Performance, RAM saved and PSI

| Threads | Limit (MiB) | Requests/s | Slowdown (×) | RAM saved (%) | PSI full (%) |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | none | 184,296 | 1.0 | 0.0 | 0.0 |
| 1 | 963 (97%) | 167,202 | 1.10 | 3.0 | 7.4 |
| 1 | 934 (94%) | 148,381 | 1.24 | 6.0 | 12.2 |
| 1 | 894 (90%) | 130,130 | 1.42 | 10.0 | 20.3 |
| 1 | 844 (85%) | 107,958 | 1.71 | 15.0 | 25.0 |
| 1 | 795 (80%) | 95,433 | 1.93 | 19.9 | 30.3 |
| 1 | 695 (70%) | 72,040 | 2.56 | 30.0 | 35.4 |
| 1 | 596 (60%) | 55,326 | 3.33 | 40.0 | 41.8 |
| 1 | 497 (50%) | 39,482 | 4.67 | 50.0 | 48.6 |
| 2 | none | 361,417 | 1.0 | 0.0 | 0.0 |
| 2 | 963 (97%) | 310,148 | 1.17 | 3.1 | 8.7 |
| 2 | 934 (94%) | 271,927 | 1.33 | 6.0 | 16.3 |
| 2 | 894 (90%) | 233,271 | 1.55 | 10.0 | 22.0 |
| 2 | 844 (85%) | 199,331 | 1.81 | 15.0 | 28.8 |
| 2 | 795 (80%) | 175,265 | 2.06 | 20.0 | 32.0 |
| 2 | 695 (70%) | 131,517 | 2.75 | 30.0 | 38.1 |
| 2 | 596 (60%) | 100,839 | 3.58 | 40.0 | 42.9 |
| 2 | 497 (50%) | 70,712 | 5.11 | 50.0 | 45.7 |
| 4 | none | 596,164 | 1.0 | 0.0 | 0.0 |
| 4 | 963 (97%) | 477,348 | 1.25 | 3.1 | 13.5 |
| 4 | 934 (94%) | 401,771 | 1.48 | 6.0 | 23.0 |
| 4 | 894 (90%) | 331,531 | 1.80 | 10.0 | 30.5 |
| 4 | 844 (85%) | 269,343 | 2.21 | 15.1 | 36.3 |
| 4 | 795 (80%) | 238,456 | 2.50 | 20.0 | 39.4 |
| 4 | 695 (70%) | 201,481 | 2.96 | 30.0 | 43.5 |
| 4 | 596 (60%) | 174,657 | 3.41 | 40.0 | 46.8 |
| 4 | 497 (50%) | 121,857 | 4.89 | 50.0 | 53.2 |
| 8 | none | 518,144 | 1.0 | 0.0 | 0.0 |
| 8 | 963 (97%) | 431,396 | 1.20 | 3.1 | 11.9 |
| 8 | 934 (94%) | 368,429 | 1.41 | 6.1 | 19.9 |
| 8 | 894 (90%) | 311,333 | 1.66 | 10.1 | 26.6 |
| 8 | 844 (85%) | 259,562 | 2.00 | 15.1 | 32.3 |
| 8 | 795 (80%) | 231,123 | 2.24 | 20.0 | 35.1 |
| 8 | 695 (70%) | 189,283 | 2.74 | 30.1 | 40.1 |
| 8 | 596 (60%) | 162,240 | 3.19 | 40.0 | 43.8 |
| 8 | 497 (50%) | 116,419 | 4.45 | 50.0 | 50.3 |

### Zswap

| Threads | Limit (MiB) | Swap-ins/s | Compression / decompression ratio | Compress, mean / P99 (µs) | Decompress, mean / P99 (µs) | Time in zswap (% of the run) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 963 (97%) | 2,201 | 2.42 / 2.43 | 17.3 / 38.9 | 7.4 / 17.4 | 5.4 |
| 1 | 934 (94%) | 4,682 | 2.42 / 2.43 | 17.1 / 38.9 | 7.2 / 17.4 | 11.4 |
| 1 | 894 (90%) | 7,769 | 2.43 / 2.43 | 16.9 / 38.9 | 7.1 / 15.9 | 18.7 |
| 1 | 844 (85%) | 10,634 | 2.43 / 2.43 | 16.9 / 34.8 | 7.2 / 17.4 | 25.7 |
| 1 | 795 (80%) | 13,214 | 2.43 / 2.44 | 16.7 / 34.8 | 7.1 / 17.4 | 31.4 |
| 1 | 695 (70%) | 17,101 | 2.44 / 2.44 | 16.7 / 34.8 | 7.2 / 17.4 | 40.6 |
| 1 | 596 (60%) | 20,043 | 2.45 / 2.45 | 16.5 / 34.8 | 7.2 / 17.4 | 47.5 |
| 1 | 497 (50%) | 22,423 | 2.47 / 2.47 | 16.8 / 34.8 | 7.4 / 17.4 | 54.2 |
| 2 | 963 (97%) | 6,498 | 2.39 / 2.39 | 18.9 / 38.9 | 8.4 / 19.5 | 17.8 |
| 2 | 934 (94%) | 12,275 | 2.39 / 2.39 | 18.8 / 34.8 | 8.2 / 17.4 | 33.1 |
| 2 | 894 (90%) | 17,859 | 2.39 / 2.39 | 18.6 / 34.8 | 8.0 / 17.4 | 47.3 |
| 2 | 844 (85%) | 21,994 | 2.40 / 2.40 | 18.2 / 34.8 | 7.8 / 17.4 | 57.1 |
| 2 | 795 (80%) | 24,678 | 2.40 / 2.41 | 17.9 / 34.8 | 7.6 / 17.4 | 63.0 |
| 2 | 695 (70%) | 31,874 | 2.41 / 2.42 | 18.0 / 34.8 | 7.7 / 17.4 | 81.6 |
| 2 | 596 (60%) | 37,223 | 2.42 / 2.43 | 17.9 / 34.8 | 7.7 / 17.4 | 94.5 |
| 2 | 497 (50%) | 42,476 | 2.45 / 2.46 | 18.2 / 34.8 | 8.0 / 17.4 | 111.0 |
| 4 | 963 (97%) | 12,953 | 2.37 / 2.37 | 20.8 / 38.9 | 9.8 / 19.5 | 39.8 |
| 4 | 934 (94%) | 24,257 | 2.36 / 2.37 | 21.2 / 38.9 | 9.9 / 19.5 | 75.6 |
| 4 | 894 (90%) | 35,039 | 2.37 / 2.37 | 21.5 / 43.0 | 9.9 / 19.5 | 110.2 |
| 4 | 844 (85%) | 45,159 | 2.37 / 2.37 | 22.0 / 38.9 | 9.7 / 19.5 | 143.0 |
| 4 | 795 (80%) | 50,822 | 2.36 / 2.36 | 22.0 / 38.9 | 9.6 / 19.5 | 160.8 |
| 4 | 695 (70%) | 59,022 | 2.39 / 2.39 | 21.2 / 38.9 | 9.1 / 19.5 | 179.9 |
| 4 | 596 (60%) | 66,392 | 2.40 / 2.40 | 19.8 / 34.8 | 9.0 / 19.5 | 190.6 |
| 4 | 497 (50%) | 75,040 | 2.43 / 2.43 | 20.9 / 38.9 | 8.9 / 19.5 | 224.0 |
| 8 | 963 (97%) | 11,579 | 2.37 / 2.37 | 21.4 / 59.4 | 10.2 / 19.5 | 37.1 |
| 8 | 934 (94%) | 21,147 | 2.37 / 2.37 | 22.6 / 63.5 | 11.3 / 21.5 | 72.3 |
| 8 | 894 (90%) | 30,716 | 2.35 / 2.35 | 22.9 / 59.4 | 11.6 / 21.5 | 105.3 |
| 8 | 844 (85%) | 40,213 | 2.36 / 2.36 | 22.7 / 51.2 | 11.5 / 21.5 | 135.5 |
| 8 | 795 (80%) | 45,420 | 2.38 / 2.38 | 22.5 / 51.2 | 11.5 / 21.5 | 154.6 |
| 8 | 695 (70%) | 53,621 | 2.38 / 2.38 | 22.1 / 51.2 | 11.7 / 21.5 | 181.5 |
| 8 | 596 (60%) | 62,115 | 2.39 / 2.39 | 20.7 / 43.0 | 11.4 / 21.5 | 198.1 |
| 8 | 497 (50%) | 70,821 | 2.43 / 2.43 | 22.0 / 43.0 | 11.9 / 21.5 | 239.9 |

### Observations

- The slowdown rises step by step, and PSI, the swap-in rate and the time in zswap all rise with it.
- The RAM saved equals the cut: memcached's memory stays at the limit.
- The time per page barely changes with the limit (16.5 to 17.3 µs to compress at 1 thread). What
  changes is the number of pages: 2,201 swap-ins per second at 963 MiB, 22,423 at 497 MiB.
- The compression ratio is about 2.4 everywhere.
- 8 threads are slower than 4, because the server has only 4 CPUs.
- The time in zswap adds up all threads, so it can go above 100%.

## Controller

The controller gets a slowdown target and moves `memory.high` every 6 s
([how it works](../../docs/controller.md)). 1 thread, means of three runs.

![Measured slowdown and RAM saved with the controller](graphs/controller.png)

Measured slowdown / RAM saved:

| Target | swap | psi | combined |
| ---: | ---: | ---: | ---: |
| 10% | 9% / 1.4% | 6% / 2.3% | 9% / 1.4% |
| 30% | 24% / 8.3% | 27% / 9.9% | 24% / 7.7% |
| 100% | 68% / 24.0% | 94% / 28.5% | 61% / 22.7% |
| 200% | 107% / 39.0% | 148% / 44.8% | 111% / 39.4% |

The fixed limits on the same VM:

| Limit (MiB) | Slowdown | RAM saved |
| ---: | ---: | ---: |
| 963 | 8% | 3.0% |
| 871 | 38% | 12.3% |
| 665 | 94% | 33.0% |
| 498 | 191% | 49.8% |

One run over time. The controller starts from the calibrated limit, gives memory back when the
swap-ins jump, then takes it again slowly:

![memory.high over time](graphs/controller-trace.png)

### Observations

- Every policy stays under every target. At 10% and 30%, the slowdown is at most 6 points under the
  target. At 200%, `psi` is the closest (148%) and saves the most RAM (45%).
- For the same RAM saved, the controller and a fixed limit give about the same slowdown. What the
  controller adds is that it finds the limit from the target.
- The start matters in a 60 s run. Started from 1000 MiB instead of the calibrated limit, `swap` with
  a 200% target only reaches 85% and saves 17% of RAM (the `-cold` rows of the table).

### What is missing

- Only 4 targets. The [older campaign](old/controller-7-targets/) has 7.
- The JSON file of each controller run was never committed. The `json` column of the tables names files
  that are only on the VM that ran them. The speeds, the swap counters and the decisions are here.

## Older runs

| Folder | What it is | Why we keep it |
| --- | --- | --- |
| [old/first-runs/](old/first-runs/README.md) | 3 limits, 60 runs, 2 and 3 December | The only runs with the tracer on and off, so the only measure of its overhead |
| [old/early-runs/](old/early-runs/README.md) | A small memcached (50 to 100 MB): fixed limits on 1 December, the psi controller on 12 December | First tests, not used in the report |
| [old/controller-7-targets/](old/controller-7-targets/) | 7 targets, 2 policies, 11 December | More targets than the final runs. Earlier controller, 2 repeats, and noisy: a 30% target gave 48% (swap) and 54% (psi) |

## Reproduce

Set up the VM first ([docs/setup.md](../../docs/setup.md)). New runs go to `runs/`, which Git ignores.

```bash
bash run_limits.sh memcached                         # fixed limits, 12 CPUs
bash workloads/memcached/night_controller.sh         # calibration, then the controller, 6 CPUs
```
