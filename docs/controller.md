# Controller

[`controller/controller.py`](../controller/controller.py) adjusts the `memory.high` of one cgroup. You give it
a slowdown target. It takes as much RAM as it can while staying under the target.

## How it works

Every 6 s in our runs (2 s by default):

1. Read the signals of the cgroup: swap-ins per second (smoothed) and PSI.
2. Compare them with two thresholds.
   - Above the high one: give memory back (+3%).
   - Below the low one: take memory, at most 2% (0.5% for PageRank and STREAM). The step gets smaller close
     to the threshold.
   - Between the two: do nothing.
3. Write the new `memory.high`, and log the decision in a CSV file.

**Where the thresholds come from.** The controller does not see the speed of the workload. We first run the
workload with fixed limits (the calibration) and write down the slowdown and the signals at each limit. The
high threshold is the signal at the target, the low one the signal at 80% of the target. The controller also
starts from the limit that gave the target.

The calibration must be done **on the same VM**. memcached at 894 MiB is 42% slower on our 12-CPU VM and 21%
slower on the 6-CPU one.

**Policies**

| Policy | Gives memory back when | Takes memory when |
| --- | --- | --- |
| `swap` | swap-ins are high | swap-ins are low |
| `psi` | PSI is high | PSI is low |
| `combined` | one of the two is high | both are low |

**Cliff mode.** PageRank and STREAM go from full speed to many times slower within 1 MiB. The controller sees it
in the calibration (more than 100 points of slowdown for 1% of memory). Then it reacts at the first decision,
and does not go back under a limit that just caused swap-ins.

## Versions

| Version | What changed | Results |
| --- | --- | --- |
| First (v1) | - | memcached (final), [PageRank](../results/pagerank/old/controller-v1/), [STREAM](../results/stream/old/controller-v1/) |
| Cliff mode (v2) | Reacts at once, keeps a minimum limit | PageRank (final), [STREAM](../results/stream/old/controller-v2/) |
| Cliff mode, higher start (v3) | Same code as v2, started at 513.25 MiB | STREAM (final) |
| In this repository | Starts 1% above the full memory use when no limit is safe, does not raise the limit when swap-ins have stopped, never goes under `memory.min` | **None yet** |

Cliff mode changes nothing for memcached, whose slowdown is gradual.

The PageRank files of v2 are named `-v3`, because an earlier try on a busy VM was called `-v2` (now in `remove/`).

## Run it

First [set up the VM](setup.md). Each script does the calibration, then the controller runs, and takes a few
hours:

```bash
bash workloads/memcached/night_controller.sh
bash workloads/pagerank/night_pagerank.sh
bash workloads/stream/night_stream.sh
```

Or step by step, for STREAM (PageRank has the same commands in `run_pagerank.sh`):

```bash
./workloads/stream/run_stream.sh ctrl-calib 1                       # fixed limits close to 100%
./workloads/stream/run_stream.sh ctrl-table 1                       # writes calibration-1t.csv
./workloads/stream/run_stream.sh ctrl 1 swap 513.25 10 20 30 50     # policy, start limit, targets
```

PageRank's start limit is in % of its full memory use.

For memcached, `sweep.sh` takes the list of runs in `CONFIGS`:

```bash
export DATA_MB=720 ITEM_MB=2048 MODE=medium THREADS=1 SERVER_CPUS=1,2 CLIENT_THREADS=16 CLIENT_CPUS=3-5 WARMUP=1 DURATION=60
REPEATS=3 SHUFFLE=1 CTRL_START=1000M CALIB=results/memcached/calibration-1t.csv \
CTRL_EARLY=1 CTRL_SETTLE=90 CTRL_INTERVAL=6 \
CTRL_ARGS="--start-limit calib --step-mode proportional --cooldown 0 --low-fraction 0.8 --ratio-up 0.03" \
CONFIGS="infinity swap10 swap30 psi10 psi30" bash workloads/memcached/sweep.sh
```

Results go to `runs/`. Set `RESULTS_DIR` to write somewhere else (PageRank and STREAM).

To control any other cgroup by hand:

```bash
python3 controller/controller.py --cgroup /sys/fs/cgroup/NAME --policy swap --iterations 0            # only prints
python3 controller/controller.py --cgroup /sys/fs/cgroup/NAME --policy swap --iterations 0 --apply    # changes memory.high
```

## The scripts

| Script | What it does |
| --- | --- |
| `controller.py`, `metrics.py` | The controller |
| `calibrate.py` | Fixed-limit runs to calibration table |
| `json_to_sweep.py` | STREAM or PageRank result files to one CSV, like memcached's |
| `check_calibration.py` | Puts the controller's runs on the calibration curve |
| `summarize.py` | Summary of decision files |
| `plot_tradeoff.py`, `cost.py` | Quick graphs of one campaign. The published graphs come from `results/make_graphs.py` |
