"""TC-14 AOF fsync: always vs everysec (run once per config file)."""

from benchmark.case import Checks, benchmark_command, find_cmd
from benchmark.steps import bench, redis_cli

ID = 14
NAME = "AOF fsync: always vs everysec"
TYPE = "Configuration Comparison"
CATEGORY = "Memory & Persistence"
DEFAULT = False

PARAMS = {"commands": ["set"], "requests": 200_000, "clients": 50}
THRESHOLDS = {}
COMMAND = benchmark_command(PARAMS)

DESCRIPTION = (
    "Compares throughput and latency between appendfsync always and appendfsync everysec. "
    "Run once with docker/redis-aof-always.conf and once with docker/redis-aof-everysec.conf. "
    "'always' flushes after every command; 'everysec' flushes once per second."
)
EXPECTED = "'always' shows lower throughput and higher latency than 'everysec'. Quantify the trade-off."
STAKEHOLDER = (
    "This test quantifies a business trade-off between data safety and speed. "
    "'Always' mode writes every change to disk immediately — zero data loss risk, but slower. "
    "'Every second' mode is faster but could lose up to one second of writes if the server crashes. "
    "The results give the business the exact cost of the safer option so an informed decision can be made."
)


def run() -> dict:
    rows = bench("TC-14", **PARAMS)
    return {
        "note": "Run this TC twice: once with redis-aof-always.conf and once with redis-aof-everysec.conf. "
        "Compare the saved JSON files.",
        "current_appendfsync": redis_cli("CONFIG", "GET", "appendfsync").strip(),
        "current_appendonly": redis_cli("CONFIG", "GET", "appendonly").strip(),
        "results": rows,
    }


def _config_value(reply) -> str:
    """Value from a `CONFIG GET name` reply ("name\nvalue")."""
    lines = str(reply or "").split()
    return lines[-1] if len(lines) >= 2 else ""


def check(data) -> Checks:
    c = Checks()
    if not isinstance(data, dict):
        return c
    # Without AOF on, appendfsync changes nothing and the comparison would be meaningless.
    aof = _config_value(data.get("current_appendonly"))
    c.add("AOF is on (appendonly yes)", aof == "yes", aof or "not read", "yes")
    fsync = _config_value(data.get("current_appendfsync"))
    c.add("appendfsync is one of the compared modes", fsync in ("always", "everysec"), fsync or "not read", "always or everysec")
    s = find_cmd(data.get("results"), "SET")
    rps = s.get("rps", 0) if s else 0
    c.add(f"SET rps ({fsync or '?'})", rps > 0, f"{rps:,.0f} req/s", "> 0")
    if s and s.get("p99_ms") is not None:
        c.add(f"SET p99 ({fsync or '?'}) recorded", True, f"{s['p99_ms']} ms", "informational")
    return c
