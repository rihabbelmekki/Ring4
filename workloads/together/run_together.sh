#!/bin/bash
# run_together.sh - run memcached, STREAM and PageRank at the same time, each in
# its own cgroup with its own memory.high, and measure the three during
# memcached's measurement. One run per call, saved in runs/together/.
#
# STREAM and PageRank run as loops (STREAM with many rounds, PageRank with many
# trials) that start before memcached and are stopped after it. memcached runs
# through run_memcached.sh as usual: fill, warm-up, then DURATION seconds.
# For each application the run gives its speed (requests/s, STREAM rounds/s,
# PageRank trials/s), PSI, pages read back from zswap and memory.
#
# Settings, for example: STREAM_LIMIT=508M run_together.sh
#   APPS             applications to run (default "memcached stream pagerank").
#                    One name runs it alone in the same way, for the baseline.
#   MEMCACHED_LIMIT STREAM_LIMIT PAGERANK_LIMIT
#                    memory.high of each one (default infinity: no limit)
#   TOTAL_LIMIT      if set, the cgroups are put in one parent cgroup
#                    (together.slice) with this memory.high, for example 1856M.
#                    It is one limit for the sum of the applications; the
#                    kernel chooses whose pages it compresses.
#   DURATION         seconds of measurement (default 60)
#   TRACE            1: run the zswap tracer during the measurement, with sudo
#                    (default 0; only when memcached is in APPS)
#   SERVER_CPUS CLIENT_CPUS STREAM_CPUS PAGERANK_CPUS
#                    CPUs of memcached, its client, STREAM and PageRank. The
#                    defaults are for 12 CPUs: 2,3 / 4-9 / 10 / 11, with CPUs
#                    0-1 left for the system and the tracer.
#   GRAPH            PageRank's graph (default graphs/kron22.sg)
# memcached has 1 server thread and 16 client threads; STREAM and PageRank have
# 1 thread each.
export LC_ALL=C
APPS=${APPS:-memcached stream pagerank}
MEMCACHED_LIMIT=${MEMCACHED_LIMIT:-infinity}
STREAM_LIMIT=${STREAM_LIMIT:-infinity}
PAGERANK_LIMIT=${PAGERANK_LIMIT:-infinity}
TOTAL_LIMIT=${TOTAL_LIMIT:-}
SLICE=${TOTAL_LIMIT:+together.slice}
DURATION=${DURATION:-60}
TRACE=${TRACE:-0}
SERVER_CPUS=${SERVER_CPUS:-2,3}
CLIENT_CPUS=${CLIENT_CPUS:-4-9}
STREAM_CPUS=${STREAM_CPUS:-10}
PAGERANK_CPUS=${PAGERANK_CPUS:-11}

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
GRAPH=${GRAPH:-$ROOT/graphs/kron22.sg}
STREAM_LOOP=$ROOT/workloads/together/stream_loop
PR=$ROOT/workloads/pagerank/gapbs/pr
NO_THP=$ROOT/workloads/pagerank/pr_no_thp
OUTPUT=$ROOT/runs/together/$(date +%Y-%m-%d_%H%M%S).json
WORK=$(mktemp -d)
SAMPLERS=()

has() {
    [[ " $APPS " == *" $1 "* ]]
}

# stamp: put the time in front of each line, to count the lines of a period later
stamp() {
    local line
    while IFS= read -r line; do
        echo "$EPOCHREALTIME $line"
    done
}

# sample CGROUP NAME: write the cgroup's counters to $WORK/NAME.samples once per
# second: time, memory.current, PSI some and full totals, zswpin, zswpout.
sample() {
    local cg=$1
    while [ -f "$cg/memory.stat" ]; do
        echo "$EPOCHREALTIME $(cat "$cg/memory.current")" \
            "$(awk -F= '/^some/ { s = $NF } /^full/ { f = $NF } END { print s, f }' "$cg/memory.pressure")" \
            "$(awk '$1 == "zswpin" { i = $2 } $1 == "zswpout" { o = $2 } END { print i, o }' "$cg/memory.stat")"
        sleep 1
    done > "$WORK/$2.samples" 2> /dev/null &
    SAMPLERS+=($!)
}

# start_loop NAME LIMIT CPUS COMMAND...: run the command in its own cgroup.
# Its lines go to $WORK/NAME.txt, and its counters to $WORK/NAME.samples.
start_loop() {
    local name=$1 limit=$2 cpus=$3 unit=together-$1-$$.service cg i
    shift 3
    systemd-run --user --quiet --collect --pipe --wait --unit="$unit" ${SLICE:+--slice="$SLICE"} \
        -p MemoryHigh="$limit" -p MemoryZSwapWriteback=no \
        --setenv=OMP_NUM_THREADS=1 --setenv=OMP_DYNAMIC=FALSE \
        taskset -c "$cpus" "$@" 2>&1 | stamp > "$WORK/$name.txt" &
    for i in $(seq 100); do
        cg=/sys/fs/cgroup$(systemctl --user show -P ControlGroup "$unit" 2> /dev/null)
        [ -f "$cg/memory.stat" ] && break
        sleep 0.1
    done
    [ -f "$cg/memory.stat" ] || { echo "$name did not start"; return 1; }
    echo "$cg" > "$WORK/$name.cgroup"
    stat -c %i "$cg" > "$WORK/$name.cgroup_id"
    cat "$cg/memory.high" > "$WORK/$name.memory.high"
    sample "$cg" "$name"
    echo "== $name: $cg, memory.high $(cat "$WORK/$name.memory.high"), CPUs $cpus"
}

# wait_for NAME TEXT: wait until the loop has printed a line with TEXT
wait_for() {
    local i
    for i in $(seq 900); do
        grep -q "$2" "$WORK/$1.txt" && return 0
        sleep 1
    done
    echo "$1 printed no \"$2\" line in 900 s:"
    tail -5 "$WORK/$1.txt"
    return 1
}

cleanup() {
    local app
    if [ -n "$SLICE" ]; then
        systemctl --user set-property --runtime "$SLICE" MemoryHigh=infinity 2> /dev/null
    fi
    for app in stream pagerank; do
        if [ -f "$WORK/$app.cgroup" ]; then
            cat "$(cat "$WORK/$app.cgroup")/memory.peak" > "$WORK/$app.memory.peak" 2> /dev/null
        fi
        systemctl --user stop "together-$app-$$.service" 2> /dev/null
    done
    [ ${#SAMPLERS[@]} -gt 0 ] && kill "${SAMPLERS[@]}" 2> /dev/null
    wait 2> /dev/null
}
trap 'cleanup; rm -rf "$WORK"' EXIT

echo "== applications: $APPS, $DURATION s, vm.page-cluster $(cat /proc/sys/vm/page-cluster)"
if has memcached && [ "$TRACE" = 1 ]; then
    sudo -v || exit 1
fi

if [ -n "$SLICE" ]; then
    systemctl --user set-property --runtime "$SLICE" MemoryHigh="$TOTAL_LIMIT" || exit 1
    systemctl --user start "$SLICE" || exit 1
    cg=/sys/fs/cgroup$(systemctl --user show -P ControlGroup "$SLICE")
    cat "$cg/memory.high" > "$WORK/total.memory.high"
    sample "$cg" total
    echo "== total: $cg, memory.high $(cat "$WORK/total.memory.high")"
fi

if has stream; then
    # The same STREAM as its own runs (512 MiB of arrays), with 50,000 rounds
    # and one line per round.
    if [ ! -x "$STREAM_LOOP" ] || [ "$ROOT/workloads/stream/stream.c" -nt "$STREAM_LOOP" ]; then
        cc -O2 -fopenmp -DSTREAM_ARRAY_SIZE=22369621 -DNTIMES=50000 -DPRINT_ROUNDS \
            -o "$STREAM_LOOP" "$ROOT/workloads/stream/stream.c" -lm 2> /dev/null || exit 1
    fi
    start_loop stream "$STREAM_LIMIT" "$STREAM_CPUS" stdbuf -oL "$STREAM_LOOP" || exit 1
fi
if has pagerank; then
    [ -x "$PR" ] && [ -x "$NO_THP" ] && [ -f "$GRAPH" ] ||
        { echo "build PageRank and its graph first: workloads/pagerank/run_pagerank.sh graph"; exit 1; }
    cat "$GRAPH" > /dev/null    # into the page cache from outside PageRank's cgroup
    start_loop pagerank "$PAGERANK_LIMIT" "$PAGERANK_CPUS" \
        "$NO_THP" stdbuf -oL "$PR" -f "$GRAPH" -n 100000 || exit 1
fi
# Measure only once both loops do their real work.
if has stream; then wait_for stream "^[0-9.]* round " || exit 1; fi
if has pagerank; then wait_for pagerank "Trial Time" || exit 1; fi

if has memcached; then
    COPY_DIR=$WORK SLICE=$SLICE LIMIT=$MEMCACHED_LIMIT DATA_MB=720 ITEM_MB=2048 MODE=medium THREADS=1 \
        SERVER_CPUS=$SERVER_CPUS CLIENT_THREADS=16 CLIENT_CPUS=$CLIENT_CPUS WARMUP=1 \
        DURATION=$DURATION TRACE=$TRACE \
        bash "$ROOT/workloads/memcached/run_memcached.sh" > "$WORK/memcached.txt" 2>&1
    status=$?
    grep -E '^(stored|warm-up|[0-9]+ requests|== saved)|rror|did not' "$WORK/memcached.txt"
    [ "$status" = 0 ] || { echo "memcached's run failed:"; tail -5 "$WORK/memcached.txt"; exit 1; }
else
    sleep 10
    start=$EPOCHREALTIME
    sleep "$DURATION"
    echo "$start $EPOCHREALTIME" > "$WORK/window.txt"
fi
cleanup

export ROOT APPS DURATION TRACE SERVER_CPUS CLIENT_CPUS STREAM_CPUS PAGERANK_CPUS GRAPH
python3 "$ROOT/workloads/together/together_json.py" "$WORK" "$OUTPUT" || exit 1
echo "== saved: $OUTPUT"
