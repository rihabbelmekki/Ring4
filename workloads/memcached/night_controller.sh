#!/bin/bash
# night_controller.sh - memcached: a new calibration, then the controller with
# it, in one go (about 4 h 30 with the defaults). Run it on the machine whose
# results you want, inside tmux or screen, with nothing else running:
#   tmux new -s night
#   bash workloads/memcached/night_controller.sh
#
# 1. Calibration: fixed memory.high values, REPEATS times, shuffled
#    (results/controller/night_calib_<date>.csv).
# 2. Calibration table: controller/calibrate.py with the mean of the unlimited
#    runs as the reference (controller/calib_memcached_<date>.csv). The old
#    table controller/calib_memcached.csv is not touched.
# 3. The fixed limits that the new table gives for each target.
# 4. Controller runs (results/controller/night_ctrl_<date>.csv), REPEATS
#    times, shuffled: the run without a limit, the calibrated fixed limits,
#    the swap controller from the calibrated limit, the swap controller from
#    CTRL_START ("cold"), the PSI controller and the combined controller (both
#    signals: give memory back if either is high, take it only if both are low).
#
# Settings (environment): REPEATS (3), TARGETS ("10 30 100 200"), CALIB_LIMITS,
# POLICIES (controllers besides swap-cold, default "swap psi combined"),
# and memcached's own settings below. Everything printed also goes to
# results/controller/night_<date>.log.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."

# memcached as in the controller's campaigns (6-CPU VM layout).
export DATA_MB=${DATA_MB:-720} ITEM_MB=${ITEM_MB:-2048} MODE=${MODE:-medium} THREADS=${THREADS:-1}
export SERVER_CPUS=${SERVER_CPUS:-1,2} CLIENT_THREADS=${CLIENT_THREADS:-16} CLIENT_CPUS=${CLIENT_CPUS:-3-5}
export WARMUP=${WARMUP:-1} DURATION=${DURATION:-60}
REPEATS=${REPEATS:-3}
TARGETS=${TARGETS:-10 30 100 200}
POLICIES=${POLICIES:-swap psi combined}
# The DRAM limits of the report (run_limits.sh): 97 94 90 85 80 70 60 50% of
# memcached's 993 MiB footprint, the same on every machine.
CALIB_LIMITS=${CALIB_LIMITS:-963M 934M 894M 844M 795M 695M 596M 497M}
STAMP=$(date +%Y%m%d_%H%M)
CALIB_OUT=results/controller/night_calib_$STAMP.csv
TABLE=controller/calib_memcached_$STAMP.csv
CTRL_OUT=results/controller/night_ctrl_$STAMP.csv
LOG=results/controller/night_$STAMP.log
mkdir -p results/controller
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
