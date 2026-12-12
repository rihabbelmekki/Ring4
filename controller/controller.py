"""P3 memory controller: adjusts memory.high of one cgroup from live signals.

Each policy looks at one sample of the cgroup's signals and answers
"up", "down" or "hold". The main loop turns that answer into a new
memory.high, keeps it inside [--min-high, --max-high], applies it
(only with --apply) and logs every sample and decision to a CSV file.
"""
import argparse
import csv
import time
from datetime import datetime, timezone
from pathlib import Path

from metrics import read_psi, read_memory_current, read_memory_stat

MIB = 1024 ** 2
SWAP_COUNTERS = ("zswpin", "pswpin")  # pages the app had to wait for


def read_memory_high(cgroup):
    value = (cgroup / "memory.high").read_text().strip()
    return None if value == "max" else int(value)


def write_memory_high(cgroup, limit):
    (cgroup / "memory.high").write_text(str(limit))


# ---- Policies ----------------------------------------------------------
# A policy receives one sample (a dict, see Sampler.read) and the parsed
# arguments, and returns "up", "down" or "hold". To add a strategy, write
# one function here and register it in POLICIES.

def policy_psi(sample, args):
    if sample["psi_some"] > args.psi_high:
        return "up"
    if sample["psi_some"] < args.psi_low:
        return "down"
    return "hold"


def policy_swap(sample, args):
    rate = sample["swap_rate"]
    if rate is None:                      # first sample: no rate yet
        return "hold"
    if rate > args.swap_high:
        return "up"
    if rate < args.swap_low:
        return "down"
    return "hold"


def policy_slowdown(sample, args):
    """To be written: decide from the application's measured slowdown."""
    raise NotImplementedError("the slowdown policy is not implemented yet")


def policy_combined(sample, args):
    """Give memory back if any signal is high; take it only if all are low."""
    votes = [policy_psi(sample, args), policy_swap(sample, args)]
    if "up" in votes:
        return "up"
    if all(vote == "down" for vote in votes):
        return "down"
    return "hold"


POLICIES = {
    "psi": policy_psi,
    "swap": policy_swap,
    "slowdown": policy_slowdown,
    "combined": policy_combined,
}


# ---- Signals -------------------------------------------------------------

class Sampler:
    """Reads the cgroup's signals and keeps a smoothed swap rate.

    The swap rate counts refaults per second: pages the application
    waited for, read back from zswap or from the disk swap. Smoothing is an exponential moving
    average: rate = smooth * old_rate + (1 - smooth) * new_rate.
    """

    def __init__(self, cgroup, smooth):
        self.cgroup = cgroup
        self.smooth = smooth
        self.prev_ops = None
        self.prev_time = None
        self.rate = None

    def read(self):
        psi = read_psi(self.cgroup)
        stat = read_memory_stat(self.cgroup)
        now = time.monotonic()
        ops = sum(stat.get(name, 0) for name in SWAP_COUNTERS)

        raw_rate = None
        if self.prev_ops is not None and now > self.prev_time and ops >= self.prev_ops:
            raw_rate = (ops - self.prev_ops) / (now - self.prev_time)
            if self.rate is None:
                self.rate = raw_rate
            else:
                self.rate = self.smooth * self.rate + (1 - self.smooth) * raw_rate
        self.prev_ops, self.prev_time = ops, now

        return {
            "psi_some": psi["some"]["avg10"],
            "psi_full": psi["full"]["avg10"],
            "memory_current": read_memory_current(self.cgroup),
            "zswap": stat.get("zswap", 0),
            "zswapped": stat.get("zswapped", 0),
            "raw_swap_rate": raw_rate,
            "swap_rate": self.rate,
        }


def next_limit(decision, limit, args):
    """Turn a policy decision into a new limit inside the configured bounds."""
    if decision == "up":
        limit += args.step_up * MIB
    elif decision == "down":
        limit -= args.step_down * MIB
    return max(args.min_high * MIB, min(limit, args.max_high * MIB))


def rate_for_slowdown(table, target):
    """Swap-in rate at which the calibrated slowdown reaches target (percent).

    table: (slowdown, rate) points from controller/calibrate.py, plus (0, 0)
    for the unlimited run. Linear interpolation between neighbours; past the
    last point, the last segment is extended.
    """
    pts = sorted(set([(0.0, 0.0)] + table))
    for (s0, r0), (s1, r1) in zip(pts, pts[1:]):
        if s0 <= target <= s1 and s1 > s0:
            return r0 + (r1 - r0) * (target - s0) / (s1 - s0)
    (s0, r0), (s1, r1) = pts[-2], pts[-1]
    return r1 + (r1 - r0) * (target - s1) / (s1 - s0) if s1 > s0 else r1


def load_calibration(path, column="swap_rate"):
    """(slowdown, signal) points of one signal column of a calibration CSV."""
    with open(path) as file:
        return [(float(r["slowdown_pct"]), float(r[column]))
                for r in csv.DictReader(file) if r.get(column, "") != ""]


def fmt(value, digits=0):
    return "n/a" if value is None else f"{value:.{digits}f}"


# ---- Main loop -----------------------------------------------------------

def parse_args():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cgroup", required=True)
    p.add_argument("--policy", choices=POLICIES, default="swap")
    p.add_argument("--apply", action="store_true",
                   help="really write memory.high (default: dry-run)")
    p.add_argument("--iterations", type=int, default=10)
    p.add_argument("--interval", type=float, default=2.0, help="seconds")
    p.add_argument("--psi-low", type=float, default=1.0, help="percent")
    p.add_argument("--psi-high", type=float, default=5.0, help="percent")
    p.add_argument("--swap-low", type=float, default=1000, help="pages/s")
    p.add_argument("--swap-high", type=float, default=2500, help="pages/s")
    p.add_argument("--smooth", type=float, default=0.5,
                   help="weight of the past swap rate, 0 = no smoothing")
    p.add_argument("--step-up", type=int, default=16, help="MiB")
    p.add_argument("--step-down", type=int, default=16, help="MiB")
    p.add_argument("--cooldown", type=int, default=1,
                   help="samples to wait after each change")
    p.add_argument("--min-high", type=int, default=64, help="MiB")
    p.add_argument("--max-high", type=int, default=1024, help="MiB")
    p.add_argument("--target", type=float,
                   help="slowdown target in percent; sets the swap and PSI thresholds "
                        "from --calibration")
    p.add_argument("--calibration",
                   help="CSV from controller/calibrate.py for this application")
    p.add_argument("--low-fraction", type=float, default=0.5,
                   help="with --target: the low thresholds are the signal at this "
                        "fraction of the target (default 0.5)")
    p.add_argument("--output", default="controller/decisions.csv")
    args = p.parse_args()

    if args.iterations < 1 or args.interval <= 0:
        p.error("--iterations and --interval must be positive")
    if not 0 <= args.psi_low < args.psi_high <= 100:
        p.error("need 0 <= --psi-low < --psi-high <= 100")
    if not 0 <= args.swap_low < args.swap_high:
        p.error("need 0 <= --swap-low < --swap-high")
    if not 0 <= args.smooth < 1:
        p.error("need 0 <= --smooth < 1")
    if args.step_up <= 0 or args.step_down <= 0:
        p.error("steps must be positive")
    if not 0 < args.min_high <= args.max_high:
        p.error("need 0 < --min-high <= --max-high")
    if args.target is not None:
        if not args.calibration:
            p.error("--target needs --calibration")
        if args.target <= 0 or not 0 < args.low_fraction < 1:
            p.error("need --target > 0 and 0 < --low-fraction < 1")
        table = load_calibration(args.calibration)
        args.swap_high = rate_for_slowdown(table, args.target)
        args.swap_low = rate_for_slowdown(table, args.target * args.low_fraction)
        if not 0 <= args.swap_low < args.swap_high:
            p.error("calibration gives no usable swap thresholds for this target")
        psi_table = load_calibration(args.calibration, "psi_some_pct")
        if len(psi_table) >= 1:
            args.psi_high = min(100.0, rate_for_slowdown(psi_table, args.target))
            args.psi_low = rate_for_slowdown(psi_table, args.target * args.low_fraction)
            if not 0 <= args.psi_low < args.psi_high:
                p.error("calibration gives no usable PSI thresholds for this target")
        elif args.policy in ("psi", "combined"):
            p.error("--calibration has no PSI column for this policy")
    return p, args


def main():
    parser, args = parse_args()
    cgroup = Path(args.cgroup).resolve()
    if not cgroup.is_dir():
        parser.error(f"cgroup does not exist: {cgroup}")

    limit = read_memory_high(cgroup)
    if limit is None:
        parser.error("the cgroup needs a finite memory.high to start from")
    if not args.min_high * MIB <= limit <= args.max_high * MIB:
        parser.error("the initial memory.high is outside --min-high/--max-high")
    hard = (cgroup / "memory.max").read_text().strip()
    if hard != "max" and args.max_high * MIB > int(hard):
        parser.error("--max-high must not exceed memory.max")

    mode = "ACTIVE" if args.apply else "DRY-RUN"
    policy = POLICIES[args.policy]
    sampler = Sampler(cgroup, args.smooth)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)

    print(f"P3 controller started ({mode}, policy={args.policy})", flush=True)
    print(f"Cgroup: {cgroup}")
    print(f"Initial limit: {limit / MIB:.1f} MiB", flush=True)
    if args.target is not None:
        print(f"Target slowdown {args.target:g}%: swap-low {args.swap_low:.0f}, "
              f"swap-high {args.swap_high:.0f} pages/s; psi-low {args.psi_low:.2f}, "
              f"psi-high {args.psi_high:.2f} %", flush=True)

    with output.open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow([
            "timestamp", "mode", "policy", "psi_some_avg10", "psi_full_avg10",
            "memory_current_mib", "zswap_mib", "zswapped_mib",
            "raw_swap_rate", "swap_rate", "decision",
            "old_limit_mib", "new_limit_mib",
        ])

        cooldown = 0
        for i in range(args.iterations):
            try:
                sample = sampler.read()
                if args.apply:
                    limit = read_memory_high(cgroup)
                    if limit is None:
                        raise RuntimeError("memory.high became unlimited")
                if cooldown > 0:
                    decision = "hold"
                    cooldown -= 1
                else:
                    decision = policy(sample, args)
                new = next_limit(decision, limit, args)
                if new != limit:
                    cooldown = args.cooldown
                    if args.apply:
                        write_memory_high(cgroup, new)
            except FileNotFoundError:
                print("Cgroup disappeared. Stopping controller.", flush=True)
                break

            action = "up" if new > limit else "down" if new < limit else "hold"
            print(
                f"[{i + 1}] PSI={sample['psi_some']:.2f}% | "
                f"RAM={sample['memory_current'] / MIB:.1f} MiB | "
                f"rate={fmt(sample['swap_rate'])} pages/s | "
                f"{action}: {limit / MIB:.1f} -> {new / MIB:.1f} MiB",
                flush=True,
            )
            writer.writerow([
                datetime.now(timezone.utc).isoformat(), mode, args.policy,
                sample["psi_some"], sample["psi_full"],
                round(sample["memory_current"] / MIB, 2),
                round(sample["zswap"] / MIB, 2),
                round(sample["zswapped"] / MIB, 2),
                fmt(sample["raw_swap_rate"], 1), fmt(sample["swap_rate"], 1),
                action, round(limit / MIB, 2), round(new / MIB, 2),
            ])
            file.flush()
            limit = new

            if i < args.iterations - 1:
                time.sleep(args.interval)

    print(f"Decisions saved to {output}", flush=True)


if __name__ == "__main__":
    main()
