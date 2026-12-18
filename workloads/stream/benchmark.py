#!/usr/bin/env python3
"""Run STREAM under memory.high limits, with or without the zswap tracer.

For every thread count and limit, each trial starts STREAM in its own cgroup and
samples the cgroup's memory files from outside it. All the trials go into one
JSON file, saved after every trial, so that --resume can continue a sweep.
run_stream.sh calls it with the settings of our runs.

With --controller, the controller moves the limit during each trial.
"""
import argparse
from decimal import Decimal, DecimalException
from fcntl import LOCK_EX, LOCK_NB, flock
import hashlib
import json
import os
from pathlib import Path
import re
import signal
from statistics import median
import subprocess
import sys
import tempfile
import time

from merge_trace import join_trial, read_capture

ROOT = Path(__file__).resolve().parents[2]
BINARY = ROOT / "workloads/stream/stream"
TRACER = ROOT / "tracer/bpftrace/zswaplat.bt"
ARRAY_SIZE = 22_369_621
KERNELS = ("Copy", "Scale", "Add", "Triad")
MIB = 2**20
SAMPLE_INTERVAL_SECONDS = 0.05
SWAP_COUNTERS = ("zswpin", "zswpout", "zswpwb", "pswpin", "pswpout")
METER_FILES = (
    "memory.current", "memory.peak", "memory.high", "memory.zswap.max",
    "memory.zswap.writeback", "memory.swap.current", "memory.events", "memory.pressure", "memory.stat",
    "cgroup.procs",
)
SAMPLE_FILES = ("memory.current", "memory.peak", "memory.swap.current",
                "memory.pressure", "memory.stat", "cgroup.procs")
SAMPLE_STATS = ("zswap", "zswapped", *SWAP_COUNTERS)


def snapshot(cgroup, files=METER_FILES):
    result = {"monotonic_seconds": time.monotonic()}
    for name in files:
        raw = (cgroup / name).read_text().strip()
        if name == "memory.pressure":
            result[name] = {
                kind: {key: float(value) if key != "total" else int(value)
                       for key, value in (word.split("=") for word in fields)}
                for kind, *fields in map(str.split, raw.splitlines())
            }
        elif name in ("memory.stat", "memory.events"):
            result[name] = {key: int(value) for key, value in map(str.split, raw.splitlines())}
            if files == SAMPLE_FILES:
                result[name] = {key: result[name][key] for key in SAMPLE_STATS if key in result[name]}
        elif name == "cgroup.procs":
            result[name] = sorted(int(pid) for pid in raw.split())
        else:
            result[name] = int(raw) if raw.isdecimal() else raw
    return result


def parse_stream(stdout):
    threads = re.search(r"Number of Threads counted =\s*(\d+)", stdout)
    kernels = {}
    for line in stdout.splitlines():
        name, sep, cells = line.partition(":")
        if sep and name in KERNELS:
            kernels[name] = dict(zip(
                ("best_mb_s", "average_seconds", "minimum_seconds", "maximum_seconds"),
                map(float, cells.split()), strict=True,
            ))
    return int(threads[1]) if threads else None, kernels


CONTROLLER = ROOT / "controller/controller.py"


def start_controller(cgroup):
    """Start the controller on STREAM's cgroup if CTRL_POLICY is set.

    The settings come from the environment of the trial service (see --controller).
    The controller runs in the runner cgroup, next to this sampler, not in
    STREAM's cgroup, and its own output goes to a log file, not to stdout,
    which carries the JSON updates of the trial.
    """
    policy = os.environ.get("CTRL_POLICY")
    if not policy:
        return None, None
    output = Path(os.environ["CTRL_OUTPUT"])
    output.parent.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable, "-B", str(CONTROLLER), "--cgroup", str(cgroup), "--apply",
        "--policy", policy, "--iterations", "1000000",
        "--interval", os.environ.get("CTRL_INTERVAL", "2"),
        "--min-high", os.environ.get("CTRL_MIN", "64"),
        "--max-high", os.environ.get("CTRL_MAX", "4096"),
        "--output", str(output), *os.environ.get("CTRL_ARGS", "").split(),
    ]
    log = output.with_suffix(".log").open("w")
    return subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT), output


def stop_controller(process):
    if process is None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def emit_trial_update(**fields):
    print(json.dumps(fields, allow_nan=False), flush=True)


def trial(timeout, requested_threads, memory_high, zswap_mode):
    relative = next(line[3:] for line in Path("/proc/self/cgroup").read_text().splitlines()
                    if line.startswith("0::"))
    runner_cgroup = Path("/sys/fs/cgroup") / relative.lstrip("/")
    delegation = runner_cgroup.parent
    if runner_cgroup.name != "runner" or "memory" not in (delegation / "cgroup.controllers").read_text().split():
        raise RuntimeError("The STREAM runner needs a systemd service with Delegate=memory and DelegateSubgroup=runner.")
    (delegation / "cgroup.subtree_control").write_text("+memory\n")
    cgroup = delegation / "stream"
    cgroup.mkdir()
    try:
        (cgroup / "memory.high").write_text(f"{memory_high}\n")
        if zswap_mode == "on":
            (cgroup / "memory.zswap.writeback").write_text("0\n")
        measure_stream(cgroup, runner_cgroup, timeout, requested_threads)
    finally:
        cgroup.rmdir()


def measure_stream(cgroup, runner_cgroup, timeout, requested_threads):
    before = snapshot(cgroup)
    emit_trial_update(cgroup=str(cgroup), cgroup_id=cgroup.stat().st_ino, before=before,
                      runner_cgroup=str(runner_cgroup), runner_pid=os.getpid())
    started = time.monotonic()
    emit_trial_update(process_started=started)
    timed_out = False
    # Move STREAM into the cgroup before exec so the sampler stays outside.
    command = [
        "/bin/sh", "-c", 'printf "%s\\n" "$$" > "$1/cgroup.procs" || exit 1; shift; exec "$@"',
        "stream-launch", str(cgroup), "stdbuf", "-oL", str(BINARY),
    ]
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        with subprocess.Popen(command, stdout=output, stderr=errors) as child:
            emit_trial_update(stream_pid=child.pid)
            controller, decisions = start_controller(cgroup)
            if controller is not None:
                emit_trial_update(controller_decisions=str(decisions))
            next_sample = started
            while child.poll() is None:
                left = timeout - (time.monotonic() - started)
                if left <= 0:
                    timed_out = True
                    child.terminate()
                    try:
                        child.wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait()
                    break
                if time.monotonic() >= next_sample:
                    sample = snapshot(cgroup, SAMPLE_FILES)
                    if child.poll() is not None:
                        break
                    emit_trial_update(sample=sample)
                    next_sample = sample["monotonic_seconds"] + SAMPLE_INTERVAL_SECONDS
                try:
                    child.wait(timeout=max(0, min(started + timeout, next_sample) - time.monotonic()))
                except subprocess.TimeoutExpired:
                    pass
            finished = time.monotonic()
            exit_code = child.returncode
            stop_controller(controller)
        after = snapshot(cgroup)
        output.seek(0)
        errors.seek(0)
        stdout = output.read().decode(errors="replace")
        stderr = errors.read().decode(errors="replace")

    actual_threads, kernels = parse_stream(stdout)
    valid = exit_code == 0 and "Solution Validates:" in stdout
    complete = valid and actual_threads == requested_threads and set(kernels) == set(KERNELS)
    oom_killed = (exit_code == -signal.SIGKILL
                  and after["memory.events"].get("oom_kill", 0) > before["memory.events"].get("oom_kill", 0))
    if timed_out:
        status = "timeout"
    elif oom_killed:
        status = "oom-kill"
    elif exit_code == -signal.SIGKILL:
        status = "killed"
    else:
        status = "completed" if complete else "failed"
    emit_trial_update(final={
        "status": status,
        "exit_code": exit_code, "validated": valid, "actual_threads": actual_threads,
        "process_seconds": finished - started, "after": after,
        "kernels": kernels or None, "stream_stdout": stdout, "stream_stderr": stderr,
    })


def read_trial(result):
    record = dict.fromkeys(("before", "after", "cgroup", "cgroup_id", "process_started",
                            "runner_cgroup", "runner_pid", "stream_pid",
                            "process_seconds", "exit_code", "validated", "actual_threads",
                            "kernels", "stream_stdout", "stream_stderr", "controller_decisions"))
    if result is None:
        record.update(status="trace-failed", samples=[])
        return record
    samples = []
    unparsed = []
    final = None
    for line in result.stdout.splitlines():
        try:
            update = json.loads(line)
        except json.JSONDecodeError:
            unparsed.append(line)
            continue
        if "sample" in update:
            samples.append(update["sample"])
        elif "final" in update:
            final = update["final"]
        else:
            record.update(update)
    if final is not None:
        record.update(final)
    else:
        failure = re.search(r"Finished with result:\s+(\S+)", result.stderr)
        statuses = {"timeout": "timeout", "oom-kill": "oom-kill", "signal": "terminated"}
        record["status"] = statuses.get(failure[1] if failure else "", "service-failed")
    record["samples"] = samples
    if unparsed:
        record["unparsed_service_stdout"] = unparsed
    return record


def validate_cgroup(record, high, zswap_mode):
    before = record["before"]
    if before is None:
        return
    stream_pid = record["stream_pid"]
    pids = {pid for sample in record["samples"] for pid in sample["cgroup.procs"]}
    if (before["memory.high"] != high
            or (zswap_mode == "on" and before["memory.zswap.writeback"] != 0)
            or before["cgroup.procs"]
            or record["cgroup"] == record["runner_cgroup"]
            or pids - {stream_pid}
            or (record["status"] in ("completed", "failed") and stream_pid not in pids)):
        record["status"] = "settings-mismatch"


def measure_trial(record):
    before, after, samples = record["before"], record["after"], record["samples"]
    end = after if after is not None else samples[-1] if samples else None
    record["measurement_window"] = "complete" if record["status"] == "completed" else (
        "partial" if end is not None else "unavailable")
    interval = end["monotonic_seconds"] - before["monotonic_seconds"] if before and end else None
    record["psi_observation_seconds"] = interval
    record["memory_psi_percent"] = {
        kind: (end["memory.pressure"][kind]["total"] - before["memory.pressure"][kind]["total"])
              / (interval * 10_000) if interval else None
        for kind in ("some", "full")
    }
    record["swap_pages"] = {
        name: end["memory.stat"][name] - before["memory.stat"][name]
        if before and end and name in before["memory.stat"] and name in end["memory.stat"] else None
        for name in SWAP_COUNTERS
    }

    start = record["process_started"]
    duration = record["process_seconds"]
    if duration is None and start is not None and samples:
        duration = samples[-1]["monotonic_seconds"] - start
    record["process_observed_seconds"] = duration
    average = None
    if before and samples and start is not None and duration:
        sample_end = start + duration
        times = [start] + [sample["monotonic_seconds"] for sample in samples] + [sample_end]
        average = sum(
            sample["memory.current"] * (right - left)
            for sample, left, right in zip([before, *samples], times[:-1], times[1:], strict=True)
        ) / duration
    record["cgroup_memory_bytes"] = {
        "average": average,
        "peak": end["memory.peak"] if end is not None else None,
    }

    zswap_samples = [sample for sample in samples if {"zswapped", "zswap"} <= sample["memory.stat"].keys()]
    peak_swap = max(zswap_samples, key=lambda sample: sample["memory.stat"]["zswapped"], default=None)
    original_bytes = peak_swap["memory.stat"]["zswapped"] if peak_swap else None
    compressed_bytes = peak_swap["memory.stat"]["zswap"] if peak_swap else None
    record["zswap_at_peak_sample"] = {
        "monotonic_seconds": peak_swap["monotonic_seconds"] if peak_swap else None,
        "original_bytes": original_bytes,
        "compressed_bytes": compressed_bytes,
        "estimated_saved_bytes": original_bytes - compressed_bytes if peak_swap else None,
        "original_to_compressed_ratio": original_bytes / compressed_bytes if compressed_bytes else None,
    }
    record["zswap_trace"] = None


def summarize_group(group):
    completed = [record for record in group["trials"] if record["status"] == "completed"]

    def stats(values):
        values = [value for value in values if value is not None]
        return {"median": median(values), "min": min(values), "max": max(values)} if values else None

    return {
        "completed": len(completed),
        "attempted": len(group["trials"]),
        "process_seconds": stats(record["process_seconds"] for record in completed),
        "kernels": {
            name: {key: stats(record["kernels"][name][key] for record in completed)
                   for key in ("best_mb_s", "average_seconds", "minimum_seconds", "maximum_seconds")}
            for name in KERNELS
        },
        "memory_psi_percent": {
            kind: stats(record["memory_psi_percent"][kind] for record in completed)
            for kind in ("some", "full")
        },
        "cgroup_memory_bytes": {
            key: stats(record["cgroup_memory_bytes"][key] for record in completed)
            for key in ("average", "peak")
        },
        "swap_pages": {
            name: stats(record["swap_pages"][name] for record in completed)
            for name in SWAP_COUNTERS
        },
        "zswap_at_peak_sample": {
            key: stats(record["zswap_at_peak_sample"][key] for record in completed)
            for key in ("original_bytes", "compressed_bytes", "estimated_saved_bytes",
                        "original_to_compressed_ratio")
        },
    }


def save(path, data):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as temp:
            temporary = Path(temp.name)
            json.dump(data, temp, indent=2, allow_nan=False)
            temp.write("\n")
            temp.flush()
            os.fsync(temp.fileno())
        temporary.replace(path)
        directory_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def trial_completed(trial):
    return (trial["status"] == "completed" and trial.get("validated") is True
            and (trial["tracer"] == "off" or trial.get("trace_status") in ("matched", "zero_activity")))


def swap_devices(snapshot):
    devices = []
    for line in snapshot.splitlines()[1:]:
        name, device_type, size, _used, priority = line.rsplit(maxsplit=4)
        devices.append((name, device_type, size, priority))
    return sorted(devices)


def load_resume(path, current, args):
    saved = json.loads(path.read_text())
    if not isinstance(saved, dict):
        raise ValueError("Expected a saved STREAM result object.")
    changed = [key for key, value in current.items()
               if key not in ("configurations", "swaps") and saved.get(key) != value]
    if swap_devices(saved["swaps"]) != swap_devices(current["swaps"]):
        changed.append("swap devices")
    if changed:
        raise ValueError(f"Settings differ from the saved run: {', '.join(changed)}.")

    groups = set()
    modes = ("off", "on") if args.tracer == "both" else (args.tracer,)
    slots = {(repeat, mode) for repeat in range(1, args.repeats + 1) for mode in modes}
    for group in saved["configurations"]:
        threads, high = key = (group["threads"], group["memory_high_bytes"])
        if (key in groups or threads not in args.threads or high not in args.limits
                or group["memory_high_mib"] != (None if high == "max" else high / MIB)):
            raise ValueError(f"Unexpected or duplicate saved configuration: {key}.")
        groups.add(key)

        completed = [trial for trial in group["trials"] if trial_completed(trial)]
        complete_slots = {(trial["repeat"], trial["tracer"]) for trial in completed}
        if len(complete_slots) != len(completed) or not complete_slots <= slots:
            raise ValueError(f"Unexpected or duplicate completed trial in configuration {key}.")
        group["trials"] = completed
        if "summary" in group:
            group["summary"] = summarize_group(group)

    return saved


def set_parameter(path, value):
    if path.read_text().strip() == value:
        return
    subprocess.run(["sudo", "tee", str(path)], input=value + "\n", text=True,
                   stdout=subprocess.DEVNULL, check=True)
    if path.read_text().strip() != value:
        raise RuntimeError(f"Could not set {path.name} to {value}")


def parse_limit(value):
    if value == "max":
        return value
    try:
        byte_count = Decimal(value) * MIB
        if (byte_count.is_finite() and byte_count >= MIB
                and byte_count % os.sysconf("SC_PAGE_SIZE") == 0):
            return int(byte_count)
    except DecimalException:
        pass
    raise argparse.ArgumentTypeError("Use max or a MiB value that lands on a page boundary.")


def main():
    parser = argparse.ArgumentParser(description="Run original STREAM under cgroup memory thresholds.")
    parser.add_argument("--threads", required=True, nargs="+", type=int)
    parser.add_argument("--limits", required=True, nargs="+", type=parse_limit, metavar="MIB_OR_MAX")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--iterations", type=int, default=10,
                        help="STREAM's compile-time NTIMES value.")
    parser.add_argument("--timeout", type=int, default=60, help="Whole trial watchdog in seconds.")
    parser.add_argument("--tracer", choices=("off", "on", "both"), default="off",
                        help="Start and collect the zswap tracer for each trial (requires sudo).")
    parser.add_argument("--zswap", choices=("on", "off"), default="on",
                        help="Temporarily disable zswap for a disk-swap control.")
    parser.add_argument("--controller", choices=("swap", "psi", "combined"),
                        help="Run the controller during each trial, starting from the limit.")
    parser.add_argument("--target", type=float, help="Controller slowdown target in percent.")
    parser.add_argument("--calibration", type=Path,
                        help="Controller calibration CSV for STREAM on this machine.")
    parser.add_argument("--ctrl-min", type=float, default=64, help="Controller minimum memory.high, MiB.")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--resume", action="store_true",
                        help="Reuse completed trials with the same settings and retry the remaining slots.")
    args = parser.parse_args()
    if (min(args.threads) < 1 or max(args.threads) > len(os.sched_getaffinity(0))
            or args.repeats < 1 or args.timeout < 1):
        parser.error("Use available thread counts, positive repeats and a positive timeout.")
    if len(set(args.threads)) != len(args.threads) or len(set(args.limits)) != len(args.limits):
        parser.error("List each thread count and memory limit once.")
    if args.iterations < 2:
        parser.error("STREAM needs at least two iterations.")
    if args.zswap == "off" and args.tracer != "off":
        parser.error("The zswap trace requires zswap to be enabled.")
    if args.controller and ("max" in args.limits or args.tracer != "off"):
        parser.error("With --controller, give finite starting limits and no tracer.")
    if (args.target is None) != (args.calibration is None):
        parser.error("--target and --calibration go together.")
    runtime_dir = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    with (runtime_dir / "ring4-stream-benchmark.lock").open("a") as lock:
        try:
            flock(lock, LOCK_EX | LOCK_NB)
        except BlockingIOError:
            parser.error("A STREAM benchmark is already running.")
        run_batch(args, parser)


def run_batch(args, parser):
    path = args.output.resolve()
    if path.exists() and not args.resume:
        parser.error("Output already exists. Use a new file name.")
    path.parent.mkdir(parents=True, exist_ok=True)
    settings = Path("/sys/module/zswap/parameters")
    zswap = {name: (settings / name).read_text().strip()
             for name in ("enabled", "compressor", "max_pool_percent")}
    if zswap["enabled"] != "Y" or zswap["compressor"] != "zstd":
        parser.error("The benchmark requires zswap enabled with Zstd.")
    swaps = Path("/proc/swaps").read_text()
    if len(swaps.splitlines()) < 2:
        parser.error("The benchmark requires active swap.")

    build = [
        "make", "-B", "stream",
        f"STREAM_CPPFLAGS=-DSTREAM_ARRAY_SIZE={ARRAY_SIZE} -DNTIMES={args.iterations}",
    ]
    data = {
        "schema_version": 5,
        "source_sha256": hashlib.sha256(BINARY.with_suffix(".c").read_bytes()).hexdigest(),
        "build_command": build, "kernel_release": os.uname().release,
        "available_cpus": len(os.sched_getaffinity(0)),
        "zswap": {**zswap, "enabled": "Y" if args.zswap == "on" else "N"},
        "swap_readahead_page_cluster": int(Path("/proc/sys/vm/page-cluster").read_text()),
        "swaps": swaps, "array_elements": ARRAY_SIZE,
        "array_bytes": 3 * ARRAY_SIZE * 8, "page_bytes": os.sysconf("SC_PAGE_SIZE"),
        "iterations": args.iterations,
        "thread_counts": args.threads,
        "memory_high_mib": [None if limit == "max" else limit / MIB for limit in args.limits],
        "repetitions": args.repeats, "trial_timeout_seconds": args.timeout,
        "memory_sample_interval_seconds": SAMPLE_INTERVAL_SECONDS,
        "measurement_cgroup": "STREAM child cgroup; Python sampled from its sibling cgroup",
        "tracer": args.tracer, "configurations": [],
        "trace_mode": "per-trial" if args.tracer != "off" else None,
        "controller": None if not args.controller else {
            "policy": args.controller, "target_percent": args.target,
            "calibration": None if args.calibration is None else str(args.calibration.resolve()),
            "min_high_mib": args.ctrl_min, "start": "memory_high_mib",
        },
    }
    if path.exists():
        try:
            data = load_resume(path, data, args)
        except (KeyError, OSError, TypeError, ValueError) as error:
            parser.error(f"Cannot resume {path}: {error}")
        completed = sum(len(group["trials"]) for group in data["configurations"])
        expected = len(args.threads) * len(args.limits) * args.repeats * (2 if args.tracer == "both" else 1)
        print(f"Resuming {path}: {completed}/{expected} completed trials.", flush=True)
        if completed == expected:
            return

    subprocess.run(build, cwd=ROOT, check=True)
    save(path, data)
    print(f"Results: {path}", flush=True)

    def interrupted(_signum, _frame):
        raise KeyboardInterrupt

    if args.zswap == "off" or args.tracer != "off":
        signal.signal(signal.SIGTERM, interrupted)
    try:
        if args.zswap == "off":
            set_parameter(settings / "enabled", "N")
        run_configuration_groups(args, data, path)
    finally:
        if args.zswap == "off":
            set_parameter(settings / "enabled", zswap["enabled"])


def stop_tracer(tracer_process, tracer_unit):
    try:
        if tracer_process.poll() is None:
            subprocess.run(["sudo", "-v"], check=True)
        if tracer_process.poll() is None:
            subprocess.run(
                ["sudo", "-n", "systemctl", "stop", tracer_unit],
                capture_output=True, text=True, check=True, timeout=15,
            )
        _, service_notes = tracer_process.communicate(timeout=10)
        return service_notes
    finally:
        if tracer_process.poll() is None:
            tracer_process.kill()
            tracer_process.communicate()


def run_traced_trial(command, timeout):
    stream_result = None
    with tempfile.TemporaryDirectory(prefix="stream-zswap-") as directory:
        trace_directory = Path(directory)
        trace_log = trace_directory / "trace.json"
        trace_notes = trace_directory / "trace.stderr"
        trace_log.touch()
        trace_notes.touch()
        tracer_unit = f"{trace_directory.name}.service"
        tracer_command = [
            "sudo", "-n", "systemd-run", "--quiet", "--wait", "--collect", f"--unit={tracer_unit}",
            "-p", "Type=exec",
            "-p", "KillSignal=SIGINT",
            "-p", "TimeoutStopSec=10s",
            "-p", f"RuntimeMaxSec={timeout + 45}s",
            "-p", f"StandardOutput=file:{trace_log}",
            "-p", f"StandardError=file:{trace_notes}",
            "bpftrace", "-f", "json", str(TRACER),
        ]
        try:
            subprocess.run(["sudo", "-v"], check=True)
            tracer_process = subprocess.Popen(
                tracer_command,
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
            )
            try:
                attach_deadline = time.monotonic() + 20
                while '"attached_probes"' not in trace_log.read_text():
                    if tracer_process.poll() is not None or time.monotonic() >= attach_deadline:
                        raise RuntimeError("bpftrace did not attach to zswap.")
                    time.sleep(0.1)
                trace_ready_at = time.monotonic()
                stream_result = subprocess.run(command, capture_output=True, text=True, check=False)
                if tracer_process.poll() is not None:
                    raise RuntimeError("bpftrace exited before the STREAM trial finished.")
            finally:
                trace_stopped_at = time.monotonic()
                service_notes = stop_tracer(tracer_process, tracer_unit)
                if service_notes.strip():
                    with trace_notes.open("a") as log:
                        log.write(service_notes)

            window = (trace_ready_at, trace_stopped_at, tracer_process.returncode)
            maps_by_cgroup, capture = read_capture(trace_log, window=window)
            capture.pop("log")
            capture["diagnostics"].extend(trace_notes.read_text().splitlines())
            return stream_result, (maps_by_cgroup, capture), None
        except (OSError, KeyError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
            command_stderr = getattr(error, "stderr", None) or ""
            notes = (str(error), command_stderr.strip(), trace_notes.read_text().strip())
            return stream_result, None, "\n".join(note for note in notes if note)


def collect_trial(command, args, data, memory_high, tracer_mode):
    trace = trace_error = None
    if tracer_mode == "on":
        stream_result, trace, trace_error = run_traced_trial(command, args.timeout)
    else:
        stream_result = subprocess.run(command, capture_output=True, text=True, check=False)

    record = read_trial(stream_result)
    if stream_result is not None and stream_result.returncode and record["status"] == "completed":
        record["status"] = "service-failed"
    validate_cgroup(record, memory_high, args.zswap)
    measure_trial(record)

    if trace is not None:
        maps_by_cgroup, capture = trace
        record["trace_capture"] = capture
        try:
            join_trial(record, maps_by_cgroup, capture, data["page_bytes"])
        except ValueError as error:
            trace_error = str(error)
    if trace_error is not None:
        record.update(status="trace-failed", trace_status="capture_failed", trace_error=trace_error)
    record.update(
        tracer=tracer_mode,
        service_exit_code=None if stream_result is None else stream_result.returncode,
        service_stderr=None if stream_result is None else stream_result.stderr,
    )
    return record


def controller_env(args, path, threads, memory_high, repeat):
    """Environment that makes the trial run the controller (empty without --controller)."""
    if not args.controller:
        return []
    extra = os.environ.get("CTRL_EXTRA", "")
    if args.target is not None:
        extra += f" --target {args.target:g} --calibration {args.calibration.resolve()}"
    decisions = path.with_name(f"{path.stem}-t{threads}-{memory_high / MIB:g}M-r{repeat}.decisions.csv")
    return [f"CTRL_POLICY={args.controller}", f"CTRL_OUTPUT={decisions}",
            f"CTRL_MIN={args.ctrl_min:g}", f"CTRL_ARGS={extra}"]


def run_configuration_groups(args, data, path):
    swap_mode = data["zswap"]["compressor"] if args.zswap == "on" else "disk swap"
    boot_id = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    for threads in args.threads:
        runs_by_limit = {group["memory_high_bytes"]: group for group in data["configurations"]
                         if group["threads"] == threads}
        for memory_high in args.limits:
            if memory_high not in runs_by_limit:
                group = {"threads": threads, "memory_high_mib": None if memory_high == "max" else memory_high / MIB,
                         "memory_high_bytes": memory_high, "trials": []}
                runs_by_limit[memory_high] = group
                data["configurations"].append(group)
        finished_slots = {
            (memory_high, trial["repeat"], trial["tracer"])
            for memory_high, group in runs_by_limit.items()
            for trial in group["trials"] if trial_completed(trial)
        }

        for repeat in range(1, args.repeats + 1):
            first_limit = (repeat - 1) % len(args.limits)
            trace_order = (args.tracer,)
            if args.tracer == "both":
                trace_order = ("off", "on") if repeat % 2 else ("on", "off")
            for memory_high in args.limits[first_limit:] + args.limits[:first_limit]:
                pending_modes = [mode for mode in trace_order if (memory_high, repeat, mode) not in finished_slots]
                if not pending_modes:
                    continue
                trial_command = [
                    "systemd-run", "--user", "--wait", "--pipe",
                    "-p", "Delegate=memory", "-p", "DelegateSubgroup=runner",
                    "-p", f"RuntimeMaxSec={args.timeout + 4}s", "-p", "TimeoutStopSec=2s",
                    "/usr/bin/env", f"OMP_NUM_THREADS={threads}", "OMP_DYNAMIC=FALSE",
                    *controller_env(args, path, threads, memory_high, repeat),
                    sys.executable, "-B", str(Path(__file__).resolve()), "--trial", str(args.timeout), str(threads),
                    str(memory_high), args.zswap,
                ]
                group = runs_by_limit[memory_high]
                limit_label = "max" if memory_high == "max" else f"{memory_high / MIB:g} MiB"
                for tracer_mode in pending_modes:
                    trial_result = collect_trial(trial_command, args, data, memory_high, tracer_mode)
                    trial_result.update(repeat=repeat, boot_id=boot_id)
                    group["trials"].append(trial_result)
                    if args.tracer != "both":
                        group["summary"] = summarize_group(group)
                    save(path, data)
                    trace_status = trial_result.get("trace_status")
                    trace_note = f" | trace: {trace_status}" if trace_status is not None else ""
                    print(
                        f"{swap_mode} | {threads} threads | {limit_label} | trial {repeat} | "
                        f"tracer {tracer_mode} | {trial_result['status']}{trace_note}", flush=True,
                    )
                    if trial_result["status"] in ("service-failed", "settings-mismatch", "trace-failed"):
                        sys.exit(f"Check the saved service diagnostics in {path} before continuing.")
                if memory_high != "max":
                    time.sleep(10)


if __name__ == "__main__":
    if len(sys.argv) == 6 and sys.argv[1] == "--trial":
        trial(int(sys.argv[2]), int(sys.argv[3]), sys.argv[4], sys.argv[5])
    else:
        main()
