# P3 controller: calibration and evaluation, per application

The controller (`controller/controller.py`) reads a signal of one cgroup every
2 s (swap-in rate or PSI) and moves `memory.high` up or down. With
`--target N --calibration TABLE` it turns a slowdown target of N% into signal
thresholds, from an offline calibration made **on the same machine**:

1. **Calibration**: the application with fixed `memory.high` limits close to its
   footprint, no controller. For each limit: slowdown, swap-in rate, PSI.
2. **Table**: `controller/calibrate.py` turns these runs into a table
   (limit, swap-in rate, slowdown, PSI).
3. **Controller runs**: the application starts at the footprint and the
   controller adjusts `memory.high`, once per policy and slowdown target.

Calibration and controller runs must be on the same VM: the slowdown for a given
limit changes a lot between machines (memcached at 70%: 158% on a 12-CPU VM,
about 360% on a 6-CPU VM).

First, once per boot, the usual `prepare` of the application.

## STREAM (1 thread)

```bash
./workloads/stream/run_stream.sh prepare
./workloads/stream/run_stream.sh ctrl-calib 1        # max + 513 512 511 510 508 505 MiB, 2 repeats
./workloads/stream/run_stream.sh ctrl-table 1        # prints the table, writes results/stream/ctrl-calib-1t.csv
./workloads/stream/run_stream.sh ctrl 1 swap 513 5 10 20 30 50 100 200
./workloads/stream/run_stream.sh ctrl 1 psi  513 5 10 20 30 50 100 200
```

- Runs use 300 STREAM rounds (`CTRL_ITER`) so that a run lasts long enough for
  the controller, 2 repeats (`CTRL_REPEATS`) and a 900 s watchdog (`CTRL_TIMEOUT`).
- Other limits: `ctrl-calib 1 512.5 511 509 ...` (MiB, multiples of 4 KiB).
- Results: `results/stream/raw/ctrl/`, one JSON file per calibration or target,
  and one `.decisions.csv` per controller run.

## PageRank (1 thread)

```bash
./workloads/pagerank/run_pagerank.sh prepare
./workloads/pagerank/run_pagerank.sh ctrl-calib 1    # max + 99.5 99 98.5 98 97 96 % of the footprint
./workloads/pagerank/run_pagerank.sh ctrl-table 1
./workloads/pagerank/run_pagerank.sh ctrl 1 swap 99.5 5 10 20 30 50 100 200
./workloads/pagerank/run_pagerank.sh ctrl 1 psi  99.5 5 10 20 30 50 100 200
```

- Runs use 40 PageRank trials (`CTRL_TRIALS`), 2 repeats, a 1800 s timeout.
- The controller never goes below 80% of the footprint (PageRank stalls below
  about 78%), and moves `memory.high` by 2-4 MiB.
- Results: `results/pagerank/raw/ctrl/`.

## memcached (1 thread)

```bash
export DATA_MB=720 ITEM_MB=2048 MODE=medium THREADS=1 SERVER_CPUS=1,2 CLIENT_THREADS=16 CLIENT_CPUS=3-5 WARMUP=1 DURATION=60
REPEATS=3 SHUFFLE=1 CONFIGS="infinity 980M 960M 940M 920M 894M" bash workloads/memcached/sweep.sh
python3 controller/calibrate.py --duration 60 --out controller/calib_memcached.csv results/controller/sweep_*.csv
REPEATS=2 SHUFFLE=1 CTRL_START=1000M CALIB=controller/calib_memcached.csv \
CONFIGS="infinity swap5 swap10 swap20 swap30 swap50 swap100 swap200 psi5 psi10 psi20 psi30 psi50 psi100 psi200" \
bash workloads/memcached/sweep.sh
```

## Plot

```bash
# STREAM or PageRank: convert, then plot (log scale for large slowdowns)
python3 controller/json_to_sweep.py --app stream --out /tmp/stream.csv results/stream/raw/ctrl/*.json
python3 controller/plot_tradeoff.py /tmp/stream.csv --log-y --out stream_tradeoff.png
```
