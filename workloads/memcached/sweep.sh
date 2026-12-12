#!/bin/bash
# sweep.sh - run memcached REPEATS times for each configuration and write one
# summary CSV. A configuration is either a fixed memory.high (infinity, 894M,
# ...) or "ctrl": start at CTRL_START and let the P3 controller (POLICY) adjust
# the limit. Repeats are the outer loop, so VM drift hits every config alike.
#
# Every setting of run_memcached.sh (DATA_MB, ITEM_MB, MODE, THREADS,
# SERVER_CPUS, CLIENT_CPUS, CLIENT_THREADS, WARMUP, DURATION...) is read from
# the environment, so the sweep uses the same memcached setup as the rest of
# the evaluation. CTRL_ARGS passes extra controller options.
# "ctrlN" (for example ctrl10) runs the controller with --target N, using the
# calibration table in CALIB (see controller/calibrate.py). "swapN", "psiN" and
# "combinedN" do the same with that policy, so one sweep can compare policies.
# A "cold" suffix (swap30cold) runs the same controller without
# "--start-limit calib" in CTRL_ARGS: it starts from CTRL_START instead of the
# calibrated limit, to compare the two starts.
# Usage: REPEATS=3 SHUFFLE=1 DURATION=60 CONFIGS="infinity 894M ctrl" bash workloads/memcached/sweep.sh
set -euo pipefail

REPEATS=${REPEATS:-3}
CONFIGS=${CONFIGS:-${LIMITS:-"infinity 128M 112M 96M 80M"}}
POLICY=${POLICY:-swap}
CTRL_START=${CTRL_START:-144M}
OUT=${OUT:-results/controller/sweep_$(date +%Y%m%d_%H%M%S).csv}
export DURATION=${DURATION:-30}
export DATA_MB=${DATA_MB:-100}

if [ "$(cat /sys/module/zswap/parameters/enabled)" != "Y" ]; then
    echo "zswap is disabled: run  echo Y | sudo tee /sys/module/zswap/parameters/enabled" >&2
    exit 1
fi

mkdir -p "$(dirname "$OUT")"
echo "config,repeat,req_per_s,p50_us,p95_us,p99_us,zswpin,zswpout,pswpin,pswpout,mean_ram_mib,json,decisions" > "$OUT"

# Counter increase during the request phase (after_run minus before_run).
delta() {
    awk -v k="$1" '
        /-- cgroup, before_run/ { s = "b" }
        /-- cgroup, after_run/  { s = "a" }
        $1 == k && s == "b" { b = $2 }
        $1 == k && s == "a" { a = $2 }
        END { print a - b }' "$2"
}

# SHUFFLE=1: a different, reproducible order of the configs in each repeat,
# so that no config always runs first (or right after another one).
order() {
    if [ "${SHUFFLE:-0}" = 1 ]; then
        printf '%s\n' $CONFIGS | awk -v seed="$1" 'BEGIN { srand(seed) } { print rand() "\t" $0 }' |
            sort -n | cut -f2
    else
        printf '%s\n' $CONFIGS
    fi
}

for r in $(seq 1 "$REPEATS"); do
    for cfg in $(order "$r"); do
        echo "=== repeat $r/$REPEATS, config $cfg"
        log=$(mktemp)
        policy=$POLICY
        cold=""
        if [[ "$cfg" =~ ^(swap|psi|combined)([0-9]+)(cold)?$ ]]; then
            # e.g. psi25: the controller with POLICY=psi and --target 25
            policy=${BASH_REMATCH[1]}
            cold=${BASH_REMATCH[3]}
            cfg="ctrl${BASH_REMATCH[2]}"
        fi
        if [[ "$cfg" == ctrl* ]]; then
            target=${cfg#ctrl}
            label="ctrl-$policy${target:+-t$target}${cold:+-cold}"
            args=${CTRL_ARGS:-}
            [ -n "$cold" ] && args=${args//--start-limit calib/}
            if [ -n "$target" ]; then
                [ -n "${CALIB:-}" ] || { echo "CALIB is needed for $cfg" >&2; exit 1; }
                args="$args --target $target --calibration $CALIB"
            fi
            run=(env LIMIT="$CTRL_START" POLICY="$policy" CTRL_ARGS="$args"
                 bash workloads/memcached/run_memcached.sh)
        else
            label=$cfg
            run=(env LIMIT="$cfg" bash workloads/memcached/run_memcached.sh)
        fi
        if ! "${run[@]}" > "$log" 2>&1; then tail -20 "$log"; exit 1; fi

        rps=$(awk '/requests\/s/ { print $1 }' "$log")
        lat=$(sed -n 's/.*p50 \([0-9]*\), p95 \([0-9]*\), p99 \([0-9]*\),.*/\1,\2,\3/p' "$log")
        json=$(sed -n 's/^== saved: //p' "$log")
        dec=$(sed -n 's/^Decisions saved to //p' "$log")
        ram=""
        # Mean memory.current over the controller's samples (column 6) of the
        # measured run (rows with phase "measure", or all rows for old files).
        [ -n "$dec" ] && ram=$(awk -F, 'NR == 1 { for (i = 1; i <= NF; i++) if ($i == "phase") p = i; next }
            !p || $p == "measure" { s += $6; n++ } END { if (n) printf "%.1f", s / n }' "$dec")
        echo "$label,$r,$rps,$lat,$(delta zswpin "$log"),$(delta zswpout "$log"),$(delta pswpin "$log"),$(delta pswpout "$log"),$ram,$json,$dec" | tee -a "$OUT"
        rm -f "$log"
    done
done

echo "Summary saved to $OUT"
