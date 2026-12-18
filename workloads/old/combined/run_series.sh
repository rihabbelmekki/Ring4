#!/bin/bash
# run_series.sh - run each application alone and all of them together, at each
# memory level, several times, then print the comparison. Each run is a call to
# run_combined.py and is saved in runs/combined/. With TRACE=1 (the default) it
# needs sudo.
#
# Settings, for example: LEVELS="100 90" REPEATS=1 run_series.sh
#   APPS        the applications (default "stream memcached")
#   LEVELS      memory.high in percent of each footprint (default "100 90 70 50")
#   REPEATS     how many times each setting runs (default 3)
#   DURATION    window in seconds (default 60)
#   TRACE       1 to run the tracer (default 1)
# The settings of run_memcached.sh can be set the same way. The CPUs of each
# application are at the top of run_combined.py, chosen for a VM with 8 CPUs.

APPS=(${APPS:-stream memcached})
LEVELS=(${LEVELS:-100 90 70 50})
REPEATS=${REPEATS:-3}
DURATION=${DURATION:-60}
TRACE=${TRACE:-1}

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
SAVED=()
together=$(IFS=,; echo "${APPS[*]}")
SETS=("${APPS[@]}")
[ "${#APPS[@]}" -gt 1 ] && SETS+=("$together")

options=(--duration "$DURATION")
if [ "$TRACE" = 1 ]; then
    options+=(--trace)
    sudo -v || exit 1
fi

# Each repeat starts the list of levels at a different place, so that a slow
# drift of the machine does not always hit the same level.
for repeat in $(seq "$REPEATS"); do
    for i in $(seq 0 $((${#LEVELS[@]} - 1))); do
        level=${LEVELS[$(((i + repeat - 1) % ${#LEVELS[@]}))]}
        for set in "${SETS[@]}"; do
            echo "##### $(date +%T) repeat $repeat of $REPEATS, level $level%, $set"
            out=$(mktemp)
            python3 -B "$ROOT/workloads/combined/run_combined.py" --apps "$set" --level "$level" \
                "${options[@]}" > "$out" 2>&1
            status=$?
            grep -vE '^(== saved|window)' "$out" | tail -8
            saved=$(sed -n 's/^== saved: //p' "$out")
            [ -n "$saved" ] && SAVED+=("$saved")
            [ "$status" = 0 ] || echo "this run failed (exit code $status)"
            rm -f "$out"
            sleep 10
        done
    done
done

echo
[ "${#SAVED[@]}" -gt 0 ] && python3 -B "$ROOT/workloads/combined/summary.py" "${SAVED[@]}"
