"""TC-02 Concurrency saturation point: same workload at rising client counts."""

from benchmark.case import Checks, benchmark_command, find_cmd
from benchmark.steps import bench

ID = 2
NAME = "Concurrency Saturation Point"
TYPE = "Scalability"
CATEGORY = "Baseline & Throughput"
DEFAULT = True

PARAMS = {"commands": ["set", "get"], "requests": 500_000, "clients": [1, 10, 50, 100, 500]}
THRESHOLDS = {"rps_rises_between_clients": [1, 50]}
COMMAND = benchmark_command(PARAMS)

DESCRIPTION = (
    "Finds the concurrency level where throughput plateaus and p99 latency climbs sharply. "
    "Runs the same workload at each client count and plots the curve."
)
EXPECTED = (
    "req/s rises then flattens; p99 stable until a knee point, then climbs sharply. Identifies the optimal concurrency ceiling."
)
STAKEHOLDER = (
    "Like opening additional service windows at a bank — at some point adding more windows stops helping "
    "because requests arrive faster than any new window can clear them. "
    "This test finds exactly where that point is for Redis, directly answering how many "
    "application servers can connect to a single Redis node before response times begin to degrade."
)


def run() -> dict:
    out = {}
    for clients in PARAMS["clients"]:
        print(f"    clients={clients}...")
        out[str(clients)] = bench(f"TC-02-c{clients}", commands=PARAMS["commands"], requests=PARAMS["requests"], clients=clients)
    return out


def check(data) -> Checks:
    c = Checks()
    if not isinstance(data, dict):
        return c
    rps_by_c = {}
    for clients, rows in data.items():
        g = find_cmd(rows, "GET")
        if g:
            rps_by_c[int(clients)] = g.get("rps", 0)
    for n in sorted(rps_by_c):
        c.add(f"GET rps at {n} clients", rps_by_c[n] > 0, f"{rps_by_c[n]:,.0f} req/s", "> 0")
    low, high = THRESHOLDS["rps_rises_between_clients"]
    if low in rps_by_c and high in rps_by_c:
        c.add(
            f"rps increases from c={low} to c={high}",
            rps_by_c[high] > rps_by_c[low],
            f"{rps_by_c[low]:,.0f} -> {rps_by_c[high]:,.0f}",
            "monotonic increase",
        )
    for clients, rows in data.items():
        g = find_cmd(rows, "GET")
        if g and g.get("p99_ms") is not None:
            c.add(f"GET p99 recorded at {clients} clients", True, f"{g['p99_ms']} ms", "data present")
    return c


def chart(data, path) -> bool:
    import matplotlib.pyplot as plt

    clients = sorted(data, key=int)
    series = {cmd: [(find_cmd(data[n], cmd) or {}) for n in clients] for cmd in ("SET", "GET")}
    x = [int(n) for n in clients]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 5))
    fig.suptitle("TC-02: Throughput and Latency vs Concurrency")
    for cmd, style in (("SET", "b-o"), ("GET", "r-o")):
        ax1.plot(x, [r.get("rps") or 0 for r in series[cmd]], style, label=cmd)
        ax2.plot(x, [r.get("p99_ms") or 0 for r in series[cmd]], style, label=f"{cmd} p99")
    ax1.set(xlabel="Concurrent clients", ylabel="Requests / sec", title="Throughput")
    ax2.set(xlabel="Concurrent clients", ylabel="p99 latency (ms)", title="Tail Latency")
    for ax in (ax1, ax2):
        ax.legend()
        ax.grid(True)
    plt.tight_layout()
    plt.savefig(path, dpi=150)
    plt.close()
    return True


def key_metric(data) -> str:
    rps, clients = max(((find_cmd(rows, "GET") or {}).get("rps", 0), int(n)) for n, rows in data.items())
    return f"GET peak {rps:,.0f} req/s at {clients} clients"
