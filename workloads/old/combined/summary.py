#!/usr/bin/env python3
"""Compare each application alone and together with the others.

Usage: summary.py RUN.json...   (the files saved by run_combined.py)

One line per application, level and set of applications running, with the
medians of the runs. "slowdown" compares with the same application alone
without a limit. "together" compares with the same application alone at the
same level: it is what the other applications cost. "zswap time" is the
tracer's compression and decompression time as a share of the window, for one
thread of the application.
"""
import argparse
from collections import defaultdict
import json
from pathlib import Path
from statistics import median


def middle(values):
    values = [value for value in values if value is not None]
    return median(values) if values else None


def number(value, digits=1):
    return "-" if value is None else f"{value:.{digits}f}"


def change(reference, value):
    """How much slower than the reference, in percent."""
    return 100 * (reference / value - 1) if reference and value else None


def bin_range(traces, operation, percentile):
    bins = [trace[operation][percentile] for trace in traces if trace[operation][percentile]]
    if not bins:
        return "-"
    return f"{min(b['min'] for b in bins) / 1000:.1f}-{max(b['max'] for b in bins) / 1000:.1f}"


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("runs", nargs="+", type=Path)
    args = parser.parse_args()

    groups = defaultdict(list)      # (application, level, applications running) -> results
    not_ready = 0
    for path in args.runs:
        run = json.loads(path.read_text())
        not_ready += bool(run["system"]["not_ready"])
        for name, result in run["results"].items():
            groups[name, run["level_percent"], ",".join(run["apps"])].append(result)
    speed = {key: middle(result["throughput"] for result in results) for key, results in groups.items()}

    print("app  level_%  running  runs  throughput  unit  slowdown_%  together_%  PSI_full_%  zswpin/s  "
          "avg_MiB  comp_mean_us  decomp_mean_us  comp_P95_us  decomp_P95_us  store_ratio  zswap_time_%  "
          "trace_count_diff_%")
    for key in sorted(groups, key=lambda key: (key[0], -key[1], key[2].count(","), key[2])):
        name, level, running = key
        results = groups[key]
        traces = [result["zswap_trace"] for result in results if result.get("zswap_trace")]
        active = [trace for trace in traces if trace["compression"]["operations"]]
        busy = middle(
            100 * (trace["compression"]["cumulative_duration_ns"] + trace["decompression"]["cumulative_duration_ns"])
            / (result["window_seconds"] * 1e9 * result["threads"])
            for result in results if (trace := result.get("zswap_trace")))
        print(name, level, running, len(results), number(speed[key], 0), results[0]["throughput_unit"],
              number(change(speed.get((name, 100, name)), speed[key])),
              number(change(speed.get((name, level, name)), speed[key])) if running != name else "-",
              number(middle(result["memory_psi_percent"]["full"] for result in results)),
              number(middle(result["swap_pages"]["zswpin"] / result["window_seconds"] for result in results), 0),
              number(middle(result["memory_bytes"]["average"] for result in results
                            if result["memory_bytes"]["average"]) / 2**20
                     if any(result["memory_bytes"]["average"] for result in results) else None),
              number(middle(trace["compression"]["mean_ns"] for trace in active) / 1000 if active else None),
              number(middle(trace["decompression"]["mean_ns"] for trace in active
                            if trace["decompression"]["mean_ns"]) / 1000
                     if any(trace["decompression"]["mean_ns"] for trace in active) else None),
              bin_range(active, "compression", "p95_bin_ns"), bin_range(active, "decompression", "p95_bin_ns"),
              number(middle(trace["store_ratio"] for trace in active), 2),
              number(busy), number(middle(trace["largest_count_difference_percent"] for trace in traces), 2),
              sep="  ")
    if not_ready:
        print(f"\n{not_ready} run(s) were made on a VM that was not set up for benchmarks (see system.not_ready).")


if __name__ == "__main__":
    main()
