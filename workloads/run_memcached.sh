#!/bin/bash
# run_memcached.sh - start memcached in its own cgroup, fill it, send requests
# to it, and print the results with the memory numbers of the cgroup. No root
# needed: the user's systemd creates the cgroup. The client runs outside it.
#
# Settings, for example: LIMIT=20M KEYS=200000 run_memcached.sh
#   LIMIT           memory.high of memcached (default infinity: no limit)
#   ITEM_MB         memcached -m, its own limit in MiB for items (default 1024)
#   THREADS         memcached -t, server threads (default 1)
#   SERVER_CPUS     CPUs of memcached (default 2,3)
#   CLIENT_CPUS     CPUs of the client (default 1)
#   KEYS KEY_SIZE VALUE_SIZE MODE
#                   client -n -k -v -m (default 100000 30 200 high)
#   CLIENT_THREADS SET_PERCENT SKEW DURATION
#                   client -t -w -z -d (default 1 0 0.99 10)

LIMIT=${LIMIT:-infinity}
ITEM_MB=${ITEM_MB:-1024}
THREADS=${THREADS:-1}
SERVER_CPUS=${SERVER_CPUS:-2,3}
CLIENT_CPUS=${CLIENT_CPUS:-1}
KEYS=${KEYS:-100000}
KEY_SIZE=${KEY_SIZE:-30}
VALUE_SIZE=${VALUE_SIZE:-200}
MODE=${MODE:-high}
CLIENT_THREADS=${CLIENT_THREADS:-1}
SET_PERCENT=${SET_PERCENT:-0}
SKEW=${SKEW:-0.99}
DURATION=${DURATION:-10}

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
CLIENT=$ROOT/workloads/memcached_client
PORT=11211
UNIT=memcached-$$.service
DATA=(-p "$PORT" -n "$KEYS" -k "$KEY_SIZE" -v "$VALUE_SIZE" -m "$MODE")

# port_open: is something listening on the port?
port_open() {
    (exec 3<> "/dev/tcp/127.0.0.1/$PORT") 2> /dev/null
}

# The counters are cumulative: subtract "before run" from "after run".
show_memory() {
    echo "-- cgroup, $1:"
    echo "memory.current $(cat "$CG/memory.current")"
    echo "memory.peak $(cat "$CG/memory.peak")"
    grep -E '^(anon|file|swapcached|pgmajfault|zswpout|zswpin|zswpwb|zswapped|zswap|pswpout|pswpin) ' "$CG/memory.stat"
    echo "memory.pressure:"
    cat "$CG/memory.pressure"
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

cleanup() {
    systemctl --user stop "$UNIT" 2> /dev/null
}

[ -x "$CLIENT" ] || { echo "build the client first: make"; exit 1; }
port_open && { echo "port $PORT is already in use"; exit 1; }
trap cleanup EXIT

# Writeback is off, so no page of memcached goes to the disk.
systemd-run --user --quiet --collect --unit="$UNIT" \
    -p MemoryHigh="$LIMIT" -p MemoryZSwapWriteback=no \
    taskset -c "$SERVER_CPUS" \
    memcached -l 127.0.0.1 -p "$PORT" -m "$ITEM_MB" -t "$THREADS" || exit 1
for i in $(seq 50); do
    port_open && break
    sleep 0.1
done
port_open || { echo "memcached did not start"; exit 1; }
CG=/sys/fs/cgroup$(systemctl --user show -P ControlGroup "$UNIT")

echo "== $CG"
echo "memory.high $(cat "$CG/memory.high"), memory.zswap.writeback $(cat "$CG/memory.zswap.writeback")"
# 0 turns swap readahead off; the kernel resets it at every boot.
echo "vm.page-cluster $(cat /proc/sys/vm/page-cluster)"

echo "== fill"
taskset -c "$CLIENT_CPUS" "$CLIENT" fill "${DATA[@]}" || exit 1
settle
show_memory "before run"

echo "== run"
taskset -c "$CLIENT_CPUS" "$CLIENT" run "${DATA[@]}" -t "$CLIENT_THREADS" \
    -w "$SET_PERCENT" -z "$SKEW" -d "$DURATION" || exit 1
show_memory "after run"

echo "== memcached"
memcstat --servers="127.0.0.1:$PORT" |
    grep -E '^[[:space:]]*(curr_items|evictions|get_hits|get_misses|cmd_set|bytes|limit_maxbytes|threads):'
