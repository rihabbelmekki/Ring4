# Results

How much RAM can each workload give up, and how much slower does it get?

| Folder | What is in it |
| --- | --- |
| [memcached/](memcached/README.md) | Fixed limits, controller, older runs |
| [pagerank/](pagerank/README.md) | Same |
| [stream/](stream/README.md) | Same |
| [together/](together/README.md) | The three at the same time |
| [graphs/](graphs/) | The graphs of this page. `python3 results/make_graphs.py` draws all of them again |

Each workload folder is organized the same way:

| Path | What it is |
| --- | --- |
| `README.md`, `graphs/` | The results to read |
| `fixed-limits.txt` | One line per thread count and limit |
| `calibration-1t.csv`, `controller-1t.csv` | What the controller used, and what it gave (one line per run) |
| `raw/` | The files written by the benchmarks |
| `old/` | Runs that we did again later, but that still show something |

## Which data is current

| | Fixed limits | Controller |
| --- | --- | --- |
| memcached | 12 December, 8 limits | 13 December, 4 targets |
| PageRank | 12 December, 8 limits | 13 December, 4 targets, cliff mode |
| STREAM | 12 December, 8 limits | 14 December, 8 targets, cliff mode started at 513.25 MiB |

The fixed limits of the three workloads were measured in one night on one VM. Each controller was run on
another VM with its own calibration. So compare fixed limits together, or a controller with the fixed limits
of the same VM, but not across the two.

## Each workload alone

![Slowdown of each workload](graphs/slowdown.png)

- memcached slows down gradually.
- PageRank and STREAM slow down abruptly, just under their full memory use.
- The shape is the same at every thread count.

## Why: the number of pages, not the time per page

![What differs between the workloads](graphs/tracer.png)

![Time per page](graphs/latency.png)

- STREAM compresses best (159 times) and has the fastest pages. It is still the slowest workload.
- More threads make each operation a little longer, at most about 1.6 times.

![PSI and swap-ins against the slowdown](graphs/signals.png)

- The swap-in rate rises with the slowdown for the three workloads.
- PSI does it for memcached only. For PageRank and STREAM it falls at the smallest limits.

## The controller

![RAM saved and slowdown](graphs/tradeoff.png)

- memcached: up to 45% of RAM saved, on the same line as the fixed limits, and always under the target.
- PageRank and STREAM: nothing to save. A fixed limit 1 MiB too low is many times slower. The controller
  avoids that.

## Cost

`cost = a × RAM + b × slowdown`, with a + b = 1. RAM is a fraction of the full memory use, and the slowdown is a
fraction too (1 means twice as slow). No limit costs `a`.

![Cost for every weight](graphs/cost.png)

Each area covers all the settings that we ran, from the cheapest to the most expensive.

memcached, the cheapest setting for each weight:

| a / b | No limit | Best fixed limit | Best controller setting |
| ---: | ---: | ---: | ---: |
| 0.25 / 0.75 | 0.25 | 0.30 (963 MiB) | 0.29 (psi, 10% target) |
| 0.5 / 0.5 | 0.50 | 0.52 (963 MiB) | 0.52 (psi, 10% target) |
| 0.75 / 0.25 | 0.75 | 0.74 (665 MiB) | 0.72 (swap, 200% target) |
| 0.9 / 0.1 | 0.90 | 0.64 (498 MiB) | 0.64 (psi, 200% target) |
| 1 / 0 | 1.00 | 0.50 (498 MiB) | 0.55 (psi, 200% target) |

- memcached: a limit is worth it when RAM matters at least 3 times more than speed (a = 0.75).
- PageRank and STREAM: no limit is the best choice, unless speed does not matter at all.
- The best settings are chosen after the runs. All the weights are in [cost.csv](cost.csv).

## Definitions

Same names everywhere, unless a page says otherwise.

- **Limit**: the `memory.high` of the workload's cgroup. The kernel slows the workload down instead of killing it.
- **Full memory use**: the memory with no limit. 993 MiB for memcached, 558 for PageRank, 513 for STREAM.
- **Slowdown (×)**: speed with no limit / speed with the limit, for the same thread count. 2 means twice as
  slow. As a percentage it is `100 × (slowdown - 1)`.
  - memcached: requests per second.
  - PageRank: trials per second.
  - STREAM: rounds per second for the fixed limits, time of the whole job for the controller.
- **RAM saved (%)**: `100 × (1 - average memory / full memory use)`.
- **PSI full (%)**: share of the time when all the tasks of the workload wait for memory.
- **Swap-ins/s**: pages read back from zswap per second.
- **Compression ratio**: size of the pages / size of their compressed copies, when they are written. The
  decompression ratio is the same for the pages read back.
- **Compress, decompress (µs)**: time of one zswap operation, from the [tracer](../docs/tracer.md). P99: 99% of the
  operations are faster.
- **Time in zswap (%)**: total time of these operations / time of the run. It adds up all the threads, so it
  can go above 100%.

In all the runs, zswap uses zstd, writeback to disk is off and `vm.page-cluster` is 0. The exception is disk swap in
the first STREAM runs.

## Make everything again from the raw data

```bash
python3 results/summary.py                           # fixed-limits.txt and together/summary.txt
python3 results/signals.py > results/signals.txt     # signals and time per page
python3 results/make_graphs.py                       # graphs and cost.csv
```
