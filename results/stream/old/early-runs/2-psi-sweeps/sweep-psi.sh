#!/usr/bin/env bash
set -u -o pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../ring4" || exit 1
if [ "$(nproc)" -lt 8 ]; then
    echo "This sweep needs eight available VM CPUs." >&2
    exit 1
fi

zswap=/sys/module/zswap/parameters
original=$(cat "$zswap/compressor") || exit 1
if [ "$(cat "$zswap/enabled")" != Y ] || ! swapon --noheadings --show=NAME | grep -q .; then
    echo "Enable zswap and make sure swap is active before starting." >&2
    exit 1
fi
test -r /proc/pressure/memory || exit 1
make stream || exit 1
batch=$(mktemp -d "$HOME/Labs/ring4-stream-psi.XXXXXX") || exit 1
printf 'Batch results: %s\n' "$batch"
{
    uname -r
    printf 'Available CPUs: %s\n' "$(nproc)"
    free -m
    swapon --show
    printf 'Starting compressor: %s\n' "$original"
    printf 'Zswap max pool percent: %s\n' "$(cat "$zswap/max_pool_percent")"
} > "$batch/vm.txt"

if ! systemd-run --user --wait --pipe -p MemoryZSwapMax=64M bash -c '
    cg="/sys/fs/cgroup$(cut -d: -f3 /proc/self/cgroup)"
    test "$(cat "$cg/memory.zswap.max")" = 67108864
' > "$batch/budget-check.txt" 2>&1; then
    cat "$batch/budget-check.txt" >&2
    echo "Could not verify the 64 MiB zswap budget." >&2
    exit 1
fi

sudo -v || exit 1
restore_compressor() {
    if ! printf '%s\n' "$original" | sudo tee "$zswap/compressor" >/dev/null ||
        [ "$(cat "$zswap/compressor")" != "$original" ]; then
        printf 'Could not restore the compressor. Its starting value was %s.\n' "$original" >&2
        return 1
    fi
    printf 'Restored zswap compressor to %s\n' "$original"
}
trap restore_compressor EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

thresholds=(500 510 512 516 517 518 519 520 524 540)
total=$((3 * 3 * 4 * ${#thresholds[@]}))
count=0
for repeat in 1 2 3; do
    case "$repeat" in
        1) compressors=(zstd lz4 lzo) ;;
        2) compressors=(lz4 lzo zstd) ;;
        3) compressors=(lzo zstd lz4) ;;
    esac
    for compressor in "${compressors[@]}"; do
        printf '%s\n' "$compressor" | sudo tee "$zswap/compressor" >/dev/null || exit 1
        [ "$(cat "$zswap/compressor")" = "$compressor" ] || exit 1
        for high in "${thresholds[@]}"; do
            for threads in 1 2 4 8; do
                trial="$batch/$compressor-t$threads-m$high-r$repeat"
                mkdir "$trial" || exit 1
                systemd-run --user --wait --pipe --working-directory="$PWD" \
                    -p "MemoryHigh=${high}M" -p MemoryZSwapMax=64M \
                    -p RuntimeMaxSec=15s -p TimeoutStopSec=2s \
                    /usr/bin/env STREAM_RESULTS_ROOT="$trial" STREAM_MIB=512 \
                    STREAM_THREADS="$threads" STREAM_REPEATS=1 STREAM_WARMUP=0 \
                    STREAM_ITERATIONS=1 STREAM_READY_TIMEOUT=13 \
                    "$PWD/workloads/stream/run.sh" baseline > "$trial/terminal.log" 2>&1
                status=$?
                printf '%s\n' "$status" > "$trial/exit-status.txt"
                count=$((count + 1))
                printf '%3d/%d | %s | %s threads | %s MiB | repeat %s | exit %s\n' \
                    "$count" "$total" "$compressor" "$threads" "$high" "$repeat" "$status"
                if [ "$high" -le 517 ]; then sleep 15; fi
            done
        done
    done
done

python3 - "$batch" "${thresholds[@]}" <<'PY'
import csv
import json
import re
import sys
from pathlib import Path
from statistics import median

batch = Path(sys.argv[1])
thresholds = [int(value) for value in sys.argv[2:]]
rows = []

def psi_percent(first, last):
    try:
        elapsed = last["monotonic_seconds"] - first["monotonic_seconds"]
        totals = [int(re.search(r"^some .*\btotal=(\d+)", s["memory.pressure"], re.M)[1])
                  for s in (first, last)]
        return 100 * (totals[1] - totals[0]) / (elapsed * 1_000_000)
    except (TypeError, KeyError, ZeroDivisionError):
        return None

for trial in sorted(batch.iterdir()):
    match = re.fullmatch(r"(zstd|lz4|lzo)-t(\d+)-m(\d+)-r(\d+)", trial.name)
    if match is None:
        continue
    compressor, threads, high, repeat = match.groups()
    threads, high, repeat = int(threads), int(high), int(repeat)
    log = (trial / "terminal.log").read_text(errors="replace")
    exit_file = trial / "exit-status.txt"
    exit_status = exit_file.read_text().strip() if exit_file.exists() else ""
    result = next(trial.rglob("stream.json"), None)
    psi = throughput = None
    window = ""
    status = "timeout" if "Finished with result: timeout" in log else "failed"
    if result and result.stat().st_size and exit_status == "0":
        data = json.loads(result.read_text())
        meta = json.loads(result.with_name("metadata.json").read_text())
        first, last = (meta[k]["stream"] for k in ("before", "after"))
        if (data["threads"] == threads
                and first["memory.high"] == str(high * 2**20)
                and first["memory.zswap.max"] == str(64 * 2**20)):
            status = "completed"
            psi = psi_percent(first, last)
            throughput = data["throughput_mib_s"]
            window = "before-after"
        else:
            status = "settings-mismatch"
    elif result:
        sample_file = result.with_name("memory-samples.jsonl")
        samples = []
        if sample_file.exists():
            for line in sample_file.read_text().splitlines():
                try:
                    samples.append(json.loads(line)["stream"])
                except (ValueError, KeyError):
                    pass
        if len(samples) > 1:
            psi = psi_percent(samples[0], samples[-1])
            window = "partial"
    rows.append([compressor, threads, high, repeat, status, window, psi, throughput])

with (batch / "trials.csv").open("w", newline="") as out:
    writer = csv.writer(out)
    writer.writerow(["compressor", "threads", "memory_high_mib", "repeat", "status",
                     "psi_window", "psi_some_pct", "throughput_mib_s"])
    writer.writerows(rows)

with (batch / "summary.csv").open("w", newline="") as out:
    writer = csv.writer(out)
    writer.writerow(["compressor", "threads", "memory_high_mib", "completed", "timeouts",
                     "trials_with_complete_psi", "median_psi_some_pct"])
    for compressor in ("zstd", "lz4", "lzo"):
        for threads in (1, 2, 4, 8):
            for high in thresholds:
                group = [r for r in rows if r[:3] == [compressor, threads, high]]
                psi = [r[6] for r in group if r[4] == "completed" and r[6] is not None]
                writer.writerow([compressor, threads, high,
                                 sum(r[4] == "completed" for r in group),
                                 sum(r[4] == "timeout" for r in group),
                                 len(psi), median(psi) if psi else ""])
print(f"Saved {len(rows)} trial records to {batch / 'trials.csv'}")
PY
status=$?
printf 'Batch results: %s\n' "$batch"
exit "$status"
