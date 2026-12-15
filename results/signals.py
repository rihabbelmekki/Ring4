#!/usr/bin/env python3
# signals.py - for each application alone under the fixed limits, print next to the slowdown: PSI full,
# pages read back per second, and what the tracer measured (time in zswap as a
# share of the run, average time of one compression and one decompression).
import glob, gzip, json, os, statistics as st
from collections import defaultdict
ROOT = os.path.dirname(os.path.abspath(__file__)) + "/"
med = st.median
rows = defaultdict(list)   # (app, threads, limit label, order) -> list of dicts

def total(m, name):
    v = m.get(name, {})
    return sum(x["total"] for x in v.values()), sum(x["count"] for x in v.values())

def add(app, threads, label, order, work, psi, zin, maps, window):
    ct, cn = total(maps, "@comp_time"); dt, dn = total(maps, "@decomp_time")
    rows[(app, threads, order, label)].append(dict(work=work, psi=psi, zin=zin,
        zshare=100 * (ct + dt) / 1e9 / window, comp=ct / cn / 1e3 if cn else 0, dec=dt / dn / 1e3 if dn else 0))

for f in sorted(glob.glob(ROOT + "memcached/raw/fixed-limits/*.json")):
    d = json.load(open(f)); s = d["settings"]
    if s["client_cpus"] != "6-11": continue
    sec = d["run"]["seconds"]; a, b = d["after_run"], d["before_run"]
    lim = s["memory.high"]
    add("memcached", s["server_threads"], "none" if lim == "max" else "%dM" % (lim // 2**20), 0 if lim == "max" else -lim,
        1 / d["run"]["requests_per_second"],
        (a["memory.pressure"]["full"]["total"] - b["memory.pressure"]["full"]["total"]) / sec / 1e4,
        (a["memory.stat"]["zswpin"] - b["memory.stat"]["zswpin"]) / sec, d.get("trace_run") or {}, sec)
for t in (1, 2, 4, 8):
    for r in json.load(open(ROOT + f"pagerank/raw/fixed-limits/pagerank-{t}t.json"))["runs"]:
        w = r["trial_window"]; dt = w["end"]["t"] - w["start"]["t"]
        add("pagerank", t, str(r["budget"]), 0 if r["budget"] == "max" else -float(r["budget"]), st.mean(r["trial_times_s"]),
            (w["end"]["psi_full_us"] - w["start"]["psi_full_us"]) / dt / 1e4, (w["end"]["zswpin"] - w["start"]["zswpin"]) / dt,
            r["trace"]["maps"], r["seconds"])
    for c in json.load(gzip.open(ROOT + f"stream/raw/fixed-limits/stream-{t}t.json.gz"))["configurations"]:
        for tr in c["trials"]:
            lim = c["memory_high_mib"]
            add("stream", t, "none" if lim is None else "%dM" % lim, 0 if lim is None else -lim,
                sum(tr["kernels"][k]["average_seconds"] for k in ("Copy", "Scale", "Add", "Triad")),
                tr["memory_psi_percent"]["full"], tr["swap_pages"]["zswpin"] / tr["psi_observation_seconds"],
                tr["zswap_trace"]["raw_maps"], tr["trace_capture"]["stop_monotonic_seconds"] - tr["trace_capture"]["start_monotonic_seconds"])

def rank_corr(x, y):
    rk = lambda v: [sorted(v).index(a) for a in v]
    return st.correlation(rk(x), rk(y))

for app in ("memcached", "pagerank", "stream"):
    for t in (1, 2, 4, 8):
        keys = sorted(k for k in rows if k[0] == app and k[1] == t)
        keys = [k for k in keys if k[2] == 0] + [k for k in reversed(keys) if k[2] != 0]   # no limit first, then large to small
        base = med(r["work"] for r in rows[keys[0]])
        print(f"\n{app}, {t} threads")
        print("limit   slowdown %  PSI full %  zswpin/s  zswap time % of run  per thread %  comp us  decomp us")
        table = []
        for k in keys[1:]:
            v = {n: med(r[n] for r in rows[k]) for n in rows[k][0]}
            v["slow"] = 100 * (v["work"] / base - 1); table.append(v)
            print(f"{k[3]:<7} {v["slow"]:>10.0f} {v["psi"]:>11.1f} {v["zin"]:>9.0f} {v["zshare"]:>20.1f} {v["zshare"] / t:>13.1f} {v["comp"]:>8.1f} {v["dec"]:>10.1f}")
        tb = [v for v in table if v["zin"] > 100]
        if len(tb) > 2:
            print("  rank correlation with slowdown (1 = always rises with it), limits with swapping only:",
                  ", ".join(f"{n} {rank_corr([v[c] for v in tb], [v["slow"] for v in tb]):+.2f}" for n, c in
                            (("PSI", "psi"), ("zswpin/s", "zin"), ("zswap time", "zshare"), ("comp us", "comp"), ("decomp us", "dec"))))
