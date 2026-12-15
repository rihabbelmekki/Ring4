#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
mode=${1:-smoke}
case "$mode" in
  smoke|baseline|pressure|all) ;;
  *) echo "Usage: $0 [smoke|baseline|pressure|all]" >&2; exit 2 ;;
esac

launcher=${STREAM_VM_LAUNCHER:-}
if [[ $mode == pressure || $mode == all ]]; then
  if [[ -z $launcher || ! -x $launcher ]]; then
    echo 'Set STREAM_VM_LAUNCHER to your team’s executable VM launcher.' >&2
    echo 'See the launcher instructions in the root README.md.' >&2
    exit 2
  fi
fi

# The saved zswap experiments use the Ring4 variant and its JSON output.
make stream-variant
results=$(mktemp -d "${STREAM_RESULTS_ROOT:-${TMPDIR:-/tmp}}/ring4-stream.XXXXXX")
printf 'Results: %s\n' "$results"
export STREAM_RUN_DIRECTORY=$results
benchmark=$PWD/workloads/stream/stream-variant

python3 - "$mode" "$benchmark" "$launcher" <<'PY'
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

mode, benchmark, launcher = sys.argv[1:]
results = Path(os.environ["STREAM_RUN_DIRECTORY"])
cgroup_root = Path("/sys/fs/cgroup")


def snapshot(cgroup):
    reading = {"monotonic_seconds": time.monotonic()}
    for name in ("memory.current", "memory.stat", "memory.pressure",
                 "memory.max", "memory.high", "memory.swap.current",
                 "memory.swap.max", "memory.zswap.current", "memory.zswap.max"):
        try:
            reading[name] = (cgroup / name).read_text().strip()
        except OSError as error:
            reading[name] = {"error": str(error)}
    return reading


def trial(label, case, args, expected_threads=None):
    directory = results / label
    directory.mkdir()
    command = [benchmark, *args, "--wait"]
    if case is not None and launcher:
        command = [launcher, case, str(directory), *command]
    data_path = directory / "stream.json"
    tracer = None
    trace_log = None
    metadata = {"command": command, "case": case}
    try:
        with data_path.open("w") as output, (directory / "stream.stderr").open("w") as errors:
            with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=output,
                                  stderr=errors, start_new_session=True) as child:
                try:
                    deadline = time.monotonic() + float(os.getenv("STREAM_READY_TIMEOUT", "300"))
                    while True:
                        log = (directory / "stream.stderr").read_bytes()
                        line, separator, _ = log.partition(b"\n")
                        if separator:
                            if line != b"READY":
                                raise RuntimeError("expected READY as the first stderr line")
                            break
                        if child.poll() is not None or time.monotonic() >= deadline:
                            raise RuntimeError("STREAM failed to reach READY; see stream.stderr")
                        time.sleep(0.02)
                    cg_file = directory / "cgroup.path"
                    if case is not None and launcher:
                        cgroup = Path(cg_file.read_text().strip())
                        if not cgroup.is_absolute() or not cgroup.is_dir():
                            raise RuntimeError("launcher must report an existing absolute cgroup path")
                    else:
                        relative = next(line[3:].strip() for line in
                                        Path(f"/proc/{child.pid}/cgroup").read_text().splitlines()
                                        if line.startswith("0::"))
                        cgroup = cgroup_root / relative.lstrip("/")
                    metadata.update(cgroup=str(cgroup))
                    try:
                        metadata["cgroup_id"] = cgroup.stat().st_ino
                    except OSError:
                        pass
                    if case is not None and os.getenv("STREAM_TRACE") == "1":
                        trace_log = (directory / "zswap-trace.txt").open("w")
                        tracer = subprocess.Popen(
                            ["bpftrace", "-B", "line", "tracer/bpftrace/zswaplat.bt"],
                            stdout=trace_log, stderr=subprocess.STDOUT,
                        )
                        deadline = time.monotonic() + 30
                        while "Attaching " not in (directory / "zswap-trace.txt").read_text():
                            if tracer.poll() is not None or time.monotonic() >= deadline:
                                raise RuntimeError("tracer attachment failed; see zswap-trace.txt")
                            time.sleep(0.1)
                    if case is None:
                        time.sleep(0.1)
                        if child.poll() is not None or data_path.stat().st_size:
                            raise RuntimeError("STREAM did not stay at the gate")
                    groups = {"stream": cgroup}
                    additional_groups = directory / "cgroups.json"
                    if additional_groups.exists():
                        for name, path in json.loads(additional_groups.read_text()).items():
                            if name == "stream" or not Path(path).is_absolute():
                                raise RuntimeError("invalid additional cgroup in cgroups.json")
                            groups[name] = Path(path)

                    def readings():
                        return {name: snapshot(path) for name, path in groups.items()}

                    metadata["before"] = readings()
                    child.stdin.write(b"\n")
                    child.stdin.flush()
                    with (directory / "memory-samples.jsonl").open("w") as samples:
                        while child.poll() is None:
                            samples.write(json.dumps(readings()) + "\n")
                            try:
                                child.wait(timeout=0.1)
                            except subprocess.TimeoutExpired:
                                pass
                    metadata["after"] = readings()
                    if child.returncode:
                        raise RuntimeError(f"STREAM exited with status {child.returncode}")
                finally:
                    if child.poll() is None:
                        os.killpg(child.pid, signal.SIGTERM)
                        try:
                            child.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            os.killpg(child.pid, signal.SIGKILL)
                            child.wait()
        data = json.loads(data_path.read_text())
        if expected_threads is not None:
            assert data["threads"] == expected_threads
            assert data["iterations"] == 3 and data["warmup_iterations"] == 1
            assert data["logical_bytes"] == 10 * (data["working_set_bytes"] // 3) * 3
            assert all(len(item["iteration_seconds"]) == 3
                       for item in data["kernels"].values())
        print(f"{label}: {data['throughput_mib_s']:,.1f} MiB/s", flush=True)
    finally:
        if tracer is not None and tracer.poll() is None:
            tracer.send_signal(signal.SIGINT)
            try:
                tracer.wait(timeout=10)
            except subprocess.TimeoutExpired:
                tracer.kill()
                tracer.wait()
        if trace_log is not None:
            trace_log.close()
        (directory / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")


if mode in ("smoke", "all"):
    for threads in (1, 2):
        trial(f"smoke-{threads}", None,
              ["--mib", "4", "--threads", str(threads), "--iterations", "3",
               "--warmup", "1"], expected_threads=threads)

if mode != "smoke":
    args = [item for option, variable, default in (
        ("--mib", "STREAM_MIB", "512"),
        ("--threads", "STREAM_THREADS", "2"),
        ("--iterations", "STREAM_ITERATIONS", "30"),
        ("--warmup", "STREAM_WARMUP", "3"),
    ) for item in (option, os.getenv(variable, default))]
    cases = ["solo-baseline"]
    if mode in ("pressure", "all"):
        cases += ["solo-mild", "solo-strong", "colocated-mild", "colocated-strong"]
    repeats = int(os.getenv("STREAM_REPEATS", "3"))
    if repeats < 1:
        raise ValueError("STREAM_REPEATS must be positive")
    for case in cases:
        for number in range(1, repeats + 1):
            trial(f"{case}-{number}", case, args)

print(f"Saved results to {results}")
PY
