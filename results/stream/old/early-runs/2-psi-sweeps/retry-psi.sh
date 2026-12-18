#!/usr/bin/env bash
# Copy the whole block into Bash on the project VM after the sweep has finished.
# Keep memcached, PageRank, and the tracer off.
(
cd ~/Labs/project/ring4 || exit 1
[ "$(nproc)" -eq 8 ] || { echo "Expected the same eight-CPU VM."; exit 1; }
[ "$(cat /sys/module/zswap/parameters/enabled)" = Y ] || { echo "Zswap is off."; exit 1; }
[ "$(cat /sys/module/zswap/parameters/compressor)" = zstd ] || { echo "Expected Zstd."; exit 1; }
swapon --noheadings --show=NAME | grep -q . || { echo "Swap is off."; exit 1; }

batch=$(mktemp -d "$HOME/Labs/ring4-stream-psi-retry.XXXXXX") || exit 1
printf 'Batch results: %s\n' "$batch"

for repeat in 1 2 3; do
  for high in 500 510 512 516 517; do
    trial="$batch/zstd-t1-m$high-r$repeat"
    mkdir "$trial" || exit 1
    systemd-run --user --wait --pipe --working-directory="$PWD" \
      -p "MemoryHigh=${high}M" -p MemoryZSwapMax=64M \
      -p RuntimeMaxSec=15s -p TimeoutStopSec=2s \
      /usr/bin/env STREAM_RESULTS_ROOT="$trial" STREAM_MIB=512 \
      STREAM_THREADS=1 STREAM_REPEATS=1 STREAM_WARMUP=0 \
      STREAM_ITERATIONS=1 STREAM_READY_TIMEOUT=13 \
      "$PWD/workloads/stream/run.sh" baseline > "$trial/terminal.log" 2>&1
    status=$?
    printf '%s\n' "$status" > "$trial/exit-status.txt"
    printf '%s MiB | repeat %s | exit %s\n' "$high" "$repeat" "$status"
    grep -E 'solo-baseline-1:|Finished with result:' "$trial/terminal.log" || true
    sleep 15
  done
done

printf 'Batch results: %s\n' "$batch"
)
