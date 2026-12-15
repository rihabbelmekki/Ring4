# To remove?

Nothing in this folder is used by the results, the report or the graphs. It is here so that everyone can check
before we delete it. If you want to keep something, say so and we move it back.

| What | Whose | Why we do not need it |
| --- | --- | --- |
| [pagerank/first-sweeps/](pagerank/first-sweeps/README.md) (1,416 files) | Rihab | Runs of 1 December. Another graph (kron20), `memory.max` instead of `memory.high`, 1 thread, no tracer. Done again on 10 December |
| [pagerank/controller-v2/](pagerank/controller-v2/) (62 files) | Rihab | Same controller settings as v3, but on a busy VM and without its own runs at no limit |
| [memcached/controller-tests/](memcached/controller-tests/) (42 files) | Zeineb | Early versions of the controller (November to 10 December) and short tuning tests (12 December) |
| [stream/night-fixed-1t.json.gz](stream/) | Rania | STREAM at 512 MiB with 1000 rounds: both runs timed out |
| [graphs/](graphs/) (12 files) | Rihab, Zeineb, Rania | Old graphs and cost tables in different styles, some in French. Replaced by `results/make_graphs.py` |
| [scripts/](scripts/) (5 files) | Zeineb, Rihab, Rania | See below |

The scripts:

- `run_memcached_ctrl.sh`, `run_memcached_dynamic.sh`, `run_memcached_v3.sh`: old copies of
  `run_memcached.sh`, which now has the controller options.
- `memory_workload.py`: a small test load for the first controller.
- `benchmarks/run.py`: one PageRank trial next to two workloads. Replaced by `workloads/together/`.

When everyone agrees:

```bash
git rm -r remove
```

The files stay in the Git history.
