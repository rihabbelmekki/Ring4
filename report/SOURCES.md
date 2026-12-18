# Where the data of the report comes from

`make_report.py` reads only the files in `data/` and writes `figures/`, `tables/` and `numbers.txt`. Each file
in `data/` is a copy of, or is made from, a result file of this repository. `numbers.txt` lists the numbers
of the report with the `data/` file they were computed from.

| File in `data/` | Same numbers as |
|---|---|
| `night-memcached-summary.txt`, `night-pagerank-summary.txt`, `night-stream-summary.txt` | `results/<workload>/fixed-limits.txt` (same file) |
| `night-signals.txt` | `results/signals.txt` (same file) |
| `night-together.txt`, `night-together-summary.txt` | `results/together/runs.txt`, `results/together/summary.txt` (same files) |
| `memcached-ctrl.csv` | `results/memcached/controller-1t.csv` |
| `memcached-calib.csv` | `results/memcached/calibration-1t.csv` (same file) |
| `pagerank-calib.csv` | `results/pagerank/calibration-1t.csv` (same file) |
| `pagerank-ctrl-v1.csv` | `results/pagerank/old/controller-v1/controller-1t.csv` (first controller) |
| `pagerank-ctrl-v3.csv` | `results/pagerank/controller-1t.csv` (second controller; called "PageRank v2" in the report) |
| `stream-calib.csv` | `results/stream/calibration-1t.csv` (same file) |
| `stream-calib-sweep.csv` | `results/stream/calibration-runs-1t.csv` |
| `stream-fine-sweep.csv` | `results/stream/calibration-fine-runs-1t.csv` |
| `stream-ctrl-v1.csv`, `stream-ctrl-v2.csv` | `results/stream/old/controller-v1/controller-1t.csv`, `results/stream/old/controller-v2/controller-1t.csv` |
| `stream-ctrl-v3.csv` | `results/stream/controller-1t.csv`, with the rows in another order |
| `night-tracer.csv` | made by `extract_night.py` from the raw files of the fixed-limit runs (`results/<workload>/raw/fixed-limits/` and `results/together/raw/`): median and 99th percentile per page from the tracer histograms, tasks that did the compressions, swap-ins and `workingset_restore_anon` |

Where a line does not say "same file", the numbers of each run are the same, but the columns that hold file
paths differ, and the two STREAM tables of the final runs have one more column in `results/` (`peak_mib`).

Numbers that are not in `data/` and are quoted from a README:

| Number | File |
|---|---|
| Compression ratios 2.4, 1.25 and 159 | `results/memcached/README.md`, `results/pagerank/README.md`, `results/README.md` |
| Tracer overhead: memcached -1% to +3%, PageRank 4% to 7%, STREAM 0.2% to 21.9% | `docs/tracer.md`, with the runs in the three `results/<workload>/old/first-runs/README.md` |
| Tracer page counts equal to `zswpout` and `zswpin` | `docs/tracer.md` |
| 2,062 MiB used by the three workloads together | `results/together/README.md` |
| memcached setup (720 MiB of data, 16 client threads, Zipf 0.99) | `results/memcached/README.md` |
| Steepness threshold of the second controller (100 points per 1% of memory) | `controller/controller.py`, option `--cliff-steepness` |

RAM saved by the controller is computed against the mean memory of the no-limit
runs measured the same way: 993 MiB for memcached, 556.1 MiB for PageRank
(`results/pagerank/raw/controller/ctrl-baseline-1t-v3.json`) and 512.2 MiB for STREAM
(`results/stream/raw/controller/night-baseline-1t.json.gz`).

## Rebuild

```bash
python3 report/extract_night.py    # data/night-tracer.csv, from the raw files
python3 report/make_report.py      # figures/, tables/ and numbers.txt
```
