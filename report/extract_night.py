"""Extract the tracer data that the summaries of the night do not hold.

Reads the raw result files of the fixed-limit runs in ../results and writes
data/night-tracer.csv: for each traced run, the median and 99th percentile of
the time per page (from the tracer histograms), which tasks did the
compressions, the swap-ins and, for PageRank and STREAM, how many swap-ins
were pages of the working set (workingset_restore_anon of memory.stat).

Usage:  python3 extract_night.py
"""
import csv
import gzip
import json
from pathlib import Path

RESULTS = Path(__file__).resolve().parent.parent / "results"
OUT = Path(__file__).resolve().parent / "data" / "night-tracer.csv"
OWN = {"memcached": ("mc-", "memcached"), "pagerank": ("pr",), "stream": ("stream",)}


def load(path):
    """One result file. The STREAM files are compressed with gzip."""
    if path.suffix == ".gz":
        with gzip.open(path, "rt") as f:
            return json.load(f)
    return json.loads(path.read_text())


def bins(hist):
    """bpftrace histogram as a list of bins; maps keyed by labels hold one list each."""
    if isinstance(hist, dict):
        hist = [b for part in hist.values() for b in part]
    return [b for b in hist if b["count"]]


def percentile(hist, q):
    """Middle of the histogram bin that holds the q-th quantile, in microseconds."""
    hist = bins(hist)
    total, seen = sum(b["count"] for b in hist), 0
    for b in hist:
        seen += b["count"]
        if seen >= q * total:
            return round((b["min"] + b["max"]) / 2000, 1)
    return ""


def tasks(by, app):
    total = sum(by.values())
    own = sum(n for task, n in by.items() if task.startswith(OWN[app]))
    others = ";".join(f"{task}:{100 * n / total:.2f}" for task, n in sorted(by.items(), key=lambda x: -x[1])
                      if not task.startswith(OWN[app]))
    return total, round(100 * own / total, 2), others


def row(app, setting, parent, threads, limit, run, comp, decomp, by, zswpin, restore):
    pages, own, others = tasks(by, app)
    return {"app": app, "setting": setting, "parent_limit_mib": parent, "threads": threads,
            "limit_mib": limit, "run": run, "comp_pages": pages,
            "comp_p50_us": percentile(comp, .5), "comp_p99_us": percentile(comp, .99),
            "decomp_p50_us": percentile(decomp, .5), "decomp_p99_us": percentile(decomp, .99),
            "own_task_pct": own, "other_tasks_pct": others, "zswpin": zswpin,
            "workingset_restore": restore}


def main():
    rows = []
    # Runs of the three together: the parent limit of each run, keyed by memcached's file.
    parent = {}
    for path in sorted((RESULTS / "together" / "raw").glob("*.json")):
        d = load(path)
        if "memcached" in d:
            limit = d.get("settings", {}).get("parent_memory_high", "")
            parent[Path(d["memcached"]["file"]).stem] = (path.stem, limit)
    limits = {}
    for line in (RESULTS / "together" / "runs.txt").read_text().splitlines()[1:]:
        c = line.split()
        if len(c) > 2:
            limits[c[0]] = c[1].rstrip("M")
    # memcached alone, and memcached in the runs of the three together, in the order of the runs.
    alone = (RESULTS / "memcached" / "raw" / "fixed-limits").glob("*.json")
    together = (RESULTS / "together" / "raw" / "memcached").glob("*.json")
    for path in sorted([*alone, *together], key=lambda p: p.name):
        name = path.name
        d = load(path)
        t = d.get("trace_run") or {}
        if not t.get("@comp_ns"):
            continue
        a, b = d["before_run"]["memory.stat"], d["after_run"]["memory.stat"]
        lim = d["settings"]["memory.high"]
        lim = "" if lim in ("max", None) else round(int(lim) / 2**20)
        run = Path(name).stem
        if run in parent:
            together_run = parent[run][0]
            setting, par = "together", limits.get(together_run, "")
        else:
            setting, par = "alone", ""
        rows.append(row("memcached", setting, par, d["settings"]["server_threads"], lim, run,
                        t["@comp_ns"], t["@decomp_ns"], t["@comp_by"], b["zswpin"] - a["zswpin"], ""))
    for threads in (1, 2, 4, 8):
        d = load(RESULTS / "stream" / "raw" / "fixed-limits" / f"stream-{threads}t.json.gz")
        for c in d["configurations"]:
            for i, tr in enumerate(c["trials"]):
                z = tr.get("zswap_trace")
                if not z or not z["compression"]["operations"]:
                    continue
                m = z["raw_maps"]
                a, b = tr["before"]["memory.stat"], tr["after"]["memory.stat"]
                rows.append(row("stream", "alone", "", threads, c["memory_high_mib"], f"{threads}t-{i}",
                                m["@comp_ns"], z["swap_in_decompression"]["histogram_ns"], m["@comp_by"],
                                b["zswpin"] - a["zswpin"], b["workingset_restore_anon"] - a["workingset_restore_anon"]))
        d = load(RESULTS / "pagerank" / "raw" / "fixed-limits" / f"pagerank-{threads}t.json")
        for r in d["runs"]:
            m = (r.get("trace") or {}).get("maps") or {}
            if not m.get("@comp_ns") or not m.get("@comp_by"):
                continue
            a, b = r["before"]["memory.stat"], r["after"]["memory.stat"]
            rows.append(row("pagerank", "alone", "", threads, r["limit_mib"], f"{threads}t-{r['repeat']}",
                            m["@comp_ns"], m["@decomp_ns"], m["@comp_by"],
                            b["zswpin"] - a["zswpin"], b["workingset_restore_anon"] - a["workingset_restore_anon"]))
    with open(OUT, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} runs written to {OUT}")


if __name__ == "__main__":
    main()
