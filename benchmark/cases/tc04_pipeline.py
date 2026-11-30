"""TC-04 Pipelining effect (calibration): how much -P inflates req/s."""

from benchmark.case import Checks, benchmark_command
from benchmark.steps import bench

ID = 4
NAME = "Pipelining Effect (Calibration)"
TYPE = "Calibration"
CATEGORY = "Calibration"
DEFAULT = True

PARAMS = {"commands": ["set"], "requests": 100_000, "clients": 50, "pipeline": [1, 8, 16]}
THRESHOLDS = {"faster_pipeline_than": [16, 1]}
COMMAND = benchmark_command(PARAMS)

DESCRIPTION = (
    "Quantifies the artificial throughput boost from pipelining. "
    "Pipelining sends multiple commands in one round-trip and inflates req/s — "
    "only valid if the application actually pipelines."
)
EXPECTED = "The deepest pipeline shows many times the req/s of -P 1. Always use -P 1 as the honest baseline."
STAKEHOLDER = (
    "Some vendors quote impressive benchmark numbers using a 'bulk order' shortcut that most applications never use. "
    "This test shows how much those numbers are inflated. "
    "We always benchmark with pipelining disabled (P=1) to report honest, comparable figures — "
    "the kind you will actually see in production."
)


def run() -> dict:
    out = {}
    for depth in PARAMS["pipeline"]:
        print(f"    pipeline={depth}...")
        out[str(depth)] = bench(
            f"TC-04-P{depth}",
            commands=PARAMS["commands"],
            requests=PARAMS["requests"],
            clients=PARAMS["clients"],
            pipeline=depth,
        )
    return out


def check(data) -> Checks:
    c = Checks()
    if not isinstance(data, dict):
        return c
    rps = {int(p): rows[0].get("rps", 0) for p, rows in data.items() if rows}
    for p in sorted(rps):
        c.add(f"rps at pipeline={p}", rps[p] > 0, f"{rps[p]:,.0f} req/s", "> 0")
    deep, shallow = THRESHOLDS["faster_pipeline_than"]
    if shallow in rps and deep in rps:
        c.add(
            f"pipeline={deep} faster than pipeline={shallow}",
            rps[deep] > rps[shallow],
            f"{rps[shallow]:,.0f} -> {rps[deep]:,.0f}",
            f"P{deep} > P{shallow}",
        )
    return c


def key_metric(data) -> str:
    depths = sorted(data, key=int)
    low, high = data[depths[0]][0]["rps"], data[depths[-1]][0]["rps"]
    return f"SET {low:,.0f} req/s at P{depths[0]} -> {high:,.0f} at P{depths[-1]} ({high / low:.1f}x)"
