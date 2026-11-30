"""TC-06 Client-side bottleneck check: more benchmark threads, same server."""

from benchmark.case import Checks, benchmark_command, find_cmd
from benchmark.steps import bench

ID = 6
NAME = "Client-Side Bottleneck Check"
TYPE = "Calibration"
CATEGORY = "Calibration"
DEFAULT = True

PARAMS = {"commands": ["get"], "requests": 1_000_000, "clients": 100, "threads": [1, 4, 8]}
THRESHOLDS = {}
COMMAND = benchmark_command(PARAMS)

DESCRIPTION = (
    "Confirms the Redis server is the limiting factor, not the benchmark client tool. "
    "If req/s rises with more client threads, the single-thread client was the bottleneck."
)
EXPECTED = "Throughput flat across thread counts = Redis is the limit. Rising = client was the bottleneck."
STAKEHOLDER = (
    "Before blaming the server for slow numbers, we verify the measuring instrument itself is not the problem. "
    "This test is like calibrating a stopwatch before timing a race. "
    "If adding more benchmark threads increases throughput, our numbers were limited by the test tool, not Redis — "
    "meaning we were under-reporting the server's true capacity."
)


def run() -> dict:
    out = {}
    for threads in PARAMS["threads"]:
        print(f"    threads={threads}...")
        out[str(threads)] = bench(
            f"TC-06-t{threads}",
            commands=PARAMS["commands"],
            requests=PARAMS["requests"],
            clients=PARAMS["clients"],
            threads=threads,
        )
    return out


def check(data) -> Checks:
    c = Checks()
    if not isinstance(data, dict):
        return c
    rps = {}
    for threads, rows in data.items():
        g = find_cmd(rows, "GET")
        if g:
            rps[int(threads)] = g.get("rps", 0)
    for t in sorted(rps):
        c.add(f"GET rps at {t} threads", rps[t] > 0, f"{rps[t]:,.0f} req/s", "> 0")
    return c


def key_metric(data) -> str:
    rps = [
        f"{t}: {(find_cmd(rows, 'GET') or {}).get('rps', 0):,.0f}" for t, rows in sorted(data.items(), key=lambda kv: int(kv[0]))
    ]
    return "GET req/s by threads " + " | ".join(rps)
