# Co-located runs: memcached + STREAM + PageRank

`corun.py` runs the three applications at the same time on one VM, each in its
own cgroup, with fixed `memory.high` budgets or with the P3 controller, and
writes one CSV row per application and run.

- memcached runs through `workloads/memcached/run_memcached.sh`, as for its own
  runs (720 MiB, `medium`, 1 server thread, 16 client threads, warm-up, 60 s).
- STREAM (1 thread, the same 512 MiB arrays) and PageRank (1 thread, kron22) run
  as long-lived loads in their own services, started before memcached and
  stopped after it. STREAM is a copy of `stream.c` with 20,000 rounds that prints
  a line after each round; PageRank runs with 100,000 trials.
- **Measurement window**: memcached's 60 s of requests. In that window:
  memcached's requests/s, STREAM's rounds/s, PageRank's trials/s, and for each
  cgroup the swap-in rate, PSI and mean `memory.current`.
- **Slowdown**: against the same application alone without a limit, measured in
  the same repeat on the same machine (the `alone` runs).
- CPUs (12-CPU VM): memcached server 1-2, client 3-6, STREAM 7, PageRank 8.
  Change them with `--mc-server-cpus`, `--mc-client-cpus`, `--stream-cpus`,
  `--pr-cpus`.

## Before

On the chosen VM, on branch `feature/p3-controller`:

```bash
make memcached                                   # memcached client
./workloads/pagerank/run_pagerank.sh graph       # pr, pr_no_thp and graphs/kron22.sg
sudo sysctl -w vm.page-cluster=0
sudo loginctl enable-linger "$USER"              # memcached's user service survives
cat /sys/module/zswap/parameters/enabled         # Y
```

## 1. Smoke test (~15 min): does everything start and measure?

```bash
sudo python3 workloads/corun/corun.py alone   --repeats 1 --duration 20 --settle 10
sudo python3 workloads/corun/corun.py budgets --repeats 1 --duration 20 --budgets 98
column -s, -t < "$(ls -t results/corun/raw/corun-budgets-*.csv | head -1)" | cut -c1-160
```

Check: `results/corun/raw/footprints.json` has three footprints (about 1000,
513 and 557 MiB); every row has `status` ok and a `req_per_s` above 0; the `98%`
rows have a `config` like `980M` and some `zswpin`.

## 2. Footprints, then fixed budgets (characterization + calibration)

```bash
sudo python3 workloads/corun/corun.py alone --repeats 1
sudo python3 workloads/corun/corun.py budgets --repeats 2 --budgets 99 98 97 95 90
```

Each repeat runs the three applications alone first (baseline), then the five
budgets in a shuffled order. STREAM and PageRank are very sensitive (at 95% they
are already 17-57x slower when alone), so leave the Mac plugged in and alone.

## 3. Calibration tables, one per application

```bash
B=$(ls -t results/corun/raw/corun-budgets-*.csv | head -1)
for app in memcached stream pagerank; do
  python3 controller/calibrate.py --app $app --out results/corun/calib-$app.csv "$B"
done
```

## 4. The controller on the three together

```bash
sudo python3 workloads/corun/corun.py controller --policy swap --repeats 2 \
    --targets 5 10 20 30 50 100 200 \
    --calib-memcached results/corun/calib-memcached.csv \
    --calib-stream results/corun/calib-stream.csv \
    --calib-pagerank results/corun/calib-pagerank.csv
```

Each application gets its own controller, from 100% of its footprint, with its
own table. The controller decisions are in `results/corun/raw/`.

## Plot one application

```bash
python3 controller/plot_tradeoff.py --app memcached --log-y --out corun_memcached.png \
    results/corun/raw/corun-budgets-*.csv results/corun/raw/corun-controller-*.csv
```
