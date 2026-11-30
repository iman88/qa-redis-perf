"""TC-12 Eviction under maxmemory (needs docker/redis-eviction.conf)."""

from benchmark.case import Checks, benchmark_command
from benchmark.steps import bench, redis_cli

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


def check(data) -> Checks:
    return Checks()
