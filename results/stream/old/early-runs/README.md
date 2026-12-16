# STREAM: early runs (24 November to 2 December)

> What we ran on STREAM before the [first runs](../first-runs/README.md).

| Folder | What was run | Contents |
| --- | --- | --- |
| [1-variant/](1-variant/REPORT.md) | Our own version of STREAM ([stream-variant.c](1-variant/stream-variant.c)), not the original. 480 to 520 MiB, zstd, lz4 and lzo, zswap on and off | Report. Raw files in `solo-results.tar.gz` |
| [2-psi-sweeps/](2-psi-sweeps/REPORT.md) | Original STREAM, 516 to 540 MiB, zstd, lz4 and lzo, tracer on and off | Report. 15 s timeout |
| [3-no-swap/](3-no-swap/) | Same limits, 60 s timeout, tracer on | No swap at all: STREAM alone uses less than 516 MiB |
| [4-first-report/](4-first-report/REPORT.md) | 500 to 530 MiB, zswap with the tracer on and off, and disk swap, 3 trials | Report |
| [5-repeat/](5-repeat/) | 4-first-report again, to see if it repeats | With the tracer: 1 to 8 threads, 7 limits. Without: 1 thread, 500 to 512 MiB |

What they show:

- **The slowdown starts between 513 and 514 MiB**, at every thread count. In `4-first-report`, 1 thread takes 31.5 s
  at 513 MiB and 1.0 s at 514 MiB. The later runs found the same place.
- **lz4 and lzo** were only tested here. All the later runs use zstd.

In `1-variant/`, `ring4-solo-latency.txt` is an output of the tracer and `stream-smoke.log` is the first time we
ran STREAM. The large files are compressed (`.json.gz`).
