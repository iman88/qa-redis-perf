"""
Run a Locust user class headless from the suite, keep Locust's own HTML report, and measure the load
generator's CPU while it runs.

Why the CPU sample: Locust runs all users in one Python process (one core; --processes is not available on
Windows). Once that process is saturated, extra users only queue inside the client, and every operation shows
the same inflated latency. A run is only valid while the client CPU stays below the limit the TC sets.
"""

from __future__ import annotations

import statistics
import subprocess
import sys
import time
from pathlib import Path

import psutil

from benchmark.parser import parse_locust_stats
from benchmark.runner import _run_log

LOCUSTFILE = Path(__file__).resolve().parent.parent / "load_tests" / "locustfile.py"


def run_locust(step_id: str, user_class: str, users: int, spawn_rate: int, run_time: str, out_prefix: Path) -> dict:
    """Run ``locust --headless`` and return its stats rows, the HTML report name and the client CPU samples."""
    html = out_prefix.with_name(out_prefix.name + ".html")
    cmd = [
        sys.executable, "-m", "locust", "-f", str(LOCUSTFILE), user_class,
        "--headless", "-u", str(users), "-r", str(spawn_rate), "--run-time", run_time,
        "--only-summary", "--csv", str(out_prefix), "--html", str(html),
    ]  # fmt: skip
    console = out_prefix.with_name(out_prefix.name + "_console.log")
    with open(console, "w", encoding="utf-8") as log:  # a file, not a pipe: a full pipe would block Locust
        proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, text=True)
        cpu = _sample_cpu(proc)
        proc.wait()
    output = console.read_text(encoding="utf-8", errors="replace")
    _run_log.append({"step": step_id, "command": " ".join(cmd), "output": output[-4000:]})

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
    }


def _sample_cpu(proc: subprocess.Popen) -> list[float]:
    """CPU % of the Locust process tree (100 = one full core), sampled every second, skipping the start-up second.

    The whole tree, because on Windows a venv's python.exe is a launcher that runs the real interpreter as a
    child process: sampling only the launcher reads 0%.
    """
    tracked: dict[int, psutil.Process] = {}
    samples: list[float] = []
    try:
        root = psutil.Process(proc.pid)
    except psutil.NoSuchProcess:
        return []
    while proc.poll() is None:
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
