"""TC-20 Bandwidth saturation: 1 KB to 100 KB payloads."""

from benchmark.case import Checks, Table, benchmark_command, find_cmd
from benchmark.steps import bench

ID = 20
NAME = "Bandwidth Saturation"
TYPE = "Throughput / Bottleneck"
CATEGORY = "Throughput Ceiling"
DEFAULT = True

PARAMS = {"commands": ["set", "get"], "requests": 50_000, "clients": 50, "data_size": [1024, 4096, 10240, 51200, 102400]}
THRESHOLDS = {}
COMMAND = benchmark_command(PARAMS)

DESCRIPTION = (
    "Ramps payload from 1 KB to 100 KB and tracks effective throughput (req/s) and bandwidth (MB/s). "
    "Finds the size at which network or memory bandwidth — not CPU — becomes the bottleneck."
)
EXPECTED = "req/s drops with payload; effective MB/s plateaus at the bandwidth ceiling, identifying the bottleneck type."
STAKEHOLDER = (
    "If the application stores large objects — images, documents, serialised models — "
    "at some size the network pipe between client and Redis becomes the ceiling, not Redis itself. "
    "This test finds that ceiling and tells the infrastructure team whether the current network link "
    "is adequate or whether larger values require a different architecture (e.g. object storage instead of Redis)."
)


def run() -> dict:
    results = {}
    for size in PARAMS["data_size"]:
        label = f"{size // 1024}KB"
        print(f"    payload={label}...")
        rows = bench(
            f"TC-20-{label}", commands=PARAMS["commands"], requests=PARAMS["requests"], clients=PARAMS["clients"], data_size=size
        )
        for r in rows:
            if r.get("rps") and r.get("payload_bytes"):
                r["bandwidth_mbps"] = round(r["rps"] * r["payload_bytes"] / 1024 / 1024, 2)
        results[label] = rows
    return results


def check(data) -> Checks:
    c = Checks()
    if not isinstance(data, dict):
        return c
    rps, bandwidth = {}, {}
    for label, rows in data.items():
        g = find_cmd(rows, "GET")
        if g:
            kb = int(label.replace("KB", ""))
            rps[kb] = g.get("rps", 0)
            bandwidth[kb] = g.get("bandwidth_mbps", 0)
    for kb in sorted(rps):
        c.add(f"GET rps at {kb}KB payload", rps[kb] > 0, f"{rps[kb]:,.0f} req/s", "> 0")
        c.add(f"bandwidth recorded at {kb}KB", bandwidth.get(kb, 0) > 0, f"{bandwidth.get(kb, 0)} MB/s", "> 0")
    sizes = sorted(rps)
    if len(sizes) >= 2:
        c.add(
            "throughput drops with larger payload",
            rps[sizes[-1]] < rps[sizes[0]],
            f"{rps[sizes[0]]:,.0f} -> {rps[sizes[-1]]:,.0f}",
            "decreasing",
        )
    return c


def results_table(data) -> list:
    rows = [
        [label, r.get("command", ""), f"{r.get('rps', 0):,.0f}", r.get("p95_ms"), r.get("p99_ms"), r.get("bandwidth_mbps")]
        for label, step in data.items()
        for r in step
        if isinstance(r, dict) and "rps" in r
    ]
    return [Table(["Payload", "Command", "RPS", "p95 ms", "p99 ms", "MB/s"], rows)]


def key_metric(data) -> str:
    largest = list(data)[-1]
    g = find_cmd(data[largest], "GET") or {}
    return f"GET at {largest}: {g.get('rps', 0):,.0f} req/s, {g.get('bandwidth_mbps')} MB/s"
