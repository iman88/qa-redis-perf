"""TC-12 Eviction under maxmemory (needs docker/redis-eviction.conf)."""

from benchmark.case import Checks, benchmark_command, find_cmd
from benchmark.steps import bench, info_value, redis_cli

ID = 12
NAME = "Eviction Under maxmemory"
TYPE = "Stress"
CATEGORY = "Memory & Persistence"
DEFAULT = False

PARAMS = {"commands": ["set"], "requests": 500_000, "clients": 50, "data_size": 512, "keyspace": 500_000}
THRESHOLDS = {}
COMMAND = benchmark_command(PARAMS)

DESCRIPTION = (
    "Fills memory past the configured limit and measures latency while LRU eviction is active. "
    "Requires Redis restarted with docker/redis-eviction.conf (maxmemory 64 MB, allkeys-lru)."
)
EXPECTED = "Latency rises when eviction triggers; evicted_keys increments in INFO stats."
STAKEHOLDER = (
    "When Redis runs out of memory it starts silently deleting old data to make room for new writes. "
    "This test measures the performance cost of that clean-up happening at the same time as live traffic. "
    "For any deployment with a memory cap, this test answers: "
    "'How much does latency degrade when we are running at full capacity?'"
)


def run() -> dict:
    info_before = redis_cli("INFO", "stats")
    print("    Filling memory past maxmemory limit...")
    rows = bench("TC-12-fill", **PARAMS)
    return {
        "note": "Restart Redis with docker/redis-eviction.conf before this TC. Check evicted_keys delta.",
        "benchmark_results": rows,
        "info_before": info_before,
        "info_after": redis_cli("INFO", "stats"),
    }


def _evicted(info) -> int | None:
    value = info_value(info, "evicted_keys") if isinstance(info, str) else None
    return int(value) if value is not None else None


def check(data) -> Checks:
    c = Checks()
    if not isinstance(data, dict):
        return c
    before, after = _evicted(data.get("info_before")), _evicted(data.get("info_after"))
    delta = after - before if before is not None and after is not None else None
    # Proves the run happened under eviction: on the base config (256 MB, noeviction) nothing is evicted.
    c.add(
        "Keys were evicted (evicted_keys rose)",
        delta is not None and delta > 0,
        f"{delta}" if delta is not None else "not read",
        "> 0",
    )
    s = find_cmd(data.get("benchmark_results"), "SET")
    rps = s.get("rps", 0) if s else 0
    # Refused writes can't hide in rps: redis-benchmark exits non-zero on the first OOM reply and the run fails.
    c.add("SET rps under eviction", rps > 0, f"{rps:,.0f} req/s", "> 0")
    if s and s.get("p99_ms") is not None:
        c.add("SET p99 under eviction recorded", True, f"{s['p99_ms']} ms", "informational")
    return c
