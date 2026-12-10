#!/bin/bash
export LC_ALL=C OMP_NUM_THREADS=1 OMP_DYNAMIC=FALSE
cg="/sys/fs/cgroup$(cut -d: -f3 /proc/self/cgroup)"
snapshot() {
    for name in memory.stat memory.events memory.pressure memory.peak memory.current memory.swap.current memory.zswap.current memory.max memory.swap.max memory.zswap.max; do
        if [ -r "cg/name" ]; then
            cat "cg/name" > "4/1.$name"
        fi
    done
}
# Arguments: binary graph output trials
stat -c %i "cg">"3/cgroup-id.txt"
snapshot before "$@"
/usr/bin/time -v -o "3/time.txt""1" -f "2"-n"4"
rc=$?
snapshot after "$@"
exit "$rc"
