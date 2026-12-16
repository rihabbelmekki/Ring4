"""P3 memory controller: adjusts memory.high of one cgroup from live signals.

Every --interval seconds the controller reads the cgroup's signals (swap-in
rate, PSI), and the policy answers "up" (give memory back), "down" (take
memory) or "hold". The main loop turns that answer into a new memory.high,
keeps it inside [--min-high, --max-high], applies it (only with --apply) and
logs every sample and decision to a CSV file.

With --target and --calibration, the thresholds come from the offline
calibration of this application (signal at the target slowdown), and with
--start-limit calib the controller first jumps to the limit that gave the
target slowdown in the fixed-limit runs, then corrects it online.

Step sizes (--step-mode):
  fixed         --step-down / --step-up MiB per decision
  proportional  the rule of Meta's TMO: take memory.current x --ratio-down x
                (1 - signal / low threshold), so big steps far from the
                threshold and small steps close to it; give back
                memory.current x --ratio-up (faster than taking, because a slow
                application costs more than a little unused memory)
"""
import argparse
import csv
import signal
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


def read_memory_min(cgroup):
    """memory.min of the cgroup in bytes (0 when unset or unreadable).

    memory.min protects a cgroup from reclaim caused by others (a parent's
    limit, the whole machine), not from its own memory.high: a memory.high
    below memory.min would undo the protection, so the controller never
    writes one.
    """
    try:
        value = (cgroup / "memory.min").read_text().strip()
    except OSError:
        return 0
    return 0 if value in ("", "max") else int(value)


# ---- Policies ----------------------------------------------------------
# A policy receives one sample (a dict, see Sampler.read) and the parsed
# arguments, and returns "up", "down" or "hold". To add a strategy, write
# one function here and register it in POLICIES.

# A policy returns (decision, room): room in [0, 1] says how far below the
# low threshold the signal is (1 = no pressure at all, 0 = at the threshold);
# the proportional step mode uses it to size a "down" step.

def threshold_decision(value, low, high):
    if value is None:                     # first sample: no value yet
        return "hold", 0.0
    if value > high:
        return "up", 0.0
    if value < low:
        return "down", 1.0 - value / low if low > 0 else 1.0
    return "hold", 0.0


def policy_psi(sample, args):
    return threshold_decision(sample["psi_some"], args.psi_low, args.psi_high)


def policy_swap(sample, args):
    decision, room = threshold_decision(sample["swap_rate"], args.swap_low, args.swap_high)
    raw = sample.get("raw_swap_rate")
    if decision == "up" and raw is not None and raw < args.raise_min_raw:
        # The smoothed rate only halves at each step: after one burst it stays
        # above the threshold for several decisions although nothing is being
        # read back any more. Raising then only grants memory nobody uses.
        return "hold", 0.0
    return decision, room


def policy_slowdown(sample, args):
    """To be written: decide from the application's measured slowdown."""
    raise NotImplementedError("the slowdown policy is not implemented yet")


def policy_combined(sample, args):
    """Give memory back if any signal is high; take it only if all are low."""
    votes = [policy_psi(sample, args), policy_swap(sample, args)]
    if any(d == "up" for d, _ in votes):
        return "up", 0.0
    if all(d == "down" for d, _ in votes):
        return "down", min(room for _, room in votes)
    return "hold", 0.0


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

    PSI: with psi_source "total" (default), the share of time with stalls since
    the previous sample, from the "total" counters (microseconds) of
    memory.pressure. That is the pressure caused by the current limit only.
    With "avg10", the kernel's 10-second average, which still contains the
    pressure from before the last decision.
    """

    def __init__(self, cgroup, smooth, psi_source="total"):
        self.cgroup = cgroup
        self.smooth = smooth
        self.psi_source = psi_source
        self.prev_ops = None
        self.prev_time = None
        self.prev_psi = None
        self.rate = None

    def psi_since_last(self, psi, now):
        totals = {k: psi[k]["total"] for k in ("some", "full")}
        out = {"some": None, "full": None}
        if self.prev_psi is not None and now > self.prev_time:
            elapsed_us = (now - self.prev_time) * 1e6
            for k in out:
                out[k] = max(0.0, 100.0 * (totals[k] - self.prev_psi[k]) / elapsed_us)
        self.prev_psi = totals
        return out

    def read(self):
        psi = read_psi(self.cgroup)
        stat = read_memory_stat(self.cgroup)
        now = time.monotonic()
        ops = sum(stat.get(name, 0) for name in SWAP_COUNTERS)
        window = self.psi_since_last(psi, now)
        if self.psi_source == "total":
            psi_some, psi_full = window["some"], window["full"]
        else:
            psi_some, psi_full = psi["some"]["avg10"], psi["full"]["avg10"]

        raw_rate = None
        if self.prev_ops is not None and now > self.prev_time and ops >= self.prev_ops:
            raw_rate = (ops - self.prev_ops) / (now - self.prev_time)
            if self.rate is None:
                self.rate = raw_rate
            else:
                self.rate = self.smooth * self.rate + (1 - self.smooth) * raw_rate
        self.prev_ops, self.prev_time = ops, now

        return {
            "psi_some": psi_some,
            "psi_full": psi_full,
            "memory_current": read_memory_current(self.cgroup),
            "zswap": stat.get("zswap", 0),
            "zswapped": stat.get("zswapped", 0),
            "raw_swap_rate": raw_rate,
            "swap_rate": self.rate,
        }


def next_limit(decision, room, limit, sample, args):
    """Turn a policy decision into a new limit inside the configured bounds."""
    if args.step_mode == "fixed":
        up, down = args.step_up * MIB, args.step_down * MIB
    else:
        current = sample["memory_current"]
        up = max(MIB, current * args.ratio_up)
        down = current * args.ratio_down * room
        down = 0 if down < args.min_step * MIB else down
    if decision == "up":
        limit += up
    elif decision == "down":
        limit -= down
    limit = int(limit) // 4096 * 4096
    return max(args.min_high * MIB, min(limit, args.max_high * MIB))


def limit_for_slowdown(path, target):
    """memory.high (MiB) that gave the target slowdown in the fixed-limit runs.

    Linear interpolation of limit against slowdown in the calibration table;
    below the smallest measured slowdown, the largest limit; past the largest,
    the last segment is extended.
    """
    with open(path) as file:
        pts = sorted({(float(r["slowdown_pct"]), float(r["limit_mib"])) for r in csv.DictReader(file)})
    if not pts:
        raise ValueError("empty calibration table")
    if target <= pts[0][0] or len(pts) == 1:
        return max(l for _, l in pts) if target <= pts[0][0] else pts[0][1]
    for (s0, l0), (s1, l1) in zip(pts, pts[1:]):
        if s0 <= target <= s1 and s1 > s0:
            return l0 + (l1 - l0) * (target - s0) / (s1 - s0)
    (s0, l0), (s1, l1) = pts[-2], pts[-1]
    return l1 + (l1 - l0) * (target - s1) / (s1 - s0) if s1 > s0 else l1


def safe_limit_for_slowdown(path, target):
    """Smallest MEASURED limit whose slowdown stayed at or under target (MiB).

    On a cliff (PageRank, STREAM) the interpolated limit lies between two points
    that were never measured and can already be inside the cliff; this one was
    measured and stayed under the target. None when no limit did (STREAM: 1 MiB
    less is already 40x slower), so that the controller keeps its start limit.
    """
    with open(path) as file:
        rows = [(float(r["limit_mib"]), float(r["slowdown_pct"])) for r in csv.DictReader(file)]
    ok = [limit for limit, slow in rows if slow <= target]
    return min(ok) if ok else None


def calibrated_footprint(path):
    """Memory (MiB) the application used at its peak without a limit, or None.

    controller/calibrate.py writes it in the footprint_mib column (the mean of
    the unlimited runs' memory.peak); older tables have no such column.
    """
    with open(path) as file:
        values = {r.get("footprint_mib") or "" for r in csv.DictReader(file)} - {""}
    return float(values.pop()) if values else None


def cliff_steepness(path):
    """Largest slowdown gained per 1% of memory taken, between neighbouring limits.

    In percentage points of slowdown per percent of the largest limit (about the
    footprint). On 12-13 Dec: memcached ~4, PageRank ~670, STREAM ~20,000.
    """
    with open(path) as file:
        rows = sorted({(float(r["limit_mib"]), float(r["slowdown_pct"])) for r in csv.DictReader(file)},
                      reverse=True)
    if len(rows) < 2:
        return 0.0
    size = rows[0][0]
    return max((s1 - s0) / ((l0 - l1) / size * 100)
               for (l0, s0), (l1, s1) in zip(rows, rows[1:]) if l0 > l1)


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
    p.add_argument("--iterations", type=int, default=10,
                   help="number of decisions; 0 = until stopped or the cgroup disappears")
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
    p.add_argument("--psi-source", choices=("total", "avg10"), default="total",
                   help="PSI since the previous sample (total) or the kernel's avg10")
    p.add_argument("--step-mode", choices=("fixed", "proportional"), default="fixed")
    p.add_argument("--ratio-down", type=float, default=0.02,
                   help="proportional mode: share of memory.current taken at most per decision")
    p.add_argument("--ratio-up", type=float, default=0.10,
                   help="proportional mode: share of memory.current given back per decision")
    p.add_argument("--min-step", type=float, default=0.5,
                   help="proportional mode: smaller 'down' steps are skipped, MiB")
    p.add_argument("--start-limit",
                   help="memory.high to set first: a number of MiB, or 'calib' for the "
                        "limit that gave --target in the calibration table")
    p.add_argument("--ignore-memory-min", action="store_true",
                   help="do not read the cgroup's memory.min (by default memory.high never goes "
                        "below it; with memory.min 0, the default of every cgroup, nothing changes)")
    p.add_argument("--raise-min-raw", type=float, default=1.0,
                   help="swap and combined: do not raise the limit on the swap signal when "
                        "the latest unsmoothed swap-in rate is below this (pages/s), i.e. "
                        "when the smoothed rate is only fading from an earlier burst "
                        "(default 1; 0 = off, the behaviour before)")
    p.add_argument("--start-hold", type=int, default=2,
                   help="with --start-limit: decisions to skip after the first jump, while "
                        "the kernel compresses the difference (default 2)")
    p.add_argument("--mode", choices=("auto", "gentle", "cliff"), default="auto",
                   help="cliff: careful mode for applications whose slowdown jumps within a "
                        "few MiB (start from a measured safe limit, give memory back at once "
                        "during the start hold if the signal is far above the high threshold, "
                        "and do not take memory below the start limit, or below a limit that "
                        "just made the signal jump, for --floor-ttl decisions). "
                        "auto (default): cliff when the calibration table is steeper than "
                        "--cliff-steepness, gentle otherwise; gentle = the controller as before")
    p.add_argument("--cliff-steepness", type=float, default=100,
                   help="auto mode: points of slowdown per 1%% of memory that make a cliff")
    p.add_argument("--emergency", type=float, default=2,
                   help="cliff mode: during the start hold, go up if the signal is this many "
                        "times the high threshold")
    p.add_argument("--footprint-margin", type=float, default=1.0,
                   help="cliff mode, when no calibrated limit stayed under the target: start "
                        "this many percent above the footprint of the table (the unlimited "
                        "runs' peak), and never go below (default 1)")
    p.add_argument("--floor-ttl", type=int, default=50,
                   help="cliff mode: decisions a learned floor lasts (50 x 6 s = 5 min)")
    p.add_argument("--phase-file",
                   help="file whose content (e.g. settle, measure) is logged in every row")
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

    if args.iterations < 0 or args.interval <= 0:
        p.error("--iterations must be >= 0 and --interval positive")
    if not (0 < args.ratio_down < 1 and 0 < args.ratio_up < 1):
        p.error("--ratio-down and --ratio-up must be in (0, 1)")
    if args.target is not None and not args.calibration:
        p.error("--target needs --calibration")
    args.steepness = cliff_steepness(args.calibration) if args.calibration else 0.0
    if args.mode == "auto":
        args.cliff = args.steepness > args.cliff_steepness
    else:
        args.cliff = args.mode == "cliff"
    args.no_safe_limit = False
    if args.start_limit == "calib":
        if args.target is None:
            p.error("--start-limit calib needs --target and --calibration")
        if args.cliff:
            args.start_mib = safe_limit_for_slowdown(args.calibration, args.target)
            if args.start_mib is None:
                args.no_safe_limit = True
                footprint = calibrated_footprint(args.calibration)
                if footprint is not None:
                    # Every measured limit is below what the application needs:
                    # give it what it used without a limit, plus a margin.
                    args.start_mib = footprint * (1 + args.footprint_margin / 100)
                    print(f"No calibrated limit stayed under the target: starting just above "
                          f"the footprint ({footprint:.1f} MiB + {args.footprint_margin:g}%), "
                          "for the whole run (there is nothing to find below it).", flush=True)
                else:
                    print("No calibrated limit stayed under the target: keeping the start limit, "
                          "for the whole run (there is nothing to find below it).", flush=True)
        else:
            args.start_mib = limit_for_slowdown(args.calibration, args.target)
    elif args.start_limit is not None:
        args.start_mib = float(args.start_limit)
    else:
        args.start_mib = None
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


def severe(sample, args):
    """Cliff mode: is the signal far above its high threshold (the app stalls)?"""
    swap = sample["swap_rate"] is not None and sample["swap_rate"] > args.emergency * args.swap_high
    psi = sample["psi_some"] is not None and sample["psi_some"] > args.emergency * args.psi_high
    return {"swap": swap, "psi": psi, "combined": swap or psi}.get(args.policy, False)


def stop_on_sigterm(signum, frame):
    raise KeyboardInterrupt


def main():
    signal.signal(signal.SIGTERM, stop_on_sigterm)   # launchers stop us with kill
    parser, args = parse_args()
    cgroup = Path(args.cgroup).resolve()
    if not cgroup.is_dir():
        parser.error(f"cgroup does not exist: {cgroup}")

    protected = 0 if args.ignore_memory_min else read_memory_min(cgroup)
    if protected > args.max_high * MIB:
        parser.error(f"memory.min ({protected / MIB:.0f} MiB) is above --max-high")
    if args.start_mib is not None and args.apply:
        start = int(max(args.min_high, min(args.start_mib, args.max_high)) * MIB) // 4096 * 4096
        start = max(start, -(-protected // 4096) * 4096)
        write_memory_high(cgroup, start)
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
    sampler = Sampler(cgroup, args.smooth, args.psi_source)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)

    print(f"P3 controller started ({mode}, policy={args.policy})", flush=True)
    print(f"Cgroup: {cgroup}")
    print(f"Initial limit: {limit / MIB:.1f} MiB"
          + (" (from the calibration table)" if args.start_limit == "calib" else ""), flush=True)
    if protected:
        print(f"Protected: memory.min {protected / MIB:.1f} MiB, memory.high never goes below it",
              flush=True)
    print(f"Steps: {args.step_mode}, interval {args.interval:g} s, PSI from {args.psi_source}",
          flush=True)
    print(f"Mode: {'cliff' if args.cliff else 'gentle'} (--mode {args.mode}; calibration "
          f"steepness {args.steepness:.0f} points of slowdown per 1% of memory)", flush=True)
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
            "old_limit_mib", "new_limit_mib", "phase",
        ])

        # Lowering memory.high to the start limit makes the kernel compress the
        # difference at once: the swap-ins and stalls of that burst say nothing
        # about the new limit, so the first decisions wait.
        cooldown = args.start_hold if args.start_mib is not None else 0
        # Cliff mode: when the signal jumps right after a "down", the limit before
        # that "down" becomes a floor for --floor-ttl decisions.
        # On a cliff, one step below the measured safe start already costs more than
        # it can save, so the start limit is the first floor.
        floor = limit if args.cliff and args.start_limit == "calib" else None
        # When no calibrated limit stayed under the target, the start floor stays:
        # probing below it can only fall into the cliff.
        floor_until = float("inf") if args.cliff and args.no_safe_limit else args.floor_ttl
        last_down_from = None
        since_down = 99
        i = 0
        try:
            while args.iterations == 0 or i < args.iterations:
                try:
                    sample = sampler.read()
                    if args.apply:
                        limit = read_memory_high(cgroup)
                        if limit is None:
                            raise RuntimeError("memory.high became unlimited")
                    if cooldown > 0:
                        decision, room = "hold", 0.0
                        cooldown -= 1
                        if args.cliff and severe(sample, args):
                            decision = "up"          # do not wait while the app stalls
                    else:
                        decision, room = policy(sample, args)
                    new = next_limit(decision, room, limit, sample, args)
                    protected = 0 if args.ignore_memory_min else read_memory_min(cgroup)
                    if new < protected:
                        new = -(-protected // 4096) * 4096     # rounded up to a page
                    if args.cliff:
                        if floor is not None and i >= floor_until:
                            floor = None
                        if decision == "up" and last_down_from is not None and since_down <= 2:
                            floor = last_down_from
                            floor_until = i + args.floor_ttl
                            print(f"Floor: no less than {floor / MIB:.1f} MiB for "
                                  f"{args.floor_ttl} decisions", flush=True)
                        if decision == "down" and floor is not None:
                            new = max(new, floor)
                        if new < limit:
                            last_down_from, since_down = limit, 0
                        else:
                            since_down += 1
                    if new != limit:
                        cooldown = args.cooldown
                        if args.apply:
                            write_memory_high(cgroup, new)
                except FileNotFoundError:
                    print("Cgroup disappeared. Stopping controller.", flush=True)
                    break

                action = "up" if new > limit else "down" if new < limit else "hold"
                phase = ""
                if args.phase_file:
                    try:
                        phase = Path(args.phase_file).read_text().strip()
                    except OSError:
                        pass
                print(
                    f"[{i + 1}] PSI={fmt(sample['psi_some'], 2)}% | "
                    f"RAM={sample['memory_current'] / MIB:.1f} MiB | "
                    f"rate={fmt(sample['swap_rate'])} pages/s | "
                    f"{action}: {limit / MIB:.1f} -> {new / MIB:.1f} MiB",
                    flush=True,
                )
                writer.writerow([
                    datetime.now(timezone.utc).isoformat(), mode, args.policy,
                    fmt(sample["psi_some"], 3), fmt(sample["psi_full"], 3),
                    round(sample["memory_current"] / MIB, 2),
                    round(sample["zswap"] / MIB, 2),
                    round(sample["zswapped"] / MIB, 2),
                    fmt(sample["raw_swap_rate"], 1), fmt(sample["swap_rate"], 1),
                    action, round(limit / MIB, 2), round(new / MIB, 2), phase,
                ])
                file.flush()
                limit = new
                i += 1

                if args.iterations == 0 or i < args.iterations:
                    time.sleep(args.interval)
        except KeyboardInterrupt:
            print("Stopped.", flush=True)

    print(f"Decisions saved to {output}", flush=True)


if __name__ == "__main__":
    main()
