# STREAM: early runs (24 November to 2 December)

> Everything we ran on STREAM before the [first runs](../first-runs/README.md). Not used in the report.
> Several of these folders were only on Rania's VM.

| Folder | What was run | State |
| --- | --- | --- |
| [1-variant/](1-variant/REPORT.md) | Our own version of STREAM ([stream-variant.c](1-variant/stream-variant.c)), not the original. 480 to 520 MiB, zstd, lz4 and lzo, zswap on and off | Complete, with a report. Raw files in `solo-results.tar.gz` |
| [2-first-tries/](2-first-tries/) | Original STREAM, first tries | Incomplete: 1 trial per limit, or stopped early. All the trials of the PSI sweep timed out (15 s) |
| [3-psi-sweeps/](3-psi-sweeps/REPORT.md) | Original STREAM, 516 to 540 MiB, zstd, lz4 and lzo, tracer on and off | Complete, with a report. 15 s timeout |
| [4-shared-cgroup/](4-shared-cgroup/REPORT.md) | Same limits, 60 s timeout, tracer on | The runner was in the same cgroup as STREAM, so the memory is about 10 MiB too high |
| [5-no-swap/](5-no-swap/) | Same limits, runner moved out of the cgroup | No swap at all: STREAM alone uses less than 516 MiB |
| [6-first-report/](6-first-report/REPORT.md) | 500 to 530 MiB, zswap with the tracer on and off, and disk swap, 3 trials | Complete, with a report |
| [7-repeat/](7-repeat/) | 6-first-report again, to see if it repeats | Incomplete: without the tracer, it stops after 1 thread at 512 MiB |

What they show:

- **The slowdown starts between 513 and 514 MiB**, at every thread count. In `6-first-report`, 1 thread takes 31.5 s
  at 513 MiB and 1.0 s at 514 MiB. The later runs found the same place.
- **lz4 and lzo** were only tested here. All the later runs use zstd.

In `1-variant/`, `ring4-solo-latency.txt` is an output of the tracer and `stream-smoke.log` is the first time we
ran STREAM. The large files are compressed (`.json.gz`).
