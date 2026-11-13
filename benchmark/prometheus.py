"""
Lightweight Prometheus query helper for TC before/after snapshots.
Falls back silently when Prometheus is not reachable (e.g. running without the stack).
"""
import json
import os
import urllib.error
import urllib.request
from typing import Optional

PROM_URL = os.getenv("PROMETHEUS_URL", "http://localhost:9090")

# Metrics captured before/after every TC for server-side context.
TC_METRICS = [
    ("commands_total",        "rate(redis_commands_processed_total[10s])",  "cmd/s",   "Commands processed"),
    ("memory_used_bytes",     "redis_memory_used_bytes",                     "bytes",   "Memory used"),
    ("connected_clients",     "redis_connected_clients",                     "clients", "Connected clients"),
    ("blocked_clients",       "redis_blocked_clients",                       "clients", "Blocked clients"),
    ("evicted_keys",          "redis_evicted_keys_total",                    "keys",    "Evicted keys (total)"),
    ("keyspace_hits",         "redis_keyspace_hits_total",                   "hits",    "Keyspace hits (total)"),
    ("keyspace_misses",       "redis_keyspace_misses_total",                 "misses",  "Keyspace misses (total)"),
    ("slowlog_length",        "redis_slowlog_length",                        "entries", "Slowlog length"),
    ("rdb_bgsave_in_progress","redis_rdb_bgsave_in_progress",                "bool",    "RDB BGSAVE in progress"),
    ("error_replies",         "redis_total_error_replies",                   "errors",  "Total error replies"),
]


def _query(expr: str) -> Optional[float]:
    """Query Prometheus instant API. Returns None on any error."""
    try:
        url = f"{PROM_URL}/api/v1/query?query={urllib.request.quote(expr)}"
        with urllib.request.urlopen(url, timeout=2) as r:
            data = json.loads(r.read())
        if data.get("status") == "success":
            results = data["data"]["result"]
            if results:
                return float(results[0]["value"][1])
    except (urllib.error.URLError, OSError, KeyError, ValueError, IndexError):
        pass
    return None


def snapshot() -> dict:
    """
    Return current values for all TC_METRICS.
    Keys are the short names (first tuple element).
    Values are floats or None if unavailable.
    """
    return {name: _query(expr) for name, expr, _, _ in TC_METRICS}


def delta(before: dict, after: dict) -> list[dict]:
    """
    Compute delta between two snapshots.
    Returns a list of dicts with name, label, unit, before, after, delta.
    """
    rows = []
    meta = {name: (unit, label) for name, _, unit, label in TC_METRICS}
    for name in before:
        b = before.get(name)
        a = after.get(name)
        unit, label = meta.get(name, ("", name))
        d = None
        if b is not None and a is not None:
            d = round(a - b, 4)
        rows.append({
            "name":   name,
            "label":  label,
            "unit":   unit,
            "before": b,
            "after":  a,
            "delta":  d,
        })
    return rows
