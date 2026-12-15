# The three workloads together

memcached, PageRank and STREAM at the same time, in the night of 12 December. [runs.txt](runs.txt) has one
line per run, [summary.txt](summary.txt) the medians.

![Speed when the three run together](graphs/together.png)

## Setup

- VM with 12 CPUs, Linux `7.1.0-ring4`, zswap with zstd, writeback to disk off.
- memcached on CPUs 2-3, its client on CPUs 4-9, STREAM on CPU 10 and PageRank on CPU 11.
- The limit is the `memory.high` of one parent cgroup that holds the three. The kernel chooses whose
  pages it compresses.

## Results

Each application is in its own cgroup, with 1 thread, for 60 seconds. The numbers
are in [runs.txt](runs.txt). Averages of the 3 runs:

| Setting | memcached requests/s | STREAM rounds/s | PageRank trials/s |
|---|---|---|---|
| Each alone, no limit | 182,758 | 14.8 | 0.41 |
| Together, no limit | 136,223 | 14.2 | 0.233 |
| Together, parent limit 1855M (90%) | 61,459 | 13.3 | 0.216 |
| Together, parent limit 1649M (80%) | see below | see below | see below |

- Together without a limit there is no memory pressure at all, but memcached and
  PageRank are still slower than alone.
- With the 90% parent limit, the kernel took the memory from memcached only, in
  all 3 runs. STREAM and PageRank kept their memory.
- With the 80% parent limit the 3 runs differ. In the first one STREAM lost
  memory (8.0 rounds/s). In the two others PageRank lost memory and finished 1
  or 2 trials in 60 seconds (0.017 and 0.033 trials/s). memcached lost memory in
  all three (44,864, 33,506 and 32,592 requests/s).

The parent limits are 90% and 80% of 2,062 MiB, the sum of the average memory of
the three applications in the last run together without a limit.

## What to keep in mind

- Not explained yet: why memcached and PageRank are slower together when no memory is taken from them.
- The controller was not run on the three together. `workloads/corun/` can do it, but it has no results.

## Files

| Path | What it is |
| --- | --- |
| [raw/](raw/) | One file per run (18 runs) |
| [raw/memcached/](raw/memcached/) | The memcached part of the 12 runs that include memcached |
| [raw/log.txt](raw/log.txt) | Everything `run_limits.sh` printed that night, for the runs alone too |

## Reproduce

```bash
bash run_limits.sh together          # new runs go to runs/together
python3 results/together.py          # prints runs.txt from results/together/raw
```

## Older run

[old/](old/) has a first test of 10 December: STREAM and memcached together, 60 s, each with a limit at 90% of its full
memory use. It used the scripts in [workloads/old/combined/](../../workloads/old/combined/).
