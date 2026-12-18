#!/usr/bin/env python3
"""Attach the tracer's results to the STREAM trials that they belong to.

benchmark.py uses read_capture and join_trial for each traced trial: they read
the tracer's JSON output, keep the maps of the trial's cgroup, and compare its
page counts with the kernel's. Run on its own, this file does the same for a
whole result file and one trace log:
  python3 workloads/stream/merge_trace.py RESULTS.json TRACE.log
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path


def read_capture(path, *, window=None):
    maps_by_owner = defaultdict(dict)
    time_markers = {}
    probes_attached = False
    lost_events = 0
    diagnostics = []

    with path.open() as log:
        for line in log:
            line = line.strip()
            if not line:
                continue
            if not line.startswith("{"):
                diagnostics.append(line)
                continue
            event = json.loads(line)
            kind = event["type"]
            if kind in ("stream_trace_started", "stream_trace_stopped"):
                if kind in time_markers:
                    raise ValueError("Expected one tracer session in the log.")
                time_markers[kind] = event
            elif kind == "attached_probes":
                probes_attached = event["data"]["probes"] > 0
            elif kind in ("map", "hist", "stats"):
                for map_name, entries in event["data"].items():
                    for key, value in entries.items():
                        owner_id, _, map_tags = key.partition(",")
                        maps_by_owner[int(owner_id)].setdefault(map_name, {})[map_tags] = value
            elif kind == "lost_events":
                lost_events += event["data"]["events"]
            elif kind in ("error", "helper_error"):
                diagnostics.append(line)

    if not probes_attached:
        raise ValueError("The trace log does not confirm probe attachment.")
    if window is None:
        start_marker = time_markers.get("stream_trace_started")
        stop_marker = time_markers.get("stream_trace_stopped")
        if start_marker is None or stop_marker is None:
            raise ValueError("Trace log needs a start and stop marker.")
        start_time = start_marker["monotonic_seconds"]
        stop_time = stop_marker["monotonic_seconds"]
        exit_status = stop_marker["status"]
    else:
        start_time, stop_time, exit_status = window
    if exit_status not in (0, 130):
        raise ValueError(f"The tracer exited with status {exit_status}. Check the trace log.")
    if stop_time <= start_time:
        raise ValueError("Invalid tracer session timestamps.")
    return maps_by_owner, {
        "log": path.name,
        "start_monotonic_seconds": start_time,
        "stop_monotonic_seconds": stop_time,
        "tracer_exit_status": exit_status,
        "decomp_n_counts_successes": window is not None,
        "lost_events": lost_events,
        "diagnostics": diagnostics,
        "rate_window": "page-owner cgroup events divided by observed STREAM process seconds",
    }


def latency(trace_maps, prefix, seconds, writeback=None):
    timing_maps = trace_maps.get(f"@{prefix}_time", {})
    histograms = trace_maps.get(f"@{prefix}_ns", {})

    def matches_writeback(key):
        return writeback is None or key.split(",", 1)[0] == writeback

    timing_stats = [entry for key, entry in timing_maps.items() if matches_writeback(key)]
    timed_calls = sum(entry["count"] for entry in timing_stats)
    total_ns = sum(entry["total"] for entry in timing_stats)
    bucket_tally = Counter()
    for key, buckets in histograms.items():
        if matches_writeback(key):
            for bucket in buckets:
                bucket_tally[(bucket["min"], bucket["max"])] += bucket["count"]
    bins = [
        {"min": lower, "max": upper, "count": count}
        for (lower, upper), count in sorted(bucket_tally.items())
    ]
    histogram_calls = sum(bucket_tally.values())
    operations = timed_calls if timing_stats else histogram_calls

    def percentile_bin(percent):
        rank = (histogram_calls * percent + 99) // 100
        for bucket in bins:
            rank -= bucket["count"]
            if rank <= 0:
                return {"min": bucket["min"], "max": bucket["max"]}
        return None

    return {
        "operations": operations,
        "operations_per_second": operations / seconds if seconds else None,
        "cumulative_duration_ns": total_ns if timing_stats or not histogram_calls else None,
        "mean_ns": total_ns / timed_calls if timed_calls else None,
        "histogram_ns": bins,
        "histogram_matches_stats": histogram_calls == timed_calls,
        "median_bin_ns": percentile_bin(50),
        "p95_bin_ns": percentile_bin(95),
        "p99_bin_ns": percentile_bin(99),
    }


def join_trial(trial, by_cgroup, capture, page_bytes):
    cgroup_id = trial["cgroup_id"]
    start_time = trial["process_started"]
    seconds = trial["process_observed_seconds"]
    trial["zswap_trace"] = None
    if cgroup_id is None or start_time is None or seconds is None:
        trial["trace_status"] = "missing_trial_window"
        return
    trace_start = capture["start_monotonic_seconds"]
    trace_stop = capture["stop_monotonic_seconds"]
    if not trace_start <= start_time <= start_time + seconds <= trace_stop:
        raise ValueError(f"The trace does not cover STREAM cgroup {cgroup_id}.")

    trace_maps = by_cgroup.get(cgroup_id, {})
    decompression_counts = trace_maps.get("@decomp_n", {})
    # Old STREAM logs kept successful calls in a separate map.
    if capture.get("decomp_n_counts_successes"):
        restored_pages = decompression_counts
    else:
        restored_pages = trace_maps.get("@decomp_pages", {})
    pages_for_counter_check = restored_pages or decompression_counts
    traced_pages = {
        "zswpout": trace_maps.get("@comp_pages", {}).get("", 0),
        "zswpin": pages_for_counter_check.get("0", 0),
        "zswpwb": pages_for_counter_check.get("1", 0),
    }
    kernel_pages = {key: trial["swap_pages"][key] for key in traced_pages}
    if not trace_maps and (any(kernel_pages.values()) or None in kernel_pages.values()):
        trial["trace_status"] = "missing_cgroup_trace"
        return

    compression = latency(trace_maps, "comp", seconds)
    decompression = latency(trace_maps, "decomp", seconds)
    compressed_bytes_read = trace_maps.get("@decomp_bytes", {})
    input_bytes = sum(compressed_bytes_read.values()) if compressed_bytes_read else None
    restored_bytes = sum(restored_pages.values()) * page_bytes if restored_pages else None
    trial["zswap_trace"] = {
        "compression": compression,
        "decompression": decompression,
        "swap_in_decompression": latency(trace_maps, "decomp", seconds, writeback="0"),
        "writeback_decompression": latency(trace_maps, "decomp", seconds, writeback="1"),
        "kernel_swap_pages": kernel_pages,
        "traced_swap_pages": traced_pages,
        "decompression_input_bytes": input_bytes,
        "decompression_restored_bytes": restored_bytes,
        "decompression_expansion_ratio": (
            restored_bytes / input_bytes
            if restored_bytes and input_bytes and restored_pages.keys() == compressed_bytes_read.keys()
            else None
        ),
        "raw_maps": trace_maps,
    }
    if capture["lost_events"]:
        trial["trace_status"] = "lost_events"
    elif any(kernel_pages[key] is not None and kernel_pages[key] != value
             for key, value in traced_pages.items()):
        trial["trace_status"] = "counter_mismatch"
    elif not (compression["histogram_matches_stats"] and decompression["histogram_matches_stats"]):
        trial["trace_status"] = "histogram_mismatch"
    else:
        trial["trace_status"] = "matched" if trace_maps else "zero_activity"


def join_trace(data, by_cgroup, capture):
    if data["tracer"] != "on" or data["zswap"]["enabled"] != "Y":
        raise ValueError("Trace data belongs in the zswap-on traced batch.")
    seen = set()
    for group in data["configurations"]:
        for trial in group["trials"]:
            join_trial(trial, by_cgroup, capture, data["page_bytes"])
            if trial["trace_status"] != "missing_trial_window":
                cgroup = trial["cgroup_id"]
                if cgroup in seen:
                    raise ValueError(f"Duplicate cgroup ID {cgroup} in the batch.")
                seen.add(cgroup)
    if not seen:
        raise ValueError("There were no STREAM trial windows to match.")
    data["trace_capture"] = capture


def main():
    from benchmark import save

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
