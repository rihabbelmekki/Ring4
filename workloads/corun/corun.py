#!/usr/bin/env python3
"""corun.py - memcached, STREAM and PageRank at the same time, each in its own
cgroup, with fixed memory.high budgets or with the P3 controller.

memcached runs through workloads/memcached/run_memcached.sh, as the normal
user, exactly like its individual runs (fill, warm-up, then DURATION seconds of
requests). STREAM and PageRank run as long-lived loads in their own system
services, started before memcached and stopped after it. The measurement window
is memcached's request phase: the script watches for memcached's measurement
client and measures the three cgroups between its start and its end.

For every application and run, one CSV row in the format of
workloads/memcached/sweep.sh (plus an "app" column), so that
controller/calibrate.py (--app) and controller/plot_tradeoff.py read it:
  - memcached: requests/s of the measurement;
  - STREAM: STREAM rounds per second during the window (a copy of stream.c
    built with many rounds that prints a line after each round);
  - PageRank: PageRank trials per second during the window (gapbs pr with many
    trials prints "Trial Time" after each one).
Swap-in rate, PSI some/full and the mean memory.current of each cgroup cover
the same window. Slowdown is against the application alone without a limit,
measured by the "alone" runs of the same repeat on the same machine.

Modes (run with sudo, on the VM chosen for the co-located runs):
  alone      each application alone, no limit: the baseline, and the
             footprints (memory.peak) that the budgets are percentages of
  budgets    the three together, every application at the same percentage of
             its footprint (--budgets 99 98 97 95 90)
  controller the three together, every application starting at --start % with
             its own P3 controller (--policy, --targets, one calibration table
             per application)

Each repeat runs the "alone" baseline first, then the levels in a shuffled order.
See workloads/corun/README.md.
"""
import argparse
import csv
import glob
import json
import os
import pwd
import random
import re
import shutil
import statistics as st
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MIB = 2 ** 20
STREAM_SRC = ROOT / "workloads/stream/stream.c"
STREAM_LOOP = ROOT / "workloads/corun/stream_loop"
STREAM_ARRAY_SIZE = 22_369_621           # the same arrays as Rania's runs: 512 MiB
PR_BIN = ROOT / "workloads/pagerank/gapbs/pr"
NO_THP = ROOT / "workloads/pagerank/pr_no_thp"
CONTROLLER = ROOT / "controller/controller.py"
COLUMNS = ["app", "config", "repeat", "req_per_s", "p50_us", "p95_us", "p99_us",
           "zswpin", "zswpout", "pswpin", "pswpout", "mean_ram_mib", "json", "decisions",
           "seconds", "psi_some", "psi_full", "threads", "peak_mib", "status"]


# ---------------------------------------------------------------- helpers

def log(*args):
    print(time.strftime("%H:%M:%S"), *args, flush=True)


def key_values(text):
    return {k: int(v) for k, v in (line.split() for line in text.splitlines())}


def pressure_totals(cg):
    out = {}
    for line in (cg / "memory.pressure").read_text().splitlines():
        kind, *fields = line.split()
        out[kind] = int(dict(f.split("=") for f in fields)["total"])
    return out


def snapshot(cg):
    stat = key_values((cg / "memory.stat").read_text())
    return {"t": time.time(), "stat": stat, "psi": pressure_totals(cg)}


def build_stream_loop():
    """stream.c with many rounds and a line on stderr after each round."""
    if STREAM_LOOP.exists() and STREAM_LOOP.stat().st_mtime > STREAM_SRC.stat().st_mtime:
        return
    src = STREAM_SRC.read_text()
    anchor = "\ttimes[3][k] = mysecond() - times[3][k];"
    if src.count(anchor) != 1:
        raise SystemExit("stream.c changed: cannot find the end of a round")
    src = src.replace(anchor, anchor + '\n\tfprintf(stderr, "round %d %.6f\\n", k, mysecond());'
                      '\n\tfflush(stderr);')
    patched = STREAM_LOOP.with_suffix(".c")
    patched.write_text(src)
    subprocess.run(["gcc", "-O2", "-fopenmp", f"-DSTREAM_ARRAY_SIZE={STREAM_ARRAY_SIZE}",
                    "-DNTIMES=20000", "-o", str(STREAM_LOOP), str(patched), "-lm"], check=True)


class Load:
    """STREAM or PageRank as a long-lived system service, read line by line."""

    def __init__(self, name, command, cpus, limit_bytes):
        self.name, self.unit = name, f"ring4-corun-{name}-{os.getpid()}.service"
        high = "infinity" if limit_bytes is None else str(limit_bytes)
        cmd = ["systemd-run", f"--unit={self.unit}", "--pipe", "--wait", "--collect", "--quiet",
               "-p", f"MemoryHigh={high}", "-p", "MemoryZSwapWriteback=no",
               "-p", f"AllowedCPUs={cpus}", "-p", "ManagedOOMMemoryPressure=auto",
               "--setenv=OMP_NUM_THREADS=1", "--setenv=OMP_DYNAMIC=FALSE", *command]
        self.lines = []             # (time.time(), text)
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, bufsize=1)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for text in self.proc.stdout:
            self.lines.append((time.time(), text.rstrip("\n")))

    def cgroup(self):
        path = Path("/sys/fs/cgroup/system.slice") / self.unit
        return path if path.is_dir() else None

    def wait_for(self, pattern, timeout):
        start = time.time()
        while time.time() - start < timeout:
            if any(re.search(pattern, text) for _, text in self.lines):
                return True
            if self.proc.poll() is not None:
                return False
            time.sleep(0.2)
        return False

    def stop(self):
        subprocess.run(["systemctl", "stop", self.unit], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
        try:
            self.proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def start_stream(a, limit):
    return Load("stream", [str(STREAM_LOOP)], a.stream_cpus, limit)


def start_pagerank(a, limit):
    subprocess.run(["cat", a.graph], stdout=subprocess.DEVNULL, check=True)   # page cache, outside the cgroup
    launcher = [str(NO_THP)] if NO_THP.exists() else []
    return Load("pagerank", [*launcher, "stdbuf", "-oL", str(PR_BIN), "-f", a.graph, "-n", "100000"],
                a.pr_cpus, limit)


def start_controller(cg, policy, target, table, extra, name, outdir, interval):
    out = outdir / f"{name}.decisions.csv"
    cmd = [sys.executable, "-B", str(CONTROLLER), "--cgroup", str(cg), "--apply", "--policy", policy,
           "--iterations", "0", "--interval", f"{interval:g}", "--output", str(out), *extra]
    if target is not None:
        cmd += ["--target", f"{target:g}", "--calibration", str(table), "--start-limit", "calib"]
    logf = out.with_suffix(".log").open("w")
    return subprocess.Popen(cmd, stdout=logf, stderr=subprocess.STDOUT), out


def stop_controller(proc):
    if proc is None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


def find_measurement_client(duration):
    """PID of memcached's measurement client (run ... -d DURATION), or None."""
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if argv and argv[0].endswith(b"memcached_client") and b"run" in argv:
            if b"-d" in argv and argv[argv.index(b"-d") + 1] == str(duration).encode():
                return int(pid)
    return None


def memcached_cgroup(uid):
    paths = glob.glob(f"/sys/fs/cgroup/user.slice/user-{uid}.slice/user@{uid}.service/"
                      "app.slice/memcached-*.service")
    return Path(max(paths, key=os.path.getmtime)) if paths else None


# ---------------------------------------------------------------- one run

def window_rows(apps, t0, t1, before, after, means, peaks):
    """Signals of each cgroup over [t0, t1]."""
    rows = {}
    for app in apps:
        b, e = before[app], after[app]
        seconds = e["t"] - b["t"]
        rows[app] = {
            **{k: e["stat"].get(k, 0) - b["stat"].get(k, 0) for k in ("zswpin", "zswpout", "pswpin", "pswpout")},
            "seconds": round(seconds, 3),
            "psi_some": (e["psi"]["some"] - b["psi"]["some"]) / (seconds * 1e4),
            "psi_full": (e["psi"]["full"] - b["psi"]["full"]) / (seconds * 1e4),
            "mean_ram_mib": round(st.mean(means[app]) / MIB, 1) if means[app] else "",
            "peak_mib": round(peaks.get(app, 0) / MIB, 1),
        }
    return rows


def progress_rate(lines, pattern, t0, t1):
    """Lines matching pattern per second inside [t0, t1] (STREAM rounds, PageRank trials)."""
    n = sum(1 for t, text in lines if t0 <= t <= t1 and re.search(pattern, text))
    return n / (t1 - t0) if t1 > t0 else 0.0


def run_memcached_script(a, limit, uid, user, policy=None, ctrl_args=""):
    env = {"XDG_RUNTIME_DIR": f"/run/user/{uid}",
           "DBUS_SESSION_BUS_ADDRESS": f"unix:path=/run/user/{uid}/bus",
           "LIMIT": limit, "DATA_MB": "720", "ITEM_MB": "2048", "MODE": "medium", "THREADS": "1",
           "SERVER_CPUS": a.mc_server_cpus, "CLIENT_CPUS": a.mc_client_cpus,
           "CLIENT_THREADS": str(a.mc_client_threads), "WARMUP": "1",
           "DURATION": str(a.duration), "TRACE": "0"}
    if policy:
        settle = a.ctrl_settle if a.ctrl_settle != a.duration else a.ctrl_settle + 1
        env.update(POLICY=policy, CTRL_ARGS=ctrl_args, CTRL_EARLY="1", CTRL_SETTLE=str(settle),
                   CTRL_INTERVAL=f"{a.ctrl_interval:g}", CTRL_MAX="4096")
    cmd = ["sudo", "-u", user, "env", *(f"{k}={v}" for k, v in env.items()),
           "bash", str(ROOT / "workloads/memcached/run_memcached.sh")]
    return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=ROOT)


def one_run(a, label, limits, uid, user, apps, controller=None):
    """Start the loads, run memcached, measure the window. limits: app -> bytes or None."""
    loads, ctrls = {}, {}
    if "stream" in apps:
        loads["stream"] = start_stream(a, limits.get("stream"))
    if "pagerank" in apps:
        loads["pagerank"] = start_pagerank(a, limits.get("pagerank"))
    try:
        if "stream" in loads and not loads["stream"].wait_for(r"^round ", 900):
            raise RuntimeError("STREAM did not start its rounds")
        if "pagerank" in loads and not loads["pagerank"].wait_for(r"^Trial Time", a.pr_start_timeout):
            raise RuntimeError("PageRank did not finish its first trial")
        # The controllers of STREAM and PageRank start now: they adjust their limit
        # while memcached fills, warms up and settles, before the measurement.
        if controller:
            for app, load in loads.items():
                ctrls[app] = start_controller(
                    load.cgroup(), controller["policy"], controller["target"], controller["tables"].get(app),
                    controller["extra"][app], f"{controller['stem']}-{label}-{app}", controller["dir"],
                    a.ctrl_interval)

        mc_out, mc_proc = [], None
        if "memcached" in apps:
            mc = limits.get("memcached")
            policy = ctrl_args = None
            if controller:
                policy = controller["policy"]
                ctrl_args = " ".join(controller["extra"]["memcached"])
                if controller["target"] is not None:
                    ctrl_args += (f" --target {controller['target']:g} --calibration "
                                  f"{controller['tables']['memcached']} --start-limit calib")
            mc_proc = run_memcached_script(a, "infinity" if mc is None else str(mc), uid, user, policy, ctrl_args)
            threading.Thread(target=lambda: mc_out.extend(mc_proc.stdout), daemon=True).start()
            # The window is the measurement client's lifetime.
            pid, start = None, time.time()
            while pid is None:
                if mc_proc.poll() is not None:
                    raise RuntimeError("run_memcached.sh ended early:\n" + "".join(mc_out[-20:]))
                if time.time() - start > 1800:
                    raise RuntimeError("memcached's measurement did not start")
                pid = find_measurement_client(a.duration)
                time.sleep(0.05)
        else:
            time.sleep(a.settle)      # alone runs of STREAM/PageRank: same steady state

        cgs = {app: loads[app].cgroup() for app in loads}
        if "memcached" in apps:
            cgs["memcached"] = memcached_cgroup(uid)
        t0 = time.time()
        before = {app: snapshot(cg) for app, cg in cgs.items()}
        means = {app: [] for app in cgs}
        peaks = {}
        while True:
            for app, cg in cgs.items():
                try:
                    means[app].append(int((cg / "memory.current").read_text()))
                except OSError:
                    pass
            if "memcached" in apps:
                if not Path(f"/proc/{pid}").exists():
                    break
            elif time.time() - t0 >= a.duration:
                break
            time.sleep(1)
        t1 = time.time()
        after = {app: snapshot(cg) for app, cg in cgs.items()}
        for app, cg in cgs.items():
            peaks[app] = int((cg / "memory.peak").read_text())
        for proc, _ in ctrls.values():
            stop_controller(proc)
        if mc_proc is not None:
            mc_proc.wait()
    finally:
        for load in loads.values():
            load.stop()

    rows = window_rows(cgs, t0, t1, before, after, means, peaks)
    text = "".join(mc_out)
    if "memcached" in rows:
        m = re.search(r"^(\d+) requests/s", text, re.M)
        lat = re.search(r"p50 (\d+), p95 (\d+), p99 (\d+)", text)
        saved = re.search(r"^== saved: (.*)$", text, re.M)
        dec = re.search(r"^Decisions saved to (.*)$", text, re.M)
        rows["memcached"].update(req_per_s=int(m[1]) if m else "", json=saved[1] if saved else "",
                                 decisions=dec[1] if dec else "",
                                 **(dict(zip(("p50_us", "p95_us", "p99_us"), lat.groups())) if lat else {}))
        rows["memcached"]["status"] = "ok" if m else "failed"
    for app, pattern in (("stream", r"^round "), ("pagerank", r"^Trial Time")):
        if app in rows:
            rate = progress_rate(loads[app].lines, pattern, t0, t1)
            rows[app].update(req_per_s=rate, status="ok" if rate > 0 else "no-progress",
                             decisions=str(ctrls[app][1]) if app in ctrls else "")
    return rows


# ---------------------------------------------------------------- main

def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("mode", choices=("alone", "budgets", "controller"))
    p.add_argument("--budgets", nargs="+", type=float, default=[99, 98, 97, 95, 90],
                   help="budgets mode: percentages of each footprint")
    p.add_argument("--policy", choices=("swap", "psi", "combined"), default="swap")
    p.add_argument("--targets", nargs="+", type=float, default=[5, 10, 20, 30, 50, 100, 200])
    p.add_argument("--start", type=float, default=100,
                   help="controller mode: budget before the controllers start, %%; with --targets "
                        "each controller then jumps to its calibrated limit")
    p.add_argument("--ctrl-interval", type=float, default=5, help="seconds between decisions")
    p.add_argument("--ctrl-settle", type=int, default=120,
                   help="memcached: seconds of unmeasured requests for the controllers to settle")
    p.add_argument("--step-mode", choices=("fixed", "proportional"), default="proportional")
    p.add_argument("--calib-memcached", type=Path)
    p.add_argument("--calib-stream", type=Path)
    p.add_argument("--calib-pagerank", type=Path)
    p.add_argument("--repeats", type=int, default=2)
    p.add_argument("--duration", type=int, default=60, help="memcached measurement, seconds")
    p.add_argument("--settle", type=int, default=30, help="alone STREAM/PageRank: seconds before measuring")
    p.add_argument("--graph", default=str(ROOT / "graphs/kron22.sg"))
    p.add_argument("--mc-server-cpus", default="1,2")
    p.add_argument("--mc-client-cpus", default="3-6")
    p.add_argument("--mc-client-threads", type=int, default=16)
    p.add_argument("--stream-cpus", default="7")
    p.add_argument("--pr-cpus", default="8")
    p.add_argument("--pr-start-timeout", type=int, default=900,
                   help="seconds for PageRank to load the graph and finish its first trial")
    p.add_argument("--output", type=Path, default=None)
    p.add_argument("--seed", type=int, default=42)
    a = p.parse_args()

    if os.geteuid() != 0 or "SUDO_USER" not in os.environ:
        p.error("run with sudo as the normal user: sudo python3 workloads/corun/corun.py ...")
    user = os.environ["SUDO_USER"]
    uid = pwd.getpwnam(user).pw_uid
    if Path("/sys/module/zswap/parameters/enabled").read_text().strip() != "Y":
        p.error("zswap must be enabled")
    for need in (PR_BIN, Path(a.graph), ROOT / "workloads/memcached/memcached_client"):
        if not Path(need).exists():
            p.error(f"missing {need}: build it first (make memcached, make pagerank, run_pagerank.sh graph)")
    if not shutil.which("gcc"):
        p.error("gcc is needed to build the STREAM loop")
    build_stream_loop()

    outdir = ROOT / "results/corun/raw"
    outdir.mkdir(parents=True, exist_ok=True)
    stem = time.strftime(f"corun-{a.mode}-%Y%m%d_%H%M%S")
    out = a.output or outdir / f"{stem}.csv"
    footprints_file = outdir / "footprints.json"
    apps = ("memcached", "stream", "pagerank")

    if a.mode != "alone" and not footprints_file.exists():
        p.error(f"run the alone mode first: it measures the footprints ({footprints_file})")
    footprints = json.loads(footprints_file.read_text()) if footprints_file.exists() else {}

    def limits_at(pct):
        return {app: int(round(footprints[app] * pct / 100)) * MIB for app in apps}

    controller = None
    if a.mode == "controller":
        tables = {"memcached": a.calib_memcached, "stream": a.calib_stream, "pagerank": a.calib_pagerank}
        if any(t is None or not t.exists() for t in tables.values()):
            p.error("controller mode needs --calib-memcached, --calib-stream and --calib-pagerank, "
                    "made from budgets runs on this machine (calibrate.py --app)")
        controller = {
            "policy": a.policy, "tables": {k: v.resolve() for k, v in tables.items()}, "dir": outdir,
            "stem": stem,
            # Same settings as the memcached tests; STREAM and PageRank take memory
            # in much smaller steps, because a few MiB too little already makes
            # them many times slower.
            "extra": {"memcached": ["--step-mode", a.step_mode, "--cooldown", "0", "--low-fraction", "0.8",
                                    "--ratio-up", "0.03"],
                      "stream": ["--step-mode", a.step_mode, "--cooldown", "0", "--low-fraction", "0.8",
                                 "--ratio-up", "0.03", "--ratio-down", "0.005", "--step-down", "1",
                                 "--step-up", "2", "--min-high", "64", "--max-high", "4096"],
                      "pagerank": ["--step-mode", a.step_mode, "--cooldown", "0", "--low-fraction", "0.8",
                                   "--ratio-up", "0.03", "--ratio-down", "0.005", "--step-down", "2",
                                   "--step-up", "4", "--max-high", "4096",
                                   "--min-high", str(round(footprints["pagerank"] * 0.8))]},
        }

    levels = {"alone": [], "budgets": a.budgets, "controller": a.targets}[a.mode]
    rng = random.Random(a.seed)
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, restval="")
        w.writeheader()
        for repeat in range(1, a.repeats + 1):
            # Baseline of this repeat: each application alone, no limit.
            for app in apps:
                log(f"repeat {repeat}: {app} alone, no limit")
                rows = one_run(a, f"alone-r{repeat}-{app}", {}, uid, user, (app,))
                row = rows[app]
                if a.mode == "alone":
                    footprints[app] = max(footprints.get(app, 0), row["peak_mib"])
                w.writerow({"app": app, "config": "infinity", "repeat": repeat, "threads": 1, **row})
                f.flush()
            order = list(levels)
            rng.shuffle(order)
            for level in order:
                if a.mode == "budgets":
                    label, lim = f"b{level:g}-r{repeat}", limits_at(level)
                    log(f"repeat {repeat}: together at {level:g}% of each footprint")
                    rows = one_run(a, label, lim, uid, user, apps)
                    for app in apps:
                        w.writerow({"app": app, "config": f"{lim[app] / MIB:g}M", "repeat": repeat,
                                    "threads": 1, **rows[app]})
                else:
                    controller["target"] = level
                    label = f"{a.policy}-t{level:g}-r{repeat}"
                    log(f"repeat {repeat}: together, controller {a.policy}, target {level:g}%")
                    rows = one_run(a, label, limits_at(a.start), uid, user, apps, controller)
                    for app in apps:
                        w.writerow({"app": app, "config": f"ctrl-{a.policy}-t{level:g}", "repeat": repeat,
                                    "threads": 1, **rows[app]})
                f.flush()
    if a.mode == "alone":
        footprints_file.write_text(json.dumps(footprints, indent=1))
        log(f"footprints (MiB): {footprints} -> {footprints_file}")
    # Files made by this root process belong to the user, for git.
    for path in [out, footprints_file, *outdir.glob(f"{stem}*"), STREAM_LOOP, STREAM_LOOP.with_suffix(".c")]:
        if Path(path).exists():
            os.chown(path, uid, pwd.getpwnam(user).pw_gid)
    log(f"saved {out}")


if __name__ == "__main__":
    main()
