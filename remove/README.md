# To remove?

Nothing in this folder is used by the results or the graphs. It is here so that everyone can check
before we delete it. If you want to keep something, say so and we move it back.

Good runs that we only did again in other conditions are not here: they are in the `old/` folders.

**Runs that we cannot trust or use**

| What | Whose | What is wrong |
| --- | --- | --- |
| [pagerank/controller-v2/](pagerank/controller-v2/) (62 files) | Rihab | Busy VM: the time of the same job goes from 1.9 to 3.1 s per trial. No runs of its own at no limit. Done again as v3 on an idle VM |
| [memcached/controller-tests/](memcached/controller-tests/) (18 files) | Zeineb | See below |
| [stream/first-tries/](stream/first-tries/) | Rania | One trial per limit, or stopped early. All the trials of the PSI sweep timed out |
| [stream/shared-cgroup/](stream/shared-cgroup/REPORT.md) | Rania | The benchmark runner was in the same cgroup as STREAM, so about 10 MiB of the memory is not STREAM's |
| [stream/night-fixed-1t.json.gz](stream/) | Rania | 512 MiB with 1000 rounds: both runs timed out |

The memcached tests:

- `sweep_20261210_144403.csv` and its two `decisions_*` files: memcached is slower with no limit than at 980 and 960 MiB,
  so the VM was not stable.
- `sweep_20261201_181248.csv` is empty, and `sweep_20261210_124820.csv` stopped after one run.
- `baseline`, `static`, `dynamic`, `v3_decisions`, `p3-*` and `sweep_20261123_162959.csv`: tests of the very first
  controller (23 November), one run each.
- The other `decisions_*` files have no speed to go with them.

**Code that was never tested**

| What | Whose | Why it is here |
| --- | --- | --- |
| [controller/last-version/](controller/last-version/) (2 files) | Zeineb | Changes made to the controller in the night of 13 to 14 December. We have no runs with them. `controller/` has the version of our last runs |

To discuss. What this version adds:

- When no limit is safe, it starts 1% above the full memory use. This needs a new calibration, made with its `calibrate.py`.
- It does not give memory back when the swap-ins have already stopped.
- It never goes under `memory.min`.

**Files that were replaced**

| What | Whose | Why we do not need it |
| --- | --- | --- |
| [graphs/](graphs/) (12 files) | Rihab, Zeineb, Rania | Old graphs and cost tables in different styles, some in French. Replaced by `results/make_graphs.py` |
| [scripts/](scripts/) (11 files) | Zeineb, Rihab, Rania | See below |

The scripts:

- `run_memcached_ctrl.sh`, `run_memcached_dynamic.sh`, `run_memcached_v3.sh`: old copies of
  `run_memcached.sh`, which now has the controller options.
- `memory_workload.py`: a small test load for the first controller.
- `benchmarks/run.py`: one PageRank trial next to two workloads. Replaced by `workloads/together/`.
- `controller/plot_tradeoff.py` (Zeineb) and `controller/cost.py` (Rihab): they drew the old graphs of RAM against slowdown
  and of the cost. Replaced by `results/make_graphs.py`.

Three more scripts are not replaced. We found no result from them in the repository, so please say if you used them:

- `controller/check_calibration.py` (Zeineb): compares the controller's runs with the calibration.
- `controller/summarize.py` (Zeineb): prints a summary of the controller's decisions.
- `workloads/corun/` (Zeineb): the three workloads together with the controller.

To run one of them again, put it back in its old folder: `controller/` or `workloads/corun/`.

When everyone agrees:

```bash
git rm -r remove
```

The files stay in the Git history.
