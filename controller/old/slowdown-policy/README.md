# Older controller (12 December)

Used for one [memcached test](../../../results/memcached/old/early-runs/README.md), with the psi policy.

It also has a `slowdown` policy: you give a slowdown target and a curve measured with fixed limits,
and it looks up the PSI target to use. The current controller does the same with its calibration table: see
[docs/controller.md](../../../docs/controller.md).
