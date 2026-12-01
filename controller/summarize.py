"""Summarize controller decision CSVs: average RAM, average limit,
number of limit changes and time spent at each limit.
Usage: python3 controller/summarize.py results/controller/decisions_swap_*.csv
"""
import csv
import sys
from collections import Counter

for path in sys.argv[1:]:
    with open(path) as file:
        rows = list(csv.DictReader(file))
    if not rows:
        continue
    ram = [float(r["memory_current_mib"]) for r in rows]
    limits = [float(r["new_limit_mib"]) for r in rows]
    changes = sum(r["decision"] != "hold" for r in rows)
    share = Counter(limits)
    spread = ", ".join(f"{lim:.0f} MiB: {100 * n / len(rows):.0f}%"
                       for lim, n in sorted(share.items()))
    print(f"{path}\n  samples={len(rows)}  mean RAM={sum(ram) / len(ram):.1f} MiB"
          f"  mean limit={sum(limits) / len(limits):.1f} MiB  changes={changes}"
          f"\n  time at each limit: {spread}")
