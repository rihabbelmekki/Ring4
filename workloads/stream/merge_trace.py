#!/usr/bin/env python3
"""Add the shared tracer's per-cgroup maps to the STREAM batch JSON."""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

from benchmark import save


def read_capture(path):
    by_cgroup = defaultdict(dict)
    markers = {}
    attached = False
    lost = 0
    diagnostics = []
    with path.open() as log:
        for line in log:
            if not line.strip():
                continue
            if not line.lstrip().startswith("{"):
                diagnostics.append(line.strip())
                continue
            event = json.loads(line)
            kind = event["type"]
            if kind in ("stream_trace_started", "stream_trace_stopped"):
                if kind in markers:
                    raise ValueError("Expected one tracer session in the log.")
                markers[kind] = event
            elif kind == "attached_probes":
                attached = event["data"]["probes"] > 0
            elif kind in ("map", "hist", "stats"):
                for name, values in event["data"].items():
                    for key, value in values.items():
                        owner, _, partition = key.partition(",")
                        by_cgroup[int(owner)].setdefault(name, {})[partition] = value
            elif kind == "lost_events":
                lost += event["data"]["events"]
            elif kind in ("error", "helper_error"):
                diagnostics.append(line.strip())
    started = markers.get("stream_trace_started")
    stopped = markers.get("stream_trace_stopped")
    if not (started and attached and stopped):
        raise ValueError("Trace log needs a start marker, attachment, and a stop marker.")
    if stopped["status"] not in (0, 130):
        raise ValueError(f"The tracer exited with status {stopped['status']}. Check the trace log.")
    start, stop = started["monotonic_seconds"], stopped["monotonic_seconds"]
    if stop <= start:
        raise ValueError("Invalid tracer session timestamps.")
    return by_cgroup, {
        "log": path.name,
        "start_monotonic_seconds": start,
        "stop_monotonic_seconds": stop,
        "tracer_exit_status": stopped["status"],
        "lost_events": lost,
        "diagnostics": diagnostics,
        "rate_window": "page-owner cgroup events divided by observed STREAM process seconds",
    }


def latency(raw, prefix, seconds, writeback=None):
    durations = raw.get(f"@{prefix}_time", {})
    histograms = raw.get(f"@{prefix}_ns", {})

    def selected(key):
        return writeback is None or key.split(",", 1)[0] == writeback

    stats = [values for key, values in durations.items() if selected(key)]
    count = sum(values["count"] for values in stats)
    total = sum(values["total"] for values in stats)
    histogram = Counter()
    for key, bins in histograms.items():
        if selected(key):
            for bucket in bins:
                histogram[(bucket["min"], bucket["max"])] += bucket["count"]
    bins = [{"min": lo, "max": hi, "count": n} for (lo, hi), n in sorted(histogram.items())]
    hist_count = sum(histogram.values())

    def percentile_bin(percent):
        rank = (hist_count * percent + 99) // 100
        for bucket in bins:
            rank -= bucket["count"]
            if rank <= 0:
                return {"min": bucket["min"], "max": bucket["max"]}
        return None

    return {
        "operations": count if stats or not hist_count else hist_count,
        "operations_per_second": (count if stats else hist_count) / seconds if seconds else None,
        "cumulative_duration_ns": total if stats or not hist_count else None,
        "mean_ns": total / count if count else None,
        "histogram_ns": bins,
        "histogram_matches_stats": hist_count == count,
        "median_bin_ns": percentile_bin(50),
        "p95_bin_ns": percentile_bin(95),
        "p99_bin_ns": percentile_bin(99),
    }


def join_trace(data, by_cgroup, capture):
    if data["tracer"] != "on" or data["zswap"]["enabled"] != "Y":
        raise ValueError("Trace data belongs in the zswap-on traced batch.")
    seen = set()
    for group in data["configurations"]:
        for trial in group["trials"]:
            cgroup = trial["cgroup_id"]
            start = trial["process_started"]
            seconds = trial["process_observed_seconds"]
            if cgroup is None or start is None or seconds is None:
                trial["zswap_trace"] = None
                trial["trace_status"] = "missing_trial_window"
                continue
            if cgroup in seen:
                raise ValueError(f"Duplicate cgroup ID {cgroup} in the batch.")
            if not capture["start_monotonic_seconds"] <= start <= start + seconds <= capture["stop_monotonic_seconds"]:
                raise ValueError(f"The trace does not cover STREAM cgroup {cgroup}.")
            seen.add(cgroup)
            raw = by_cgroup.get(cgroup, {})
            swap_pages = trial["swap_pages"]
            traced_pages = {
                "zswpout": raw.get("@comp_pages", {}).get("", 0),
                "zswpin": raw.get("@decomp_n", {}).get("0", 0),
                "zswpwb": raw.get("@decomp_n", {}).get("1", 0),
            }
            recorded_pages = {key: swap_pages[key] for key in traced_pages}
            if not raw and (any(recorded_pages.values()) or None in recorded_pages.values()):
                trial["zswap_trace"] = None
                trial["trace_status"] = "missing_cgroup_trace"
                continue
            compression = latency(raw, "comp", seconds)
            decompression = latency(raw, "decomp", seconds)
            restored_pages = raw.get("@decomp_pages", {})
            input_bytes = raw.get("@decomp_bytes", {})
            stored_bytes = sum(input_bytes.values()) if input_bytes else None
            restored_bytes = sum(restored_pages.values()) * data["page_bytes"] if restored_pages else None
            trial["zswap_trace"] = {
                "compression": compression,
                "decompression": decompression,
                "swap_in_decompression": latency(raw, "decomp", seconds, writeback="0"),
                "writeback_decompression": latency(raw, "decomp", seconds, writeback="1"),
                "kernel_swap_pages": recorded_pages,
                "traced_swap_pages": traced_pages,
                "decompression_input_bytes": stored_bytes,
                "decompression_restored_bytes": restored_bytes,
                "decompression_expansion_ratio": (
                    restored_bytes / stored_bytes
                    if restored_bytes and stored_bytes and restored_pages.keys() == input_bytes.keys()
                    else None
                ),
                "raw_maps": raw,
            }
            if any(recorded_pages[key] is not None and recorded_pages[key] != value
                   for key, value in traced_pages.items()):
                trial["trace_status"] = "counter_mismatch"
            elif not (compression["histogram_matches_stats"] and decompression["histogram_matches_stats"]):
                trial["trace_status"] = "histogram_mismatch"
            else:
                trial["trace_status"] = "matched" if raw else "zero_activity"
    if not seen:
        raise ValueError("There were no STREAM trial windows to match.")
    data["trace_capture"] = capture


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    parser.add_argument("trace_log", type=Path)
    args = parser.parse_args()
    try:
        data = json.loads(args.results.read_text())
        by_cgroup, capture = read_capture(args.trace_log)
        join_trace(data, by_cgroup, capture)
        save(args.results, data)
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    statuses = Counter(trial["trace_status"] for group in data["configurations"] for trial in group["trials"])
    print(f"Trace data attached to {args.results}: {dict(statuses)}")


if __name__ == "__main__":
    main()
