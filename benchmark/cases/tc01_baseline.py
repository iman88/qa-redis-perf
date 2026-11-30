"""TC-01 SET/GET baseline latency: one connection, no pipelining."""

from benchmark.case import Checks, benchmark_command
from benchmark.steps import bench

ID = 1
NAME = "SET/GET Baseline Latency"
TYPE = "Baseline"
CATEGORY = "Baseline & Throughput"
DEFAULT = True

PARAMS = {"commands": ["set", "get"], "requests": 100_000, "clients": 1, "pipeline": 1}
THRESHOLDS = {"p50_max_ms": 0.5, "p99_max_ms": 1.0, "min_rps": 10_000}
COMMAND = benchmark_command(PARAMS)

DESCRIPTION = (
    "Establishes a reference latency/throughput for basic SET and GET operations "
    "using a single connection and no pipelining. All other TCs are compared against this baseline."
)
EXPECTED = "Sub-millisecond p50 and p99 on localhost. Records the baseline req/s for all later comparisons."
STAKEHOLDER = (
    "This measures a single connection sending requests one at a time — "
    "the simplest possible workload and the reference point every other test is compared against. "
    "If this number drops between runs, the server itself has regressed, not the workload."
)


def run() -> list:
    return bench("TC-01", **PARAMS)


def check(data) -> Checks:
    t = THRESHOLDS
    c = Checks()
    if not isinstance(data, list):
        return c
    for r in data:
        cmd = r.get("command", "")
        p99 = r.get("p99_ms")
        c.add(f"{cmd} p99", p99 is not None and p99 < t["p99_max_ms"], f"{p99} ms", f"< {t['p99_max_ms']} ms")
        p50 = r.get("p50_ms")
        c.add(f"{cmd} p50", p50 is not None and p50 < t["p50_max_ms"], f"{p50} ms", f"< {t['p50_max_ms']} ms")
        rps = r.get("rps", 0)
        c.add(f"{cmd} rps", rps >= t["min_rps"], f"{rps:,.0f} req/s", f"> {t['min_rps']:,} req/s")
    return c
