"""
Workload building blocks shared by the test cases: run redis-benchmark, seed keys, run traffic in
the background, read INFO fields. Every tool call is logged by the runner for the report.
"""

from __future__ import annotations

import os
import re
import threading
from typing import Any

import redis

from benchmark.parser import parse_redis_benchmark
from benchmark.runner import (
    REDIS_HOST,
    REDIS_PASSWORD,
    REDIS_PORT,
    BenchmarkConfig,
    redis_cli,
    run_in_container,
)


def bench(step_id: str, **config: Any) -> list[dict]:
    """Run redis-benchmark once and return the parsed rows (one dict per command)."""
    raw = run_in_container(BenchmarkConfig(test_id=step_id, **config))
    return [r.to_dict() for r in parse_redis_benchmark(raw)]


class BackgroundBench:
    """redis-benchmark running in a thread, so a test can do something else during the traffic."""

    def __init__(self, step_id: str, **config: Any):
        self._rows: list[dict] = []
        self._thread = threading.Thread(target=self._run, args=(step_id, config), daemon=True)

    def _run(self, step_id: str, config: dict) -> None:
        self._rows = bench(step_id, **config)

    def start(self) -> BackgroundBench:
        self._thread.start()
        return self

    def join(self) -> list[dict]:
        self._thread.join()
        return self._rows


REDIS_TLS = os.getenv("REDIS_TLS", "false").lower() == "true"

# Keys the Locust cases own. Reset only ever deletes under this namespace: the suite may run against a Redis that
# also holds other data, and `cache:*` or `rate:*` there belong to someone else.
BENCH_NAMESPACE = "bench:"


def redis_client() -> redis.Redis:
    """The same connection settings as the Locust users (load_tests/locustfile.py), TLS included."""
    return redis.Redis(
        host=REDIS_HOST,
        port=REDIS_PORT,
        password=REDIS_PASSWORD or None,
        ssl=REDIS_TLS,
        decode_responses=True,
    )


def seed_strings(prefix: str, count: int, batch: int = 10_000) -> None:
    """SET <prefix><i> value:<i> for i in range(count), pipelined in batches."""
    r = redis_client()
    pipe = r.pipeline(transaction=False)
    for i in range(count):
        pipe.set(f"{prefix}{i}", f"value:{i}")
        if (i + 1) % batch == 0:
            pipe.execute()
            pipe = r.pipeline(transaction=False)
    pipe.execute()
    r.close()


def seed_sessions(prefix: str, count: int, value_bytes: int, field: str | None = None, batch: int = 10_000) -> None:
    """Session keys <prefix>1..<prefix><count> (the uids Locust draws), each a value of ``value_bytes`` bytes:
    a string with SET, or with ``field`` a hash field with HSET. Pipelined in batches."""
    if len(f"{count}:") > value_bytes:
        raise ValueError(f"value_bytes={value_bytes} is too small for {count} session keys")
    r = redis_client()
    pipe = r.pipeline(transaction=False)
    for uid in range(1, count + 1):
        value = f"{uid}:".ljust(value_bytes, "x")
        if field is None:
            pipe.set(f"{prefix}{uid}", value)
        else:
            pipe.hset(f"{prefix}{uid}", field, value)
        if uid % batch == 0:
            pipe.execute()
            pipe = r.pipeline(transaction=False)
    pipe.execute()
    r.close()


def check_reset_pattern(pattern: str) -> None:
    """A reset pattern must be exactly one case's namespace, ``bench:<case>:*``. The case name takes no glob characters:
    Redis also reads ``[..]`` and a backslash as glob syntax, so anything looser can match another case's keys."""
    if not re.fullmatch(re.escape(BENCH_NAMESPACE) + r"[a-z0-9_-]+:\*", pattern):
        raise ValueError(f"reset pattern {pattern!r} is outside a case namespace ({BENCH_NAMESPACE}<case>:*); nothing deleted")


def reset_keys(patterns: list[str], batch: int = 10_000) -> int:
    """UNLINK every key matching the glob patterns (SCAN, never KEYS) and return how many were removed.
    Every pattern is checked first; one outside a case namespace stops the reset before anything is deleted."""
    for pattern in patterns:
        check_reset_pattern(pattern)
    r = redis_client()
    removed = 0
    for pattern in patterns:
        keys: list[str] = []
        for key in r.scan_iter(match=pattern, count=batch):
            keys.append(key)
            if len(keys) == batch:
                removed += r.unlink(*keys)
                keys = []
        if keys:
            removed += r.unlink(*keys)
    r.close()
    return removed


KEYSPACE_COUNTERS = ("keyspace_hits", "keyspace_misses")


def keyspace_stats() -> dict[str, int] | None:
    """keyspace_hits and keyspace_misses from INFO stats (server-wide counters since start), read with the same
    client as the workload. None when they can't be read: a missing value is never reported as 0."""
    try:
        r = redis_client()
        try:
            info = r.info("stats")
        finally:
            r.close()
        return {k: int(info[k]) for k in KEYSPACE_COUNTERS}
    except (redis.RedisError, OSError, KeyError, TypeError, ValueError):
        return None


def keyspace_delta(before: dict[str, int] | None, after: dict[str, int] | None) -> dict[str, int] | None:
    """Hits and misses over the run, or None when either read failed or a counter went down (CONFIG RESETSTAT or a
    restart during the run): the delta would then be wrong, not just small."""
    if before is None or after is None:
        return None
    delta = {k: after[k] - before[k] for k in KEYSPACE_COUNTERS}
    return delta if all(v >= 0 for v in delta.values()) else None


def info_value(info: str, key: str) -> str | None:
    """Value of ``key`` in redis-cli INFO output, or None."""
    for line in info.splitlines():
        if line.startswith(f"{key}:"):
            return line.split(":", 1)[1].strip()
    return None


__all__ = [
    "BackgroundBench",
    "bench",
    "info_value",
    "keyspace_stats",
    "redis_cli",
    "redis_client",
    "reset_keys",
    "seed_sessions",
    "seed_strings",
]
