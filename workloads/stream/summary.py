#!/usr/bin/env python3
"""Print the tables of one or more STREAM result files (see benchmark.py):
speed, slowdown, PSI and memory, then the tracer's results if there are any.
"""
import argparse
from collections import Counter, defaultdict
import gzip
import json
from pathlib import Path
from statistics import median

MIB = 2**20


def median_reading(values):
    readings = [value for value in values if value is not None]
    return median(readings) if readings else None


def number(value, digits=2):
    return "-" if value is None else f"{value:.{digits}f}"


def percent_change(numerator, denominator):
    if numerator is None or not denominator:
        return None
    return 100 * (numerator / denominator - 1)


def throughput(trial, batch):
    seconds = trial.get("process_seconds")
    if seconds:
        return batch["array_bytes"] / 3 * 10 * batch["iterations"] / (MIB * seconds)
    return None


def percentile_range(traces, operation, percentile):
    bins = [trace[operation][percentile] for trace in traces if trace[operation][percentile]]
    if not bins:
        return "-"
    return f"{min(bucket['min'] for bucket in bins) / 1000:.2f}–{max(bucket['max'] for bucket in bins) / 1000:.2f}"


def store_ratio(trace, page_bytes):
    maps = trace["raw_maps"]
    pages = maps.get("@comp_pages", {}).get("", 0)
    compressed = maps.get("@comp_bytes", {}).get("", 0)
    return pages * page_bytes / compressed if pages and compressed else None


def read_ratio(trial, batch):
    maps = trial["zswap_trace"]["raw_maps"]
    capture = trial.get("trace_capture", batch.get("trace_capture", {}))
    success_map = "@decomp_n" if capture.get("decomp_n_counts_successes") else "@decomp_pages"
    pages = maps.get(success_map, {}).get("0", 0)
    compressed = maps.get("@decomp_bytes", {}).get("0", 0)
    return pages * batch["page_bytes"] / compressed if pages and compressed else None


def own_cgroup_share(trace, map_name):
    # The last key field says whether a task of the page owner's cgroup did the work.
    calls = trace["raw_maps"].get(map_name, {})
    total = sum(entry["count"] for entry in calls.values())
    own = sum(entry["count"] for key, entry in calls.items() if key.rsplit(",", 1)[-1] == "true")
    return 100 * own / total if total else None


def zswap_time(trial, threads, baseline_seconds):
    trace = trial["zswap_trace"]
    compression, decompression = trace["compression"], trace["decompression"]
    compress_ns = compression["cumulative_duration_ns"]
    decompress_ns = decompression["cumulative_duration_ns"]
    if not compression["operations"] or compress_ns is None or decompress_ns is None:
        return None
    extra_seconds = trial["process_seconds"] - baseline_seconds
    zswap_seconds = (compress_ns + decompress_ns) / 1e9
    return {
        "extra_seconds": extra_seconds,
        "compress_seconds": compress_ns / 1e9,
        "decompress_seconds": decompress_ns / 1e9,
        "share": 100 * zswap_seconds / (threads * extra_seconds) if extra_seconds > 0 else None,
        "compress_mean_us": compression["mean_ns"] / 1000,
        "decompress_mean_us": decompression["mean_ns"] / 1000 if decompression["mean_ns"] else None,
        "compress_own": own_cgroup_share(trace, "@comp_time"),
        "decompress_own": own_cgroup_share(trace, "@decomp_time"),
    }


def tracer_overhead(traced, untraced, batch):
    untraced_by_repeat = {trial["repeat"]: trial for trial in untraced}
    overhead_samples = []
    cross_boot_pairs = 0
    for trial in traced:
        baseline = untraced_by_repeat.get(trial["repeat"])
        if baseline is None:
            continue
        boot_id, baseline_boot = trial.get("boot_id"), baseline.get("boot_id")
        if boot_id and baseline_boot and boot_id != baseline_boot:
            cross_boot_pairs += 1
            continue
        overhead_samples.append(percent_change(throughput(baseline, batch), throughput(trial, batch)))
    return median_reading(overhead_samples), cross_boot_pairs


def summarize(batch, filename):
    trials = defaultdict(list)
    for group in batch["configurations"]:
        for trial in group["trials"]:
            mode = trial.get("tracer", batch["tracer"])
            trials[group["threads"], group["memory_high_mib"], mode].append(trial)
    completed = {
        key: [trial for trial in group if trial["status"] == "completed"]
        for key, group in trials.items()
    }
    median_speed = {
        key: median_reading(throughput(trial, batch) for trial in group)
        for key, group in completed.items()
    }
    median_memory = {
        key: median_reading(trial["cgroup_memory_bytes"]["average"] for trial in group)
        for key, group in completed.items()
    }
    median_peak = {
        key: median_reading(trial["cgroup_memory_bytes"]["peak"] for trial in group)
        for key, group in completed.items()
    }
    limits = sorted({(threads, limit) for threads, limit, _ in trials},
                    key=lambda setting: (setting[0], setting[1] is not None, -(setting[1] or 0)))
    print(f"{filename}  zswap {batch['zswap']['enabled']}  whole process")
    print("threads  limit_MiB  tracer  completed  MiB/s median [min–max]  slowdown_%  "
          "PSI_some_%  PSI_full_%  PSI_full_s  avg_MiB  peak_MiB  peak_saved_MiB  peak_saved_%")
    for threads, limit in limits:
        for mode in ("off", "on"):
            key = (threads, limit, mode)
            if key not in trials:
                continue
            group = completed[key]
            baseline = (threads, None, mode)
            speed = median_speed[key]
            speeds = [value for trial in group if (value := throughput(trial, batch)) is not None]
            spread = f"{number(speed)} [{number(min(speeds))}–{number(max(speeds))}]" if speeds else "-"
            memory = median_memory[key]
            peak = median_peak[key]
            base_peak = median_peak.get(baseline)
            saved_mib = (base_peak - peak) / MIB if base_peak is not None and peak is not None else None
            saved_percent = 100 * saved_mib * MIB / base_peak if saved_mib is not None and base_peak else None
            some = median_reading(trial["memory_psi_percent"]["some"] for trial in group)
            full = median_reading(trial["memory_psi_percent"]["full"] for trial in group)
            full_seconds = median_reading(
                trial["memory_psi_percent"]["full"] * trial["psi_observation_seconds"] / 100
                for trial in group if trial["memory_psi_percent"]["full"] is not None
            )
            print(threads, "max" if limit is None else f"{limit:g}", mode, f"{len(group)}/{len(trials[key])}",
                  spread, number(percent_change(median_speed.get(baseline), speed)),
                  number(some), number(full), number(full_seconds),
                  number(memory / MIB if memory is not None else None),
                  number(peak / MIB if peak is not None else None),
                  number(saved_mib), number(saved_percent), sep="  ")
            failures = [trial["status"] for trial in trials[key] if trial["status"] != "completed"]
            if failures:
                print("  incomplete", ", ".join(failures))

    if any(key[2] == "on" for key in trials):
        print("\nthreads  limit_MiB  valid_traces  paired_overhead_%  comp_calls  decomp_calls  comp/s  decomp/s  store_ratio  "
              "read_ratio  comp_P50_us  comp_P95_us  decomp_P50_us  decomp_P95_us")
        for threads, limit in limits:
            traced = completed.get((threads, limit, "on"))
            if traced is None:
                continue
            valid = [trial for trial in traced if trial.get("trace_status") in ("matched", "zero_activity")]
            overhead, cross_boot_pairs = tracer_overhead(valid, completed.get((threads, limit, "off"), []), batch)
            traces = [trial["zswap_trace"] for trial in valid]
            operation_stats = [median_reading(trace[key][field] for trace in traces)
                               for field in ("operations", "operations_per_second")
                               for key in ("compression", "decompression")]
            percentiles = [percentile_range(traces, operation, percentile)
                           for operation in ("compression", "decompression")
                           for percentile in ("median_bin_ns", "p95_bin_ns")]
            print(threads, "max" if limit is None else f"{limit:g}", f"{len(valid)}/{len(traced)}",
                  number(overhead), *(number(stat) for stat in operation_stats),
                  number(median_reading(store_ratio(trace, batch["page_bytes"]) for trace in traces)),
                  number(median_reading(read_ratio(trial, batch) for trial in valid)), *percentiles, sep="  ")
            if cross_boot_pairs:
                print(f"  tracer overhead excludes {cross_boot_pairs} pair(s) measured across a reboot")
            problems = Counter(trial.get("trace_status", "missing") for trial in traced
                               if trial.get("trace_status") not in ("matched", "zero_activity"))
            if problems:
                print("  trace issues", ", ".join(f"{status}={count}" for status, count in problems.items()))

        print("\nthreads  limit_MiB  valid_traces  extra_runtime_s  comp_s  decomp_s  zswap_share_of_extra_thread_time_%  "
              "comp_mean_us  decomp_mean_us  comp_by_own_cgroup_%  decomp_by_own_cgroup_%")
        for threads, limit in limits:
            traced = completed.get((threads, limit, "on"))
            baseline_seconds = median_reading(
                trial["process_seconds"] for trial in completed.get((threads, None, "on"), []))
            if traced is None or limit is None or baseline_seconds is None:
                continue
            rows = [row for trial in traced if trial.get("trace_status") == "matched"
                    and (row := zswap_time(trial, threads, baseline_seconds)) is not None]
            fields = ("extra_seconds", "compress_seconds", "decompress_seconds", "share",
                      "compress_mean_us", "decompress_mean_us", "compress_own", "decompress_own")
            print(threads, f"{limit:g}", f"{len(rows)}/{len(traced)}",
                  *(number(median_reading(row[field] for row in rows)) for field in fields), sep="  ")
    print()


def main():
    parser = argparse.ArgumentParser(description="Summarize STREAM benchmark JSON files.")
    parser.add_argument("results", nargs="+", type=Path)
    args = parser.parse_args()
    for path in args.results:
        data = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
        summarize(json.loads(data), path.name.removesuffix(".gz"))


if __name__ == "__main__":
    main()
