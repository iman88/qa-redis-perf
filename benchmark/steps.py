"""
Workload building blocks shared by the test cases: run redis-benchmark, seed keys, run traffic in
the background, read INFO fields. Every tool call is logged by the runner for the report.
"""

from __future__ import annotations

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


def redis_client() -> redis.Redis:
    return redis.Redis(
        host=REDIS_HOST,
        port=REDIS_PORT,
        password=REDIS_PASSWORD or None,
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


def info_value(info: str, key: str) -> str | None:
    """Value of ``key`` in redis-cli INFO output, or None."""
    for line in info.splitlines():
        if line.startswith(f"{key}:"):
            return line.split(":", 1)[1].strip()
    return None


__all__ = ["BackgroundBench", "bench", "info_value", "redis_cli", "redis_client", "seed_strings"]
