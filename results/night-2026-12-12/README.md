# Fixed-limit runs of the night of 2026-12-12

One run of `run_limits.sh` on the VM, from 22:44 to 05:59. Every command ended
with exit code 0. Nothing was written to disk swap (`pswpout` and `zswpwb` are 0)
and nothing was killed for lack of memory.

## Files

| Path | What it is |
|---|---|
| `log.txt` | Everything `run_limits.sh` printed |
| `memcached/` | One file per memcached run: 108 runs alone, 12 from the runs together |
| `pagerank/` | `calibration.json` and one file per thread count (27 runs each) |
| `stream/` | One file per thread count (27 runs each) |
| `together/` | One file per run of the applications side by side (18 runs) |
| `summary.py` and the four `*-summary.txt` | One line per setting, with the same columns: one file per application alone, and `together-summary.txt` for each application in the runs together |
| `signals.py`, `signals.txt` | For each application alone: slowdown next to PSI, swap rate and tracer time |
| `together.py`, `together.txt` | One line per run in `together/` |

`python3 summary.py` writes the four summary files again from the raw files.
`python3 signals.py` and `python3 together.py` print the two other `.txt` files.

## Setup

- Code: `main` at commit `b2f8cfd`, no uncommitted changes.
- VM: Linux `7.1.0-ring4`, 12 CPUs, 15 GiB, zswap with zstd, writeback to disk
  off for every cgroup, `vm.page-cluster` 0, laptop on the charger.
- The limit is the cgroup's `memory.high`. Each setting ran 3 times, with the
  tracer on.
- memcached: 720 MiB of data, footprint 993 MiB, limits at 97, 94, 90, 85, 80,
  70, 60 and 50% of the footprint.
- PageRank: `pr` on `kron22.sg`, footprint 558.1 MiB, limits at 99.9, 99.8,
  99.6, 99.4, 99.2, 99, 98 and 95% of the footprint.
- STREAM: three arrays of 512 MiB in total, limits from 508 MiB to 154 MiB.
- Thread counts: 1, 2, 4 and 8 for each application.

## Slowdown of each application alone

All numbers come from `signals.txt` and are medians of the 3 runs. The slowdown
is against the runs without a limit. The three last columns are for 1 thread:
PSI full, pages read back from zswap per second, and the time the tracer
measured inside zswap as a share of the run.

### memcached (slowdown of requests per second)

| Limit | 1 thread | 2 threads | 4 threads | 8 threads | PSI full | zswpin/s | zswap time |
|---|---|---|---|---|---|---|---|
| 963M | 10% | 17% | 25% | 20% | 7.4% | 2201 | 5.4% |
| 934M | 24% | 33% | 48% | 41% | 12.2% | 4682 | 11.4% |
| 894M | 42% | 55% | 80% | 66% | 20.3% | 7769 | 18.7% |
| 844M | 71% | 81% | 121% | 100% | 25.0% | 10634 | 25.7% |
| 795M | 93% | 106% | 150% | 124% | 30.3% | 13214 | 31.4% |
| 695M | 156% | 175% | 196% | 174% | 35.4% | 17101 | 40.6% |
| 596M | 233% | 258% | 241% | 219% | 41.8% | 20043 | 47.5% |
| 497M | 367% | 411% | 389% | 345% | 48.6% | 22423 | 54.2% |

The slowdown rises step by step, and PSI, the swap rate and the zswap time all
rise with it.

### PageRank (slowdown of the time of one trial)

| Limit (% of footprint) | 1 thread | 2 threads | 4 threads | 8 threads | PSI full | zswpin/s | zswap time |
|---|---|---|---|---|---|---|---|
| 99.9 | -2% | -2% | -1% | -1% | 0.0% | 0 | 0.0% |
| 99.8 | 0% | 1% | 2% | 257% | 0.0% | 2 | 0.0% |
| 99.6 | 284% | 295% | 218% | 302% | 53.1% | 21796 | 50.2% |
| 99.4 | 275% | 274% | 284% | 337% | 47.5% | 21375 | 49.5% |
| 99.2 | 296% | 352% | 333% | 345% | 51.3% | 21448 | 49.9% |
| 99 | 340% | 376% | 362% | 409% | 59.5% | 22476 | 52.8% |
| 98 | 1122% | 1187% | 1172% | 1169% | 68.8% | 28154 | 68.8% |
| 95 | 1088% | 1142% | 1136% | 1179% | 46.2% | 28634 | 70.0% |

The slowdown jumps from 0% to about 300% within 1 MiB of limit. No limit gives
a slowdown in between. PSI full falls from 68.8% to 46.2% between the two last
limits while the slowdown stays the same.

### STREAM (slowdown of the time of one round)

The slowdown here uses only the rounds (the sum of the average times of Copy,
Scale, Add and Triad). The benchmark's own summary uses the time of the whole
process, which gives lower numbers.

| Limit | 1 thread | 2 threads | 4 threads | 8 threads | PSI full | zswpin/s | zswap time |
|---|---|---|---|---|---|---|---|
| 508M | 1783% | 1319% | 1275% | 883% | 77.3% | 43627 | 52.2% |
| 498M | 2331% | 2683% | 1912% | 1240% | 78.2% | 44360 | 53.8% |
| 489M | 3307% | 2919% | 2332% | 1464% | 79.5% | 47753 | 56.8% |
| 463M | 6103% | 4716% | 3371% | 2048% | 80.8% | 48989 | 58.9% |
| 411M | 7707% | 5665% | 3980% | 2689% | 65.6% | 49849 | 60.5% |
| 360M | 9331% | 7370% | 4719% | 3023% | 58.2% | 52762 | 64.1% |
| 257M | 9749% | 7691% | 4705% | 3344% | 55.7% | 53557 | 65.1% |
| 154M | 12608% | 9223% | 5773% | 3784% | 55.8% | 53465 | 65.1% |

The smallest slowdown is already 883%. PSI full falls while the slowdown rises.
With 1 thread the swap rate stops rising near 54,000 pages per second.

## The applications together

Each application is in its own cgroup, with 1 thread, for 60 seconds. The numbers
are in `together.txt`. Averages of the 3 runs:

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

- `make memcached` ran one small test run (100,000 keys) at the start of the
  night. It is not part of the series and its file was left out.
- The speed in the summary files is requests per second for memcached, trials
  per second for PageRank and rounds per second for STREAM. PSI, the swap rates
  and the memory cover the 60 s of measurement for memcached, the trials for
  PageRank, and the whole process for STREAM.
- The two last columns of the summary files are the p99 of the time of one zswap
  compression and one decompression, in microseconds, from the tracer. The
  tracer keeps a histogram, so the value is the middle of the bucket that holds
  the p99. With very little swapping (PageRank at 557 MiB) it comes from a few
  hundred operations only.
- In the runs alone, the memcached server has 4 CPUs (2 to 5). So the 8 server
  threads share 4 CPUs, and the 8-thread runs are slower than the 4-thread runs.
- Not explained yet: why PSI full falls at the smallest limits for PageRank and
  STREAM, and why memcached and PageRank are slower together when no memory is
  taken from them.
