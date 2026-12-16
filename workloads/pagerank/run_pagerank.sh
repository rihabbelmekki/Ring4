#!/usr/bin/env bash
# run_pagerank.sh - our PageRank sweeps, like run_stream.sh.
# Run from anywhere on the VM, as the normal user (it asks for sudo).
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
# New runs go to runs/ (ignored by Git). The published ones are in results/pagerank;
# for example, to write the tables of the first runs again:
#   RESULTS_DIR=results/pagerank/old/first-runs ./workloads/pagerank/run_pagerank.sh summary
results_dir=${RESULTS_DIR:-runs/pagerank}
raw_dir=$results_dir/raw
graph=${GRAPH:-graphs/kron22.sg}
scale=${SCALE:-22}
gapbs=${GAPBS_DIR:-workloads/pagerank/gapbs}    # source in the repository
# % of the footprint. Not STREAM's 70-10%: PageRank's data compresses only
# about 1.3:1 and writeback is off, so below about 78% even the compressed
# pool does not fit in memory.high and PageRank stalls (see
# results/pagerank/old/first-runs/README.md).
budgets=(max 95 90 85 80)
repeats=${REPEATS:-3}
trials=${TRIALS:-5}
timeout=${TIMEOUT:-3600}
sweep=(sudo python3 -B workloads/pagerank/sweep.py --binary "$gapbs/pr" --graph "$graph"
       --trials "$trials" --timeout "$timeout" --repeats "$repeats")
saved_readahead="${XDG_RUNTIME_DIR:-/run/user/$UID}/ring4-pagerank-page-cluster"
# Controller runs: more trials, so that a run lasts long enough for the
# controller (it decides every 6 s), and budgets close to 100%: at 95%
# PageRank is already more than 10 times slower.
ctrl_trials=${CTRL_TRIALS:-40}
ctrl_repeats=${CTRL_REPEATS:-2}
ctrl_timeout=${CTRL_TIMEOUT:-1800}
ctrl_budgets=(max 99.5 99 98.5 98 97 96)

usage() {
    cat <<'HELP'
Usage: ./workloads/pagerank/run_pagerank.sh COMMAND

  prepare            Turn off swap readahead (vm.page-cluster=0) after each boot.
  graph              Build pr, converter and pr_no_thp, make the graph (kron 2^22 by default).
  calibrate          Measure the footprint: no limit, 1 2 4 8 threads, no tracer.
  smoke              One traced run at max and at 80% with 4 threads, in /tmp.
  main THREADS       The main sweep with the tracer: all budgets, 3 repeats.
  overhead THREADS   Tracer off and on, paired, all budgets, 3 repeats.
  summary            Write results.txt from raw/*.json.
  compact            Shorten raw/*.json to one record per run (results.txt stays the same).
  restore            Put back the vm.page-cluster value saved by prepare.

Controller:
  ctrl-calib THREADS [BUDGET...]       Fixed budgets close to 100%, longer runs.
  ctrl-table THREADS                   Make the controller's calibration table.
  ctrl THREADS POLICY START TARGET...  The controller (swap, psi or combined) from
                                       START % of the footprint, once per target.

Controller settings, in the environment: CTRL_TRIALS, CTRL_REPEATS, CTRL_TIMEOUT.
CTRL_TAG=-v2 adds -v2 to the output names, to keep earlier runs.

Results go to runs/pagerank, or to the folder in RESULTS_DIR.
Settings: GRAPH, SCALE, GAPBS_DIR, REPEATS, TRIALS, TIMEOUT (environment).
HELP
}

footprint() {
    [[ -f $raw_dir/calibration.json ]] || { echo 'run calibrate first' >&2; exit 2; }
    python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["footprint_mib"])' \
        "$raw_dir/calibration.json"
}

threads_arg() {
    case "${1:-}" in
        1|2|4|8) ;;
        *) echo 'give one thread count: 1, 2, 4 or 8' >&2; exit 2 ;;
    esac
}

write_summary() {
    local files=("$raw_dir"/*.json) draft
    [[ -e ${files[0]} ]] || { echo 'no sweep in raw/ yet' >&2; exit 2; }
    draft=$(mktemp "$results_dir/.results.XXXXXX")
    if python3 -B workloads/pagerank/summary.py "${files[@]}" > "$draft"; then
        mv -- "$draft" "$results_dir/results.txt"
        echo "Summary: $PWD/$results_dir/results.txt"
    else
        rm -f -- "$draft"
        return 1
    fi
}

stage=${1:---help}
if (( $# > 0 )); then shift; fi
case "$stage" in -h|--help|help|prepare|restore|graph) ;; *) mkdir -p "$raw_dir/controller" ;; esac

case "$stage" in
    prepare)
        previous=$(sysctl -n vm.page-cluster)
        if [[ $previous != 0 ]]; then
            [[ -e $saved_readahead ]] || echo "$previous" > "$saved_readahead"
            sudo sysctl -w vm.page-cluster=0
        fi
        echo "vm.page-cluster $(sysctl -n vm.page-cluster)"
        echo "transparent huge pages: $(cat /sys/kernel/mm/transparent_hugepage/enabled 2>/dev/null || echo 'not built')"
        echo "zswap: enabled $(cat /sys/module/zswap/parameters/enabled), $(cat /sys/module/zswap/parameters/compressor)," \
             "pool $(cat /sys/module/zswap/parameters/max_pool_percent)%"
        ;;
    restore)
        if [[ -f $saved_readahead ]]; then
            sudo sysctl -w vm.page-cluster="$(cat "$saved_readahead")"
            rm -- "$saved_readahead"
        else
            echo 'nothing saved by prepare'
        fi
        ;;
    graph)
        if [[ $gapbs == workloads/pagerank/gapbs ]]; then
            make pagerank
        else
            make -C "$gapbs" pr converter
            make workloads/pagerank/pr_no_thp
        fi
        mkdir -p "$(dirname "$graph")"
        [[ -f $graph ]] || "$gapbs/converter" -g "$scale" -b "$graph"
        ls -l "$graph"
        ;;
    calibrate)
        "${sweep[@]}" --threads 1 2 4 8 --budgets max --repeats 1 --tracer off \
            --output "$raw_dir/calibration.json"
        echo "footprint: $(footprint) MiB"
        ;;
    smoke)
        out=$(mktemp -d /tmp/ring4-pagerank-smoke.XXXXXX)
        "${sweep[@]}" --threads 4 --budgets max 80 --repeats 1 --tracer on \
            --footprint "$(footprint)" --output "$out/smoke.json"
        python3 -B workloads/pagerank/summary.py "$out/smoke.json"
        ;;
    main)
        threads_arg "$@"
        "${sweep[@]}" --threads "$1" --budgets "${budgets[@]}" --tracer on \
            --footprint "$(footprint)" --resume --output "$raw_dir/pagerank-$1t.json"
        write_summary
        ;;
    overhead)
        threads_arg "$@"
        "${sweep[@]}" --threads "$1" --budgets "${budgets[@]}" --tracer both \
            --footprint "$(footprint)" --resume --output "$raw_dir/pagerank-overhead-$1t.json"
        write_summary
        ;;
    ctrl-calib)
        threads_arg "$@"
        t=$1; shift
        if (( $# )); then calib_budgets=(max "$@"); else calib_budgets=("${ctrl_budgets[@]}"); fi
        "${sweep[@]}" --threads "$t" --budgets "${calib_budgets[@]}" --tracer off \
            --trials "$ctrl_trials" --repeats "$ctrl_repeats" --timeout "$ctrl_timeout" \
            --footprint "$(footprint)" --resume --output "$raw_dir/controller/ctrl-calib-${t}t.json"
        ;;
    ctrl-table)
        threads_arg "$@"
        python3 -B controller/json_to_sweep.py --app pagerank \
            --out "$results_dir/calibration-runs-$1t.csv" "$raw_dir/controller/ctrl-calib-$1t.json"
        python3 -B controller/calibrate.py --baseline "${CTRL_BASELINE:-mean}" --out "$results_dir/calibration-$1t.csv" \
            "$results_dir/calibration-runs-$1t.csv"
        ;;
    ctrl)
        threads_arg "$@"
        t=$1; policy=${2:-}; start=${3:-}
        case "$policy" in swap|psi|combined) ;; *) echo 'give a policy: swap, psi or combined' >&2; exit 2 ;; esac
        shift 3 || { usage >&2; exit 2; }
        (( $# )) || { echo 'give one or more slowdown targets in percent' >&2; exit 2; }
        table="$results_dir/calibration-${t}t.csv"
        [[ -f $table ]] || { echo "run ctrl-table $t first" >&2; exit 2; }
        # PageRank is very sensitive: move memory.high by 2-4 MiB, not the default 16-32.
        ctrl_extra=${CTRL_EXTRA:---step-mode proportional --ratio-down 0.005 --ratio-up 0.03 --low-fraction 0.8 --start-limit calib --cooldown 0}
        for target in "$@"; do
            "${sweep[@]}" --threads "$t" --budgets "$start" --tracer off \
                --trials "$ctrl_trials" --repeats "$ctrl_repeats" --timeout "$ctrl_timeout" \
                --controller "$policy" --target "$target" --calibration "$table" \
                "--ctrl-extra=$ctrl_extra" \
                --footprint "$(footprint)" --resume \
                --output "$raw_dir/controller/ctrl-${policy}-t${target}-${t}t${CTRL_TAG:-}.json"
        done
        ;;
    summary)
        write_summary
        ;;
    compact)
        # Files from before sweep.py kept one short record per run (like
        # memcached's): drop the 0.1 s samples and the timestamped lines, and
        # keep what summary.py reads from them. results.txt must not change.
        python3 -B - "$raw_dir"/*.json <<'PY'
import json, sys
from pathlib import Path
sys.path.insert(0, 'workloads/pagerank')
from sweep import save, shorten
for name in sys.argv[1:]:
    path = Path(name)
    old = path.read_text()
    data = json.loads(old)
    data['runs'] = [shorten(r) for r in data['runs']]
    if data.get('calibration'):
        data['calibration'] = shorten(data['calibration'])
    save(path, data)
    print(f'{path}: {old.count(chr(10))} -> {path.read_text().count(chr(10))} lines')
PY
        ;;
    -h|--help|help)
        usage
        ;;
    *)
        echo "unknown command: $stage" >&2
        usage >&2
        exit 2
        ;;
esac
