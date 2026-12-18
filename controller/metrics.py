"""Read the memory files of a cgroup: pressure (PSI), current use and counters.

Run on its own, it prints them for the current shell.
"""
from pathlib import Path


def read_psi(cgroup_path):
    """Read memory pressure metrics for a cgroup."""
    psi_file = Path(cgroup_path) / "memory.pressure"
    result = {}

    with psi_file.open() as file:
        for line in file:
            parts = line.strip().split()
            category = parts[0]

            values = {}
            for item in parts[1:]:
                key, value = item.split("=")
                values[key] = (
                    int(value) if key == "total"
                    else float(value)
                )

            result[category] = values

    return result


def read_memory_current(cgroup_path):
    """Read current memory usage in bytes."""
    memory_file = Path(cgroup_path) / "memory.current"
    return int(memory_file.read_text().strip())


def read_memory_stat(cgroup_path):
    """Read memory.stat counters for a cgroup."""
    stat_file = Path(cgroup_path) / "memory.stat"
    result = {}

    for line in stat_file.read_text().splitlines():
        key, value = line.split()
        result[key] = int(value)

    return result


if __name__ == "__main__":
    relative_path = next(
        line.split("::", 1)[1]
        for line in Path("/proc/self/cgroup").read_text().splitlines()
        if line.startswith("0::")
    )
    cgroup = Path("/sys/fs/cgroup") / relative_path.lstrip("/")

    psi = read_psi(cgroup)
    memory = read_memory_current(cgroup)

    print("Memory PSI:", psi)
    print("Memory usage:", memory / (1024 ** 2), "MiB")
