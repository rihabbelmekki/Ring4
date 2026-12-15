#!/usr/bin/env python3
"""Run applications at the same time, each in its own cgroup, and measure
them over one common window.

Usage: run_combined.py --apps stream,memcached --level 90 [--trace]

Every application gets its own memory.high: its footprint without a limit
times --level percent. "stream" runs round after round until it is stopped.
"memcached" is run by workloads/memcached/run_memcached.sh, and its measured
run is the window. Without memcached the window is --duration seconds.

The run with one application and the run with several use this same script,
so the two can be compared. Each run is saved in runs/combined/. With --trace
the zswap tracer records the window for all the cgroups, and needs sudo.

To add an application that works round after round (PageRank), add one entry
to BACKGROUND_APPS: its command, the line it prints after each round, and its
footprint.
"""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "workloads/stream"))
from merge_trace import latency, read_capture  # noqa: E402

TRACER = ROOT / "tracer/bpftrace/zswaplat.bt"
MEMCACHED_SCRIPT = ROOT / "workloads/memcached/run_memcached.sh"
MIB = 2**20
STREAM_ARRAY_ELEMENTS = 22_369_621
SNAPSHOT_FILES = ("memory.current", "memory.peak", "memory.stat", "memory.pressure", "memory.events")
SWAP_COUNTERS = ("zswpout", "zswpin", "zswpwb", "pswpout", "pswpin")

# Applications that work round after round. Footprints are memory.peak without
# a limit, in MiB. The CPUs leave CPU 0 to the system and the tracer.
BACKGROUND_APPS = {
    "stream": {
        "command": [str(ROOT / "workloads/stream/stream_rounds")],
        "build": ["make", "-s", "-C", str(ROOT), "stream-rounds"],
        "round_line": r"^Round \d+ done",
        "footprint_mib": 514.5,
        "cpus": "4,5",
        "threads": 2,
        # Copy and Scale read or write two arrays, Add and Triad three.
        "mib_per_round": STREAM_ARRAY_ELEMENTS * 8 * 10 / MIB,
    },
}
# The settings of run_memcached.sh for the combined runs. Environment
# variables with the same names replace them.
MEMCACHED = {
    "footprint_mib": 993.4,
    "settings": {
        "DATA_MB": "720", "ITEM_MB": "2048", "MODE": "medium", "THREADS": "1",
        "SERVER_CPUS": "1", "CLIENT_THREADS": "8", "CLIENT_CPUS": "2,3", "WARMUP": "1",
    },
}


def snapshot(cgroup):
    # The tracer's key for a cgroup is the inode number of its directory.
    result = {"monotonic_seconds": time.monotonic(), "cgroup_id": cgroup.stat().st_ino}
    for name in SNAPSHOT_FILES:
        text = (cgroup / name).read_text().strip()
        if name == "memory.pressure":
            result[name] = {
                kind: {key: float(value) if key != "total" else int(value)
                       for key, value in (word.split("=") for word in fields)}
                for kind, *fields in map(str.split, text.splitlines())
            }
        elif name in ("memory.stat", "memory.events"):
            result[name] = {key: int(value) for key, value in map(str.split, text.splitlines())}
        else:
            result[name] = int(text)
    return result


def snapshot_all(state):
    cgroups = json.loads((state / "cgroups.json").read_text())
    return {name: snapshot(Path(path)) for name, path in cgroups.items()}


# ---- Tracer --------------------------------------------------------------

def start_tracer(state):
    """Start the tracer as a system service and wait until it has attached."""
    log, notes = state / "trace.json", state / "trace.err"
    log.touch()
    notes.touch()
    unit = f"zswaplat-combined-{os.getpid()}.service"
    subprocess.run(
        ["sudo", "-n", "systemd-run", "--quiet", "--collect", f"--unit={unit}",
         "-p", "KillSignal=SIGINT", "-p", f"StandardOutput=file:{log}",
         "-p", f"StandardError=file:{notes}", "bpftrace", "-f", "json", str(TRACER)],
        check=True)
    (state / "tracer_unit").write_text(unit)
    deadline = time.monotonic() + 20
    while '"attached_probes"' not in log.read_text():
        if time.monotonic() > deadline:
            raise RuntimeError(f"The tracer did not attach: {notes.read_text().strip()}")
        time.sleep(0.1)


def stop_tracer(state):
    """Stop the tracer. systemctl waits until it has written its maps."""
    unit_file = state / "tracer_unit"
    if not unit_file.exists():
        return
    subprocess.run(["sudo", "-n", "systemctl", "stop", unit_file.read_text()], check=False)
    unit_file.unlink()


# ---- Window --------------------------------------------------------------
# The window starts and ends here, for every cgroup at once. With memcached,
# run_memcached.sh calls these through RUN_HOOK around its measured run.

def window_start(state, memcached_cgroup=None):
    if memcached_cgroup:
        cgroups = json.loads((state / "cgroups.json").read_text())
        cgroups["memcached"] = memcached_cgroup
        (state / "cgroups.json").write_text(json.dumps(cgroups))
    if (state / "trace_wanted").exists():
        start_tracer(state)
    (state / "before.json").write_text(json.dumps(snapshot_all(state)))


def window_end(state):
    (state / "after.json").write_text(json.dumps(snapshot_all(state)))
    stop_tracer(state)


# ---- Applications that work round after round -----------------------------

class BackgroundApp:
    def __init__(self, name, limit_mib, zswap_max_mib):
        self.name = name
        self.spec = BACKGROUND_APPS[name]
        self.limit_mib = limit_mib
        self.unit = f"combined-{name}-{os.getpid()}.service"
        self.rounds = []        # time.monotonic() at the end of each round
        self.output = []        # the last lines that are not round lines
        limits = ["-p", f"MemoryHigh={'infinity' if limit_mib is None else f'{limit_mib}M'}",
                  "-p", "MemoryZSwapWriteback=no"]
        if zswap_max_mib is not None:
            limits += ["-p", f"MemoryZSwapMax={zswap_max_mib}M"]
        command = ["systemd-run", "--user", "--quiet", "--collect", "--wait", "--pipe",
                   f"--unit={self.unit}", *limits,
                   "taskset", "-c", self.spec["cpus"],
                   "env", f"OMP_NUM_THREADS={self.spec['threads']}", "OMP_DYNAMIC=FALSE",
                   "stdbuf", "-oL", *self.spec["command"]]
        self.process = subprocess.Popen(command, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, text=True)
        self.reader = threading.Thread(target=self.read_rounds, daemon=True)
        self.reader.start()
        self.cgroup = self.find_cgroup()

    def read_rounds(self):
        pattern = re.compile(self.spec["round_line"])
        for line in self.process.stdout:
            if pattern.search(line):
                self.rounds.append(time.monotonic())
            else:
                self.output = self.output[-40:] + [line.rstrip()]

    def find_cgroup(self):
        for _ in range(100):
            path = subprocess.run(
                ["systemctl", "--user", "show", "-P", "ControlGroup", self.unit],
                capture_output=True, text=True).stdout.strip()
            if path and (Path("/sys/fs/cgroup") / path.lstrip("/") / "memory.current").exists():
                return Path("/sys/fs/cgroup") / path.lstrip("/")
            self.check_alive()
            time.sleep(0.05)
        raise RuntimeError(f"{self.name}: no cgroup for {self.unit}")

    def check_alive(self):
        if self.process.poll() is not None:
            self.reader.join(timeout=2)
            raise RuntimeError(f"{self.name} stopped early (exit code {self.process.returncode}):\n"
                               + "\n".join(self.output[-10:]))

    def wait_for_rounds(self, count, timeout):
        deadline = time.monotonic() + timeout
        while len(self.rounds) < count:
            self.check_alive()
            if time.monotonic() > deadline:
                raise RuntimeError(f"{self.name}: fewer than {count} rounds in {timeout} s")
            time.sleep(0.1)

    def stop(self):
        subprocess.run(["systemctl", "--user", "stop", self.unit],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        try:
            self.process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            self.process.kill()


def rounds_per_second(rounds, start, end):
    """Rounds done in the window, counting the parts of the rounds cut by its
    two ends as if a round advanced at a constant speed."""
    inside = [t for t in rounds if start < t <= end]
    before = max((t for t in rounds if t <= start), default=None)
    after = min((t for t in rounds if t > end), default=None)
    if not inside:
        return 1 / (after - before) if before is not None and after is not None else None
    done = len(inside) - 1
    first, last = inside[0], inside[-1]
    if before is not None:
        done += (first - start) / (first - before)
        first = start
    if after is not None:
        done += (end - last) / (after - last)
        last = end
    return done / (last - first) if last > first else None


# ---- Results ---------------------------------------------------------------

def measure(before, after, in_window):
    """The numbers of one cgroup for the window. in_window: its memory.current
    samples taken during the window."""
    seconds = after["monotonic_seconds"] - before["monotonic_seconds"]
    stat0, stat1 = before["memory.stat"], after["memory.stat"]
    return {
        "window_seconds": seconds,
        "memory_psi_percent": {
            kind: (after["memory.pressure"][kind]["total"] - before["memory.pressure"][kind]["total"])
                  / (seconds * 10_000)
            for kind in ("some", "full")
        },
        "swap_pages": {name: stat1[name] - stat0[name] for name in SWAP_COUNTERS},
        "memory_bytes": {
            "average": sum(in_window) / len(in_window) if in_window else None,
            "samples": len(in_window),
            "peak_since_start": after["memory.peak"],
        },
        "zswap_at_end": {
            "original_bytes": stat1["zswapped"], "compressed_bytes": stat1["zswap"],
            "ratio": stat1["zswapped"] / stat1["zswap"] if stat1["zswap"] else None,
        },
        "before": before, "after": after,
    }


def trace_result(maps, result):
    """The tracer's numbers for one cgroup, next to the kernel's counters."""
    seconds = result["window_seconds"]
    decompressed = maps.get("@decomp_n", {})
    traced = {"zswpout": maps.get("@comp_pages", {}).get("", 0),
              "zswpin": decompressed.get("0", 0), "zswpwb": decompressed.get("1", 0)}
    kernel = {name: result["swap_pages"][name] for name in traced}
    compressed = maps.get("@comp_bytes", {}).get("", 0)
    read_bytes = maps.get("@decomp_bytes", {}).get("0", 0)
    own = {}
    for name, key in (("compression", "@comp_time"), ("decompression", "@decomp_time")):
        calls = maps.get(key, {})
        total = sum(entry["count"] for entry in calls.values())
        mine = sum(entry["count"] for tags, entry in calls.items() if tags.rsplit(",", 1)[-1] == "true")
        own[name] = 100 * mine / total if total else None
    return {
        "compression": latency(maps, "comp", seconds),
        "decompression": latency(maps, "decomp", seconds),
        "store_ratio": traced["zswpout"] * 4096 / compressed if compressed else None,
        "read_ratio": traced["zswpin"] * 4096 / read_bytes if read_bytes else None,
        "own_cgroup_percent": own,
        "traced_swap_pages": traced, "kernel_swap_pages": kernel,
        # The tracer attaches a moment before the first snapshot, so a busy
        # cgroup shows a small difference here.
        "largest_count_difference_percent": max(
            (100 * abs(traced[name] - kernel[name]) / kernel[name] for name in traced if kernel[name]),
            default=0.0),
        "raw_maps": maps,
    }


def git(*args):
    done = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else None


def check_vm(args):
    problems = []
    zswap = Path("/sys/module/zswap/parameters")
    if (zswap / "enabled").read_text().strip() != "Y" or (zswap / "compressor").read_text().strip() != "zstd":
        problems.append("zswap must be enabled with zstd")
    if Path("/proc/sys/vm/page-cluster").read_text().strip() != "0":
        problems.append("vm.page-cluster is not 0")
    policy = subprocess.run(
        ["systemctl", "show", f"user@{os.getuid()}.service", "--property=ManagedOOMMemoryPressure", "--value"],
        capture_output=True, text=True).stdout.strip()
    if policy == "kill":
        problems.append("systemd-oomd kills applications under memory pressure")
    if problems and not args.unprepared:
        sys.exit("The VM is not ready: " + "; ".join(problems)
                 + ".\nRun ./workloads/stream/run_stream.sh prepare first, or pass --unprepared for a test.")
    return problems


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--apps", required=True,
                        help=f"comma-separated: {', '.join([*BACKGROUND_APPS, 'memcached'])}")
    parser.add_argument("--level", type=int, default=100,
                        help="memory.high of each application, in percent of its footprint (default 100: no limit)")
    parser.add_argument("--duration", type=int, default=60, help="window in seconds (default 60)")
    parser.add_argument("--zswap-max", type=int, metavar="MIB",
                        help="memory.zswap.max of each application (default: no limit)")
    parser.add_argument("--trace", action="store_true", help="run the zswap tracer during the window (sudo)")
    parser.add_argument("--unprepared", action="store_true", help="run even if the VM is not set up for benchmarks")
    args = parser.parse_args()
    apps = args.apps.split(",")
    unknown = [name for name in apps if name != "memcached" and name not in BACKGROUND_APPS]
    if unknown or len(set(apps)) != len(apps) or not 1 <= args.level <= 100 or args.duration < 1:
        parser.error("Use each known application once, a level from 1 to 100 and a positive duration.")
    if args.zswap_max is not None and "memcached" in apps:
        parser.error("run_memcached.sh has no memory.zswap.max setting yet.")
    vm_problems = check_vm(args)

    def limit_mib(footprint):
        return None if args.level == 100 else round(footprint * args.level / 100)

    for name in apps:
        if name in BACKGROUND_APPS:
            subprocess.run(BACKGROUND_APPS[name]["build"], check=True)
    if args.trace:
        subprocess.run(["sudo", "-v"], check=True)
        keeper = threading.Thread(target=keep_sudo, daemon=True)
        keeper.start()

    run_id = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    output = ROOT / "runs/combined" / f"{run_id}.json"
    background, samples, memcached_run = [], {}, None
    stop_sampling = threading.Event()
    with tempfile.TemporaryDirectory(prefix="ring4-combined-") as directory:
        state = Path(directory)
        if args.trace:
            (state / "trace_wanted").touch()
        try:
            for name in apps:
                if name in BACKGROUND_APPS:
                    app = BackgroundApp(name, limit_mib(BACKGROUND_APPS[name]["footprint_mib"]), args.zswap_max)
                    background.append(app)
                    samples[name] = []
                    print(f"{name}: started, memory.high {app.limit_mib or 'max'} MiB, CPUs {app.spec['cpus']}", flush=True)
            (state / "cgroups.json").write_text(json.dumps({app.name: str(app.cgroup) for app in background}))

            def sample():
                while not stop_sampling.wait(1):
                    for app in background:
                        try:
                            samples[app.name].append(
                                (time.monotonic(), int((app.cgroup / "memory.current").read_text())))
                        except OSError:
                            pass
            threading.Thread(target=sample, daemon=True).start()

            # The first round loads every page; start after the second one.
            for app in background:
                app.wait_for_rounds(2, timeout=600)

            if "memcached" in apps:
                memcached_run = run_memcached(args, state, limit_mib(MEMCACHED["footprint_mib"]))
            else:
                window_start(state)
                print(f"window: {args.duration} s", flush=True)
                time.sleep(args.duration)
                window_end(state)
            for app in background:
                app.check_alive()

            # Let the round cut by the end of the window finish, to count its part.
            window_closed = time.monotonic()
            for app in background:
                longest = max((b - a for a, b in zip(app.rounds, app.rounds[1:])), default=1)
                deadline = window_closed + min(120, 1.5 * longest + 1)
                while time.monotonic() < deadline and not any(t > window_closed for t in app.rounds):
                    time.sleep(0.05)
        finally:
            stop_sampling.set()
            stop_tracer(state)
            for app in background:
                app.stop()

        before = json.loads((state / "before.json").read_text())
        after = json.loads((state / "after.json").read_text())
        maps_by_cgroup, capture = {}, None
        if args.trace:
            first = min(entry["monotonic_seconds"] for entry in before.values())
            last = max(entry["monotonic_seconds"] for entry in after.values())
            maps_by_cgroup, capture = read_capture(state / "trace.json", window=(first, last, 0))
            capture.pop("log")
            capture.pop("rate_window")
            capture["diagnostics"].extend((state / "trace.err").read_text().splitlines())
        cgroups = json.loads((state / "cgroups.json").read_text())

    results = {}
    for app in background:
        start, end = before[app.name]["monotonic_seconds"], after[app.name]["monotonic_seconds"]
        result = measure(before[app.name], after[app.name],
                         [value for stamp, value in samples[app.name] if start <= stamp <= end])
        rate = rounds_per_second(app.rounds, start, end)
        result.update(
            memory_high_mib=app.limit_mib, cpus=app.spec["cpus"], threads=app.spec["threads"],
            cgroup=str(app.cgroup), cgroup_id=before[app.name]["cgroup_id"],
            rounds_in_window=sum(start < t <= end for t in app.rounds),
            rounds_per_second=rate,
            throughput=rate * app.spec["mib_per_round"] if rate and "mib_per_round" in app.spec else rate,
            throughput_unit="MiB/s" if "mib_per_round" in app.spec else "rounds/s",
        )
        results[app.name] = result
    if memcached_run is not None:
        result = measure(before["memcached"], after["memcached"],
                         memcached_run["memory_during_run"]["samples"])
        result.update(
            memory_high_mib=limit_mib(MEMCACHED["footprint_mib"]),
            cpus=memcached_run["settings"]["server_cpus"], threads=memcached_run["settings"]["server_threads"],
            cgroup=cgroups["memcached"], cgroup_id=before["memcached"]["cgroup_id"],
            throughput=memcached_run["run"]["requests_per_second"], throughput_unit="requests/s",
            get_us=memcached_run["run"].get("get_us"),
            run_memcached=memcached_run,
        )
        results["memcached"] = result
    for name, result in results.items():
        if args.trace:
            result["zswap_trace"] = trace_result(maps_by_cgroup.get(result["cgroup_id"], {}), result)

    zswap = Path("/sys/module/zswap/parameters")
    changes = git("status", "--porcelain", "--untracked-files=no")
    data = {
        "id": run_id, "apps": apps, "level_percent": args.level,
        "duration_seconds": args.duration, "zswap_max_mib": args.zswap_max, "trace": args.trace,
        "system": {
            "kernel": os.uname().release, "cpus": os.cpu_count(),
            "vm.page-cluster": int(Path("/proc/sys/vm/page-cluster").read_text()),
            "zswap": {name: (zswap / name).read_text().strip()
                      for name in ("enabled", "compressor", "max_pool_percent")},
            "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
            "not_ready": vm_problems,
            "git_commit": git("rev-parse", "HEAD"),
            "git_uncommitted_changes": None if changes is None else bool(changes),
        },
        "trace_capture": capture, "results": results,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")
    for name, result in results.items():
        throughput = result["throughput"]
        print(f"{name}: {'-' if throughput is None else f'{throughput:.0f}'} {result['throughput_unit']}, "
              f"PSI full {result['memory_psi_percent']['full']:.1f}%, "
              f"zswpin {result['swap_pages']['zswpin']}", flush=True)
    print(f"== saved: {output}", flush=True)


def keep_sudo():
    while True:
        time.sleep(60)
        subprocess.run(["sudo", "-n", "-v"], check=False)


def run_memcached(args, state, limit):
    """Run run_memcached.sh. It calls back into this script (--hook) around
    its measured run, which is the window."""
    env = dict(os.environ)
    for key, value in MEMCACHED["settings"].items():
        env.setdefault(key, value)
    env.update(
        LIMIT="infinity" if limit is None else f"{limit}M", DURATION=str(args.duration), TRACE="0",
        RUN_HOOK=f"{sys.executable} -B {Path(__file__).resolve()} --hook {state}",
    )
    subprocess.run(["make", "-s", "-C", str(ROOT), "workloads/memcached/memcached_client"], check=True)
    print(f"memcached: started, memory.high {limit or 'max'} MiB, "
          f"server CPUs {env['SERVER_CPUS']}, client CPUs {env['CLIENT_CPUS']}", flush=True)
    done = subprocess.run(["bash", str(MEMCACHED_SCRIPT)], env=env, capture_output=True, text=True)
    saved = re.search(r"^== saved: (.+)$", done.stdout, re.MULTILINE)
    if done.returncode or not saved:
        raise RuntimeError("run_memcached.sh failed:\n" + "\n".join((done.stdout + done.stderr).splitlines()[-15:]))
    for line in done.stdout.splitlines():
        if re.match(r"(stored|warm-up|\d+ requests)", line):
            print("memcached:", line, flush=True)
    return json.loads(Path(saved[1]).read_text())


def hook():
    """Called by run_memcached.sh: --hook STATE start|end CGROUP."""
    state, moment, memcached_cgroup = Path(sys.argv[2]), sys.argv[3], sys.argv[4]
    if moment == "start":
        window_start(state, memcached_cgroup)
    else:
        window_end(state)


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--hook":
        hook()
    else:
        main()
