# Missing or open

Internal notes, not for the final repository.

**Data**

- memcached, controller runs of 13 December: the JSON files of the 63 runs (48 with the controller) are only on the VM
  that ran them. We have the speeds, the swap counters and the decisions. Ask Zeineb.
- STREAM, `old/early-runs/5-repeat`: without the tracer, it stops after 1 thread at 512 MiB.
- PageRank, `old/kron20-runs`: 4 threads stopped before 111 MiB, and 8 threads never ran.
- PageRank, `old/first-runs`: no file was kept for the two runs at 50%. The numbers in the README were read while they
  ran.

**Not tested**

- memcached and PageRank have 4 slowdown targets, STREAM has 8. The staff suggested 6 to 8.
- PageRank and STREAM have two runs per target, memcached three.
- The controller was not run on the three workloads together.
- The last version of the controller: see [README.md](README.md).
- The `slowdown` policy of the older controller (`controller/old/slowdown-policy/`).

**Not explained**

- PageRank and STREAM: PSI full falls at the smallest limits, while the slowdown stays the same or grows.
- memcached and PageRank are slower together even when no memory is taken from them.
- PageRank, first sweeps: 136M was always OOM-killed and 132M sometimes, but 128M never.

**Other**

- PageRank, `old/first-runs`: the 1-thread, 2-thread and overhead sweeps ran at commit `da6a227` with uncommitted
  changes, so their summary flags them. The saved settings are the same as the 4-thread sweep's, apart from the path of
  the binary.
- PageRank controller: the files of v2 are named `-v3` because an earlier try on a busy VM was called `-v2`.
- The old scripts in `workloads/old/` do not run from there: their paths were not updated.
