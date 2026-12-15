# First slowdown policy (12 December)

A version of the controller with one more policy, `slowdown`: you give a slowdown target and a curve measured
with fixed limits, and it looks up the PSI target to use. Never committed before, and no results.
The current controller does the same with its calibration table: see [docs/controller.md](../../../docs/controller.md).
