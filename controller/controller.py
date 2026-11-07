import argparse
import csv
import time
from datetime import datetime, timezone
from pathlib import Path

from metrics import read_psi, read_memory_current

MIB = 1024 ** 2

# Initial experimental parameters
MIN_HIGH = 128 * MIB
MAX_HIGH = 1024 * MIB
STEP = 64 * MIB

PSI_LOW = 1.0
PSI_HIGH = 5.0

CSV_FILE = Path("controller/decisions.csv")


def read_memory_high(cgroup_path):
    value = (Path(cgroup_path) / "memory.high").read_text().strip()
    return None if value == "max" else int(value)


def decide(psi_some, current_limit, memory_usage):
    """Propose a new memory.high limit without applying it."""

    if psi_some > PSI_HIGH:
        new_limit = min(current_limit + STEP, MAX_HIGH)
        action = "increase"

    elif psi_some < PSI_LOW:
        # Avoid proposing a limit below current usage plus a margin.
        safe_floor = max(MIN_HIGH, memory_usage + 64 * MIB)
        new_limit = max(current_limit - STEP, safe_floor)
        new_limit = min(new_limit, current_limit)
        action = "decrease" if new_limit < current_limit else "hold"

    else:
        new_limit = current_limit
        action = "hold"

    if new_limit == current_limit:
        action = "hold"

    return action, new_limit


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cgroup", required=True)
    parser.add_argument("--iterations", type=int, default=10)
    args = parser.parse_args()

    cgroup = Path(args.cgroup)

    if args.iterations < 1:
        parser.error("--iterations must be positive")

    if not cgroup.is_dir():
        parser.error(f"Cgroup does not exist: {cgroup}")

    current_limit = read_memory_high(cgroup)

    if current_limit is None:
        parser.error("This prototype requires a finite memory.high")

    # Simulation state: never write to memory.high.
    simulated_limit = current_limit

    CSV_FILE.parent.mkdir(parents=True, exist_ok=True)

    with CSV_FILE.open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow([
            "timestamp", "psi_some_avg10",
            "memory_current_mib", "old_limit_mib",
            "action", "proposed_limit_mib"
        ])

        print("P3 Controller started (DRY-RUN)")
        print(f"Cgroup: {cgroup}")
        print(f"Actual memory.high: {current_limit / MIB:.0f} MiB")

        for i in range(args.iterations):
            psi = read_psi(cgroup)
            usage = read_memory_current(cgroup)
            pressure = psi["some"]["avg10"]

            action, new_limit = decide(
                pressure, simulated_limit, usage
            )

            print(
                f"[{i + 1}] PSI={pressure:.2f}% | "
                f"Memory={usage / MIB:.1f} MiB | "
                f"Simulated limit={simulated_limit / MIB:.0f} MiB | "
                f"{action} -> {new_limit / MIB:.0f} MiB"
            )

            writer.writerow([
                datetime.now(timezone.utc).isoformat(),
                pressure,
                round(usage / MIB, 2),
                round(simulated_limit / MIB, 2),
                action,
                round(new_limit / MIB, 2)
            ])
            file.flush()

            simulated_limit = new_limit

            if i < args.iterations - 1:
                time.sleep(2)

    print(f"Decisions saved to {CSV_FILE}")


if __name__ == "__main__":
    main()
