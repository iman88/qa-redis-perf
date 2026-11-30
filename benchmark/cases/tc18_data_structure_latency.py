"""TC-18 Per data-structure p95/p99 under identical load."""

from benchmark.case import Checks, Table
from benchmark.steps import bench

ID = 18
NAME = "Per Data-Structure Latency Profile"
TYPE = "Latency"
CATEGORY = "Latency SLA Validation"
DEFAULT = True

PARAMS = {
    "structures": {
        "STRING": ["set", "get"],
        "HASH": ["hset"],
        "LIST": ["lpush", "lrange_100"],
        "SORTED_SET": ["zadd", "zpopmin"],
        "INCR": ["incr"],
    },
    "requests": 100_000,
    "clients": 50,
}
THRESHOLDS = {"p99_max_ms": 2.0}
COMMAND = "redis-benchmark -t {set,get | hset | lpush,lrange_100 | zadd,zpopmin | incr} -n 100,000 -c 50"

DESCRIPTION = (
    "Measures p95/p99 for STRING, HASH, LIST, SORTED SET, and INCR under identical 50-client load. "
    "Identifies which data structure produces the worst tail latency."
)
EXPECTED = "Every structure stays under the p99 limit on localhost. The ranked table shows relative per-structure cost."
STAKEHOLDER = (
    "Not all Redis operations cost the same. Storing a simple string is faster than managing a sorted leaderboard. "
    "This test profiles every data type the application uses and ranks them by slowness. "
    "If a leaderboard operation dominates the p99 budget, the team knows which feature to optimise first "
    "— before it becomes a production incident."
)


def run() -> dict:
    results = {}
    for label, commands in PARAMS["structures"].items():
        print(f"    {label}...")
        results[label] = bench(f"TC-18-{label}", commands=commands, requests=PARAMS["requests"], clients=PARAMS["clients"])
    ranking = sorted(
        (
            {
                "structure": label,
                "command": r["command"],
                "p99_ms": r.get("p99_ms"),
                "p95_ms": r.get("p95_ms"),
                "rps": r.get("rps"),
            }
            for label, rows in results.items()
            for r in rows
            if r.get("p99_ms") is not None
        ),
        key=lambda x: x["p99_ms"],
        reverse=True,
    )
    return {"results": results, "p99_ranking": ranking}


def check(data) -> Checks:
    c = Checks()
    if not isinstance(data, dict) or "p99_ranking" not in data:
        return c
    limit = THRESHOLDS["p99_max_ms"]
    for r in data["p99_ranking"]:
        p99 = r.get("p99_ms")
        c.add(
            f"{r.get('structure')} {r.get('command')} p99 < {limit} ms",
            p99 is not None and p99 < limit,
            f"{p99} ms" if p99 is not None else "missing",
            f"< {limit} ms",
        )
    return c


def results_table(data) -> list:
    rows = [
        [r.get("structure", ""), r.get("command", ""), f"{r.get('rps', 0):,.0f}", r.get("p95_ms"), r.get("p99_ms")]
        for r in data.get("p99_ranking", [])
    ]
    return [Table(["Structure", "Command", "RPS", "p95 ms", "p99 ms"], rows)]


def key_metric(data) -> str:
    worst = (data.get("p99_ranking") or [{}])[0]
    return f"worst p99 {worst.get('p99_ms')} ms ({worst.get('structure')} {worst.get('command')})"
