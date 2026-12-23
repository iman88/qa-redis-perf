"""
Run a Locust user class headless from the suite, keep Locust's own HTML report, and measure the load
generator's CPU while it runs.

Why the CPU sample: Locust runs all users in one Python process (one core; --processes is not available on
Windows). Once that process is saturated, extra users only queue inside the client, and every operation shows
the same inflated latency. A run is only valid while the client CPU stays below the limit the TC sets.
"""

from __future__ import annotations

import contextlib
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

import psutil

from benchmark.parser import parse_locust_stats
from benchmark.runner import _run_log
from benchmark.steps import keyspace_delta, keyspace_stats, reset_keys, seed_sessions

LOCUSTFILE = Path(__file__).resolve().parent.parent / "load_tests" / "locustfile.py"

# Locust gets its run time plus this much for start-up and shutdown; past it the process tree is killed and the
# case fails, so a hung Locust can't block the rest of run_all.
LOCUST_GRACE_S = 60


def data_args(params: dict) -> list[str]:
    """The test-data options of load_tests/locustfile.py, from a Locust TC's PARAMS (seed, namespace, sessions)."""
    s = params["sessions"]
    args = ["--seed", str(params["seed"]), "--key-namespace", params["namespace"]]
    args += ["--session-prefix", s["prefix"], "--session-keys", str(s["keys"]), "--sessions-seeded"]
    return args + (["--session-field", s["field"]] if s.get("field") else [])


def reset_patterns(params: dict) -> list[str]:
    """What a Locust TC removes before its run: everything under its own namespace, and nothing else."""
    return [f"{params['namespace']}*"]


def run_time_seconds(run_time: str) -> int:
    """Locust --run-time ("90", "90s", "2m", "1h30m") in seconds; what Locust refuses is refused here too."""
    if re.fullmatch(r"\d+", run_time):
        return int(run_time)
    parts = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", run_time)
    if not run_time or not parts:
        raise ValueError(f"run time {run_time!r} is not like 90s, 2m or 1h30m")
    hours, minutes, seconds = (int(x or 0) for x in parts.groups())
    return hours * 3600 + minutes * 60 + seconds


def locust_command(params: dict) -> str:
    """COMMAND text of a Locust TC, built from its PARAMS."""
    p = params
    return (
        f"locust -f load_tests/locustfile.py {p['user_class']} --headless -u {p['users']} -r {p['spawn_rate']} "
        f"--run-time {p['run_time']} {' '.join(data_args(p))} --csv ... --html ..."
    )


def run_locust_case(step_id: str, params: dict, out_prefix: Path) -> dict:
    """Known start state, then the Locust run: remove the case's own keys, seed its session keys, measure the keyspace
    hits and misses over the run (INFO stats delta), and remove the keys again, so no later TC or shared Redis keeps them."""
    p, s = params, params["sessions"]
    run_time_s = run_time_seconds(p["run_time"])  # a mistyped run time stops here, before any key is touched
    removed = reset_keys(reset_patterns(p))
    try:
        seed_sessions(s["prefix"], s["keys"], s["value_bytes"], s.get("field"))
        before = keyspace_stats()
        out = run_locust(step_id, p["user_class"], p["users"], p["spawn_rate"], p["run_time"], out_prefix, data_args(p))
        delta = keyspace_delta(before, keyspace_stats())
    finally:
        reset_keys(reset_patterns(p))
    rows = out.pop("rows")
    return {
        "user_class": p["user_class"],
        "users": p["users"],
        "run_time": p["run_time"],
        "run_time_s": run_time_s,
        "seed": p["seed"],
        "keys_reset": removed,
        "sessions_seeded": s["keys"],
        # None, not 0, when INFO could not be read or a counter went down: the report then says "not measured".
        "keyspace_hits": delta["keyspace_hits"] if delta else None,
        "keyspace_misses": delta["keyspace_misses"] if delta else None,
        "operations": [r for r in rows if r["name"] != "Aggregated"],
        "aggregated": next((r for r in rows if r["name"] == "Aggregated"), {}),
        **out,
    }


def run_locust(
    step_id: str, user_class: str, users: int, spawn_rate: int, run_time: str, out_prefix: Path, extra: list[str] = ()
) -> dict:
    """Run ``locust --headless`` and return its stats rows, the HTML report name and the client CPU samples."""
    html = out_prefix.with_name(out_prefix.name + ".html")
    cmd = [
        sys.executable, "-m", "locust", "-f", str(LOCUSTFILE), user_class,
        "--headless", "-u", str(users), "-r", str(spawn_rate), "--run-time", run_time, *extra,
        "--only-summary", "--csv", str(out_prefix), "--html", str(html),
    ]  # fmt: skip
    console = out_prefix.with_name(out_prefix.name + "_console.log")
    started = time.monotonic()
    deadline = started + run_time_seconds(run_time) + LOCUST_GRACE_S
    still_alive: list[int] = []
    with open(console, "w", encoding="utf-8") as log:  # a file, not a pipe: a full pipe would block Locust
        proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, text=True)
        cpu = _sample_cpu(proc, deadline)
        try:
            proc.wait(timeout=max(1.0, deadline - time.monotonic()))
            timed_out = False
        except subprocess.TimeoutExpired:
            still_alive = _kill_tree(proc)
            timed_out = True
    duration_s = round(time.monotonic() - started, 1)
    output = console.read_text(encoding="utf-8", errors="replace")
    _run_log.append({"step": step_id, "command": " ".join(cmd), "output": output[-4000:]})
    if timed_out:
        outcome = f"could NOT be killed (still alive: {still_alive})" if still_alive else "killed"
        raise RuntimeError(
            f"[{step_id}] Locust still running {LOCUST_GRACE_S} s after its run time; {outcome}:\n{output[-2000:]}"
        )

    stats_file = out_prefix.with_name(out_prefix.name + "_stats.csv")
    if not stats_file.exists():
        raise RuntimeError(f"[{step_id}] Locust wrote no stats (exit {proc.returncode}):\n{output[-2000:]}")
    return {
        "rows": parse_locust_stats(stats_file.read_text(encoding="utf-8")),
        "html_report": html.name,
        "client_cpu_median_pct": round(statistics.median(cpu), 1) if cpu else None,
        "client_cpu_avg_pct": round(sum(cpu) / len(cpu), 1) if cpu else None,
        "client_cpu_max_pct": round(max(cpu), 1) if cpu else None,
        "client_cpu_samples": [round(x, 1) for x in cpu],
        "exit_code": proc.returncode,
        "duration_s": duration_s,
    }


def _kill_tree(proc: subprocess.Popen) -> list[int]:
    """Kill the Locust process and its children (on Windows the venv launcher runs the interpreter as a child), wait
    for all of them, and return the PIDs that are still alive."""
    try:
        root = psutil.Process(proc.pid)
        procs = [*root.children(recursive=True), root]
    except psutil.Error:
        procs = []
    for p in procs:
        with contextlib.suppress(psutil.Error):  # one that is gone or refuses must not stop the others
            p.kill()
    _, alive = psutil.wait_procs(procs, timeout=10)
    with contextlib.suppress(subprocess.TimeoutExpired):
        proc.wait(timeout=1)
    return [p.pid for p in alive]


def _sample_cpu(proc: subprocess.Popen, deadline: float = float("inf")) -> list[float]:
    """CPU % of the Locust process tree (100 = one full core), sampled every second, skipping the start-up second.
    Stops at ``deadline`` (time.monotonic()) even if Locust is still running: the caller then kills it.

    The whole tree, because on Windows a venv's python.exe is a launcher that runs the real interpreter as a
    child process: sampling only the launcher reads 0%.
    """
    tracked: dict[int, psutil.Process] = {}
    samples: list[float] = []
    try:
        root = psutil.Process(proc.pid)
    except psutil.NoSuchProcess:
        return []
    while proc.poll() is None and time.monotonic() < deadline:
        try:
            for p in [root, *root.children(recursive=True)]:
                if p.pid not in tracked:
                    tracked[p.pid] = p
                    p.cpu_percent(None)  # first call primes the counter
        except psutil.NoSuchProcess:
            pass
        time.sleep(1)
        total = 0.0
        for p in list(tracked.values()):
            try:
                total += p.cpu_percent(None)
            except psutil.NoSuchProcess:
                tracked.pop(p.pid, None)
        if proc.poll() is None:
            samples.append(total)
    return samples[1:] if len(samples) > 1 else samples
