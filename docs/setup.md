# Set up the VM

Everything runs on Linux 7.1 in a VM. Run the commands from the repository root.

## 1. Kernel

The tracer attaches to functions of `mm/zswap.c` that GCC normally inlines, so the kernel needs one extra
flag. `make kernel` adds it.

```bash
make kernel KERNEL_SRC=$HOME/linux      # creates .config if it is missing, then builds
```

Then install the kernel and reboot. `uname -r` prints `7.1.0-ring4`.

The options come from two files: `env/base.config` (the lab's, or `env/base-arm64.config` on ARM) and
`env/ring4.config` (ours: zswap on, zstd, PSI, the tracer's hooks).

## 2. Tools

- A swap device or a swap file. We used 4 GiB.
- bpftrace 0.25, memcached 1.6.40, and g++ with OpenMP for PageRank.
- Python 3.12 or newer, with matplotlib for the graphs.

```bash
make                                                  # memcached client and tracer test
./workloads/pagerank/run_pagerank.sh graph            # PageRank and its graph (kron22)
```

STREAM is built by its own script.

## 3. After every boot

```bash
./workloads/stream/run_stream.sh prepare
```

It does two things, for the three workloads:

- **Turns off swap readahead** (`vm.page-cluster=0`), so one page fault reads back one page.
- **Tells systemd-oomd to ignore memory pressure** in your session. Otherwise it can kill a workload that
  is slow on purpose.

`./workloads/stream/run_stream.sh restore` puts the old values back.

## 4. Run

```bash
bash run_limits.sh                  # all the fixed-limit runs, one full night
bash run_limits.sh together         # or one block: memcached, pagerank, stream, together
```

New runs go to `runs/`, which Git ignores. Copy the ones you want to keep to `results/`. The controller runs
are in [controller.md](controller.md).

## Our VMs

The slowdown for one limit changes from one VM to another. Never compare a run with a baseline from another
VM.

| Runs | CPUs |
| --- | ---: |
| Fixed limits, 12 December (the three workloads, alone and together) | 12 |
| memcached controller | 6 |
| PageRank first runs and controller | 8 |
| STREAM first runs | 8 |
| STREAM controller | 12 |
