# memcached: early runs

> Fixed limits and controller tests from before the final runs of 13 December.

`sweep_*.csv` has one line per run. `decisions_*.csv` has what the controller did during a run.

**Small memcached (about 100 MB), 1 and 2 December**

| Files | What it is |
| --- | --- |
| `sweep_20261201_181449.csv` | Fixed limits from 128 to 80 MiB, three runs each |
| `sweep_20261201_190840.csv` | Fixed limits from 128 to 96 MiB, two runs each |
| `sweep_20261202_124751.csv`, `tradeoff_20261202.png` | Fixed limits and the first swap controller, three runs each |

**Same size as the final runs (720 MiB of data), 10 and 12 December**

| Files | What it is |
| --- | --- |
| `sweep_20261210_133731.csv` | 894 and 695 MiB, and the swap controller, three runs each |
| `sweep_20261212_165835.csv`, `sweep_20261212_171234.csv` | Swap controller, 30% target, one run each |
| `sweep_20261212_180717.csv` | Psi controller, 30% target, one run |
| `sweep_20261212_183946.csv` | Swap and psi controllers, 30% target, three runs each |
| `tests_20261212.png` | Graph of the tests of 12 December |

**Test of the older controller, 12 December**

| Files | What it is |
| --- | --- |
| `2026-12-12_141108.json` | 50 MB of data, one 30 s run with the psi policy. Made with an [older controller](../../../../controller/old/slowdown-policy/) |
| `psi_1t_2026-12-12_141108.csv`, `.log` | The decisions of the controller in that run |
