#!/usr/bin/env python3

import argparse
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

ROOT = Path(__file__).resolve().parents[2]
BINARY = ROOT / "workloads/stream/stream"
ARRAY_SIZE = 22_369_621
KERNELS = ("Copy", "Scale", "Add", "Triad")
MIB = 2**20
SAMPLE_INTERVAL_SECONDS = 0.05
ZSWAP_BUDGET_MIB = 64
SWAP_COUNTERS = ("zswpin", "zswpout", "zswpwb", "pswpin", "pswpout")
METER_FILES = (
    "memory.current", "memory.peak", "memory.high", "memory.zswap.max",
    "memory.swap.current", "memory.events", "memory.pressure", "memory.stat",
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


def emit_trial_update(**fields):
    print(json.dumps(fields, allow_nan=False), flush=True)


def trial(timeout, requested_threads, memory_high):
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
        (cgroup / "memory.zswap.max").write_text(f"{ZSWAP_BUDGET_MIB * MIB}\n")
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
    # The child moves itself before exec. Python stays in the sibling cgroup.
    command = [
        "/bin/sh", "-c", 'printf "%s\\n" "$$" > "$1/cgroup.procs" || exit 1; shift; exec "$@"',
        "stream-launch", str(cgroup), "stdbuf", "-oL", str(BINARY),
    ]
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        with subprocess.Popen(command, stdout=output, stderr=errors) as child:
            emit_trial_update(stream_pid=child.pid)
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
                            "kernels", "stream_stdout", "stream_stderr"))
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


def validate_cgroup(record, high, zswap_budget):
    before = record["before"]
    if before is None:
        return
    stream_pid = record["stream_pid"]
    pids = {pid for sample in record["samples"] for pid in sample["cgroup.procs"]}
    if (before["memory.high"] != high or before["memory.zswap.max"] != zswap_budget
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

    # Hold each sample until the next one. The final, post-exit reading is for
    # counters and the peak only, since the workload's memory may be gone.
    start = record["process_started"]
    duration = record["process_seconds"]
    if duration is None and start is not None and samples:
        duration = samples[-1]["monotonic_seconds"] - start
    record["process_observed_seconds"] = duration
    average = None
    if samples and duration:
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

    resident = [sample for sample in samples if {"zswapped", "zswap"} <= sample["memory.stat"].keys()]
    peak = max(resident, key=lambda sample: sample["memory.stat"]["zswapped"], default=None)
    original = peak["memory.stat"]["zswapped"] if peak else None
    compressed = peak["memory.stat"]["zswap"] if peak else None
    record["zswap_at_peak_sample"] = {
        "monotonic_seconds": peak["monotonic_seconds"] if peak else None,
        "original_bytes": original,
        "compressed_bytes": compressed,
        "estimated_saved_bytes": original - compressed if peak else None,
        "original_to_compressed_ratio": original / compressed if compressed else None,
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
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as temp:
        json.dump(data, temp, indent=2, allow_nan=False)
        temp.write("\n")
        temporary = Path(temp.name)
    temporary.replace(path)


def set_parameter(path, value):
    if path.read_text().strip() == value:
        return
    subprocess.run(["sudo", "tee", str(path)], input=value + "\n", text=True,
                   stdout=subprocess.DEVNULL, check=True)
    if path.read_text().strip() != value:
        raise RuntimeError(f"Could not set {path.name} to {value}")


def reused_groups(path, current):
    if path is None:
        return {}
    base = json.loads(path.read_text())
    keys = ("schema_version", "source_sha256", "kernel_release", "available_cpus", "array_elements",
            "iterations", "zswap_budget_bytes", "trial_timeout_seconds", "tracer")
    if any(base.get(key) != current[key] for key in keys) or base["zswap"] != current["zswap"]:
        raise ValueError(f"{path} settings do not match this sweep")
    return {(g.get("compressor", base["zswap"]["compressor"]), g["threads"], g["memory_high_mib"]): g
            for g in base["configurations"]}


def main():
    parser = argparse.ArgumentParser(description="Run original STREAM under cgroup memory thresholds.")
    parser.add_argument("--threads", required=True, nargs="+", type=int)
    parser.add_argument("--limits", required=True, nargs="+", metavar="MIB_OR_MAX")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--iterations", type=int, default=10,
                        help="STREAM's compile-time NTIMES value.")
    parser.add_argument("--timeout", type=int, default=60)
    parser.add_argument("--tracer", choices=("off", "on"), default="off",
                        help="Record whether an externally started tracer is running.")
    parser.add_argument("--zswap", choices=("on", "off"), default="on",
                        help="Temporarily disable zswap for a disk-swap control.")
    parser.add_argument("--compressors", nargs="+", choices=("zstd", "lz4", "lzo"),
                        help="Temporarily switch compressors for the sweep.")
    parser.add_argument("--reuse", type=Path, help="Reuse matching groups from an existing batch.")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if (min(args.threads) < 1 or max(args.threads) > len(os.sched_getaffinity(0))
            or args.repeats < 1 or args.timeout < 1):
        parser.error("Use available thread counts, positive repeats and a positive timeout.")
    if args.iterations < 2:
        parser.error("STREAM needs at least two iterations.")
    if any(limit != "max" and (not limit.isdecimal() or int(limit) < 1) for limit in args.limits):
        parser.error("Each limit must be a positive integer in MiB or max.")
    if args.zswap == "off" and (args.compressors or args.reuse):
        parser.error("Run the zswap-off control separately from the compressor sweep.")
    if args.zswap == "off" and args.tracer == "on":
        parser.error("The zswap trace requires zswap to be enabled.")
    if args.reuse and not args.compressors:
        parser.error("--reuse is for the compressor sweep.")
    if args.output.exists():
        parser.error("Output already exists. Use a new file name.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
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
    subprocess.run(build, cwd=ROOT, check=True)
    data = {
        "schema_version": 3,
        "source_sha256": hashlib.sha256(BINARY.with_suffix(".c").read_bytes()).hexdigest(),
        "build_command": build, "kernel_release": os.uname().release,
        "available_cpus": len(os.sched_getaffinity(0)),
        "zswap": {**zswap, "enabled": "Y" if args.zswap == "on" else "N"},
        "compressors": args.compressors or ["zstd"], "swaps": swaps, "array_elements": ARRAY_SIZE,
        "array_bytes": 3 * ARRAY_SIZE * 8, "page_bytes": os.sysconf("SC_PAGE_SIZE"),
        "iterations": args.iterations, "zswap_budget_bytes": ZSWAP_BUDGET_MIB * MIB,
        "thread_counts": args.threads, "memory_high_mib": [None if l == "max" else int(l) for l in args.limits],
        "repetitions": args.repeats, "trial_timeout_seconds": args.timeout,
        "memory_sample_interval_seconds": SAMPLE_INTERVAL_SECONDS,
        "measurement_cgroup": "STREAM child cgroup; Python sampled from its sibling cgroup",
        "tracer": args.tracer, "configurations": [],
    }
    path = args.output.resolve()
    try:
        reuse = reused_groups(args.reuse, data)
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    save(path, data)
    print(f"Results: {path}", flush=True)
    def interrupted(_signum, _frame):
        raise KeyboardInterrupt

    if args.compressors or args.zswap == "off":
        signal.signal(signal.SIGTERM, interrupted)
    try:
        if args.zswap == "off":
            set_parameter(settings / "enabled", "N")
        for compressor in data["compressors"]:
            if args.compressors:
                set_parameter(settings / "compressor", compressor)
            run_configuration_groups(args, compressor, data, path, reuse)
    finally:
        if args.compressors:
            set_parameter(settings / "compressor", zswap["compressor"])
        if args.zswap == "off":
            set_parameter(settings / "enabled", zswap["enabled"])


def run_configuration_groups(args, compressor, data, path, reuse):
    for threads in args.threads:
        for limit in args.limits:
            memory_high = None if limit == "max" else int(limit)
            high = "max" if memory_high is None else memory_high * MIB
            existing = reuse.get((compressor, threads, memory_high))
            if existing and len(existing["trials"]) == args.repeats and all(
                    record["status"] in ("completed", "timeout") for record in existing["trials"]):
                data["configurations"].append({**existing, "compressor": compressor,
                                                "reused_from": str(args.reuse)})
                save(path, data)
                print(f"{compressor} | {threads} threads | {limit} MiB | reused", flush=True)
                continue
            group = {"compressor": compressor, "threads": threads,
                     "memory_high_mib": memory_high, "trials": []}
            data["configurations"].append(group)
            for repeat in range(1, args.repeats + 1):
                command = [
                    "systemd-run", "--user", "--wait", "--pipe",
                    "-p", "Delegate=memory", "-p", "DelegateSubgroup=runner",
                    "-p", f"RuntimeMaxSec={args.timeout + 4}s", "-p", "TimeoutStopSec=2s",
                    "/usr/bin/env", f"OMP_NUM_THREADS={threads}", "OMP_DYNAMIC=FALSE",
                    sys.executable, str(Path(__file__).resolve()), "--trial", str(args.timeout), str(threads),
                    str(high),
                ]
                result = subprocess.run(command, capture_output=True, text=True, check=False)
                record = read_trial(result)
                if result.returncode and record["status"] == "completed":
                    record["status"] = "service-failed"
                validate_cgroup(record, high, data["zswap_budget_bytes"])
                measure_trial(record)
                record.update(repeat=repeat, service_exit_code=result.returncode,
                              service_stderr=result.stderr)
                group["trials"].append(record)
                group["summary"] = summarize_group(group)
                save(path, data)
                print(f"{compressor} | {threads} threads | {limit} MiB | trial {repeat} | {record['status']}", flush=True)
                if record["status"] in ("service-failed", "settings-mismatch"):
                    sys.exit(f"Check the saved service diagnostics in {path} before continuing.")
                if limit != "max":
                    time.sleep(10)


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--trial":
        trial(int(sys.argv[2]), int(sys.argv[3]), sys.argv[4])
    else:
        main()
