#!/bin/bash
# run_memcached.sh - one memcached run in its own cgroup: start it, fill it, send
# requests, print the results. Saved in runs/memcached/<date>_<time>.json.
#
# Settings, for example: LIMIT=20M KEYS=200000 run_memcached.sh
#   LIMIT           memory.high (default infinity: no limit)
#   ITEM_MB         memcached -m, its own limit for items in MiB (default 1024)
#   THREADS         server threads (default 1)
#   HASHPOWER       2^HASHPOWER hash buckets (default: enough to never grow)
#   SERVER_CPUS CLIENT_CPUS   default 2,3 and 1
#   KEYS            number of keys (default 100000), or DATA_MB: total size in MiB
#   KEY_SIZE VALUE_SIZE MODE  client -k -v -m (default 30 200 high)
#   CLIENT_THREADS SET_PERCENT SKEW DURATION
#                   client -t -w -z -d (default 1 0 0.99 10)
#   WARMUP          1: warm up first (default 0; all our final runs use 1)
#   TRACE           1: run the zswap tracer, needs sudo (default 0)
# With the controller:
#   POLICY          swap, psi or combined. It starts from LIMIT
#   CTRL_INTERVAL CTRL_MIN CTRL_MAX   seconds, MiB, MiB (default 2 64 2048)
#   CTRL_ARGS       other controller options, e.g. "--swap-low 800"
#   CTRL_EARLY      1: start it before the warm-up (default 0)
#   CTRL_SETTLE     seconds of requests before the measurement (default 0)
# For run_together.sh: UNIT (service name), SLICE (parent cgroup), COPY_DIR
# (folder that also gets the measurement times and the trace).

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
# Growing the hash table visits every item, which would disturb the run.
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

# start_tracer NAME: record to $WORK/trace_NAME.json. As a service, stopping it
# sends SIGINT (like Ctrl-C) and waits for its results.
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

# save_memory NAME: copy the cgroup's files to $WORK/NAME
save_memory() {
    local f
    mkdir "$WORK/$1"
    for f in memory.current memory.peak memory.stat memory.pressure; do
        cat "$CG/$f" > "$WORK/$1/$f"
    done
}

# The counters are cumulative: subtract "before_run" from "after_run".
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

# warm_up: send requests until memcached's background scan (the LRU crawler) has
# finished. It loads compressed pages, and the next one starts about 125 s later,
# so the measurement fits in between.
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

# start_controller PHASE: run the controller on memcached's cgroup.
CTRL_INTERVAL=${CTRL_INTERVAL:-2}
CTRL_SETTLE=${CTRL_SETTLE:-0}
CTRL_EARLY=${CTRL_EARLY:-0}
start_controller() {
    [ -n "${POLICY:-}" ] && [ -z "${CONTROLLER_PID:-}" ] || return 0
    local iterations=$(( DURATION / CTRL_INTERVAL + 1 ))
    if [ "$CTRL_EARLY" = 1 ] || [ "$CTRL_SETTLE" -gt 0 ]; then iterations=0; fi
    mkdir -p "$ROOT/runs/controller"
    echo "== starting the controller (policy $POLICY, during $1)"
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
