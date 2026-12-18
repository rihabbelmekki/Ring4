#!/bin/bash
# run_memcached_psi.sh - one memcached run with the controller moving
# memory.high. It calls run_memcached.sh with the settings of run_series.sh,
# so the run compares with the fixed-limit runs. No sudo (no tracer).
#
# The controller starts when the fill is done and stops when memcached does.
# It finds its limit during the warm-up, the client measures after that.
#
# Settings, for example: THREADS=4 PSI_TARGET=10 run_memcached_psi.sh
#   THREADS          memcached server threads (default 1)
#   START            memory.high at the start (default 1000M, a bit above the
#                    993 MiB footprint)
#   POLICY           psi, slowdown, swap or combined (default psi)
#   PSI_TARGET       percent, for psi (default 5)
#   SLOWDOWN_TARGET  percent, for slowdown
#   CURVE            file with psi,slowdown of the fixed-limit runs, for slowdown
#   BACKOFF STEP MIN_HIGH MAX_HIGH
#                    controller --backoff, steps and bounds in MiB
#                    (default 8 16 64 1024)
# The other settings of run_memcached.sh can be set the same way.

export DATA_MB=${DATA_MB:-720}
export ITEM_MB=${ITEM_MB:-2048}
export MODE=${MODE:-medium}
export THREADS=${THREADS:-1}
export SERVER_CPUS=${SERVER_CPUS:-2,3,4,5}
export CLIENT_THREADS=${CLIENT_THREADS:-16}
export CLIENT_CPUS=${CLIENT_CPUS:-6-11}
export WARMUP=${WARMUP:-1}
export DURATION=${DURATION:-60}
export TRACE=0
START=${START:-1000M}
POLICY=${POLICY:-psi}
STEP=${STEP:-16}

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
CSV=$ROOT/runs/controller/${POLICY}_${THREADS}t_$(date +%Y-%m-%d_%H%M%S).csv
LOG=$(mktemp)
BOSS=           # the controller, once it runs

cleanup() {
    [ -n "$BOSS" ] && kill "$BOSS" 2> /dev/null
    [ -n "$RUN" ] && kill "$RUN" 2> /dev/null
    rm -f "$LOG"
}
trap cleanup EXIT

knobs=(--policy "$POLICY" --psi-target "${PSI_TARGET:-5}" --backoff "${BACKOFF:-8}"
       --step-up "$STEP" --step-down "$STEP"
       --min-high "${MIN_HIGH:-64}" --max-high "${MAX_HIGH:-1024}")
if [ "$POLICY" = slowdown ]; then
    knobs+=(--slowdown-target "$SLOWDOWN_TARGET" --curve "$CURVE")
fi

make -s -C "$ROOT" workloads/memcached/memcached_client || exit 1
mkdir -p "$ROOT/runs/controller"

LIMIT=$START bash "$ROOT/workloads/memcached/run_memcached.sh" > "$LOG" 2>&1 &
RUN=$!

# "stored ..." is the last line of the fill
while kill -0 "$RUN" 2> /dev/null && ! grep -q '^stored' "$LOG"; do
    sleep 0.5
done
CG=$(sed -n 's|^== \(/sys/fs/cgroup.*\)|\1|p' "$LOG" | head -1)
if [ -z "$CG" ] || ! grep -q '^stored' "$LOG"; then
    echo "memcached did not get to the end of the fill:"
    tail -5 "$LOG"
    exit 1
fi

python3 "$ROOT/controller/controller.py" --cgroup "$CG" --apply "${knobs[@]}" \
    --output "$CSV" > "${CSV%.csv}.log" 2>&1 &
BOSS=$!
sleep 1
if ! kill -0 "$BOSS" 2> /dev/null; then
    echo "the controller did not start:"
    cat "${CSV%.csv}.log"
    exit 1
fi

wait "$RUN"
status=$?
RUN=
wait "$BOSS"    # it stops by itself when the cgroup is gone
BOSS=

grep -E '^(stored|warm-up|[0-9]+ requests|== saved)|rror|did not' "$LOG"
[ "$status" = 0 ] || { echo "this run failed (exit code $status):"; tail -5 "$LOG"; exit 1; }
echo "== decisions: $CSV"
# only the part the client measured
python3 "$ROOT/controller/summarize.py" --last "$DURATION" "$CSV"
