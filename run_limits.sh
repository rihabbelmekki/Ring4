#!/bin/bash
# run_limits.sh - the fixed-limit runs of the report, one block after the other:
#   memcached, pagerank, stream   each application alone, 8 memory limits, with
#                                 1, 2, 4 and 8 threads, 3 repeats, tracer on
#   together                      1 thread each, 3 repeats: each application
#                                 alone and the three at the same time without
#                                 a limit, then the three in a parent cgroup
#                                 limited to 90% and 80% of their memory
#                                 (workloads/together)
# It takes several hours and asks for the sudo password once at the start.
# Start it inside screen, so that it survives a closed terminal:
#   screen -S limits bash run_limits.sh
# One block or several:  bash run_limits.sh memcached together
# Running it again continues pagerank and stream where they stopped (--resume);
# memcached and together start again.
#
# Results: runs/memcached, runs/pagerank/limits, runs/stream/limits and
# runs/together (ignored by Git). Everything printed also goes to
# runs/run_limits_*.txt.
export LC_ALL=C
cd "$(dirname "${BASH_SOURCE[0]}")" || exit 1
BLOCKS=${*:-memcached pagerank stream together}
mkdir -p runs
LOG=runs/run_limits_$(date +%F_%H%M).txt

# Limits. Why these values: where each application's slowdown changes the most.
# memcached: 97 94 90 85 80 70 60 50% of its 993 MiB footprint.
# pagerank: % of the footprint that its calibration run measures on this machine.
# stream: 99 97 95 90 80 70 50 30% of its 513 MiB footprint, in MiB.
MEMCACHED_LIMITS="none 963M 934M 894M 844M 795M 695M 596M 497M"
PAGERANK_BUDGETS="max 99.9 99.8 99.6 99.4 99.2 99 98 95"
STREAM_LIMITS="max 508 498 489 463 411 360 257 154"

run() {
    echo
    echo "+ $(date '+%F %T') $*"
    "$@"
    echo "+ $(date '+%F %T') finished with exit code $?"
}

exec > >(tee -a "$LOG") 2>&1
echo "log: $LOG"
echo "blocks: $BLOCKS"
echo "commit: $(git log --oneline -1)"
git status --short --untracked-files=no

if [ "$(cat /proc/sys/vm/page-cluster)" != 0 ] ||
   [ "$(systemctl show "user@$UID.service" -P ManagedOOMMemoryPressure)" != auto ]; then
    echo "Set these first (they are lost when the machine restarts):"
    echo "  sudo sysctl -w vm.page-cluster=0"
    echo "  sudo systemctl set-property --runtime user@$UID.service ManagedOOMMemoryPressure=auto"
    exit 1
fi

sudo -v || exit 1
while sleep 60; do sudo -n -v; done &    # keep sudo valid until the end
KEEPER=$!
trap 'kill $KEEPER 2> /dev/null' EXIT

run make memcached pagerank
[ -f graphs/kron22.sg ] || run ./workloads/pagerank/run_pagerank.sh graph

for block in $BLOCKS; do
    case $block in
    memcached)
        for threads in 1 2 4 8; do
            run env THREADS=$threads LIMITS="$MEMCACHED_LIMITS" bash workloads/memcached/run_series.sh
        done
        ;;
    pagerank)
        out=runs/pagerank/limits
        sweep=(sudo python3 -B workloads/pagerank/sweep.py --binary workloads/pagerank/gapbs/pr
               --graph graphs/kron22.sg --trials 5 --timeout 3600)
        [ -f "$out/calibration.json" ] ||
            run "${sweep[@]}" --threads 1 2 4 8 --budgets max --repeats 1 --tracer off \
                --output "$out/calibration.json"
        footprint=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["footprint_mib"])' \
            "$out/calibration.json")
        echo "pagerank footprint: $footprint MiB"
        [ -n "$footprint" ] || continue
        for threads in 1 2 4 8; do
            run "${sweep[@]}" --threads $threads --budgets $PAGERANK_BUDGETS --repeats 3 --tracer on \
                --footprint "$footprint" --resume --output "$out/pagerank-${threads}t.json"
        done
        ;;
    stream)
        for threads in 1 2 4 8; do
            run python3 -B workloads/stream/benchmark.py --threads $threads --limits $STREAM_LIMITS \
                --repeats 3 --tracer on --timeout 3600 --resume \
                --output "runs/stream/limits/stream-${threads}t.json"
        done
        ;;
    together)
        # Without a limit first. Each application alone in the same way is
        # the baseline of the run with the three.
        for repeat in 1 2 3; do
            for apps in memcached stream pagerank "memcached stream pagerank"; do
                run env APPS="$apps" TRACE=1 bash workloads/together/run_together.sh
            done
        done
        # Then one limit for the three together, on a parent cgroup: 90% and 80%
        # of the memory that the three used in the last run above.
        total=$(python3 -c 'import json, sys; d = json.load(open(sys.argv[1]))
print(sum(d[a]["memory_average"] for a in ("memcached", "stream", "pagerank")) // 2**20)' \
            "$(ls runs/together/*.json | tail -1)")
        echo "memory of the three together without a limit: $total MiB"
        [ -n "$total" ] || continue
        for percent in 90 80; do
            for repeat in 1 2 3; do
                run env TOTAL_LIMIT=$((total * percent / 100))M TRACE=1 bash workloads/together/run_together.sh
            done
        done
        ;;
    *)
        echo "unknown block: $block"
        ;;
    esac
done

echo
echo "+ $(date '+%F %T') all blocks done"
