#!/bin/bash
# sweep.sh - run memcached REPEATS times for each memory limit and write one
# summary CSV. Repeats are the outer loop so VM drift is spread across limits.
# Usage: REPEATS=3 LIMITS="infinity 128M 112M" bash workloads/memcached/sweep.sh
set -euo pipefail

REPEATS=${REPEATS:-3}
LIMITS=${LIMITS:-"infinity 128M 112M 96M 80M"}
OUT=${OUT:-results/controller/sweep_$(date +%Y%m%d_%H%M%S).csv}

if [ "$(cat /sys/module/zswap/parameters/enabled)" != "Y" ]; then
    echo "zswap is disabled: run  echo Y | sudo tee /sys/module/zswap/parameters/enabled" >&2
    exit 1
fi

mkdir -p "$(dirname "$OUT")"
echo "limit,repeat,req_per_s,p50_us,p95_us,p99_us,zswpin,zswpout,pswpin,pswpout,json" > "$OUT"

# Counter increase during the request phase (after_run minus before_run).
delta() {
    awk -v k="$1" '
        /-- cgroup, before_run/ { s = "b" }
        /-- cgroup, after_run/  { s = "a" }
        $1 == k && s == "b" { b = $2 }
        $1 == k && s == "a" { a = $2 }
        END { print a - b }' "$2"
}

for r in $(seq 1 "$REPEATS"); do
    for limit in $LIMITS; do
        echo "=== repeat $r/$REPEATS, limit $limit"
        log=$(mktemp)
        if ! make -s memcached LIMIT="$limit" DATA_MB=100 DURATION=${DURATION:-30} TRACE=0 > "$log" 2>&1; then tail -20 "$log"; exit 1; fi
        rps=$(awk '/requests\/s/ { print $1 }' "$log")
        lat=$(sed -n 's/.*p50 \([0-9]*\), p95 \([0-9]*\), p99 \([0-9]*\),.*/\1,\2,\3/p' "$log")
        json=$(sed -n 's/^== saved: //p' "$log")
        echo "$limit,$r,$rps,$lat,$(delta zswpin "$log"),$(delta zswpout "$log"),$(delta pswpin "$log"),$(delta pswpout "$log"),$json" | tee -a "$OUT"
        rm -f "$log"
    done
done

echo "Summary saved to $OUT"
