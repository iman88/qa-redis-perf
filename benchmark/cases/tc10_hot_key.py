"""TC-10 Hot key contention: all traffic on two keys (memtier_benchmark)."""

from benchmark.case import Checks, memtier_args, memtier_command
from benchmark.parser import parse_memtier
from benchmark.runner import run_memtier

ID = 10
NAME = "Hot Key Contention"
TYPE = "Stress"
CATEGORY = "Realistic Scenarios"
DEFAULT = True

PARAMS = {"ratio": "1:4", "clients": 50, "threads": 4, "test_time": 60, "key_maximum": 2}
THRESHOLDS = {}
COMMAND = memtier_command(PARAMS)

DESCRIPTION = (
    "Heavy concurrent access concentrated on just 2 keys. "
    "Simulates a hot-key anti-pattern where all clients compete for the same data."
)
EXPECTED = "Throughput lower than distributed access (TC-09); p99 increases due to serialised contention."
STAKEHOLDER = (
    "When many users simultaneously request the same piece of data, Redis must serve them one at a time — "
    "each request queues behind the previous one. "
    "This test shows how much slower the system becomes under that concentrated pressure, "
    "and whether the architecture needs measures to distribute the load, such as local caches or read replicas."
)


def run() -> dict:
    raw = run_memtier("TC-10", memtier_args(PARAMS))
    metrics = parse_memtier(raw)
    metrics["raw_tail"] = raw[-2000:]
    return metrics


def check(data) -> Checks:
    c = Checks()
    ops = data.get("ops_per_sec") if isinstance(data, dict) else None
    c.add("ops/sec recorded", ops is not None and ops > 0, f"{ops:,.0f}" if ops else "missing", "> 0")
    return c
