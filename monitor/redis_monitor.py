"""
Live Redis monitoring helpers — wraps redis-cli INFO, SLOWLOG, and --latency.
Use these alongside benchmark runs to capture server-side metrics.
"""

import json
import os
import subprocess
import time
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

CONTAINER = os.getenv("REDIS_CONTAINER", "redis-perf")
PASSWORD = os.getenv("REDIS_PASSWORD", "")
RESULTS_DIR = Path(os.getenv("RESULTS_DIR", "results"))


def _cli(*args: str) -> str:
    cmd = ["docker", "exec", CONTAINER, "redis-cli"]
    if PASSWORD:
        cmd += ["-a", PASSWORD, "--no-auth-warning"]
    cmd += list(args)
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    return result.stdout


def snapshot_info(section: str = "all") -> dict:
    """Return a parsed INFO section as key→value dict."""
    raw = _cli("INFO", section)
    result: dict = {}
    for line in raw.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and ":" in line:
            k, _, v = line.partition(":")
            result[k.strip()] = v.strip()
    return result


def read_slowlog(count: int = 25) -> str:
    """Return SLOWLOG GET output as raw string."""
    return _cli("SLOWLOG", "GET", str(count))


def reset_slowlog():
    _cli("SLOWLOG", "RESET")


def poll_info(keys: list[str], duration_sec: int, interval_sec: int = 5) -> list[dict]:
    """
    Poll specific INFO keys every interval_sec for duration_sec seconds.
    Returns a list of timestamped snapshots.

    Example:
        samples = poll_info(["used_memory_human", "evicted_keys"], duration_sec=60)
    """
    samples: list[dict] = []
    deadline = time.time() + duration_sec
    while time.time() < deadline:
        info = snapshot_info()
        sample: dict = {"ts": time.strftime("%H:%M:%S")}
        for k in keys:
            sample[k] = info.get(k)
        samples.append(sample)
        time.sleep(interval_sec)
    return samples


def save_info_snapshot(label: str) -> Path:
    """Capture full INFO and write to results/info_<label>_<ts>.json."""
    info = snapshot_info()
    ts = time.strftime("%Y%m%dT%H%M%S")
    RESULTS_DIR.mkdir(exist_ok=True)
    out = RESULTS_DIR / f"info_{label}_{ts}.json"
    with open(out, "w") as f:
        json.dump(info, f, indent=2)
    print(f"INFO snapshot saved → {out}")
    return out


def memory_drift(duration_sec: int = 3600, interval_sec: int = 60) -> Path:
    """
    Poll memory metrics for TC-15 soak test.
    Saves used_memory, used_memory_peak, and evicted_keys over time.
    """
    samples = poll_info(
        ["used_memory_human", "used_memory_peak_human", "evicted_keys", "total_commands_processed"],
        duration_sec=duration_sec,
        interval_sec=interval_sec,
    )
    ts = time.strftime("%Y%m%dT%H%M%S")
    RESULTS_DIR.mkdir(exist_ok=True)
    out = RESULTS_DIR / f"TC-15_memory_drift_{ts}.json"
    with open(out, "w") as f:
        json.dump(samples, f, indent=2)
    print(f"Memory drift data saved → {out}")
    return out
