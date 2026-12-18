# PageRank results

PageRank runs at full speed until about 1 MiB under its full memory use, then it is several times
slower. The controller finds almost nothing to save (0.2% of RAM at most).

| Section | Runs | Data |
| --- | --- | --- |
| [Fixed limits](#fixed-limits) | 12 December, 8 limits, 1, 2, 4 and 8 threads | [fixed-limits.txt](fixed-limits.txt), [raw/fixed-limits/](raw/fixed-limits/) |
| [Controller](#controller) | 13 December, 4 targets, 3 policies, 1 thread | [controller-1t.csv](controller-1t.csv), [controller-mean-1t.csv](controller-mean-1t.csv), [calibration-1t.csv](calibration-1t.csv), [raw/controller/](raw/controller/) |
| [Older runs](#older-runs) | 1 to 13 December | [old/](old/) |

## Setup

- `pr` from the GAP benchmark suite on `kron22.sg`, a generated graph of 2^22 nodes. Huge pages are off.
- The trials are measured, loading the graph is not.
- **Fixed limits**: VM with 12 CPUs, 5 trials per run, tracer on, three runs per setting. Without a
  limit PageRank uses 558.1 MiB.
- **Controller**: another VM with 8 CPUs, 40 trials per run, tracer off, two runs per setting. There,
  PageRank uses 557.1 MiB.

## Fixed limits

![Slowdown of PageRank at each limit](graphs/limits.png)

The graph shows the calibration runs of the controller (total time of the trials, means of three runs).
The tables below are the 12-CPU runs, medians of three runs. The columns are defined in [results/README.md](../README.md#definitions).

### Performance, RAM saved and PSI

| Threads | Limit (MiB) | Trials/s | Slowdown (×) | RAM saved (%) | PSI full (%) |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | none | 0.437 | 1.0 | 0.0 | 0.0 |
| 1 | 558 (99.9%) | 0.444 | 0.98 | 0.3 | 0.0 |
| 1 | 557 (99.8%) | 0.437 | 1.00 | 0.3 | 0.0 |
| 1 | 556 (99.6%) | 0.114 | 3.84 | 0.4 | 53.1 |
| 1 | 555 (99.4%) | 0.117 | 3.75 | 0.6 | 47.5 |
| 1 | 554 (99.2%) | 0.110 | 3.96 | 0.7 | 51.3 |
| 1 | 553 (99%) | 0.099 | 4.40 | 0.9 | 59.5 |
| 1 | 547 (98%) | 0.036 | 12.22 | 2.0 | 68.8 |
| 1 | 530 (95%) | 0.037 | 11.88 | 5.0 | 46.2 |
| 2 | none | 0.882 | 1.0 | 0.0 | 0.0 |
| 2 | 558 (99.9%) | 0.898 | 0.98 | 0.4 | 0.0 |
| 2 | 557 (99.8%) | 0.873 | 1.01 | 0.3 | 0.5 |
| 2 | 556 (99.6%) | 0.223 | 3.95 | 0.4 | 60.9 |
| 2 | 555 (99.4%) | 0.236 | 3.74 | 0.6 | 57.4 |
| 2 | 554 (99.2%) | 0.195 | 4.52 | 0.7 | 62.1 |
| 2 | 553 (99%) | 0.185 | 4.76 | 0.9 | 63.0 |
| 2 | 547 (98%) | 0.069 | 12.87 | 2.0 | 76.9 |
| 2 | 530 (95%) | 0.071 | 12.42 | 5.0 | 51.2 |
| 4 | none | 1.775 | 1.0 | 0.0 | 0.0 |
| 4 | 558 (99.9%) | 1.788 | 0.99 | 0.4 | 0.0 |
| 4 | 557 (99.8%) | 1.746 | 1.02 | 0.4 | 0.4 |
| 4 | 556 (99.6%) | 0.558 | 3.18 | 0.4 | 51.5 |
| 4 | 555 (99.4%) | 0.462 | 3.84 | 0.6 | 55.8 |
| 4 | 554 (99.2%) | 0.410 | 4.33 | 0.8 | 61.7 |
| 4 | 553 (99%) | 0.384 | 4.62 | 0.9 | 61.4 |
| 4 | 547 (98%) | 0.140 | 12.72 | 2.0 | 78.1 |
| 4 | 530 (95%) | 0.144 | 12.36 | 5.0 | 54.9 |
| 8 | none | 3.650 | 1.0 | 0.0 | 0.0 |
| 8 | 558 (99.9%) | 3.685 | 0.99 | 0.8 | 0.4 |
| 8 | 557 (99.8%) | 1.022 | 3.57 | 0.3 | 55.3 |
| 8 | 556 (99.6%) | 0.908 | 4.02 | 0.5 | 55.0 |
| 8 | 555 (99.4%) | 0.835 | 4.37 | 0.6 | 58.7 |
| 8 | 554 (99.2%) | 0.820 | 4.45 | 0.8 | 61.5 |
| 8 | 553 (99%) | 0.717 | 5.09 | 1.0 | 63.9 |
| 8 | 547 (98%) | 0.288 | 12.69 | 2.0 | 76.4 |
| 8 | 530 (95%) | 0.285 | 12.79 | 5.0 | 53.9 |

### Zswap

Only the limits where PageRank swaps.

| Threads | Limit (MiB) | Swap-ins/s | Compression / decompression ratio | Compress, mean / P99 (µs) | Decompress, mean / P99 (µs) | Time in zswap (% of the run) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 556 (99.6%) | 21,796 | 1.26 / 1.26 | 16.2 / 38.9 | 8.4 / 25.6 | 50.2 |
| 1 | 555 (99.4%) | 21,375 | 1.27 / 1.27 | 16.3 / 38.9 | 8.5 / 27.6 | 49.5 |
| 1 | 554 (99.2%) | 21,448 | 1.27 / 1.27 | 16.4 / 38.9 | 8.5 / 27.6 | 49.9 |
| 1 | 553 (99%) | 22,476 | 1.27 / 1.27 | 16.4 / 38.9 | 8.5 / 27.6 | 52.8 |
| 1 | 547 (98%) | 28,154 | 1.26 / 1.26 | 16.4 / 38.9 | 8.5 / 27.6 | 68.8 |
| 1 | 530 (95%) | 28,634 | 1.24 / 1.24 | 16.4 / 38.9 | 8.5 / 27.6 | 70.0 |
| 2 | 556 (99.6%) | 41,969 | 1.26 / 1.26 | 16.8 / 34.8 | 8.6 / 25.6 | 93.9 |
| 2 | 555 (99.4%) | 39,522 | 1.27 / 1.27 | 17.0 / 38.9 | 8.8 / 27.6 | 89.6 |
| 2 | 554 (99.2%) | 42,798 | 1.27 / 1.26 | 17.0 / 38.9 | 8.8 / 27.6 | 98.7 |
| 2 | 553 (99%) | 43,418 | 1.27 / 1.27 | 17.0 / 38.9 | 8.8 / 27.6 | 100.9 |
| 2 | 547 (98%) | 53,626 | 1.26 / 1.26 | 17.0 / 38.9 | 9.0 / 27.6 | 134.2 |
| 2 | 530 (95%) | 54,910 | 1.23 / 1.23 | 17.0 / 38.9 | 8.9 / 27.6 | 136.1 |
| 4 | 556 (99.6%) | 66,216 | 1.25 / 1.25 | 18.0 / 38.9 | 9.3 / 27.6 | 136.7 |
| 4 | 555 (99.4%) | 74,451 | 1.27 / 1.26 | 18.1 / 38.9 | 9.3 / 27.6 | 159.4 |
| 4 | 554 (99.2%) | 78,921 | 1.27 / 1.27 | 17.9 / 38.9 | 9.3 / 27.6 | 172.1 |
| 4 | 553 (99%) | 79,440 | 1.27 / 1.27 | 18.0 / 38.9 | 9.3 / 27.6 | 176.7 |
| 4 | 547 (98%) | 101,547 | 1.26 / 1.26 | 17.8 / 38.9 | 9.3 / 27.6 | 254.4 |
| 4 | 530 (95%) | 103,583 | 1.25 / 1.25 | 17.7 / 38.9 | 9.3 / 27.6 | 255.8 |
| 8 | 557 (99.8%) | 115,416 | 1.24 / 1.24 | 19.7 / 43.0 | 10.3 / 29.7 | 219.2 |
| 8 | 556 (99.6%) | 130,166 | 1.25 / 1.25 | 19.2 / 43.0 | 10.0 / 27.6 | 246.8 |
| 8 | 555 (99.4%) | 132,780 | 1.25 / 1.25 | 19.6 / 43.0 | 10.1 / 29.7 | 262.9 |
| 8 | 554 (99.2%) | 136,180 | 1.27 / 1.27 | 19.5 / 43.0 | 10.0 / 29.7 | 267.3 |
| 8 | 553 (99%) | 142,850 | 1.27 / 1.27 | 19.4 / 43.0 | 9.9 / 29.7 | 292.3 |
| 8 | 547 (98%) | 183,925 | 1.26 / 1.26 | 19.1 / 38.9 | 9.9 / 27.6 | 454.8 |
| 8 | 530 (95%) | 186,078 | 1.24 / 1.24 | 19.0 / 43.0 | 9.9 / 29.7 | 459.4 |

### Observations

- The slowdown jumps from 1.0 to 3.8 times between 557 and 556 MiB at 1 thread. With 8 threads it starts
  one limit earlier.
- PageRank reads its whole graph at every iteration. The kernel evicts the page used the longest time
  ago, and that is the page needed next. So a small lack of RAM is enough to swap all the time.
- The compression ratio is only about 1.25. At best zswap could save about 20% of the RAM.
- PSI full falls between 547 and 530 MiB while the slowdown stays the same.

## Controller

1 thread, means of two runs. The reference is the three runs without a limit made at the end of the
session.

![PageRank with the controller](graphs/controller.png)

The result depends on how the 40 trials become one number, so we give both.

**Median trial** ([controller-1t.csv](controller-1t.csv)). It leaves out the
few very slow trials:

| Target | swap | psi | combined |
| ---: | ---: | ---: | ---: |
| 10% | 4.8% | -1.6% | -5.5% |
| 30% | 0.3% | -2.1% | -4.3% |
| 100% | 0.9% | 0.1% | 0.2% |
| 200% | 0.0% | -1.0% | 4.7% |

**Total time** ([controller-mean-1t.csv](controller-mean-1t.csv)), which counts them. This is how we
measure memcached and STREAM:

| Target | swap | psi | combined |
| ---: | ---: | ---: | ---: |
| 10% | 11.9% | 4.7% | -1.1% |
| 30% | 4.8% | -2.1% | -4.4% |
| 100% | 4.3% | 2.2% | 3.4% |
| 200% | 40.7% | 20.2% | 23.1% |

### Observations

- No RAM saved: 0.1 to 0.2% in every run.
- The typical trial is not slower. But the controller sometimes goes a little too low, and the trials
  that run at that moment take up to 12 s instead of 1.9 s. With a 200% target, the total time is 20 to
  41% longer.
- The runs vary a lot: `swap` at 200% gave 17% and 64% of extra time. In the second run, 13 of the 40
  trials were slow.
- A fixed limit is far worse: 555 MiB makes PageRank 2.4 times slower.

## Older runs

| Folder | What it is | What it adds |
| --- | --- | --- |
| [old/first-runs/](old/first-runs/README.md) | Limits from 95% to 80%, 10 December | The only runs at 80 to 90%, the tracer overhead, and why PageRank cannot go below 78% |
| [old/first-sweeps/](old/first-sweeps/README.md) | Smaller graph, 8 limits, 1 December, 1 thread | The only runs with a hard limit (`memory.max`), which kills PageRank just under its full memory use |
| [old/kron20-runs/](old/kron20-runs/README.md) | Smaller graph, 3 limits, 10 December | The slowdown is abrupt on another graph too |
| [old/controller-v1/](old/controller-v1/) | First version of the controller | Shows the version before. In total time it was 12 to 19% slower on average, against 5 to 15% now |

## Reproduce

Set up the VM first ([docs/setup.md](../../docs/setup.md)). New runs go to `runs/`, which Git ignores.

```bash
bash run_limits.sh pagerank                          # fixed limits
bash workloads/pagerank/night_pagerank.sh            # calibration, then the controller
```

To make the CSVs of this folder again from `raw/controller/`, from the top of the repository
(`fixed-limits.txt` and the graphs: see [results/README.md](../README.md#make-everything-again-from-the-raw-data)):

```bash
R=results/pagerank; C=$R/raw/controller
python3 -B controller/json_to_sweep.py --app pagerank --time median --out $R/calibration-runs-1t.csv $C/ctrl-calib-1t.json
python3 -B controller/json_to_sweep.py --app pagerank --time mean --out $R/calibration-runs-mean-1t.csv $C/ctrl-calib-1t.json
python3 -B controller/calibrate.py --baseline mean --out $R/calibration-1t.csv $R/calibration-runs-1t.csv
python3 -B controller/json_to_sweep.py --app pagerank --time median --out $R/controller-1t.csv $C/ctrl-baseline-end-1t-v3.json $C/ctrl-{swap,psi,combined}-t*-1t-v3.json
python3 -B controller/json_to_sweep.py --app pagerank --time mean --out $R/controller-mean-1t.csv $C/ctrl-baseline-end-1t-v3.json $C/ctrl-{swap,psi,combined}-t*-1t-v3.json
```
