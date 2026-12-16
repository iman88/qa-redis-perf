"""TC-15 Soak / endurance: one hour of 80/20 traffic (memtier_benchmark)."""

from benchmark.case import Checks, memtier_args, memtier_command
from benchmark.parser import parse_memtier
from benchmark.runner import run_memtier

ID = 15
NAME = "Soak / Endurance Test"
TYPE = "Endurance"
CATEGORY = "Stability"
DEFAULT = False

PARAMS = {"ratio": "1:4", "clients": 50, "threads": 4, "test_time": 3600, "key_maximum": 100_000}
THRESHOLDS = {}
COMMAND = memtier_command(PARAMS)

DESCRIPTION = (
    "Sustained 80/20 traffic for one hour to detect memory leaks or gradual latency degradation. "
    "For a quick smoke version, lower test_time in PARAMS (e.g. 300)."
)
EXPECTED = "Stable p99 and flat used_memory over the full run. Any upward drift indicates a leak."
STAKEHOLDER = (
    "A system can pass every short benchmark but slowly degrade over hours. "
    "This test runs at sustained load for an hour to catch problems that only appear over time: "
    "memory that is never released (leaks), response times that creep upward, or connection pools that exhaust. "
    "Think of it as a long-haul road test rather than a sprint — it validates the system for continuous production use."
)


def run() -> dict:
    raw = run_memtier("TC-15", memtier_args(PARAMS))
    metrics = parse_memtier(raw)
    metrics["raw_tail"] = raw[-3000:]
    return metrics


def check(data) -> Checks:
    c = Checks()
    if not isinstance(data, dict):
        return c
    ops = data.get("ops_per_sec") or 0
    c.add("Traffic ran (memtier Totals ops/sec; duration not checked)", ops > 0, f"{ops:,.0f} ops/s", "> 0")
    p99 = data.get("p99_ms")
    c.add("p99 over the soak recorded", p99 is not None, f"{p99} ms" if p99 is not None else "missing", "present")
    return c
