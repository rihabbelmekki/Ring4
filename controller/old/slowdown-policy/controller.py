# P3 memory controller: moves memory.high of one cgroup from live signals.
#
# A policy looks at one sample of the cgroup's signals and says "up", "down"
# or "hold". The loop turns that into a new memory.high, keeps it inside
# [--min-high, --max-high], writes it (only with --apply) and logs every
# sample to a CSV file. One controller per application.
import argparse
import csv
import itertools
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
# To add one: write a function (sample, args) -> "up" / "down" / "hold" and
# put it in POLICIES.

# above the target: give memory back. below half of it: take some. the gap in
# between is there so the limit does not flip-flop around the target
def policy_psi(sample, args):
    psi = sample["psi_some"]
    if psi is None:                       # first sample: no interval yet
        return "hold"
    if psi > args.psi_target:
        return "up"
    if psi < args.psi_target / 2:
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


# up if any signal complains, down only if all of them are happy
def policy_combined(sample, args):
    votes = [policy_psi(sample, args), policy_swap(sample, args)]
    if "up" in votes:
        return "up"
    if all(vote == "down" for vote in votes):
        return "down"
    return "hold"


# "slowdown" is the psi policy: main() turns --slowdown-target into a PSI
# target with the measured curve, the controller never reads the throughput
POLICIES = {
    "psi": policy_psi,
    "swap": policy_swap,
    "slowdown": policy_psi,
    "combined": policy_combined,
}


# The curve file comes from the runs with a fixed limit: one line per limit,
# columns psi,slowdown (both in percent), for one application and one thread
# count. Straight lines between the points, (0, 0) added.
def slowdown_to_psi(target, path):
    points = [(0.0, 0.0)]
    with open(path) as file:
        for row in csv.DictReader(line for line in file if not line.startswith("#")):
            points.append((float(row["slowdown"]), float(row["psi"])))
    points.sort()
    for (s0, p0), (s1, p1) in zip(points, points[1:]):
        if s0 <= target <= s1 and s1 > s0:
            return p0 + (p1 - p0) * (target - s0) / (s1 - s0)
    return points[-1][1]                  # slower than anything measured


# ---- Signals -------------------------------------------------------------

# PSI here = share of the time since the last sample that tasks of the cgroup
# were stalled on memory: increase of "total" in memory.pressure (microseconds)
# over the elapsed time. The kernel's avg10 is a 10 s average, so it follows a
# limit change several samples late; logged anyway.
#
# Swap rate = pages per second the app waited for (read back from zswap or
# from the disk swap), smoothed: rate = smooth * old + (1 - smooth) * new
class Sampler:
    def __init__(self, cgroup, smooth):
        self.cgroup = cgroup
        self.smooth = smooth
        self.prev_ops = None
        self.prev_time = None
        self.prev_stall = None
        self.rate = None

    def read(self):
        psi = read_psi(self.cgroup)
        stat = read_memory_stat(self.cgroup)
        now = time.monotonic()
        ops = sum(stat.get(name, 0) for name in SWAP_COUNTERS)

        stall = {kind: psi[kind]["total"] for kind in ("some", "full")}
        recent = {"some": None, "full": None}
        if self.prev_stall is not None and now > self.prev_time:
            elapsed_us = (now - self.prev_time) * 1e6
            recent = {kind: 100 * (stall[kind] - self.prev_stall[kind]) / elapsed_us
                      for kind in stall}
        self.prev_stall = stall

        raw_rate = None
        if self.prev_ops is not None and now > self.prev_time and ops >= self.prev_ops:
            raw_rate = (ops - self.prev_ops) / (now - self.prev_time)
            if self.rate is None:
                self.rate = raw_rate
            else:
                self.rate = self.smooth * self.rate + (1 - self.smooth) * raw_rate
        self.prev_ops, self.prev_time = ops, now

        return {
            "psi_some": recent["some"],
            "psi_full": recent["full"],
            "psi_some_avg10": psi["some"]["avg10"],
            "psi_full_avg10": psi["full"]["avg10"],
            "memory_current": read_memory_current(self.cgroup),
            "zswap": stat.get("zswap", 0),
            "zswapped": stat.get("zswapped", 0),
            "raw_swap_rate": raw_rate,
            "swap_rate": self.rate,
        }


def squeeze(limit, args):
    return max(args.min_high * MIB, min(limit, args.max_high * MIB))


def next_limit(decision, limit, args):
    if decision == "up":
        limit += args.step_up * MIB
    elif decision == "down":
        limit -= args.step_down * MIB
    return squeeze(limit, args)


def fmt(value, digits=0):
    return "n/a" if value is None else f"{value:.{digits}f}"


# ---- Main loop -----------------------------------------------------------

def parse_args():
    p = argparse.ArgumentParser(
        description="Moves memory.high of one cgroup from PSI or swap activity.")
    p.add_argument("--cgroup", required=True)
    p.add_argument("--policy", choices=POLICIES, default="swap")
    p.add_argument("--apply", action="store_true",
                   help="really write memory.high (default: dry-run)")
    p.add_argument("--iterations", type=int, default=0,
                   help="samples to take; 0 = until the cgroup disappears")
    p.add_argument("--interval", type=float, default=2.0, help="seconds")
    p.add_argument("--psi-target", type=float, default=5.0,
                   help="percent of time stalled on memory (some) to stay near")
    p.add_argument("--slowdown-target", type=float,
                   help="percent, for --policy slowdown (needs --curve)")
    p.add_argument("--curve",
                   help="CSV with columns psi,slowdown from the fixed-limit runs")
    p.add_argument("--swap-low", type=float, default=1000, help="pages/s")
    p.add_argument("--swap-high", type=float, default=2500, help="pages/s")
    p.add_argument("--smooth", type=float, default=0.5,
                   help="weight of the past swap rate, 0 = no smoothing")
    p.add_argument("--step-up", type=int, default=16, help="MiB")
    p.add_argument("--step-down", type=int, default=16, help="MiB")
    p.add_argument("--cooldown", type=int, default=1,
                   help="samples to wait after each change")
    p.add_argument("--backoff", type=int, default=0,
                   help="samples to stay above a limit that brought the pressure "
                        "back, doubled each time it happens again; 0 = off")
    p.add_argument("--min-high", type=int, default=64, help="MiB")
    p.add_argument("--max-high", type=int, default=1024, help="MiB")
    p.add_argument("--output", default="controller/decisions.csv")
    args = p.parse_args()

    if args.iterations < 0 or args.interval <= 0:
        p.error("--iterations must not be negative and --interval must be positive")
    if args.policy == "slowdown":
        if args.slowdown_target is None or args.curve is None:
            p.error("--policy slowdown needs --slowdown-target and --curve")
        if args.slowdown_target <= 0:
            p.error("--slowdown-target must be positive")
        args.psi_target = slowdown_to_psi(args.slowdown_target, args.curve)
    if not 0 < args.psi_target <= 100:
        p.error("need 0 < --psi-target <= 100")
    if args.backoff < 0:
        p.error("--backoff must not be negative")
    if not 0 <= args.swap_low < args.swap_high:
        p.error("need 0 <= --swap-low < --swap-high")
    if not 0 <= args.smooth < 1:
        p.error("need 0 <= --smooth < 1")
    if args.step_up <= 0 or args.step_down <= 0:
        p.error("steps must be positive")
    if not 0 < args.min_high <= args.max_high:
        p.error("need 0 < --min-high <= --max-high")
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
    if args.policy == "slowdown":
        print(f"Slowdown target {args.slowdown_target:g}% -> PSI target "
              f"{args.psi_target:.2f}%")
    print(f"Initial limit: {limit / MIB:.1f} MiB", flush=True)

    with output.open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow([
            "timestamp", "mode", "policy", "psi_some", "psi_full",
            "psi_some_avg10", "psi_full_avg10",
            "memory_current_mib", "zswap_mib", "zswapped_mib",
            "raw_swap_rate", "swap_rate", "decision",
            "old_limit_mib", "new_limit_mib", "wanted",
        ])

        cooldown = 0
        # Back-off: when the limit goes up right after going down, the lower
        # limit was too low. Do not go below `nope` for `sulk` samples, and
        # sulk twice as long each time it happens again. Otherwise an app with
        # no memory to spare gets pushed under its footprint over and over.
        nope, nope_left, sulk = None, 0, args.backoff
        last_change = None
        samples = range(args.iterations) if args.iterations else itertools.count()
        for i in samples:
            try:
                sample = sampler.read()
                if args.apply:
                    limit = read_memory_high(cgroup)
                    if limit is None:
                        raise RuntimeError("memory.high became unlimited")
                if i == 0 and sample["memory_current"] < limit:
                    # the limit starts above what the app uses: every step down
                    # to there would change nothing, so jump (rounded up to 1 MiB)
                    wanted = "snap"
                    new = squeeze(-(-sample["memory_current"] // MIB) * MIB, args)
                elif cooldown > 0:
                    wanted = "wait"
                    cooldown -= 1
                    new = limit
                else:
                    wanted = policy(sample, args)
                    new = next_limit(wanted, limit, args)
                if args.backoff:
                    if nope_left > 0:
                        nope_left -= 1
                    else:
                        nope = None
                    if new > limit and last_change == "down":
                        nope, nope_left = new, sulk
                        sulk *= 2
                    elif new < limit and last_change == "down":
                        sulk = args.backoff       # two steps down in a row: all good again
                    if nope is not None and new < nope:
                        new = limit
                        wanted = "down-blocked"
                if new != limit:
                    last_change = "up" if new > limit else "down"
                    cooldown = args.cooldown
                    if args.apply:
                        write_memory_high(cgroup, new)
            except OSError:
                # the files of a cgroup that is going away fail in a few ways
                print("Cgroup disappeared. Stopping controller.", flush=True)
                break

            # "decision" is what happened to the limit, "wanted" is why
            action = "up" if new > limit else "down" if new < limit else "hold"
            print(
                f"[{i + 1}] PSI={fmt(sample['psi_some'], 2)}% | "
                f"RAM={sample['memory_current'] / MIB:.1f} MiB | "
                f"rate={fmt(sample['swap_rate'])} pages/s | "
                f"{action}: {limit / MIB:.1f} -> {new / MIB:.1f} MiB",
                flush=True,
            )
            writer.writerow([
                datetime.now(timezone.utc).isoformat(), mode, args.policy,
                fmt(sample["psi_some"], 2), fmt(sample["psi_full"], 2),
                sample["psi_some_avg10"], sample["psi_full_avg10"],
                round(sample["memory_current"] / MIB, 2),
                round(sample["zswap"] / MIB, 2),
                round(sample["zswapped"] / MIB, 2),
                fmt(sample["raw_swap_rate"], 1), fmt(sample["swap_rate"], 1),
                action, round(limit / MIB, 2), round(new / MIB, 2), wanted,
            ])
            file.flush()
            limit = new

            if not args.iterations or i < args.iterations - 1:
                time.sleep(args.interval)

    print(f"Decisions saved to {output}", flush=True)


if __name__ == "__main__":
    main()
