"""TC-19 Maximum sustainable throughput (MST) below the p99 SLA."""

from benchmark.case import Checks, KeyValues, benchmark_command, find_cmd
from benchmark.steps import bench

ID = 19
NAME = "Maximum Sustainable Throughput"
TYPE = "Throughput"
CATEGORY = "Throughput Ceiling"
DEFAULT = True

PARAMS = {
    "commands": ["set", "get"],
    "requests": 200_000,
    "clients": [1, 5, 10, 25, 50, 75, 100, 150],  # server: add 200, 300, 500
    "keyspace": 100_000,
}
THRESHOLDS = {"p99_sla_ms": 5.0, "min_mst_rps": 50_000}
COMMAND = benchmark_command(PARAMS)

DESCRIPTION = (
    "Incrementally increases concurrency until GET p99 exceeds the SLA threshold. "
    "Reports the MST — the highest req/s at which the SLA is still met — and the concurrency knee point."
)
EXPECTED = "MST and knee-point concurrency clearly identified. Chart: p99 vs concurrency with the SLA line annotated."
STAKEHOLDER = (
    "This is the single most important number for capacity planning: "
    "the maximum traffic Redis can handle while still meeting the agreed response-time SLA. "
    "Beyond this point, adding more load makes the system slower for everyone. "
    "The MST tells operations exactly when to scale out, and tells the business how much headroom exists "
    "before the next infrastructure investment is needed."
)


def run() -> dict:
    sla = THRESHOLDS["p99_sla_ms"]
    mst_rps, mst_clients, knee_clients = 0.0, 0, None
    steps = {}
    for clients in PARAMS["clients"]:
        print(f"    clients={clients}...")
        rows = bench(
            f"TC-19-c{clients}",
            commands=PARAMS["commands"],
            requests=PARAMS["requests"],
            clients=clients,
            keyspace=PARAMS["keyspace"],
        )
        steps[str(clients)] = rows
        get = find_cmd(rows, "GET")
        if get and get.get("p99_ms") is not None:
            if get["p99_ms"] <= sla:
                mst_rps, mst_clients = get["rps"], clients
            elif knee_clients is None:
                knee_clients = clients

    summary = {
        "sla_threshold_ms": sla,
        "mst_rps": round(mst_rps),
        "mst_at_clients": mst_clients,
        "sla_breach_at_clients": knee_clients,
        "verdict": "MST FOUND" if mst_rps > 0 else "SLA NEVER MET",
    }
    print(f"  MST: {summary['mst_rps']:,} req/s at {mst_clients} clients; SLA breach at {knee_clients} clients")
    return {"summary": summary, "steps": steps}


def check(data) -> Checks:
    c = Checks()
    if not isinstance(data, dict) or "summary" not in data:
        return c
    s = data["summary"]
    mst = s.get("mst_rps", 0)
    floor = THRESHOLDS["min_mst_rps"]
    c.add("MST found (SLA met at some concurrency)", mst > 0, f"{mst:,} req/s", "> 0")
    c.add(f"MST >= {floor:,} req/s", mst >= floor, f"{mst:,} req/s", f">= {floor:,}")
    c.add("SLA threshold recorded", s.get("sla_threshold_ms") is not None, f"{s.get('sla_threshold_ms')} ms", "data present")
    breach = s.get("sla_breach_at_clients")
    c.add(
        "SLA breach point identified",
        breach is not None or mst > 0,
        f"breach at {breach} clients" if breach else "no breach in tested range",
        "identified or none",
    )
    return c


def results_table(data) -> list:
    s = data.get("summary", {})
    found = "val-pass" if s.get("mst_rps", 0) > 0 else "val-fail"
    return [
        KeyValues(
            [
                ("Verdict", (s.get("verdict", ""), found)),
                ("SLA threshold", f"{s.get('sla_threshold_ms')} ms p99"),
                ("MST", f"{s.get('mst_rps', 0):,} req/s at {s.get('mst_at_clients')} clients"),
                ("SLA breach at", f"{s['sla_breach_at_clients']} clients" if s.get("sla_breach_at_clients") else "not reached"),
            ]
        )
    ]


def key_metric(data) -> str:
    s = data.get("summary", {})
    return f"MST {s.get('mst_rps', 0):,} req/s @ {s.get('mst_at_clients')} clients"


def chart(data, path) -> bool:
    import matplotlib.pyplot as plt

    summary, steps = data.get("summary", {}), data.get("steps", {})
    points = [(int(n), find_cmd(steps[n], "GET")) for n in sorted(steps, key=int)]
    points = [(n, g) for n, g in points if g]
    x = [n for n, _ in points]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5))
    fig.suptitle("TC-19: Maximum Sustainable Throughput")
    ax1.plot(x, [g.get("rps") or 0 for _, g in points], "b-o")
    if summary.get("mst_at_clients"):
        ax1.axvline(summary["mst_at_clients"], color="green", linestyle="--", label=f"MST @ {summary['mst_at_clients']} clients")
    ax1.set(xlabel="Concurrent clients", ylabel="Requests / sec", title="Throughput")

    ax2.plot(x, [g.get("p99_ms") or 0 for _, g in points], "r-o")
    if summary.get("sla_threshold_ms"):
        ax2.axhline(summary["sla_threshold_ms"], color="red", linestyle="--", label=f"SLA {summary['sla_threshold_ms']} ms")
    if summary.get("sla_breach_at_clients"):
        ax2.axvline(
            summary["sla_breach_at_clients"],
            color="orange",
            linestyle="--",
            label=f"Breach @ {summary['sla_breach_at_clients']} clients",
        )
    ax2.set(xlabel="Concurrent clients", ylabel="p99 latency (ms)", title="p99 Latency vs SLA")
    for ax in (ax1, ax2):
        ax.legend()
        ax.grid(True)
    plt.tight_layout()
    plt.savefig(path, dpi=150)
    plt.close()
    return True
