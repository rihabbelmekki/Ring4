# PageRank results

> Runs of 10 December on a smaller graph (kron20, 138 MiB). Not finished: 1 and 2 threads are complete, 4 threads
> stopped before 111 MiB, and 8 threads never ran. We then used kron22: see [the PageRank results](../../README.md).
> The scripts are in [workloads/old/pagerank-kron20/](../../../../workloads/old/pagerank-kron20/). The text below is
> the one written at the time, so its commands are for these old scripts.
>
> The slowdown is abrupt here too: at 131 MiB (95%), PageRank is about 60 times slower (1 thread, 30.8 s per
> trial against 0.49 s).

PageRank running alone. The benchmark files go to [raw/](raw/) and the tables to
[summary.txt](summary.txt). The results sections are added once the sweeps have run.

## Setup

- VM with Linux `7.1.0`, 8 vCPUs, and 4 KiB pages. PageRank runs in its own cgroup. A process
  outside that cgroup samples memory every 50 ms.
- PageRank (`pr`) from the GAP benchmark suite, built from the sources in
  `workloads/pagerank/gapbs` with the suite's own compiler flags. It reads
  `graphs/kron20.sg`, a Kronecker graph of 2^20 nodes and 15,699,691 undirected edges, and runs
  3 trials per run. We used 1, 2, 4, and 8 OpenMP threads with `OMP_DYNAMIC=FALSE` and checked the
  number of threads seen in the cgroup.
- PageRank runs through `pr_no_thp`, which turns transparent huge pages off for it.
- Zswap on runs use Zstd with a VM-wide pool limit of 20%. The PageRank cgroup has
  `memory.zswap.max=max` and `memory.zswap.writeback=0`.
- `vm.page-cluster=0` throughout. The runner's `prepare` command sets this value and sets the user
  service's `ManagedOOMMemoryPressure` to `auto`. `restore` puts back the values saved by `prepare`.

The 8-thread run at `max` used 138.4 MiB at its peak. The budget column uses that peak as 100%.
`memory.high` is the reclaim threshold, rounded to whole MiB.

| Budget | `memory.high` |
| --- | ---: |
| Unrestricted | `max` |
| 95% | 131 MiB |
| 90% | 125 MiB |
| 80% | 111 MiB |

PageRank's pages compress to about 1.3:1, and the zswap pool counts in the cgroup's memory. With
all of its memory compressed, the cgroup still needs about 107 MiB (77%). A test at 69 MiB (50%)
with 8 threads did not finish one trial in 500 s, so the sweep stops at 80%.

## Reproduce

Build PageRank and make the graph. Git ignores `graphs/`:

~~~bash
make pagerank
mkdir -p graphs
./workloads/pagerank/converter -g 20 -b graphs/kron20.sg
~~~

Run these commands from the repository root. `main` resumes the JSON for that thread count. Move the
corresponding JSON aside before starting a fresh sweep.

~~~bash
./workloads/pagerank/run_pagerank.sh prepare
./workloads/pagerank/run_pagerank.sh main 1
./workloads/pagerank/run_pagerank.sh main 2
./workloads/pagerank/run_pagerank.sh main 4
./workloads/pagerank/run_pagerank.sh main 8
./workloads/pagerank/run_pagerank.sh restore
~~~

Regenerate the text tables with `./workloads/pagerank/run_pagerank.sh summary`.
