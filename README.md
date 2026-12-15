# Ring4: how much RAM can we take back with zswap?

Zswap compresses the pages that a program does not use and keeps them in RAM. It saves memory, but costs CPU
time each time a page comes back. We measured this cost on three workloads, and wrote a controller that takes
back as much RAM as it can while keeping the slowdown under a target.

CS-477 project, EPFL. Youssef Benhayoun, Rihab Belmekki, Rania Hida, Zeineb Sellami.

## Main results

**1. It depends on the workload, not on how well it compresses.** memcached can give up RAM little by little.
PageRank and STREAM are several times slower as soon as 1 MiB is missing, even if STREAM compresses 159 times.

![Slowdown of each workload](results/graphs/slowdown.png)

**2. What costs is the number of pages, not the time per page.** The slowdown follows the swap-ins per second.

![What differs between the workloads](results/graphs/tracer.png)

**3. The controller saves up to 45% of memcached's RAM** and stays under the target. On PageRank and STREAM
there is nothing to save.

![memcached with the controller](results/memcached/graphs/controller.png)

**4. Is it worth it?** Only for memcached, when RAM matters at least 3 times more than speed.

![Cost for every weight](results/graphs/cost.png)

## Read more

| | |
| --- | --- |
| [All the results](results/README.md) | Comparison of the three workloads, cost, definitions |
| [memcached](results/memcached/README.md), [PageRank](results/pagerank/README.md), [STREAM](results/stream/README.md) | Every number for each workload |
| [The three together](results/together/README.md) | Who loses memory when they share a limit |
| [Tracer](docs/tracer.md) | How we time each page |
| [Controller](docs/controller.md) | How it decides, and how to run it |
| [Set up the VM](docs/setup.md) | Kernel, tools, and what to do after each boot |
| [Report](report/SOURCES.md) | LaTeX source of the report, its data, and how to build it |

## What is where

| Folder | What it is |
| --- | --- |
| `tracer/` | The bpftrace script and its test |
| `controller/` | The controller and its calibration tools |
| `workloads/` | Scripts that run memcached, PageRank, STREAM, and the three together |
| `results/` | Tables, graphs and raw data |
| `env/` | Kernel options |
| `report/` | Source of the report |
| `slides/` | [The slides](slides/README.md) |
| `remove/` | [Files that we may delete](remove/README.md) |

## Quick start

After the [setup](docs/setup.md):

```bash
make run                              # test the tracer
./workloads/stream/run_stream.sh prepare
bash run_limits.sh                    # all the fixed-limit runs, one night
python3 results/make_graphs.py        # draw the graphs again
```

## Limits

- The controller in this repository is newer than the one we measured. It has no results yet.
- memcached and PageRank were tested with 4 slowdown targets, STREAM with 8.
- The controller was never run on the three workloads at the same time.
