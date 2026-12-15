# memcached: first runs (2 and 3 December)

> These runs were done again on 12 December with 8 limits instead of 3: see
> [the memcached results](../../README.md). We keep them for the [tracer overhead](#tracer-overhead).

`summary.txt` has one line per run and the averages,
made by `summary.py`. The run files are in `raw/`, with the logs of everything the
runs printed (`2026-12-02_log_1_and_2_threads.txt`,
`2026-12-03_log_4_and_8_threads.txt`, `2026-12-03_log_4_threads_no_tracer.txt`).

## Setup

- Code: branch `memcached-eval`, run with `workloads/memcached/run_series.sh`.
  1 and 2 threads: commit `b10d383`, 2026-12-02 from 19:49 to 20:47.
  4 and 8 threads: commit `d672fb1` (only results added), 2026-12-03 from 17:32
  to 18:37.
- VM: Linux 7.1, 12 CPUs, zswap with zstd, writeback off, `vm.page-cluster` 0,
  laptop on the charger.
- memcached: 720 MiB of keys and values (3,282,498 keys, 30-byte keys, 200-byte
  values, `medium` compressibility), hash table of 2^22 buckets, on CPUs 2-5.
  Footprint without a limit (`memory.peak`): 993.4 MiB.
- Client: 16 threads on CPUs 6-11, only gets, Zipfian keys (skew 0.99).
- Each run: fill, warm-up until memcached's crawler has scanned the data once, then
  60 s of measurement with the tracer.
- Limits (`memory.high`): none, 894M, 695M and 497M (90%, 70% and 50% of the
  footprint). Three runs for each limit and thread count, 48 runs in all.

## Results

Averages of the three runs. The three runs of a setting are within 2% of each
other, except the ones listed under "Spread" below.

| Threads | Limit | Requests/s | Slowdown | DRAM savings | p99 | PSI full | Time in zswap |
|---|---|---|---|---|---|---|---|
| 1 | none | 185,483 | 0% | 0% | 165 us | 0% | 0% |
| 1 | 894M | 129,767 | 43% | 10% | 979 us | 21% | 19% |
| 1 | 695M | 71,889 | 158% | 30% | 2,742 us | 38% | 41% |
| 1 | 497M | 40,935 | 353% | 50% | 3,059 us | 46% | 55% |
| 2 | none | 363,389 | 0% | 0% | 85 us | 0% | 0% |
| 2 | 894M | 237,180 | 53% | 10% | 132 us | 23% | 48% |
| 2 | 695M | 133,100 | 173% | 30% | 2,400 us | 39% | 82% |
| 2 | 497M | 72,184 | 403% | 50% | 2,990 us | 49% | 109% |
| 4 | none | 581,134 | 0% | 0% | 58 us | 0% | 0% |
| 4 | 894M | 338,552 | 72% | 10% | 94 us | 31% | 112% |
| 4 | 695M | 209,431 | 177% | 30% | 2,120 us | 44% | 182% |
| 4 | 497M | 126,532 | 359% | 50% | 2,834 us | 54% | 227% |
| 8 | none | 525,204 | 0% | 0% | 71 us | 0% | 0% |
| 8 | 894M | 309,533 | 70% | 10% | 273 us | 28% | 110% |
| 8 | 695M | 187,537 | 180% | 30% | 2,002 us | 42% | 193% |
| 8 | 497M | 119,321 | 340% | 50% | 2,823 us | 51% | 244% |

- Slowdown: requests/s without a limit / requests/s with the limit - 1, for the
  same number of threads.
- DRAM savings: 1 - average `memory.current` during the run with the limit /
  without.
- PSI full: share of the run during which all of memcached's tasks waited for
  memory (`memory.pressure`).
- Time in zswap: the tracer's total compression and decompression time during the
  run, as a share of the 60 s. It adds up all threads, so it can go above 100%.
  Divided by the CPUs memcached used (1, 2, 4 and 4), it is about 19-28% at 894M,
  41-48% at 695M and 55-61% at 497M.

## Compression ratio and latency

From the tracer, averages of the three runs. The percentiles are the middle of the histogram bucket
that holds them.

| Threads | Limit | Compression / decompression ratio | Compress: mean / P50 / P95 / P99 (µs) | Decompress: mean / P50 / P95 / P99 (µs) |
|---|---|---|---|---|
| 1 | 894M | 2.42 / 2.42 | 17.0 / 15.9 / 22.2 / 37.5 | 7.1 / 6.9 / 9.0 / 16.9 |
| 1 | 695M | 2.44 / 2.44 | 16.6 / 15.9 / 21.5 / 34.8 | 7.1 / 6.9 / 9.7 / 17.4 |
| 1 | 497M | 2.47 / 2.47 | 16.7 / 15.9 / 21.5 / 36.2 | 7.3 / 6.9 / 10.4 / 17.4 |
| 2 | 894M | 2.39 / 2.39 | 18.5 / 17.4 / 25.6 / 37.5 | 7.9 / 7.4 / 11.4 / 17.4 |
| 2 | 695M | 2.41 / 2.42 | 18.0 / 17.4 / 23.6 / 34.8 | 7.5 / 7.4 / 9.7 / 17.4 |
| 2 | 497M | 2.45 / 2.45 | 18.1 / 17.4 / 23.6 / 34.8 | 7.8 / 7.4 / 10.8 / 17.4 |
| 4 | 894M | 2.36 / 2.36 | 21.6 / 19.5 / 27.6 / 38.9 | 9.7 / 7.9 / 11.8 / 19.5 |
| 4 | 695M | 2.38 / 2.38 | 21.2 / 19.5 / 27.6 / 38.9 | 9.0 / 7.9 / 11.8 / 18.1 |
| 4 | 497M | 2.43 / 2.43 | 20.8 / 19.5 / 27.6 / 38.9 | 8.6 / 7.9 / 11.8 / 18.8 |
| 8 | 894M | 2.36 / 2.36 | 22.8 / 19.5 / 27.6 / 55.3 | 11.2 / 7.9 / 12.5 / 21.5 |
| 8 | 695M | 2.38 / 2.38 | 22.0 / 19.5 / 27.6 / 45.7 | 11.2 / 7.9 / 11.8 / 20.1 |
| 8 | 497M | 2.43 / 2.43 | 22.0 / 19.5 / 27.6 / 43.0 | 11.6 / 7.9 / 12.8 / 21.5 |
- The time per page does not depend on the limit. It grows with the thread count: 17 µs to compress with
  1 thread, 22 to 23 µs with 8.

## Spread

- 4 threads, no limit: 552,413 to 598,207 requests/s (8%).
- 8 threads, 695M: 181,574 to 190,845 (5%).
- 4 threads, 695M: 205,102 to 212,781 (4%).
- All other settings: within 2%.

## Observations

- Without a limit, 2 threads were almost twice as fast as 1, and 4 threads 1.6
  times as fast as 2. 8 threads were 10% slower than 4: memcached has only 4 CPUs
  (2-5), so 8 threads share them.
- With 4 server threads, the client may limit the speed without a limit: a test
  with 24 client threads gave 635k requests/s instead of about 593k with 16. If so,
  the 4-thread slowdowns are a little too low.
- The slowdown grows a little with more threads at 90% (43%, 53%, 72%, 70%), and
  is about the same at 70% (158-180%) and 50% (340-403%).
- The DRAM savings equal the cut: memcached's memory stays at the limit.
- The compression ratio was about 2.4:1 in every run, both for the pages stored
  in zswap (`memory.stat`) and for the pages read back during the run (tracer).
- memcached's request threads (`mc-worker`) did most of the compressions. The rest
  were done by memcached's LRU maintainer thread (`mc-lrumaint`). At 894M its share
  grows with the thread count: 2%, 20%, 33% and 30%. At 497M it is 1-4%.
- The tracer's page counts matched the kernel's (`zswpout`, `zswpin`) in every run,
  nothing was written to disk swap, and `summary.py` found no problem in any run.

## Tracer overhead

12 more runs with 4 server threads and the tracer off (`TRACE=0`), same settings
otherwise (2026-12-03 from 18:52 to 19:23, commit `d672fb1`, log
`2026-12-03_log_4_threads_no_tracer.txt`). Averages of three runs, with the
lowest and highest run:

| Limit | Tracer on | Tracer off | Off / on - 1 |
|---|---|---|---|
| none | 581,134 (552,413-598,207) | 595,374 (586,134-605,510) | +2.5% |
| 894M | 338,552 (337,344-340,892) | 335,246 (333,946-336,457) | -1.0% |
| 695M | 209,431 (205,102-212,781) | 207,135 (203,031-210,048) | -1.1% |
| 497M | 126,532 (126,206-126,946) | 129,799 (127,955-132,626) | +2.6% |

- The differences are between -1% and +3%, about the size of the spread between
  runs of the same setting.
- Without a limit the tracer's probes never run (no zswap activity), so the +2.5%
  there is run-to-run variation (one traced run at 552k), not tracer cost.
- At 894M and 695M the runs with the tracer were slightly faster, so the tracer's
  cost is below what these runs can measure.
- At 497M, where zswap is used most (about 77,000 pages read back per second), the
  runs without the tracer were 2.6% faster and the ranges do not overlap. This is
  the clearest estimate of the tracer's cost: about 3% at the highest zswap load.
- p99 response times under a limit were within 4% with and without the tracer
  (58 against 54 us without a limit).
- So the slowdowns and DRAM savings in the main table are not changed much by the
  tracer: at most a few percent of requests/s.

## Reproduce

The VM needs the kernel built with `make kernel` (Linux 7.1 with
`env/ring4.config`: zswap on by default, with zstd), a swap device, memcached
1.6.40 and bpftrace 0.25. Give the VM 12 CPUs.

After every boot of the VM, turn off swap readahead, so that each fault reads
back one page, and let systemd-oomd ignore the memory pressure of the user's
session, so that it does not kill memcached during long series:

~~~bash
sudo sysctl -w vm.page-cluster=0
sudo systemctl set-property --runtime user@$(id -u).service ManagedOOMMemoryPressure=auto
~~~

Then run from the repository root, with the laptop on the charger. Each series
runs the four limits three times, takes about 30 minutes, asks for the sudo
password once (for the tracer), and builds the client if needed:

~~~bash
THREADS=1 bash workloads/memcached/run_series.sh
THREADS=2 bash workloads/memcached/run_series.sh
THREADS=4 bash workloads/memcached/run_series.sh
THREADS=8 bash workloads/memcached/run_series.sh
THREADS=4 TRACE=0 bash workloads/memcached/run_series.sh
~~~

The last line is the series without the tracer. Each run is saved in
`runs/memcached/`, which Git ignores. Copy the runs to `raw/` and make the
summary again:

~~~bash
python3 workloads/memcached/summary.py results/memcached/old/first-runs/raw/*.json > results/memcached/old/first-runs/summary.txt
~~~
