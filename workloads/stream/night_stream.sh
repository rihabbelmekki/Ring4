#!/bin/bash
# night_stream.sh - STREAM with 1 thread: the controller's calibration, then
# the controller with it, in one go, without anyone at the keyboard.
#   tmux new -s night
#   bash workloads/stream/night_stream.sh
# It asks for the sudo password once at the start.
#
# 1. calibration   the limits of run_limits.sh plus three just under 100%
#                  (run_stream.sh ctrl-calib 1)
# 2. table         calibration-1t.csv (mean of the unlimited runs
#                  as the reference of the slowdown)
# 3. baseline      STREAM without a limit, as long as the controlled runs
# 4. fixed         the fixed limit that the table gives for each target
# 5. controller    swap, psi and combined, each target (run_stream.sh ctrl 1 ...)
# A step that fails is reported and the next one still runs.
#
# Settings (environment): TARGETS ("10 30 100 200"), POLICIES ("swap psi combined"),
# CTRL_REPEATS (calibration 3, other steps 2), CTRL_RUN_ITER (1000 rounds),
# CTRL_START (513.25 MiB, the limit that the controller starts from).
# Results: raw/controller/ and calibration-1t.csv in runs/stream (or RESULTS_DIR).
# Everything printed also goes to raw/controller/night_<date>.log.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
export RESULTS_DIR=${RESULTS_DIR:-runs/stream}
TARGETS=${TARGETS:-10 30 100 200}
POLICIES=${POLICIES:-swap psi combined}
ITER=${CTRL_RUN_ITER:-1000}
REPEATS=${CTRL_REPEATS:-2}
# MiB. Just above the slowdown, as in our final runs: at 513 STREAM is already
# about 40x slower. The controller keeps it when no calibrated limit is safe.
START=${CTRL_START:-513.25}
RAW=$RESULTS_DIR/raw/controller
TABLE=$RESULTS_DIR/calibration-1t.csv
LOG=$RAW/night_$(date +%Y%m%d_%H%M).log
mkdir -p "$RAW"
exec > >(tee -a "$LOG") 2>&1

step() { echo; echo "== $(date '+%F %T') $*"; }
run() { "$@" || echo "!! failed (exit code $?): $*"; }

step "night run of STREAM, commit $(git log --oneline -1)"
sudo -v || exit 1
while sleep 60; do sudo -n -v; done &       # keep sudo valid all night
KEEPER=$!
trap 'kill $KEEPER 2> /dev/null' EXIT
run ./workloads/stream/run_stream.sh prepare

# The limits of the fixed-limit runs (run_limits.sh: 99 97 95 90 80 70% of the
# 513 MiB footprint), plus three just under the footprint, where STREAM's
# slowdown starts: without them the table has no point below ~10x slower.
# Not 257 and 154 MiB (50 and 30%): there, 300 rounds took more than 75 min
# and timed out on our VM, so they give no data, and the controller's
# targets (up to 200%) are far below that slowdown anyway.
CALIB_LIMITS=${CALIB_LIMITS:-512 511 510 508 498 489 463 411 360}

step "1. calibration: no limit and $CALIB_LIMITS MiB, ${CTRL_REPEATS:-3} repeats"
CTRL_REPEATS=${CTRL_REPEATS:-3} run ./workloads/stream/run_stream.sh ctrl-calib 1 $CALIB_LIMITS

step "2. calibration table"
run ./workloads/stream/run_stream.sh ctrl-table 1
[ -f "$TABLE" ] || { echo "no calibration table, stopping"; exit 1; }
cat "$TABLE"

step "3. baseline: no limit, $ITER rounds, $REPEATS repeats"
run python3 -B workloads/stream/benchmark.py --threads 1 --limits max --repeats "$REPEATS" \
    --iterations "$ITER" --tracer off --timeout 900 --output "$RAW/night-baseline-1t.json" --resume

step "4. calibrated fixed limits"
FIXED=$(python3 - "$TABLE" $TARGETS <<'EOF'
import sys
sys.path.insert(0, "controller")
from controller import limit_for_slowdown
seen = []
for t in sys.argv[2:]:
    mib = round(limit_for_slowdown(sys.argv[1], float(t)))
    print(f"target {t}%: {mib} MiB", file=sys.stderr)
    if mib not in seen:      # STREAM's curve is steep: two targets can give one limit
        seen.append(mib)
print(" ".join(map(str, seen)))
EOF
)
[ -n "$FIXED" ] && run python3 -B workloads/stream/benchmark.py --threads 1 --limits $FIXED \
    --repeats "$REPEATS" --iterations "$ITER" --tracer off --timeout 900 \
    --output "$RAW/night-fixed-1t.json" --resume

for policy in $POLICIES; do
    step "5. controller $policy, targets $TARGETS, $REPEATS repeats"
    CTRL_REPEATS=$REPEATS run ./workloads/stream/run_stream.sh ctrl 1 "$policy" "$START" $TARGETS
done

step "done; results in $RAW and $TABLE"
