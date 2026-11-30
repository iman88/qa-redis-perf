"""TC-09 Mixed 80/20 read-write workload (memtier_benchmark)."""

from benchmark.case import Checks, memtier_args, memtier_command
from benchmark.parser import parse_memtier
from benchmark.runner import run_memtier

ID = 9
NAME = "Mixed 80/20 Read-Write Workload"
TYPE = "Load"
CATEGORY = "Realistic Scenarios"
DEFAULT = True

PARAMS = {"ratio": "1:4", "clients": 50, "threads": 4, "test_time": 60, "key_pattern": "R:R", "key_maximum": 100_000}
THRESHOLDS = {}
COMMAND = memtier_command(PARAMS)

DESCRIPTION = (
    "Simulates a realistic cache pattern with 4 GETs per SET using memtier_benchmark. "
    "More representative of production traffic than isolated single-command benchmarks."
)
EXPECTED = "Combined p50/p99 and ops/sec representative of production read-heavy cache traffic."
STAKEHOLDER = (
    "Most real applications read far more than they write — a typical web cache is 80% reads, 20% writes. "
    "This test simulates that realistic mix and produces the numbers closest to what end users actually experience: "
    "how fast the system responds under everyday load, not just one operation at a time."
)


def run() -> dict:
    raw = run_memtier("TC-09", memtier_args(PARAMS))
    metrics = parse_memtier(raw)
    metrics["raw_tail"] = raw[-2000:]
    return metrics


def check(data) -> Checks:
    c = Checks()
    ops = data.get("ops_per_sec") if isinstance(data, dict) else None
    c.add("ops/sec recorded", ops is not None and ops > 0, f"{ops:,.0f}" if ops else "missing", "> 0")
    if isinstance(data, dict):
        avg = data.get("avg_ms")
        c.add("avg latency recorded", avg is not None, f"{avg} ms" if avg else "missing", "data present")
    return c
