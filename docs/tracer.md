# Tracer

[`tracer/bpftrace/zswaplat.bt`](../tracer/bpftrace/zswaplat.bt) measures how long zswap takes to compress and
decompress each page, and for which cgroup.

```bash
make trace          # needs root, Ctrl-C prints the results
```

The benchmark scripts start and stop it on their own.

## How it works

| Probe on | What we get |
| --- | --- |
| `zswap_compress`, entry and exit | Time to compress one page, compressed size, rejected pages |
| `zswap_decompress`, entry and exit | Time to decompress one page, compressed size |
| `zswap_store_page` | The cgroup that owns the page |
| `zswap_writeback_entry` | Whether a decompression is a swap-in or a writeback to disk |

The owner matters: the task that compresses a page is not always the one that owns it. A kernel thread or
another cgroup can do the work.

## What it prints

For each cgroup:

- a histogram of the compression and decompression times (8 buckets per power of two),
- the number of pages and of compressed bytes, which give the compression ratio,
- the name of the tasks that did the work.

The list of the maps is at the top of the script.

## Is it right?

- **Test program**: `make run` pages out a known amount of memory in three ways (by itself, by another process,
  and with writeback to disk) and prints the kernel's counters next to the tracer's.
- **Every real run** is compared with the kernel's counters `zswpout` and `zswpin`. They were equal in every
  memcached run. A few 8-thread runs of PageRank (3) and STREAM (2) missed some events. Their traces are
  left out of the tables of the first runs.

## What it costs

Same runs with the tracer on and off, from the first runs:

| Workload | Overhead under a limit | Details |
| --- | --- | --- |
| memcached, 4 threads | -1% to +3%, like the noise between two runs | [first runs](../results/memcached/old/first-runs/README.md#tracer-overhead) |
| PageRank, 4 threads | +4% to +7% | [first runs](../results/pagerank/old/first-runs/README.md#tracer-overhead-4-threads-trial-time-tracer-on--off---1) |
| STREAM, 1 to 8 threads | +0.2% to +21.9%, hard to measure: the runs without a limit last under one second | [first runs](../results/stream/old/first-runs/README.md#table-2-zswap-operations-ratios-and-memory-savings) |

## What we learned with it

![What differs between the workloads](../results/graphs/tracer.png)

The time per page does not explain the slowdown. STREAM has the fastest pages and is the slowest workload. What
follows the slowdown is how many pages are swapped in per second.
