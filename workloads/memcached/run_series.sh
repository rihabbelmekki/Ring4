#!/bin/bash
# run_series.sh - run memcached with each memory limit several times, then print
# a summary of the runs. Each run is a call to run_memcached.sh and is saved in
# runs/memcached/ as usual. With TRACE=1 (the default) it needs sudo.
#
# Settings, for example: THREADS=2 run_series.sh
#   THREADS     memcached server threads (default 1)
#   LIMITS      memory.high values, "none" for no limit (default "none 894M
#               695M 497M": 90%, 70% and 50% of the 993.4 MiB footprint of one
#               server thread without a limit, the same for every thread count)
#   REPEATS     how many times each limit runs (default 3)
#   TRACE       1 to run the tracer (default 1)
# The other settings of run_memcached.sh can be set the same way. The defaults
# below are the ones chosen for the report, for a VM with 12 CPUs: memcached
# on CPUs 2-5 for every thread count, the client on CPUs 6-11, and CPUs 0-1
# left for the system and the tracer. With 8 server threads, two threads share
# each of memcached's CPUs.

export DATA_MB=${DATA_MB:-720}
export ITEM_MB=${ITEM_MB:-2048}
export MODE=${MODE:-medium}
export THREADS=${THREADS:-1}
export SERVER_CPUS=${SERVER_CPUS:-2,3,4,5}
export CLIENT_THREADS=${CLIENT_THREADS:-16}
export CLIENT_CPUS=${CLIENT_CPUS:-6-11}
export WARMUP=${WARMUP:-1}
export DURATION=${DURATION:-60}
export TRACE=${TRACE:-1}
LIMITS=(${LIMITS:-none 894M 695M 497M})
REPEATS=${REPEATS:-3}

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
SAVED=()

keep_sudo() {
    while sleep 60; do
        sudo -n -v
    done
}

cleanup() {
    [ -n "$KEEPER" ] && kill "$KEEPER" 2> /dev/null
}
trap cleanup EXIT

make -s -C "$ROOT" workloads/memcached/memcached_client || exit 1
[ "$(nproc)" -ge 12 ] || echo "warning: $(nproc) CPUs, the default CPU layout needs 12"
if [ "$TRACE" = 1 ]; then
    sudo -v || exit 1
    keep_sudo &
    KEEPER=$!
fi

# Each repeat starts the list of limits at a different place, so that a slow
# drift of the machine does not always hit the same limit.
for repeat in $(seq "$REPEATS"); do
    for i in $(seq 0 $((${#LIMITS[@]} - 1))); do
        limit=${LIMITS[$(((i + repeat - 1) % ${#LIMITS[@]}))]}
        echo "##### $(date +%T) repeat $repeat of $REPEATS, limit $limit, $THREADS server threads"
        out=$(mktemp)
        if [ "$limit" = none ]; then
            LIMIT=infinity bash "$ROOT/workloads/memcached/run_memcached.sh" > "$out" 2>&1
        else
            LIMIT=$limit bash "$ROOT/workloads/memcached/run_memcached.sh" > "$out" 2>&1
        fi
        status=$?
        grep -E '^(stored|warm-up|[0-9]+ requests|zswp[a-z]+: kernel|== saved)|rror|did not' "$out"
        saved=$(sed -n 's/^== saved: //p' "$out")
        [ -n "$saved" ] && SAVED+=("$saved")
        [ "$status" = 0 ] || { echo "this run failed (exit code $status):"; tail -5 "$out"; }
        rm -f "$out"
    done
done

echo
python3 "$ROOT/workloads/memcached/summary.py" "${SAVED[@]}"
