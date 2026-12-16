#!/bin/bash
# run_pageout.sh - run pageout_test under the tracer and print the kernel's
# counters next to the tracer's output for the test cgroup. Run as root.
#
#   run_pageout.sh [self|external|writeback]
#
#   self       pageout_test pages its own memory out
#   external   another process (tee) reclaims the test cgroup's memory
#              through memory.reclaim
#   writeback  like self, with a tiny memory.zswap.max, so that zswap has to
#              write entries to the disk swap device
#
# Without an argument, all three run.

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
BT=$ROOT/tracer/bpftrace/zswaplat.bt
TEST=$ROOT/tracer/tests/pageout_test
CGROOT=${CGROOT:-/sys/fs/cgroup}
PAGES=${PAGES:-25600}

# kernel_stats CGROUP LABEL: the zswap and swap lines of the cgroup's memory.stat
kernel_stats() {
    echo "-- kernel, $2:"
    grep -E '^(zswpout|zswpin|zswpwb|zswapped|zswap|pswpout|pswpin) ' "$1/memory.stat"
}

# show_maps ID FILE: the tracer's maps for one cgroup, histograms included
show_maps() {
    awk -v a="[${1}]" -v b="[${1}," '
        /^@/ { show = index($0, a) || index($0, b) }
        /^$/ { show = 0 }
        show' "$2"
}

# wait_for FILE TEXT: wait up to 20 s for TEXT to appear in FILE
wait_for() {
    local i
    for i in $(seq 100); do
        grep -qF "$2" "$1" 2> /dev/null && return 0
        sleep 0.2
    done
    return 1
}

# new_cgroup NAME: create a cgroup and print its path
new_cgroup() {
    mkdir "$CGROOT/$1" && echo "$CGROOT/$1"
}

# start_tracer OUTFILE: run the tracer in the background, wait until attached
start_tracer() {
    bpftrace "$BT" > "$1" 2>&1 &
    BT_PID=$!
    wait_for "$1" "Attached" || { echo "tracer did not attach:"; cat "$1"; return 1; }
}

# Ctrl-C makes bpftrace print its maps
stop_tracer() {
    kill -INT "$BT_PID"
    wait "$BT_PID" 2>/dev/null
    BT_PID=
}

# start_test CGROUP OUTFILE [hold]: start pageout_test inside the cgroup.
# Its input is a FIFO (fd 3), so the script can press Enter for it.
start_test() {
    FIFO=$WORK/fifo
    mkfifo "$FIFO"
    exec 3<>"$FIFO"
    (
        echo "$BASHPID" > "$1/cgroup.procs"
        exec "$TEST" "$PAGES" medium ${3:-} < "$FIFO" > "$2"
    ) &
    TEST_PID=$!
}

press_enter_and_wait() {
    echo >&3
    wait "$TEST_PID"
    exec 3>&-
    rm -f "$FIFO"
}

# run MODE: one scenario
run() {
    local mode=$1 cg id out prog
    out=$WORK/$mode.bt
    prog=$WORK/$mode.out
    cg=$(new_cgroup "pageout-$$-$mode") || return 1
    id=$(stat -c %i "$cg")
    echo "== $mode (cgroup $id) =="
    # A tiny pool limit makes zswap write older entries to the disk (writeback).
    [ "$mode" = writeback ] && echo 10M > "$cg/memory.zswap.max"

    start_tracer "$out" || return 1
    if [ "$mode" = external ]; then
        start_test "$cg" "$prog" hold
        wait_for "$prog" "resident" || echo "test program did not report"
        echo 100M | tee "$cg/memory.reclaim" > /dev/null || true
    else
        start_test "$cg" "$prog"
        wait_for "$prog" "paged out" || echo "test program did not report"
    fi
    kernel_stats "$cg" "after the page-out"
    press_enter_and_wait
    stop_tracer

    kernel_stats "$cg" "after the read-back"
    echo "-- tracer, cgroup $id:"
    show_maps "$id" "$out"
}

cleanup() {
    [ -n "${BT_PID:-}" ] && kill -INT "$BT_PID" 2>/dev/null
    { exec 3>&-; } 2>/dev/null
    rmdir "$CGROOT"/pageout-$$-* 2>/dev/null
    rm -rf "$WORK"
}

main() {
    [ "$(id -u)" -eq 0 ] || { echo "run as root: sudo $0"; exit 1; }
    [ -x "$TEST" ] || { echo "build the test program first: make"; exit 1; }
    set -m    # job control: otherwise the background tracer ignores Ctrl-C
    WORK=$(mktemp -d)
    trap cleanup EXIT

    case "${1:-all}" in
    (self|external|writeback)    run "$1" ;;
    (all|both)    run self; echo; run external; echo; run writeback ;;
    (*)        echo "usage: $0 [self|external|writeback]"; exit 1 ;;
    esac
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
    main "$@"
fi
