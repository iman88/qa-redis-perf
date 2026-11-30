"""TC-03 Payload size impact on throughput."""

from benchmark.case import Checks, benchmark_command, find_cmd
from benchmark.steps import bench

ID = 3
NAME = "Payload Size Impact on Throughput"
TYPE = "Load"
CATEGORY = "Baseline & Throughput"
DEFAULT = True

PARAMS = {"commands": ["set", "get"], "requests": 100_000, "clients": 50, "data_size": [64, 512, 1024, 10240]}
THRESHOLDS = {}
COMMAND = benchmark_command(PARAMS)

DESCRIPTION = (
    "Measures how value size affects throughput and latency, from small values to 10 KB. "
    "Reveals where serialisation or network bandwidth becomes the bottleneck."
)
EXPECTED = "Throughput decreases as payload grows. Document the drop at each size relative to TC-01."
STAKEHOLDER = (
    "A delivery system can move many small packages per hour, but throughput drops when packages are large and heavy. "
    "If the application stores large objects such as images or JSON documents, "
    "the real throughput will be much lower than benchmarks that use tiny values. "
    "This test reveals the true capacity for the actual data sizes used in production."
)


def run() -> dict:
    out = {}
    for size in PARAMS["data_size"]:
        print(f"    payload={size}b...")
        out[str(size)] = bench(
            f"TC-03-d{size}",
            commands=PARAMS["commands"],
            requests=PARAMS["requests"],
            clients=PARAMS["clients"],
            data_size=size,
        )
    return out


def check(data) -> Checks:
    c = Checks()
    if not isinstance(data, dict):
        return c
    rps = {}
    for size, rows in data.items():
        g = find_cmd(rows, "GET")
        if g:
            rps[int(size)] = g.get("rps", 0)
    sizes = sorted(rps)
    for s in sizes:
        c.add(f"GET rps at {s}B payload", rps[s] > 0, f"{rps[s]:,.0f} req/s", "> 0")
    if len(sizes) >= 2:
        c.add(
            "rps drops as payload grows",
            rps[sizes[-1]] < rps[sizes[0]],
            f"{rps[sizes[0]]:,.0f} -> {rps[sizes[-1]]:,.0f}",
            "decreasing",
        )
    return c


def key_metric(data) -> str:
    sizes = sorted(data, key=int)
    first, last = (find_cmd(data[s], "GET") or {} for s in (sizes[0], sizes[-1]))
    return f"GET {first.get('rps', 0):,.0f} req/s at {sizes[0]} B -> {last.get('rps', 0):,.0f} at {sizes[-1]} B"
