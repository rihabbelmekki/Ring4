#!/bin/bash
# run_memcached.sh - start memcached in its own cgroup, fill it, send requests
# to it, and print the results with the memory numbers of the cgroup. No root
# needed without TRACE=1: the user's systemd creates the cgroup. The client runs
# outside it.
#
# Each run is also saved in runs/memcached/<date>_<time>.json. Git ignores
# runs/: copy the runs used in the report to results/memcached/.
#
# Settings, for example: LIMIT=20M KEYS=200000 run_memcached.sh
#   LIMIT           memory.high of memcached (default infinity: no limit)
#   ITEM_MB         memcached -m, its own limit in MiB for items (default 1024)
#   THREADS         memcached -t, server threads (default 1)
#   HASHPOWER       memcached starts with a hash table of 2^HASHPOWER buckets
#                   (default: the smallest, from 16, that never has to grow)
#   SERVER_CPUS     CPUs of memcached (default 2,3)
#   CLIENT_CPUS     CPUs of the client (default 1)
#   KEYS            client -n, number of keys (default 100000)
#   DATA_MB         size of all the keys and values in MiB, instead of KEYS:
#                   the number of keys is computed from it and rounded down
#   KEY_SIZE VALUE_SIZE MODE
#                   client -k -v -m (default 30 200 high)
#   CLIENT_THREADS SET_PERCENT SKEW DURATION
#                   client -t -w -z -d (default 1 0 0.99 10)
#   WARMUP          1: before run, send the same kind of requests without
#                   counting them, until the LRU crawler has scanned the data
#                   once (default 0). Use 1 for the results of the report
#   POLICY          if set (psi, swap, combined, slowdown): run the P3 controller
#                   during run, starting from LIMIT (must be finite). Its decisions
#                   go to runs/controller/. CTRL_INTERVAL (default 2 s),
#                   CTRL_MIN/CTRL_MAX in MiB (default 64/2048), CTRL_ARGS for
#                   any other controller option, e.g. "--swap-low 800"
#   CTRL_EARLY      1: start the controller right after fill, so that it already
#                   adjusts the limit during the warm-up (default 0)
#   CTRL_SETTLE     seconds of the same requests, not measured, between the
#                   warm-up and the measured run, so that the controller reaches
#                   its limit before the measurement (default 0). With
#                   CTRL_EARLY or CTRL_SETTLE, the controller runs until the end
#                   of the measured run; its rows say warmup, settle or measure
#   UNIT            systemd unit name of memcached (default memcached-PID.service),
#                   so that a launcher knows the cgroup path in advance
#   SLICE           if set, the systemd slice (parent cgroup) that memcached's
#                   cgroup is put in, for run_together.sh
#   COPY_DIR        if set, a folder that also gets the start and end time of
#                   the measurement (window.txt) and the tracer's full output
#                   for it (trace_run.json), for run_together.sh
#   TRACE           1: also run the zswap tracer, with sudo (default 0). It makes
#                   one recording for fill and settling, and one for run

LIMIT=${LIMIT:-infinity}
ITEM_MB=${ITEM_MB:-1024}
THREADS=${THREADS:-1}
SERVER_CPUS=${SERVER_CPUS:-2,3}
CLIENT_CPUS=${CLIENT_CPUS:-1}
KEY_SIZE=${KEY_SIZE:-30}
VALUE_SIZE=${VALUE_SIZE:-200}
PAIR_SIZE=$((KEY_SIZE + VALUE_SIZE))
if [ -n "$KEYS" ] && [ -n "$DATA_MB" ]; then
    echo "set KEYS or DATA_MB, not both"
    exit 1
fi
if [ -n "$DATA_MB" ]; then
    KEYS=$((DATA_MB * 1024 * 1024 / PAIR_SIZE))
fi
KEYS=${KEYS:-100000}
# memcached grows its hash table above 1.5 items per bucket. That visits every
# item, so under a limit it loads many compressed pages and disturbs the run.
if [ -z "$HASHPOWER" ]; then
    HASHPOWER=16
    while [ $((2 * KEYS)) -gt $((3 * (1 << HASHPOWER))) ]; do
        HASHPOWER=$((HASHPOWER + 1))
    done
fi
MODE=${MODE:-high}
CLIENT_THREADS=${CLIENT_THREADS:-1}
SET_PERCENT=${SET_PERCENT:-0}
SKEW=${SKEW:-0.99}
DURATION=${DURATION:-10}
WARMUP=${WARMUP:-0}
TRACE=${TRACE:-0}

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
CLIENT=$ROOT/workloads/memcached/memcached_client
BT=$ROOT/tracer/bpftrace/zswaplat.bt
PORT=11211
UNIT=${UNIT:-memcached-$$.service}
TRACER_UNIT=    # set while the tracer runs
SAMPLER=        # set while memory.current is recorded
WORK=$(mktemp -d)
OUTPUT=$ROOT/runs/memcached/$(date +%Y-%m-%d_%H%M%S).json
DATA=(-p "$PORT" -n "$KEYS" -k "$KEY_SIZE" -v "$VALUE_SIZE" -m "$MODE")
REQUESTS=(-t "$CLIENT_THREADS" -w "$SET_PERCENT" -z "$SKEW")

# port_open: is something listening on the port?
port_open() {
    (exec 3<> "/dev/tcp/127.0.0.1/$PORT") 2> /dev/null
}

# start_tracer NAME: record to $WORK/trace_NAME.json, wait until it is ready.
# The tracer runs as a system service, so that stopping the service sends it
# SIGINT (like Ctrl-C) and waits until it has written its results.
start_tracer() {
    local out=$WORK/trace_$1.json err=$WORK/trace_$1.err i
    [ "$TRACE" = 1 ] || return 0
    : > "$out"
    : > "$err"
    TRACER_UNIT=zswaplat-$$-$1.service
    sudo systemd-run --quiet --collect --unit="$TRACER_UNIT" -p KillSignal=SIGINT \
        -p StandardOutput=file:"$out" -p StandardError=file:"$err" \
        bpftrace -f json "$BT" || return 1
    for i in $(seq 100); do
        grep -q attached_probes "$out" && return 0
        sleep 0.2
    done
    echo "the tracer did not attach:"
    cat "$out" "$err"
    return 1
}

stop_tracer() {
    [ -n "$TRACER_UNIT" ] || return 0
    sudo systemctl stop "$TRACER_UNIT"
    TRACER_UNIT=
}

# save_memory NAME: copy the cgroup's files to $WORK/NAME, so that the printed
# numbers and the JSON file come from the same reading
save_memory() {
    local f
    mkdir "$WORK/$1"
    for f in memory.current memory.peak memory.stat memory.pressure; do
        cat "$CG/$f" > "$WORK/$1/$f"
    done
}

# The counters are cumulative: subtract "before_run" from "after_run". They
# start at 0 with the cgroup, so "after_fill" covers fill and settling.
show_memory() {
    echo "-- cgroup, $1:"
    echo "memory.current $(cat "$WORK/$1/memory.current")"
    echo "memory.peak $(cat "$WORK/$1/memory.peak")"
    grep -E '^(anon|file|swapcached|pgmajfault|zswpout|zswpin|zswpwb|zswapped|zswap|pswpout|pswpin) ' "$WORK/$1/memory.stat"
    echo "memory.pressure:"
    cat "$WORK/$1/memory.pressure"
}

# settle: wait until memory.current changes by less than 1% in 2 s
settle() {
    local old new diff i
    old=$(cat "$CG/memory.current")
    for i in $(seq 30); do
        sleep 2
        new=$(cat "$CG/memory.current")
        diff=$((new - old))
        [ "${diff#-}" -lt $((old / 100)) ] && return 0
        old=$new
    done
    echo "memory.current was still changing after 60 s"
}

# start_sampler: write memory.current to $WORK/samples.txt once per second
start_sampler() {
    while cat "$CG/memory.current"; do
        sleep 1
    done > "$WORK/samples.txt" 2> /dev/null &
    SAMPLER=$!
}

stop_sampler() {
    [ -n "$SAMPLER" ] || return 0
    kill "$SAMPLER" 2> /dev/null
    wait "$SAMPLER" 2> /dev/null
    SAMPLER=
}

# memcached_stat NAME: one of memcached's own counters
memcached_stat() {
    memcstat --servers="127.0.0.1:$PORT" | awk -v name="$1:" '$1 == name { print $2 }'
}

# warm_up: send requests until the LRU crawler has scanned the data once. Its
# first scan starts about 65 s after memcached. It is a background scan that
# loads compressed pages, and the next one starts about 125 s after it ends, so
# the measurement fits between the two. The seeds differ from the one of run.
warm_up() {
    local start=$SECONDS i checked running
    for i in $(seq 60); do
        taskset -c "$CLIENT_CPUS" "$CLIENT" run "${DATA[@]}" "${REQUESTS[@]}" \
            -d 5 -r $((1000 + i)) > /dev/null || return 1
        checked=$(memcached_stat crawler_items_checked)
        running=$(memcached_stat lru_crawler_running)
        # The scan can miss a few items, so do not wait for all of them.
        if [ "$running" = 0 ] && [ "$checked" -ge $((KEYS * 9 / 10)) ]; then
            echo "warm-up: $((SECONDS - start)) s, $checked items scanned"
            echo "$((SECONDS - start))" > "$WORK/warmup_seconds"
            return 0
        fi
    done
    echo "warm-up: the crawler did not finish its scan in $((SECONDS - start)) s"
    return 1
}

cleanup() {
    stop_sampler
    [ -n "${CONTROLLER_PID:-}" ] && kill "$CONTROLLER_PID" 2> /dev/null
    stop_tracer
    systemctl --user stop "$UNIT" 2> /dev/null
    rm -rf "$WORK"
}
trap cleanup EXIT
set -o pipefail    # a failed client must also fail behind tee

[ -x "$CLIENT" ] || { echo "build the client first: make"; exit 1; }
port_open && { echo "port $PORT is already in use"; exit 1; }
if [ "$TRACE" = 1 ]; then
    sudo -v || exit 1    # ask for the password before starting anything
fi
start_tracer fill || exit 1

# Writeback is off, so no page of memcached goes to the disk.
systemd-run --user --quiet --collect --unit="$UNIT" ${SLICE:+--slice="$SLICE"} \
    -p MemoryHigh="$LIMIT" -p MemoryZSwapWriteback=no \
    taskset -c "$SERVER_CPUS" \
    memcached -l 127.0.0.1 -p "$PORT" -m "$ITEM_MB" -t "$THREADS" \
    -o hashpower="$HASHPOWER" || exit 1
for i in $(seq 50); do
    port_open && break
    sleep 0.1
done
port_open || { echo "memcached did not start"; exit 1; }
CG=/sys/fs/cgroup$(systemctl --user show -P ControlGroup "$UNIT")

stat -c %i "$CG" > "$WORK/cgroup_id"

echo "== $CG"
cat "$CG/memory.high" > "$WORK/memory.high"
cat "$CG/memory.zswap.writeback" > "$WORK/memory.zswap.writeback"
echo "memory.high $(cat "$WORK/memory.high"), memory.zswap.writeback $(cat "$WORK/memory.zswap.writeback")"
# 0 turns swap readahead off; the kernel resets it at every boot.
echo "vm.page-cluster $(cat /proc/sys/vm/page-cluster)"

# Only the keys and values: memcached needs more memory than this.
awk -v n="$KEYS" -v size="$PAIR_SIZE" \
    'BEGIN { printf "data: %d keys x %d bytes = %.1f MiB\n", n, size, n * size / 1048576 }'
echo "hash table: 2^$HASHPOWER buckets"

echo "== fill"
taskset -c "$CLIENT_CPUS" "$CLIENT" fill "${DATA[@]}" | tee "$WORK/fill.txt" || exit 1
settle
save_memory after_fill
stop_tracer

# start_controller PHASE: run the P3 controller on memcached's cgroup.
# Started early (CTRL_EARLY/CTRL_SETTLE), it runs until it is stopped after the
# measured run; otherwise it makes one decision every CTRL_INTERVAL of the run.
CTRL_INTERVAL=${CTRL_INTERVAL:-2}
CTRL_SETTLE=${CTRL_SETTLE:-0}
CTRL_EARLY=${CTRL_EARLY:-0}
start_controller() {
    [ -n "${POLICY:-}" ] && [ -z "${CONTROLLER_PID:-}" ] || return 0
    local iterations=$(( DURATION / CTRL_INTERVAL + 1 ))
    if [ "$CTRL_EARLY" = 1 ] || [ "$CTRL_SETTLE" -gt 0 ]; then iterations=0; fi
    mkdir -p "$ROOT/runs/controller"
    echo "== starting P3 controller (policy $POLICY, during $1)"
    python3 "$ROOT/controller/controller.py" --cgroup "$CG" --apply \
        --policy "$POLICY" --interval "$CTRL_INTERVAL" --iterations "$iterations" \
        --min-high "${CTRL_MIN:-64}" --max-high "${CTRL_MAX:-2048}" ${CTRL_ARGS:-} \
        --phase-file "$WORK/ctrl_phase" \
        --output "$ROOT/runs/controller/decisions_${POLICY}_$(date +%Y%m%d_%H%M%S).csv" &
    CONTROLLER_PID=$!
}

if [ "$CTRL_EARLY" = 1 ]; then
    echo warmup > "$WORK/ctrl_phase"
    start_controller warm-up
fi
if [ "$WARMUP" = 1 ]; then
    warm_up || exit 1
fi
if [ -n "${POLICY:-}" ] && [ "$CTRL_SETTLE" -gt 0 ]; then
    echo settle > "$WORK/ctrl_phase"
    start_controller settling
    echo "== settling: $CTRL_SETTLE s of requests, not measured"
    taskset -c "$CLIENT_CPUS" "$CLIENT" run "${DATA[@]}" "${REQUESTS[@]}" \
        -d "$CTRL_SETTLE" > "$WORK/settle.txt" || exit 1
fi

start_tracer run || exit 1
memcstat --servers="127.0.0.1:$PORT" > "$WORK/memcstat_before.txt"
save_memory before_run
start_sampler
echo measure > "$WORK/ctrl_phase"
if [ -n "${POLICY:-}" ]; then
    echo "memory.high at the start of the measurement: $(cat "$CG/memory.high")"
fi
start_controller run
run_start=$EPOCHREALTIME
taskset -c "$CLIENT_CPUS" "$CLIENT" run "${DATA[@]}" "${REQUESTS[@]}" \
    -d "$DURATION" > "$WORK/run.txt" || exit 1
run_end=$EPOCHREALTIME
stop_sampler
if [ -n "${CONTROLLER_PID:-}" ]; then
    if [ "$CTRL_EARLY" = 1 ] || [ "$CTRL_SETTLE" -gt 0 ]; then
        kill "$CONTROLLER_PID"
    fi
    wait "$CONTROLLER_PID" || exit 1
    CONTROLLER_PID=
    echo "Final memory.high: $(cat "$CG/memory.high")"
fi
save_memory after_run
stop_tracer
if [ -n "${COPY_DIR:-}" ]; then
    echo "$run_start $run_end" > "$COPY_DIR/window.txt"
    [ "$TRACE" = 1 ] && cp "$WORK/trace_run.json" "$COPY_DIR/"
fi
memcstat --servers="127.0.0.1:$PORT" > "$WORK/memcstat.txt"

show_memory before_run
echo "== run"
cat "$WORK/run.txt"
show_memory after_run
echo "== memcached"
grep -E '^[[:space:]]*(curr_items|evictions|hash_power_level|hash_is_expanding|get_hits|get_misses|cmd_set|bytes|limit_maxbytes|threads):' "$WORK/memcstat.txt"

export ROOT ITEM_MB THREADS HASHPOWER SERVER_CPUS CLIENT_CPUS KEYS KEY_SIZE VALUE_SIZE \
    PAIR_SIZE MODE CLIENT_THREADS SET_PERCENT SKEW DURATION WARMUP TRACE
python3 "$ROOT/workloads/memcached/memcached_json.py" "$WORK" "$OUTPUT" || exit 1
echo "== saved: $OUTPUT"
