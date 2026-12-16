#!/usr/bin/env bash
# run_stream.sh - set up the VM for STREAM, and run its sweeps, its calibration
# and the controller on it. Without arguments it prints the commands.
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
# New runs go to runs/ (ignored by Git). The published ones are in results/stream;
# for example, to write the summary of the first runs again:
#   RESULTS_DIR=results/stream/old/first-runs ./workloads/stream/run_stream.sh summary
results_dir=${RESULTS_DIR:-runs/stream}
raw_dir="$results_dir/raw"
runner=(python3 -B workloads/stream/benchmark.py)
summarizer=(python3 -B workloads/stream/summary.py)
threads=(1 2 4 8)
default_limits=(max 489 463 360 257 154 51)
trial_timeout=3600
# Calibration runs: more rounds than the default 10, so that each run lasts longer.
ctrl_iterations=${CTRL_ITER:-300}
# Runs with the controller: longer, so that a decision every 6 s still leaves it
# enough decisions (1000 STREAM rounds take about 70 s without a limit).
ctrl_run_iterations=${CTRL_RUN_ITER:-1000}
ctrl_repeats=${CTRL_REPEATS:-2}
ctrl_timeout=${CTRL_TIMEOUT:-900}
# Close to the 513 MiB footprint: at 489 MiB (95%) STREAM is already ~57x slower.
ctrl_limits=(513 512 511 510 508 505)
runtime_dir="${XDG_RUNTIME_DIR:-/run/user/$UID}"
user_service="user@$UID.service"
saved_oomd_policy="$runtime_dir/ring4-benchmark-oomd.policy"
saved_readahead="$runtime_dir/ring4-stream-page-cluster"

usage() {
    cat <<'HELP'
Usage: ./workloads/stream/run_stream.sh COMMAND

  prepare                  Set up the VM for benchmarking.
  calibrate                Try the preset memory limits without tracing.
  smoke LIMIT_MIB          Check tracing at max and the given limit. Uses /tmp.
  main THREADS [LIMIT...]  Run or resume zswap with 1, 2, 4, or 8 threads.
  disk [LIMIT...]          Run the disk-swap sweep.
  summary                  Update summary.txt from raw/*.json or raw/*.json.gz.
  restore                  Restore the VM settings saved by prepare.

Controller:
  ctrl-calib THREADS [LIMIT...]        Fixed limits close to 100% with longer runs.
  ctrl-table THREADS                   Make the controller's calibration table.
  ctrl THREADS POLICY START TARGET...  The controller (swap, psi or combined) from
                                       START MiB, once per slowdown target.

Controller settings, in the environment: CTRL_ITER (rounds of the calibration
runs), CTRL_RUN_ITER (rounds of the runs with the controller), CTRL_INTERVAL,
CTRL_REPEATS, CTRL_TIMEOUT. CTRL_TAG=-v2 adds -v2 to the output names, to keep
earlier runs.

Results go to runs/stream, or to the folder in RESULTS_DIR.

Optional memory limits are in MiB. Some commands require sudo.
HELP
}

require_limits() {
    if (( $# == 0 )); then
        printf '%s\n' 'Provide one or more numeric memory limits in MiB.' >&2
        exit 2
    fi
    local limit
    for limit in "$@"; do
        if [[ ! $limit =~ ^[0-9]+([.][0-9]+)?$ ]]; then
            printf 'Use a numeric MiB limit, got %s.\n' "$limit" >&2
            exit 2
        fi
    done
}

result_path() {
    local run_file=$1
    if [[ ! -e "$raw_dir/$run_file" && -e "$results_dir/$run_file" ]]; then
        printf '%s/%s\n' "$results_dir" "$run_file"
        return
    fi
    printf '%s/%s\n' "$raw_dir" "$run_file"
}

write_summary() {
    local run_file run_path draft_summary
    local saved_runs=()
    for run_file in calibration.json stream-zstd.json stream-zstd-{1,2,4,8}t.json stream-disk.json; do
        run_path=$(result_path "$run_file")
        [[ -f $run_path ]] || run_path+=.gz
        if [[ -f $run_path ]]; then
            saved_runs+=("$run_path")
        fi
    done
    if (( ${#saved_runs[@]} == 0 )); then
        printf '%s\n' 'Run calibration or a benchmark stage first.' >&2
        return 1
    fi
    draft_summary=$(mktemp "$results_dir/.summary.XXXXXX")
    if "${summarizer[@]}" "${saved_runs[@]}" > "$draft_summary"; then
        mv -- "$draft_summary" "$results_dir/summary.txt"
        printf 'Summary: %s/%s/summary.txt\n' "$PWD" "$results_dir"
    else
        rm -f -- "$draft_summary"
        return 1
    fi
}

read_oomd_policy() {
    systemctl show "$user_service" --property=ManagedOOMMemoryPressure --value
}

set_oomd_policy() {
    sudo systemctl set-property --runtime "$user_service" "ManagedOOMMemoryPressure=$1"
    if [[ $(read_oomd_policy) != "$1" ]]; then
        printf 'Could not verify the oomd policy for %s.\n' "$user_service" >&2
        return 1
    fi
}

prepare_oomd() {
    local current_policy
    current_policy=$(read_oomd_policy)
    case "$current_policy" in
        auto) printf '%s: oomd policy is already auto.\n' "$user_service"; return ;;
        kill) ;;
        *) printf 'Unexpected oomd policy for %s: %s\n' "$user_service" "$current_policy" >&2; return 1 ;;
    esac
    if [[ ! -e "$saved_oomd_policy" ]]; then
        (umask 077; set -o noclobber; printf '%s\n' "$current_policy" > "$saved_oomd_policy")
    fi
    set_oomd_policy auto
    printf '%s: oomd policy set to auto for benchmarking.\n' "$user_service"
}

restore_oomd() {
    if [[ ! -f "$saved_oomd_policy" ]]; then
        printf '%s: no oomd policy was saved by prepare.\n' "$user_service"
        return
    fi
    local current_policy original_policy
    read -r original_policy < "$saved_oomd_policy"
    case "$original_policy" in
        auto|kill) ;;
        *) printf 'Invalid saved oomd policy: %s\n' "$original_policy" >&2; return 1 ;;
    esac
    current_policy=$(read_oomd_policy)
    if [[ $current_policy != "$original_policy" ]]; then
        set_oomd_policy "$original_policy"
    fi
    rm -- "$saved_oomd_policy"
    printf '%s: restored oomd policy to %s.\n' "$user_service" "$original_policy"
}

set_readahead() {
    sudo sysctl -w "vm.page-cluster=$1"
    if [[ $(sysctl -n vm.page-cluster) != "$1" ]]; then
        printf '%s\n' 'Could not verify the swap readahead setting.' >&2
        return 1
    fi
}

prepare_readahead() {
    local previous
    previous=$(sysctl -n vm.page-cluster)
    if [[ $previous == 0 ]]; then
        printf '%s\n' 'vm.page-cluster is already 0.'
        return
    fi
    if [[ ! -e "$saved_readahead" ]]; then
        (umask 077; set -o noclobber; printf '%s\n' "$previous" > "$saved_readahead")
    fi
    set_readahead 0
}

restore_readahead() {
    if [[ ! -f "$saved_readahead" ]]; then
        printf '%s\n' 'No swap readahead setting was saved by prepare.'
        return
    fi
    local previous
    read -r previous < "$saved_readahead"
    if [[ ! $previous =~ ^[0-9]+$ ]]; then
        printf 'Invalid saved swap readahead value: %s\n' "$previous" >&2
        return 1
    fi
    set_readahead "$previous"
    rm -- "$saved_readahead"
}

stage=${1:---help}
if (( $# > 0 )); then
    shift
fi

case "$stage" in -h|--help|help|prepare|restore|smoke) ;; *) mkdir -p "$raw_dir/controller" ;; esac

case "$stage" in
    prepare|restore)
        (( $# == 0 )) || { usage >&2; exit 2; }
        if (( EUID == 0 )); then
            printf '%s\n' 'Run this as the VM user running STREAM, without sudo in front of the script.' >&2
            exit 2
        fi
        "${stage}_oomd"
        "${stage}_readahead"
        ;;
    calibrate)
        (( $# == 0 )) || { usage >&2; exit 2; }
        "${runner[@]}" --threads "${threads[@]}" \
            --limits "${default_limits[@]}" \
            --repeats 1 --tracer off --timeout "$trial_timeout" --output "$(result_path "calibration.json")"
        write_summary
        ;;
    smoke)
        (( $# == 1 )) || { usage >&2; exit 2; }
        require_limits "$@"
        sudo -v
        smoke_scratch=$(mktemp -d /tmp/ring4-stream-smoke.XXXXXX)
        "${runner[@]}" --threads 8 --limits max "$1" --repeats 1 \
            --tracer on --timeout "$trial_timeout" --output "$smoke_scratch/smoke.json"
        "${summarizer[@]}" "$smoke_scratch/smoke.json"
        ;;
    ctrl-calib)
        case "${1:-}" in 1|2|4|8) thread_count=$1 ;; *) echo 'Give one thread count: 1, 2, 4 or 8.' >&2; exit 2 ;; esac
        shift
        if (( $# )); then require_limits "$@"; calib_limits=("$@"); else calib_limits=("${ctrl_limits[@]}"); fi
        "${runner[@]}" --threads "$thread_count" --limits max "${calib_limits[@]}" \
            --repeats "$ctrl_repeats" --iterations "$ctrl_iterations" --tracer off \
            --timeout "$ctrl_timeout" --output "$raw_dir/controller/ctrl-calib-${thread_count}t.json" --resume
        ;;
    ctrl-table)
        case "${1:-}" in 1|2|4|8) thread_count=$1 ;; *) echo 'Give one thread count: 1, 2, 4 or 8.' >&2; exit 2 ;; esac
        python3 -B controller/json_to_sweep.py --app stream --out "$results_dir/calibration-runs-${thread_count}t.csv" \
            "$raw_dir/controller/ctrl-calib-${thread_count}t.json"
        python3 -B controller/calibrate.py --baseline "${CTRL_BASELINE:-mean}" --out "$results_dir/calibration-${thread_count}t.csv" \
            "$results_dir/calibration-runs-${thread_count}t.csv"
        ;;
    ctrl)
        case "${1:-}" in 1|2|4|8) thread_count=$1 ;; *) echo 'Give one thread count: 1, 2, 4 or 8.' >&2; exit 2 ;; esac
        policy=${2:-}; start=${3:-}
        case "$policy" in swap|psi|combined) ;; *) echo 'Give a policy: swap, psi or combined.' >&2; exit 2 ;; esac
        shift 3 || { usage >&2; exit 2; }
        require_limits "$start"
        (( $# )) || { echo 'Give one or more slowdown targets in percent.' >&2; exit 2; }
        table="$results_dir/calibration-${thread_count}t.csv"
        [[ -f $table ]] || { echo "Run ctrl-table $thread_count first." >&2; exit 2; }
        # STREAM is very sensitive: take memory in steps of at most 0.5% (2-3 MiB),
        # give back 3% at once. One decision every 6 s, like memcached and PageRank.
        export CTRL_INTERVAL=${CTRL_INTERVAL:-6}
        export CTRL_EXTRA=${CTRL_EXTRA:---step-mode proportional --ratio-down 0.005 --ratio-up 0.03 --low-fraction 0.8 --start-limit calib --cooldown 0}
        for target in "$@"; do
            "${runner[@]}" --threads "$thread_count" --limits "$start" \
                --repeats "$ctrl_repeats" --iterations "$ctrl_run_iterations" --tracer off \
                --timeout "$ctrl_timeout" --controller "$policy" --target "$target" \
                --calibration "$table" --ctrl-min "${CTRL_MIN:-64}" \
                --output "$raw_dir/controller/ctrl-${policy}-t${target}-${thread_count}t${CTRL_TAG:-}.json" --resume
        done
        ;;
    main)
        case "${1:-}" in
            1|2|4|8) thread_count=$1 ;;
            *)
                printf '%s\n' 'Use main with one thread count: 1, 2, 4, or 8.' >&2
                exit 2
                ;;
        esac
        shift
        if [[ $(sysctl -n vm.page-cluster) != 0 ]]; then
            printf '%s\n' 'Run ./workloads/stream/run_stream.sh prepare before main.' >&2
            exit 2
        fi
        if (( $# == 0 )); then
            set -- "${default_limits[@]}"
        else
            require_limits "$@"
            set -- max "$@"
        fi
        sudo -v
        "${runner[@]}" --threads "$thread_count" --limits "$@" \
            --repeats 3 --tracer both --timeout "$trial_timeout" --resume \
            --output "$(result_path "stream-zstd-${thread_count}t.json")"
        write_summary
        ;;
    disk)
        if (( $# == 0 )); then
            set -- "${default_limits[@]}"
        else
            require_limits "$@"
        fi
        sudo -v
        "${runner[@]}" --threads "${threads[@]}" --limits "$@" \
            --repeats 3 --tracer off --zswap off --timeout "$trial_timeout" --output "$(result_path "stream-disk.json")"
        write_summary
        ;;
    summary)
        (( $# == 0 )) || { usage >&2; exit 2; }
        write_summary
        ;;
    -h|--help|help)
        usage
        ;;
    *)
        printf 'Unknown stage: %s\n' "$stage" >&2
        usage >&2
        exit 2
        ;;
esac
