"""TC-26 TTL expiry overhead: GET traffic while many keys expire at once."""

from benchmark.case import Checks, KeyValues, bench_table, find_cmd
from benchmark.steps import bench, info_value, redis_cli, redis_client

ID = 26
NAME = "TTL / Key Expiry Overhead"
TYPE = "Bottleneck Analysis"
CATEGORY = "Key Expiry & Safe Iteration"
DEFAULT = True

PARAMS = {
    "keys": 200_000,
    "ttl_sec": 3,
    "traffic": {"commands": ["get"], "requests": 500_000, "clients": 50, "keyspace": 200_000},
}
THRESHOLDS = {"min_expired_ratio": 0.5, "p99_max_ms": 5.0}
COMMAND = "redis-py SETEX x 200,000 keys (TTL=3s) + redis-benchmark -t get -n 500,000 -c 50 -r 200,000"

DESCRIPTION = (
    "Seeds keys with a short TTL then runs concurrent GET traffic while Redis's "
    "active expiry cycle is deleting those keys. Captures the expired_keys delta and traffic p99 "
    "to quantify the CPU and latency cost of high-churn TTL workloads."
)
EXPECTED = "Most seeded keys expire during the traffic window; GET p99 stays under the limit during the expiry cycle."
STAKEHOLDER = (
    "Session caches, rate limiters, and OTP tokens all rely on automatic key expiration. "
    "When thousands of keys expire at once, Redis runs a background scan to clean them up — "
    "and that scan competes with live requests. "
    "This test shows how much latency and CPU that expiry work costs, "
    "so the team can decide whether to spread expiry times (add jitter to TTLs) "
    "or provision more CPU headroom."
)


def run() -> dict:
    n, ttl = PARAMS["keys"], PARAMS["ttl_sec"]
    print(f"    Seeding {n:,} keys with TTL={ttl}s...")
    r = redis_client()
    pipe = r.pipeline(transaction=False)
    for i in range(n):
        pipe.setex(f"tc26:ttl:{i}", ttl, f"value:{i}")
        if (i + 1) % 10_000 == 0:
            pipe.execute()
            pipe = r.pipeline(transaction=False)
    pipe.execute()
    r.close()

    before = redis_cli("INFO", "stats")
    print(f"    Running GET traffic while keys expire (~{ttl}s window)...")
    rows = bench("TC-26-traffic", **PARAMS["traffic"])
    after = redis_cli("INFO", "stats")

    expired = int(info_value(after, "expired_keys") or 0) - int(info_value(before, "expired_keys") or 0)
    print(f"    Expired keys delta: {expired:,}")
    return {"keys_seeded": n, "ttl_seconds": ttl, "expired_keys_delta": expired, "traffic_results": rows}


def check(data) -> Checks:
    c = Checks()
    if not isinstance(data, dict):
        return c
    t = THRESHOLDS
    expired = data.get("expired_keys_delta", 0)
    seeded = data.get("keys_seeded", PARAMS["keys"])
    ratio = t["min_expired_ratio"]
    c.add("Expired keys delta recorded", expired > 0, f"{expired:,}", "> 0")
    c.add(
        "Majority of seeded keys expired",
        expired >= seeded * ratio,
        f"{expired:,} / {seeded:,}",
        f">= {int(seeded * ratio):,} ({ratio:.0%})",
    )
    g = find_cmd(data.get("traffic_results", []), "GET")
    if g:
        rps, p99 = g.get("rps", 0), g.get("p99_ms")
        c.add("GET rps during expiry > 0", rps > 0, f"{rps:,.0f} req/s", "> 0")
        c.add(
            f"GET p99 during expiry < {t['p99_max_ms']:g} ms",
            p99 is not None and p99 < t["p99_max_ms"],
            f"{p99} ms",
            f"< {t['p99_max_ms']} ms",
        )
    return c


def results_table(data) -> list:
    return [
        KeyValues(
            [
                (f"Keys seeded (TTL={data.get('ttl_seconds')}s)", f"{data.get('keys_seeded', 0):,}"),
                ("Expired keys delta", f"{data.get('expired_keys_delta', 0):,}"),
            ]
        ),
        bench_table(data.get("traffic_results", [])),
    ]


def key_metric(data) -> str:
    g = find_cmd(data.get("traffic_results", []), "GET") or {}
    return f"{data.get('expired_keys_delta', 0):,} keys expired | GET p99 {g.get('p99_ms')} ms"
