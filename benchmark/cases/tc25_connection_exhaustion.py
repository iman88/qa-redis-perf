"""TC-25 Connection exhaustion: p99 growth from 10 to 500 (server: 2,000) connections."""

from benchmark.case import Checks, Table, find_cmd
from benchmark.steps import bench

ID = 25
NAME = "Connection Exhaustion"
TYPE = "Scalability / Bottleneck"
CATEGORY = "Scalability Validation"
DEFAULT = True

PARAMS = {
    "commands": ["get"],
    "clients": [10, 50, 100, 250, 500],  # server: add 1000, 2000
    "requests_per_client": 1_000,
    "min_requests": 100_000,
    "keyspace": 100_000,
}
THRESHOLDS = {"p99_max_ms": 5.0, "growth_signal_x": 2}
COMMAND = "redis-benchmark -t get -n max(c x 1,000, 100,000) -c {10,50,100,250,500} -r 100,000"

DESCRIPTION = (
    "Ramps active connections and tracks p99 growth factor vs the lowest connection count. "
    "Finds where OS scheduler overhead and Redis client-tracking cost become visible in latency."
)
EXPECTED = (
    "p99 under the absolute limit at every tested connection count. "
    "The growth factor is a diagnostic indicator of where connection overhead becomes visible — "
    "recorded informationally, not used as a gate, because a very low baseline "
    "makes even normal variation look like a large multiplier."
)
STAKEHOLDER = (
    "Each application server holds a pool of open connections to Redis. "
    "As the number of app servers grows (deployments, auto-scaling), so does the total connection count. "
    "This test checks whether Redis slows down under hundreds or thousands of simultaneous connections "
    "— even when each connection is not busy. A growth factor above 2x means the infrastructure team "
    "needs to introduce connection pooling or a proxy layer before the next scaling event."
)


def run() -> dict:
    steps = {}
    for n in PARAMS["clients"]:
        print(f"    connections={n}...")
        steps[str(n)] = bench(
            f"TC-25-c{n}",
            commands=PARAMS["commands"],
            requests=max(n * PARAMS["requests_per_client"], PARAMS["min_requests"]),
            clients=n,
            keyspace=PARAMS["keyspace"],
        )

    base_n = PARAMS["clients"][0]
    baseline_p99 = None
    summary = []
    for n in PARAMS["clients"]:
        get = find_cmd(steps.get(str(n), []), "GET")
        if get:
            p99 = get.get("p99_ms")
            if n == base_n:
                baseline_p99 = p99
            summary.append(
                {
                    "connections": n,
                    "rps": get.get("rps"),
                    "p99_ms": p99,
                    f"p99_growth_vs_{base_n}": round(p99 / baseline_p99, 2) if (baseline_p99 and p99) else None,
                }
            )
    return {"summary": summary, "steps": steps}


def _growth_key() -> str:
    return f"p99_growth_vs_{PARAMS['clients'][0]}"


def check(data) -> Checks:
    c = Checks()
    if not isinstance(data, dict) or not isinstance(data.get("summary"), list):
        return c
    limit, signal = THRESHOLDS["p99_max_ms"], THRESHOLDS["growth_signal_x"]
    base_n = PARAMS["clients"][0]
    summary = data["summary"]
    base = next((r for r in summary if r.get("connections") == base_n), None)
    if base:
        p99 = base.get("p99_ms")
        c.add(
            f"Baseline p99 at {base_n} connections < {limit:g} ms", p99 is not None and p99 < limit, f"{p99} ms", f"< {limit} ms"
        )
    # The absolute p99 SLA at every level is the gate that matters for production.
    for r in summary:
        p99 = r.get("p99_ms")
        c.add(
            f"p99 < {limit:g} ms at {r.get('connections')} connections",
            p99 is not None and p99 < limit,
            f"{p99} ms" if p99 is not None else "n/a",
            f"< {limit} ms",
        )
    # Growth factor is informational: > signal x marks the overhead knee point.
    for r in summary:
        growth = r.get(_growth_key())
        if growth is not None and r.get("connections") != base_n:
            c.add(
                f"Growth factor at {r.get('connections')} connections (> {signal}x signals overhead)",
                True,
                f"{growth}x",
                "informational",
            )
    return c


def results_table(data) -> list:
    signal = THRESHOLDS["growth_signal_x"]
    rows = []
    for r in data.get("summary", []):
        growth = r.get(_growth_key())
        rows.append(
            [
                r.get("connections"),
                f"{(r.get('rps') or 0):,.0f}",
                r.get("p99_ms"),
                (f"{growth}x", "val-warn" if growth and growth > signal else ""),
            ]
        )
    return [Table(["Connections", "RPS", "p99 ms", "Growth vs baseline"], rows)]


def key_metric(data) -> str:
    last = data["summary"][-1]
    return f"p99 at {last['connections']} conns: {last.get('p99_ms')} ms ({last.get(_growth_key())}x)"
