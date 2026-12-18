# Ring4: Zswap Latency Characterization and Budget Allocation

**How much RAM can we take away from a program before it becomes too slow?**

RAM is expensive, and programs often hold memory that they rarely use. Zswap, a part of the Linux kernel, compresses those pages and keeps them in RAM instead of writing them to disk. This frees memory, but it is not free: the CPU has to compress each page, and decompress it when the program needs it again.

We took three programs that use memory in very different ways, gave them less and less RAM, and timed what zswap does. We wanted to know:

1. Does zswap cost the same for every program, and does that cost explain the slowdown?
2. Can a controller take RAM back on its own, and keep the slowdown under a target that we choose?

## What we built

- **A tracer.** It times every page that zswap compresses or decompresses, and finds which program the page belongs to, even when the kernel does the work in the background. It is written in eBPF, so it runs inside the kernel without changing the programs. [How it works](docs/tracer.md)
- **A set of experiments.** Each program runs alone with 8 memory limits and 1 to 8 threads, then the three run together. [All the results](results/README.md)
- **A controller.** Every few seconds, it looks at how much the program is swapping or waiting for memory, and raises or lowers its memory limit. [How it decides](docs/controller.md)

## The three programs

| | What it is | How it uses its memory |
| --- | --- | --- |
| [memcached](results/memcached/README.md) | A key-value store | A few keys get most of the requests, the rest is rarely read |
| [PageRank](results/pagerank/README.md) | A graph algorithm | Reads the whole graph at every step |
| [STREAM](results/stream/README.md) | A memory speed test | Goes through all its arrays, again and again |

## What we found

### Good compression does not mean a small slowdown

We expected the program that compresses best to be the easiest to take RAM from. It is not: STREAM compresses best by far, and it is the one that suffers the most.

![Compression and slowdown of the three programs](results/graphs/overview.png)

What matters is whether the program really needs all its memory. memcached has pages that it rarely reads, so it slows down little by little. PageRank and STREAM always need all of theirs: 1 or 2 MiB too little is enough to make them several times slower.

### What costs is how many pages come back

One page does not cost the same for every program: STREAM's take 7 µs to compress, the others' about 17 µs. But this does not explain the slowdown, since STREAM has the fastest pages and is the slowest. And when we lower the limit, the time per page hardly changes. The number of pages that come back every second does, and the slowdown follows it. This is why our controller watches the swapping and the time spent waiting for memory, not the time per page.

### The controller works when there is something to save

On memcached, the slowdown stays under every target that we set. The controller saves 10% of the RAM if we accept 30% of slowdown, and up to 45% if we accept 200%.

![memcached with the controller: measured slowdown for each target, and RAM saved](results/memcached/graphs/controller.png)

On PageRank and STREAM there is nothing to save. There, the controller mostly avoids a limit that is too low.

## Run it

You need a VM with our kernel: [docs/setup.md](docs/setup.md) explains how to build it. Then:

```bash
make run              # checks that the tracer works
bash run_limits.sh    # all the experiments with fixed limits, takes some time
```

The runs with the controller have one script per program. Each script does the calibration first, then the runs with the controller:

```bash
bash workloads/memcached/night_controller.sh
bash workloads/pagerank/night_pagerank.sh
bash workloads/stream/night_stream.sh
```

The controller has [its own page](docs/controller.md#run-it), with the settings of these scripts. To draw the graphs again from our data, you do not need the VM, only Python and matplotlib:

```bash
python3 results/make_graphs.py
```

## What is in this repository

| | |
| --- | --- |
| `tracer/` | The eBPF tracer and its test |
| `controller/` | The controller and its calibration tools |
| `workloads/` | The scripts that run the three programs, alone and together |
| `results/` | Tables, graphs and raw data |
| `docs/` | Setup, tracer and controller, explained |
| `env/` | The kernel options |

## Participants

Youssef Benhayoun, Rihab Belmekki, Rania Hida and Zeineb Sellami. Project for CS-477 at EPFL.

We used AI assistants during this project: see the [AI disclaimer](AI_DISCLAIMER.md).
