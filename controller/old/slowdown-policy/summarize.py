# Summarize controller decision CSVs: average RAM, average limit, average PSI,
# number of limit changes and time spent at each limit.
#
#   python3 controller/summarize.py runs/controller/*.csv
#   python3 controller/summarize.py --last 60 runs/controller/*.csv
#
# --last 60 keeps only the last 60 s of each file. The controller starts
# before the measured run and needs a while to find its limit, so the average
# over the whole file says more about the start limit than about the policy.
import argparse
import csv
from collections import Counter
from datetime import datetime

p = argparse.ArgumentParser()
p.add_argument("files", nargs="+")
p.add_argument("--last", type=float, default=0, help="seconds, 0 = whole file")
args = p.parse_args()

for path in args.files:
    with open(path) as file:
        rows = list(csv.DictReader(file))
    if not rows:
        continue
    if args.last:
        end = datetime.fromisoformat(rows[-1]["timestamp"])
        rows = [r for r in rows
                if (end - datetime.fromisoformat(r["timestamp"])).total_seconds() <= args.last]
    ram = [float(r["memory_current_mib"]) for r in rows]
    limits = [float(r["new_limit_mib"]) for r in rows]
    psi = [float(r["psi_some"]) for r in rows if r["psi_some"] != "n/a"]
    changes = sum(r["decision"] != "hold" for r in rows)
    share = Counter(limits)
    spread = ", ".join(f"{lim:.0f} MiB: {100 * n / len(rows):.0f}%"
                       for lim, n in sorted(share.items()))
    mean_psi = f"{sum(psi) / len(psi):.2f}%" if psi else "n/a"
    print(f"{path}\n  samples={len(rows)}  mean RAM={sum(ram) / len(ram):.1f} MiB"
          f"  mean limit={sum(limits) / len(limits):.1f} MiB"
          f"  mean PSI={mean_psi}  changes={changes}"
          f"\n  time at each limit: {spread}")
