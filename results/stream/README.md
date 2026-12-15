# STREAM results

STREAM needs all its memory. In the calibration it ran at full speed at 513.25 MiB and 39 times slower at
513 MiB.
The controller saves nothing, and our last version costs about 5% of time.

| Section | Runs | Data |
| --- | --- | --- |
| [Fixed limits](#fixed-limits) | 12 December, 8 limits, 1, 2, 4 and 8 threads | [fixed-limits.txt](fixed-limits.txt), [raw/fixed-limits/](raw/fixed-limits/) |
| [Where the slowdown starts](#where-the-slowdown-starts) | 13 December, 1 thread | [calibration-runs-1t.csv](calibration-runs-1t.csv), [calibration-fine-runs-1t.csv](calibration-fine-runs-1t.csv) |
| [Controller](#controller) | 14 December, 8 targets, 3 policies, 1 thread | [controller-1t.csv](controller-1t.csv), [calibration-1t.csv](calibration-1t.csv), [raw/controller/](raw/controller/) |
| [Older runs](#older-runs) | 24 November to 13 December | [old/](old/) |

## Setup

- Stock STREAM 5.10 with three arrays, 512 MiB in total. All elements of an array have the same value,
  so every page compresses very well (159 times).
- **Fixed limits**: VM with 12 CPUs, 10 rounds per run, tracer on, three runs per setting.
- **Calibration and controller**: another VM with 12 CPUs, 1 thread, tracer off, two runs per setting
  (one for the limits between 512.25 and 513.25 MiB). 200 rounds for the calibration, 1000 for the
  controller.

**Two ways to measure the slowdown.** The fixed limits use the time of one round. The calibration, the
controller and the [first runs](old/first-runs/README.md) use the time of the whole job, with the
initialization. That is one reason why 489 MiB gives 34 times here and 57 times in the first runs. They
also ran on different VMs.

## Fixed limits

Medians of three runs. The columns are defined in [results/README.md](../README.md#definitions).

### Performance, RAM saved and PSI

| Threads | Limit (MiB) | Rounds/s | Slowdown (×) | RAM saved (%) | PSI full (%) |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | none | 15.739 | 1.0 | 0.0 | 0.0 |
| 1 | 508 (99%) | 0.836 | 18.8 | 1.9 | 77.3 |
| 1 | 498 (97%) | 0.647 | 24.3 | 3.6 | 78.2 |
| 1 | 489 (95%) | 0.462 | 34.1 | 5.1 | 79.5 |
| 1 | 463 (90%) | 0.254 | 62.0 | 10.0 | 80.8 |
| 1 | 411 (80%) | 0.202 | 78.1 | 20.1 | 65.6 |
| 1 | 360 (70%) | 0.167 | 94.3 | 30.0 | 58.2 |
| 1 | 257 (50%) | 0.160 | 98.5 | 50.0 | 55.7 |
| 1 | 154 (30%) | 0.124 | 127.1 | 70.0 | 55.8 |
| 2 | none | 20.600 | 1.0 | 0.0 | 0.0 |
| 2 | 508 (99%) | 1.452 | 14.2 | 1.9 | 72.5 |
| 2 | 498 (97%) | 0.740 | 27.8 | 3.6 | 78.2 |
| 2 | 489 (95%) | 0.682 | 30.2 | 5.2 | 78.3 |
| 2 | 463 (90%) | 0.428 | 48.2 | 10.0 | 77.3 |
| 2 | 411 (80%) | 0.357 | 57.6 | 20.1 | 65.6 |
| 2 | 360 (70%) | 0.276 | 74.7 | 30.0 | 60.0 |
| 2 | 257 (50%) | 0.264 | 77.9 | 50.0 | 57.9 |
| 2 | 154 (30%) | 0.221 | 93.2 | 70.0 | 58.0 |
| 4 | none | 22.675 | 1.0 | 0.0 | 0.0 |
| 4 | 508 (99%) | 1.649 | 13.8 | 1.9 | 70.2 |
| 4 | 498 (97%) | 1.127 | 20.1 | 3.5 | 75.9 |
| 4 | 489 (95%) | 0.932 | 24.3 | 5.2 | 75.8 |
| 4 | 463 (90%) | 0.653 | 34.7 | 10.1 | 73.3 |
| 4 | 411 (80%) | 0.556 | 40.8 | 20.1 | 64.3 |
| 4 | 360 (70%) | 0.471 | 48.2 | 30.0 | 59.4 |
| 4 | 257 (50%) | 0.472 | 48.0 | 50.1 | 58.8 |
| 4 | 154 (30%) | 0.386 | 58.7 | 70.0 | 59.5 |
| 8 | none | 22.285 | 1.0 | 0.0 | 0.0 |
| 8 | 508 (99%) | 2.266 | 9.8 | 2.1 | 61.6 |
| 8 | 498 (97%) | 1.663 | 13.4 | 3.8 | 67.2 |
| 8 | 489 (95%) | 1.425 | 15.6 | 5.5 | 69.1 |
| 8 | 463 (90%) | 1.038 | 21.5 | 10.3 | 68.7 |
| 8 | 411 (80%) | 0.799 | 27.9 | 20.3 | 62.4 |
| 8 | 360 (70%) | 0.714 | 31.2 | 30.1 | 58.2 |
| 8 | 257 (50%) | 0.647 | 34.4 | 50.0 | 57.2 |
| 8 | 154 (30%) | 0.574 | 38.8 | 70.1 | 57.6 |

### Zswap

| Threads | Limit (MiB) | Swap-ins/s | Compression / decompression ratio | Compress, mean / P99 (µs) | Decompress, mean / P99 (µs) | Time in zswap (% of the run) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 508 (99%) | 43,627 | 159 / 159 | 7.0 / 21.5 | 5.1 / 17.4 | 52.2 |
| 1 | 498 (97%) | 44,360 | 159 / 159 | 7.0 / 25.6 | 5.1 / 19.5 | 53.8 |
| 1 | 489 (95%) | 47,753 | 159 / 159 | 6.9 / 25.6 | 5.1 / 19.5 | 56.8 |
| 1 | 463 (90%) | 48,989 | 159 / 159 | 6.9 / 23.6 | 5.1 / 19.5 | 58.9 |
| 1 | 411 (80%) | 49,849 | 159 / 159 | 6.9 / 19.5 | 5.1 / 19.5 | 60.5 |
| 1 | 360 (70%) | 52,762 | 159 / 159 | 6.9 / 23.6 | 5.2 / 21.5 | 64.1 |
| 1 | 257 (50%) | 53,557 | 159 / 159 | 6.9 / 23.6 | 5.2 / 19.5 | 65.1 |
| 1 | 154 (30%) | 53,465 | 159 / 159 | 6.8 / 19.5 | 5.1 / 17.4 | 65.1 |
| 2 | 508 (99%) | 44,805 | 160 / 160 | 7.5 / 23.6 | 5.4 / 21.5 | 56.8 |
| 2 | 498 (97%) | 51,385 | 159 / 159 | 7.3 / 25.6 | 5.3 / 21.5 | 65.2 |
| 2 | 489 (95%) | 55,984 | 159 / 159 | 7.4 / 23.6 | 5.4 / 21.5 | 71.1 |
| 2 | 463 (90%) | 55,661 | 159 / 159 | 7.3 / 23.6 | 5.3 / 21.5 | 71.0 |
| 2 | 411 (80%) | 79,377 | 159 / 159 | 7.6 / 21.5 | 5.5 / 17.4 | 103.9 |
| 2 | 360 (70%) | 86,002 | 159 / 159 | 7.5 / 17.4 | 5.5 / 13.8 | 112.5 |
| 2 | 257 (50%) | 90,220 | 159 / 159 | 7.5 / 19.5 | 5.4 / 15.9 | 117.8 |
| 2 | 154 (30%) | 92,126 | 159 / 159 | 7.6 / 23.6 | 5.5 / 17.4 | 121.4 |
| 4 | 508 (99%) | 58,774 | 159 / 159 | 8.2 / 23.6 | 5.8 / 21.5 | 82.3 |
| 4 | 498 (97%) | 65,834 | 160 / 160 | 8.1 / 23.6 | 5.8 / 19.5 | 91.4 |
| 4 | 489 (95%) | 76,356 | 159 / 159 | 8.2 / 19.5 | 5.9 / 17.4 | 106.9 |
| 4 | 463 (90%) | 80,798 | 159 / 159 | 8.1 / 19.5 | 5.8 / 17.4 | 111.9 |
| 4 | 411 (80%) | 124,180 | 159 / 159 | 8.4 / 19.5 | 6.0 / 15.9 | 179.0 |
| 4 | 360 (70%) | 143,268 | 159 / 159 | 8.4 / 25.6 | 6.0 / 19.5 | 207.3 |
| 4 | 257 (50%) | 154,603 | 159 / 159 | 8.4 / 23.6 | 5.8 / 17.4 | 221.3 |
| 4 | 154 (30%) | 154,804 | 159 / 159 | 8.5 / 19.5 | 5.8 / 15.9 | 223.8 |
| 8 | 508 (99%) | 62,766 | 159 / 159 | 8.8 / 21.5 | 6.3 / 19.5 | 94.0 |
| 8 | 498 (97%) | 90,018 | 159 / 159 | 9.1 / 21.5 | 6.5 / 17.4 | 140.5 |
| 8 | 489 (95%) | 98,171 | 159 / 159 | 9.3 / 21.5 | 6.6 / 17.4 | 155.0 |
| 8 | 463 (90%) | 118,029 | 159 / 159 | 9.4 / 21.5 | 6.6 / 17.4 | 188.8 |
| 8 | 411 (80%) | 168,850 | 159 / 158 | 9.6 / 21.5 | 6.7 / 17.4 | 275.2 |
| 8 | 360 (70%) | 202,471 | 159 / 159 | 9.6 / 23.6 | 6.7 / 17.4 | 329.3 |
| 8 | 257 (50%) | 225,647 | 159 / 159 | 9.7 / 21.5 | 6.8 / 17.4 | 368.2 |
| 8 | 154 (30%) | 220,508 | 159 / 159 | 9.9 / 21.5 | 6.7 / 15.9 | 368.1 |

### Observations

- The smallest slowdown is already 9.8 times, with 8 threads at 508 MiB.
- STREAM reads and writes all its memory in every round, in the same order. The page that the kernel
  evicts is always the one needed next.
- Compressing a STREAM page takes 7 µs at 1 thread, against 17 µs for memcached. STREAM is still the
  slowest, because it swaps far more.
- PSI full falls while the slowdown rises: 77.3% at 508 MiB, 55.8% at 154 MiB. PSI alone does not tell how
  slow STREAM is. We did not explain it.
- More threads give a smaller slowdown.

## Where the slowdown starts

![Slowdown of STREAM at each limit](graphs/limits.png)

| Limit (MiB) | Slowdown (×) |
| ---: | ---: |
| 513.25 | 1.0 |
| 513 | 39.2 |
| 512.75 | 39.4 |
| 512.5 | 43.5 |
| 512.25 | 47.4 |
| 512 | 43.3 |
| 511 | 53.9 |
| 510 | 62.4 |
| 508 | 75.2 |
| 498 | 115.0 |
| 489 | 165.4 |
| 463 | 264.4 |
| 411 | 340.7 |

There is no limit between "no slowdown" and "39 times slower". The limits from 513.25 to 512.25 MiB have
one run each. The controller runs below show that 513.25 MiB is not always enough.

## Controller

Mean slowdown over all the targets:

| Version | swap | psi | combined | What it does |
| --- | ---: | ---: | ---: | --- |
| First controller (v1) | 23% | 32% | 24% | Starts at 512 MiB, waits 12 s before it reacts |
| Cliff mode (v2) | 12% | 22% | 12% | Reacts after 6 s, keeps a minimum limit |
| Cliff mode, higher start (v3) | 5% | 12% | 5% | Starts at 513.25 MiB |

![STREAM with the three versions of the controller](graphs/controller.png)

The last version, target by target (measured slowdown):

| Target | swap | psi | combined |
| ---: | ---: | ---: | ---: |
| 10% | 5.4% | 2.5% | 7.4% |
| 20% | 2.4% | 25.0% | 7.4% |
| 30% | 14.4% | 13.9% | 13.8% |
| 50% | 2.9% | 2.5% | 1.3% |
| 60% | 7.7% | 20.0% | 7.6% |
| 80% | 2.1% | 7.0% | 4.6% |
| 100% | 1.8% | 19.7% | 0.3% |
| 200% | 1.4% | 1.4% | 0.9% |

What each version does to the limit:

![memory.high over time](graphs/controller-trace.png)

### Observations

- No version saves RAM. There is nothing between "enough" and "far too little".
- Each version costs less than the one before. Most of the lost time is at the start: at 512 MiB STREAM is
  43 times slower, and v1 stays there for 12 s.
- The slowdown does not follow the target. It depends on luck: 513.25 MiB is just at the edge. The limit
  never went below it, but STREAM still swapped right at the start in 16 of the 48 runs. Each time it
  stalls for 6 s, until the next decision, which costs about 13% of the run. The other runs lose 0 to 8%.
- `psi` is the slowest because it lowers the limit back to 513.25 MiB during the run. In 5 of its 16 runs
  STREAM swapped a second time.
- A run lasts about one minute, so about 9 decisions.

## Older runs

| Folder | What it is | Why we keep it |
| --- | --- | --- |
| [old/first-runs/](old/first-runs/README.md) | 6 limits, 280 trials, 2 to 10 December | The only runs with disk swap, without the tracer, and at 10% of the memory |
| [old/early-runs/](old/early-runs/README.md) | Everything before that, 24 November to 2 December | The only runs with lz4 and lzo, and 1 MiB steps around 513 MiB |
| [old/controller-v1/](old/controller-v1/), [old/controller-v2/](old/controller-v2/) | First two versions of the controller | Show the progress in the table above |

Zswap against a swap file on disk, from the first runs:

![Zswap against disk swap](graphs/zswap-vs-disk.png)

## Raw data

The raw files are compressed one by one (`.json.gz`), because they hold a memory sample every 50 ms.
The scripts read them directly. To read one by hand:

```bash
zcat results/stream/raw/fixed-limits/stream-1t.json.gz | less
```

## Reproduce

Set up the VM first ([docs/setup.md](../../docs/setup.md)). New runs go to `runs/`, which Git ignores.

```bash
bash run_limits.sh stream                            # fixed limits
bash workloads/stream/night_stream.sh                # calibration, then the controller
```
