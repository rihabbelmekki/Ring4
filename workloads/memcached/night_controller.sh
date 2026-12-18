#!/bin/bash
# night_controller.sh - memcached with the controller, in one go:
# calibration, table, fixed limits that match the targets, then the controller.
#   tmux new -s night
#   bash workloads/memcached/night_controller.sh
#
# Settings: REPEATS (3), TARGETS ("10 30 100 200"), POLICIES ("swap psi combined"),
# CALIB_LIMITS, and memcached's own settings. Results: runs/controller/.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."

# memcached as in the controller's campaigns (6-CPU VM layout).
export DATA_MB=${DATA_MB:-720} ITEM_MB=${ITEM_MB:-2048} MODE=${MODE:-medium} THREADS=${THREADS:-1}
export SERVER_CPUS=${SERVER_CPUS:-1,2} CLIENT_THREADS=${CLIENT_THREADS:-16} CLIENT_CPUS=${CLIENT_CPUS:-3-5}
export WARMUP=${WARMUP:-1} DURATION=${DURATION:-60}
REPEATS=${REPEATS:-3}
TARGETS=${TARGETS:-10 30 100 200}
POLICIES=${POLICIES:-swap psi combined}
# The same limits as run_limits.sh.
CALIB_LIMITS=${CALIB_LIMITS:-963M 934M 894M 844M 795M 695M 596M 497M}
STAMP=$(date +%Y%m%d_%H%M)
CALIB_OUT=runs/controller/night_calib_$STAMP.csv
TABLE=runs/controller/calib_memcached_$STAMP.csv
CTRL_OUT=runs/controller/night_ctrl_$STAMP.csv
LOG=runs/controller/night_$STAMP.log
mkdir -p runs/controller
exec > >(tee -a "$LOG") 2>&1

echo "== $(date '+%F %T') night run, commit $(git log --oneline -1)"
[ "$(cat /proc/sys/vm/page-cluster)" = 0 ] || echo "warning: vm.page-cluster is not 0 (sudo sysctl -w vm.page-cluster=0)"

echo "== $(date '+%F %T') 1. calibration: infinity $CALIB_LIMITS, $REPEATS repeats"
REPEATS=$REPEATS SHUFFLE=1 OUT=$CALIB_OUT CONFIGS="infinity $CALIB_LIMITS" \
    bash workloads/memcached/sweep.sh

echo "== $(date '+%F %T') 2. calibration table (reference: mean of the unlimited runs)"
python3 controller/calibrate.py --duration "$DURATION" --baseline mean --out "$TABLE" "$CALIB_OUT"

echo "== $(date '+%F %T') 3. calibrated fixed limits"
FIXED=$(python3 - "$TABLE" $TARGETS <<'EOF'
import sys
sys.path.insert(0, "controller")
from controller import limit_for_slowdown
table, targets = sys.argv[1], sys.argv[2:]
limits = [f"{round(limit_for_slowdown(table, float(t)))}M" for t in targets]
for t, l in zip(targets, limits):
    print(f"target {t}%: {l}", file=sys.stderr)
print(" ".join(limits))
EOF
)
CONFIGS="infinity $FIXED"
for t in $TARGETS; do
    CONFIGS="$CONFIGS swap${t}cold"
    for policy in $POLICIES; do CONFIGS="$CONFIGS $policy$t"; done
done
echo "configs: $CONFIGS"

echo "== $(date '+%F %T') 4. controller runs, $REPEATS repeats"
REPEATS=$REPEATS SHUFFLE=1 OUT=$CTRL_OUT CTRL_START=1000M CALIB=$TABLE \
CTRL_EARLY=1 CTRL_SETTLE=90 CTRL_INTERVAL=6 \
CTRL_ARGS="--start-limit calib --step-mode proportional --cooldown 0 --low-fraction 0.8 --ratio-up 0.03" \
CONFIGS="$CONFIGS" bash workloads/memcached/sweep.sh

echo "== $(date '+%F %T') done"
echo "calibration runs: $CALIB_OUT"
echo "calibration table: $TABLE"
echo "controller runs: $CTRL_OUT"
