"""TC-05 Single hot key vs a distributed keyspace."""

from benchmark.case import Checks, find_cmd
from benchmark.steps import bench

ID = 5
NAME = "Single-Key vs Distributed Keyspace"
TYPE = "Calibration"
CATEGORY = "Calibration"
DEFAULT = True

PARAMS = {
    "commands": ["set", "get"],
    "requests": 100_000,
    "clients": 50,
    "keyspace": {"single_key": None, "distributed_1M": 1_000_000},
}
THRESHOLDS = {}
COMMAND = "redis-benchmark -t set,get -n 100,000 -c 50 [no -r | -r 1,000,000]"

DESCRIPTION = (
    "Compares a hot single-key workload against a realistic 1M-key distribution. "
    "On bare-metal, single-key benefits from CPU L1 cache effects and is artificially fast. "
    "In Docker or virtualised environments (WSL2, Hyper-V) that cache advantage disappears — "
    "distributed can equal or outperform single-key because 50 clients serialising on one key "
    "creates more internal contention than spreading across many keys."
)
EXPECTED = (
    "Bare-metal: single-key faster (CPU cache effect). "
    "Docker/VM: distributed may be equal or faster (cache effect absent, single-key contention visible). "
    "Both keyspace modes must produce results; the comparison is recorded informationally."
)
STAKEHOLDER = (
    "This test compares two scenarios: everyone requesting the exact same record (unrealistic) "
    "versus requests spread across a million different records (realistic). "
    "On a dedicated server the single-record scenario is artificially fast due to CPU caching. "
    "In a Docker or cloud VM environment that advantage disappears — which is actually the honest result. "
    "The key finding is that both scenarios complete successfully and the gap between them is documented."
)


def run() -> dict:
    out = {}
    for label, keyspace in PARAMS["keyspace"].items():
        print(f"    keyspace={label}...")
        out[label] = bench(
            f"TC-05-{label}",
            commands=PARAMS["commands"],
            requests=PARAMS["requests"],
            clients=PARAMS["clients"],
            keyspace=keyspace,
        )
    return out


def check(data) -> Checks:
    c = Checks()
    if not isinstance(data, dict):
        return c
    for label, rows in data.items():
        g = find_cmd(rows, "GET")
        rps = g.get("rps", 0) if g else 0
        c.add(f"GET rps ({label})", rps > 0, f"{rps:,.0f} req/s", "> 0")
    single = find_cmd(data.get("single_key"), "GET")
    dist = find_cmd(data.get("distributed_1M"), "GET")
    if single and dist:
        sr, dr = single.get("rps", 0), dist.get("rps", 0)
        faster = "single-key" if sr > dr else "distributed"
        # Informational: on bare-metal single-key wins (CPU L1 cache); in Docker/WSL2 it may reverse.
        c.add(
            f"Comparison recorded ({faster} was faster this run)",
            True,
            f"single {sr:,.0f} vs dist {dr:,.0f}",
            "informational",
        )
    return c


def key_metric(data) -> str:
    single = (find_cmd(data.get("single_key"), "GET") or {}).get("rps", 0)
    spread = (find_cmd(data.get("distributed_1M"), "GET") or {}).get("rps", 0)
    return f"GET one key {single:,.0f} vs 1M keys {spread:,.0f} req/s"
