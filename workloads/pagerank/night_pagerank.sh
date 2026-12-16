#!/bin/bash
# night_pagerank.sh - PageRank with 1 thread: the controller's calibration,
# then the controller with it, in one go, without anyone at the keyboard.
#   tmux new -s night
#   bash workloads/pagerank/night_pagerank.sh
# It asks for the sudo password once at the start.
#
# 0. graph         builds PageRank and its graph, and measures the footprint,
#                  if that was not done yet
# 1. calibration   the budgets of run_limits.sh (run_pagerank.sh ctrl-calib 1)
# 2. table         calibration-1t.csv (mean of the unlimited
#                  runs as the reference of the slowdown)
# 3. baseline      PageRank without a limit, as long as the controlled runs
# 4. fixed         the fixed budget that the table gives for each target
# 5. controller    swap, psi and combined, each target (run_pagerank.sh ctrl 1 ...)
# A step that fails is reported and the next one still runs.
#
# Settings (environment): TARGETS ("10 30 100 200"), POLICIES ("swap psi combined"),
# CTRL_REPEATS (calibration 3, other steps 2), CTRL_TRIALS (40).
# Results: raw/controller/ and calibration-1t.csv in runs/pagerank (or RESULTS_DIR).
# Everything printed also goes to raw/controller/night_<date>.log.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
export RESULTS_DIR=${RESULTS_DIR:-runs/pagerank}
TARGETS=${TARGETS:-10 30 100 200}
POLICIES=${POLICIES:-swap psi combined}
TRIALS=${CTRL_TRIALS:-40}
REPEATS=${CTRL_REPEATS:-2}
GRAPH=${GRAPH:-graphs/kron22.sg}
RAW=$RESULTS_DIR/raw/controller
TABLE=$RESULTS_DIR/calibration-1t.csv
LOG=$RAW/night_$(date +%Y%m%d_%H%M).log
mkdir -p "$RAW"
exec > >(tee -a "$LOG") 2>&1

step() { echo; echo "== $(date '+%F %T') $*"; }
run() { "$@" || echo "!! failed (exit code $?): $*"; }

step "night run of PageRank, commit $(git log --oneline -1)"
sudo -v || exit 1
while sleep 60; do sudo -n -v; done &       # keep sudo valid all night
KEEPER=$!
trap 'kill $KEEPER 2> /dev/null' EXIT
run ./workloads/pagerank/run_pagerank.sh prepare

step "0. graph and footprint"
[ -f "$GRAPH" ] || run ./workloads/pagerank/run_pagerank.sh graph
[ -f "$RESULTS_DIR/raw/calibration.json" ] || run ./workloads/pagerank/run_pagerank.sh calibrate
FOOTPRINT=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["footprint_mib"])' \
    "$RESULTS_DIR/raw/calibration.json") || { echo "no footprint, stopping"; exit 1; }
echo "footprint: $FOOTPRINT MiB"
sweep=(sudo python3 -B workloads/pagerank/sweep.py --binary workloads/pagerank/gapbs/pr --graph "$GRAPH"
       --threads 1 --tracer off --trials "$TRIALS" --timeout 1800 --footprint "$FOOTPRINT" --resume)

# The budgets of the fixed-limit runs (run_limits.sh), in % of the footprint.
CALIB_BUDGETS=${CALIB_BUDGETS:-99.9 99.8 99.6 99.4 99.2 99 98 95}

step "1. calibration: no limit and budgets $CALIB_BUDGETS %, ${CTRL_REPEATS:-3} repeats"
CTRL_REPEATS=${CTRL_REPEATS:-3} run ./workloads/pagerank/run_pagerank.sh ctrl-calib 1 $CALIB_BUDGETS

step "2. calibration table"
run ./workloads/pagerank/run_pagerank.sh ctrl-table 1
[ -f "$TABLE" ] || { echo "no calibration table, stopping"; exit 1; }
cat "$TABLE"

step "3. baseline: no limit, $TRIALS trials, $REPEATS repeats"
run "${sweep[@]}" --budgets max --repeats "$REPEATS" --output "$RAW/night-baseline-1t.json"

step "4. calibrated fixed budgets"
BUDGETS=$(python3 - "$TABLE" "$FOOTPRINT" $TARGETS <<'EOF'
import sys
sys.path.insert(0, "controller")
from controller import limit_for_slowdown
table, footprint = sys.argv[1], float(sys.argv[2])
seen = []
for t in sys.argv[3:]:
    mib = limit_for_slowdown(table, float(t))
    budget = min(99.99, round(mib / footprint * 100, 2))
    print(f"target {t}%: {mib:.1f} MiB = {budget:g}% of {footprint:g} MiB", file=sys.stderr)
    if budget not in seen:   # a steep curve can give two targets one budget
        seen.append(budget)
print(" ".join(f"{b:g}" for b in seen))
EOF
)
[ -n "$BUDGETS" ] && run "${sweep[@]}" --budgets $BUDGETS --repeats "$REPEATS" \
    --output "$RAW/night-fixed-1t.json"

for policy in $POLICIES; do
    step "5. controller $policy, targets $TARGETS, $REPEATS repeats"
    CTRL_REPEATS=$REPEATS run ./workloads/pagerank/run_pagerank.sh ctrl 1 "$policy" max $TARGETS
done

step "done; results in $RAW and $TABLE"
