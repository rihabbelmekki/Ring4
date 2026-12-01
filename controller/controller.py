import argparse
import csv
import time
from datetime import datetime, timezone
from pathlib import Path

from metrics import (
    read_psi,
    read_memory_current,
    read_swap_current,
    read_memory_stat,
)

MIB = 1024 ** 2


def read_memory_high(cgroup_path):
    value = (Path(cgroup_path) / "memory.high").read_text().strip()
    return None if value == "max" else int(value)


def write_memory_high(cgroup_path, limit):
    """Apply a new memory.high limit."""
    path = Path(cgroup_path) / "memory.high"
    path.write_text(str(limit))


def decide(pressure, current_limit, usage, args, swap_rate=None):
    """Compute the next memory.high limit."""

    step = args.step * MIB
    margin = args.margin * MIB
    min_high = args.min_high * MIB
    max_high = args.max_high * MIB

    if pressure > args.psi_high or (
        swap_rate is not None and swap_rate > args.swap_high
    ):
        new_limit = min(current_limit + step, max_high)

    elif pressure < args.psi_low and (
        swap_rate is not None and swap_rate < args.swap_low
    ):
        safe_floor = max(min_high, usage + margin)
        new_limit = max(current_limit - step, safe_floor)
        new_limit = min(new_limit, current_limit)

    else:
        new_limit = current_limit

    if new_limit > current_limit:
        action = "increase"
    elif new_limit < current_limit:
        action = "decrease"
    else:
        action = "hold"

    return action, new_limit


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("--cgroup", required=True)
    parser.add_argument("--iterations", type=int, default=10)
    parser.add_argument("--apply", action="store_true")

    parser.add_argument("--psi-low", type=float, default=1.0)
    parser.add_argument("--psi-high", type=float, default=5.0)

    parser.add_argument("--swap-low", type=float, default=50)
    parser.add_argument("--swap-high", type=float, default=500)

    parser.add_argument("--step", type=int, default=64)
    parser.add_argument("--margin", type=int, default=64)
    parser.add_argument("--min-high", type=int, default=128)
    parser.add_argument("--max-high", type=int, default=1024)
    parser.add_argument("--interval", type=float, default=2.0)

    parser.add_argument(
        "--output",
        default="controller/decisions.csv"
    )

    args = parser.parse_args()
    cgroup = Path(args.cgroup).resolve()

    if not cgroup.is_dir():
        parser.error("Cgroup does not exist")

    if args.iterations < 1 or args.interval <= 0:
        parser.error("Invalid iterations or interval")

    if not 0 <= args.psi_low < args.psi_high <= 100:
        parser.error("Invalid PSI thresholds")

    if not 0 < args.min_high <= args.max_high:
        parser.error("Invalid memory bounds")

    if args.step <= 0 or args.margin < 0:
        parser.error("Invalid step or margin")

    if not 0 <= args.swap_low < args.swap_high:
        parser.error("Invalid swap thresholds")

    current_limit = read_memory_high(cgroup)

    if current_limit is None:
        parser.error("A finite memory.high is required")

    if not args.min_high * MIB <= current_limit <= args.max_high * MIB:
        parser.error("Initial limit is outside configured bounds")

    max_value = (cgroup / "memory.max").read_text().strip()

    if max_value != "max":
        if args.max_high * MIB > int(max_value):
            parser.error("Set --max-high at or below memory.max")

    simulated_limit = current_limit
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)

    mode = "ACTIVE" if args.apply else "DRY-RUN"

    print(f"P3 Controller started ({mode})")
    print(f"Cgroup: {cgroup}")
    print(f"Initial limit: {current_limit / MIB:.1f} MiB")

    previous_swapin = None
    previous_swapout = None
    previous_time = None

    with output.open("w", newline="") as file:
        writer = csv.writer(file)

        writer.writerow([
            "timestamp",
            "mode",
            "psi_some_avg10",
            "psi_full_avg10",
            "memory_current_mib",
            "swap_current_mib",
            "swapin_pages_per_sec",
            "swapout_pages_per_sec",
            "swap_activity_pages_per_sec",
            "zswap_mib",
            "zswpin",
            "zswpout",
            "zswpwb",
            "actual_limit_mib",
            "old_limit_mib",
            "action",
            "proposed_limit_mib",
            "resulting_actual_limit_mib",
        ])

        for i in range(args.iterations):

            try:
                psi = read_psi(cgroup)
                usage = read_memory_current(cgroup)
                swap = read_swap_current(cgroup)
                stat = read_memory_stat(cgroup)

                now = time.monotonic()
                swapin = stat.get("pswpin", 0) + stat.get("zswpin", 0)
                swapout = stat.get("pswpout", 0) + stat.get("zswpout", 0)

                swapin_rate = None
                swapout_rate = None
                swap_rate = None

                if (
                    previous_time is not None
                    and swapin is not None
                    and swapout is not None
                    and previous_swapin is not None
                    and previous_swapout is not None
                ):
                    elapsed = now - previous_time

                    if (
                        elapsed > 0
                        and swapin >= previous_swapin
                        and swapout >= previous_swapout
                    ):
                        swapin_rate = (
                            swapin - previous_swapin
                        ) / elapsed

                        swapout_rate = (
                            swapout - previous_swapout
                        ) / elapsed

                        swap_rate = swapin_rate + swapout_rate

                previous_swapin = swapin
                previous_swapout = swapout
                previous_time = now

                pressure = psi["some"]["avg10"]
                full_pressure = psi["full"]["avg10"]

                actual_limit = read_memory_high(cgroup)

                if actual_limit is None:
                    raise RuntimeError("memory.high became unlimited")

                old_limit = (
                    actual_limit if args.apply
                    else simulated_limit
                )

                if not args.min_high * MIB <= old_limit <= args.max_high * MIB:
                    raise RuntimeError("Limit outside configured bounds")

                action, new_limit = decide(
                    pressure, old_limit, usage, args, swap_rate
                )

                if args.apply and new_limit != old_limit:
                    write_memory_high(cgroup, new_limit)

                resulting_limit = read_memory_high(cgroup)

                if resulting_limit is None:
                    raise RuntimeError("memory.high became unlimited")

                simulated_limit = new_limit

                print(
                    f"[{i + 1}] "
                    f"PSI={pressure:.2f}% | "
                    f"RAM={usage / MIB:.1f} MiB | "
                    f"Swap={swap / MIB:.1f} MiB | "
                    f"Swap rate={swap_rate if swap_rate is not None else 'N/A'} pages/s | "
                    f"{action}: "
                    f"{old_limit / MIB:.1f} -> "
                    f"{new_limit / MIB:.1f} MiB | "
                    f"Actual={resulting_limit / MIB:.1f} MiB",
                    flush=True
                )

                writer.writerow([
                    datetime.now(timezone.utc).isoformat(),
                    mode,
                    pressure,
                    full_pressure,
                    round(usage / MIB, 2),
                    round(swap / MIB, 2),
                    round(swapin_rate, 2)
                        if swapin_rate is not None else "",
                    round(swapout_rate, 2)
                        if swapout_rate is not None else "",
                    round(swap_rate, 2)
                        if swap_rate is not None else "",
                    round(stat["zswap"] / MIB, 2)
                        if "zswap" in stat else "",
                    stat.get("zswpin", ""),
                    stat.get("zswpout", ""),
                    stat.get("zswpwb", ""),
                    actual_limit / MIB,
                    old_limit / MIB,
                    action,
                    new_limit / MIB,
                    resulting_limit / MIB,
                ])

                file.flush()

            except FileNotFoundError:
                print("Cgroup disappeared. Stopping controller.")
                break

            if i < args.iterations - 1:
                time.sleep(args.interval)

    print(f"Decisions saved to {output}")


if __name__ == "__main__":
    main()
