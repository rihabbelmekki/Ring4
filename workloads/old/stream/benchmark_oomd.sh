#!/usr/bin/env bash
set -euo pipefail

usage() {
    cat <<'HELP'
Usage: ./benchmark_oomd.sh status|prepare|restore

  status   Show the memory-pressure policy for your user service.
  prepare  Save the current policy and temporarily set it to auto.
  restore  Put back the policy saved by prepare.

Run this as the VM user who runs the benchmarks. The script asks for sudo
when changing the policy. One prepare covers all benchmark apps run by
that user. Restore after the last run. The override also expires at reboot.
HELP
}

if (( $# > 1 )); then
    usage >&2
    exit 2
fi
case "${1:---help}" in
    -h|--help|help) usage; exit ;;
    status|prepare|restore) action=$1 ;;
    *) usage >&2; exit 2 ;;
esac

uid=$(id -u)
if [[ $uid == 0 ]]; then
    printf '%s\n' 'Run this as your normal VM user, without sudo in front of the script.' >&2
    exit 2
fi

unit="user@$uid.service"
saved_policy="${XDG_RUNTIME_DIR:-/run/user/$uid}/ring4-benchmark-oomd.policy"

read_policy() {
    systemctl show "$unit" --property=ManagedOOMMemoryPressure --value
}

set_policy() {
    sudo systemctl set-property --runtime "$unit" "ManagedOOMMemoryPressure=$1"
    if [[ $(read_policy) != "$1" ]]; then
        printf 'Could not verify the policy for %s.\n' "$unit" >&2
        return 1
    fi
}

current_policy=$(read_policy)
case "$current_policy" in
    auto|kill) ;;
    *) printf 'Unexpected policy for %s: %s\n' "$unit" "$current_policy" >&2; exit 1 ;;
esac

case "$action" in
    status)
        printf '%s: ManagedOOMMemoryPressure=%s\n' "$unit" "$current_policy"
        if [[ -f "$saved_policy" ]]; then
            printf 'Saved policy for restore: %s\n' "$(cat -- "$saved_policy")"
        fi
        ;;
    prepare)
        if [[ $current_policy == auto ]]; then
            printf '%s: already set to auto.\n' "$unit"
            exit 0
        fi
        if [[ ! -e "$saved_policy" ]]; then
            (umask 077; set -o noclobber; printf '%s\n' "$current_policy" > "$saved_policy")
        fi
        set_policy auto
        printf '%s: temporarily set to auto. Run restore after benchmarking.\n' "$unit"
        ;;
    restore)
        if [[ ! -f "$saved_policy" ]]; then
            printf '%s: no saved policy. Current value is %s.\n' "$unit" "$current_policy"
            exit 0
        fi
        original_policy=$(cat -- "$saved_policy")
        case "$original_policy" in
            auto|kill) ;;
            *) printf 'Invalid saved policy: %s\n' "$original_policy" >&2; exit 1 ;;
        esac
        if [[ $current_policy != "$original_policy" ]]; then
            set_policy "$original_policy"
        fi
        rm -- "$saved_policy"
        printf '%s: restored ManagedOOMMemoryPressure=%s.\n' "$unit" "$original_policy"
        ;;
esac
