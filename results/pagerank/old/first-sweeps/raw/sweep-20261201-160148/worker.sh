#!/bin/bash
export LC_ALL=C OMP_NUM_THREADS=1 OMP_DYNAMIC=FALSE

binary="$1"
graph="$2"
out="$3"
trials="$4"

cg="/sys/fs/cgroup$(cut -d: -f3 /proc/self/cgroup)"

snapshot() {
    for name in memory.stat memory.events memory.pressure memory.peak memory.current memory.swap.current memory.zswap.current memory.max memory.swap.max memory.zswap.max; do
        if [ -r "$cg/$name" ]; then
            cat "$cg/$name" > "$out/$1.$name"
        fi
    done
}

stat -c %i "$cg" > "$out/cgroup-id.txt"
snapshot before

/usr/bin/time -v -o "$out/time.txt" \
    "$binary" -f "$graph" -n "$trials"
rc=$?

snapshot after
exit "$rc"
