# Old scripts

Not used any more. They are here because they made some of the old results, or were never committed before.

| Folder | What it is | Replaced by |
| --- | --- | --- |
| `combined/` | STREAM and memcached at the same time, each with its own limit | [together/](../together/), [corun/](../corun/) |
| `memcached/run_memcached_psi.sh` | One memcached run with the [first slowdown policy](../../controller/old/slowdown-policy/) | [night_controller.sh](../memcached/night_controller.sh) |
| `pagerank-kron20/` | The scripts of the [kron20 runs](../../results/pagerank/old/kron20-runs/README.md) | [pagerank/](../pagerank/) |
| `stream/benchmark_oomd.sh` | Stops `systemd-oomd` from killing the benchmarks | `run_stream.sh prepare` |

The paths inside the scripts were not updated, so they do not run from here.
