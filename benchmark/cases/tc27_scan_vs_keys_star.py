"""TC-27 SCAN vs KEYS *: cursor iteration during live traffic, the safe alternative to TC-07."""

import time

from benchmark.case import Checks, KeyValues, Note, bench_table, find_cmd
from benchmark.steps import BackgroundBench, redis_cli, redis_client, seed_strings

ID = 27
NAME = "SCAN vs KEYS * Safety"
TYPE = "Stress / Calibration"
CATEGORY = "Key Expiry & Safe Iteration"
DEFAULT = True

PARAMS = {
    "seed_keys": 100_000,
    "scan_count": 200,
    "traffic": {"commands": ["get"], "requests": 2_000_000, "clients": 100, "keyspace": 100_000},
    "scan_after_sec": 2,
}
THRESHOLDS = {"p99_max_ms": 2.0}
COMMAND = "redis-py r.scan() cursor loop (count=200) + redis-benchmark -t get -n 2,000,000 -c 100 (background)"

DESCRIPTION = (
    "Iterates the whole keyspace using SCAN (cursor-based, incremental) during live GET traffic "
    "and records the impact on concurrent request p99. "
    "Directly contrasts with TC-07 (KEYS *) to demonstrate that SCAN is the "
    "production-safe alternative — it yields control between cursor steps "
    "so other clients are never blocked."
)
EXPECTED = "Traffic p99 during SCAN stays under the limit (no blocking spike); every seeded key is found."
STAKEHOLDER = (
    "TC-07 showed the danger: KEYS * freezes every user request until the scan completes. "
    "SCAN solves this by doing the same work in small, interruptible steps. "
    "This test proves that scanning the full keyspace with SCAN causes no visible latency spike — "
    "the p99 stays near baseline throughout. "
    "The lesson: any code that used to call KEYS * can be safely replaced with SCAN."
)


def run() -> dict:
    print(f"    Seeding {PARAMS['seed_keys']:,} keys...")
    seed_strings("tc27:key:", PARAMS["seed_keys"])
    redis_cli("SLOWLOG", "RESET")

    print("    Starting GET traffic (background)...")
    traffic = BackgroundBench("TC-27-traffic", **PARAMS["traffic"]).start()
    time.sleep(PARAMS["scan_after_sec"])

    print("    Running SCAN cursor iteration over full keyspace...")
    r = redis_client()
    t0 = time.perf_counter()
    scanned, cursor = 0, 0
    while True:
        cursor, keys = r.scan(cursor, match="tc27:key:*", count=PARAMS["scan_count"])
        scanned += len(keys)
        if cursor == 0:
            break
    elapsed = time.perf_counter() - t0
    r.close()

    rows = traffic.join()
    print(f"    SCAN: {scanned:,} keys in {elapsed:.2f}s ({scanned / elapsed:,.0f} keys/s)")
    return {
        "note": "Compare traffic p99 with TC-07 (KEYS *) and TC-01 (baseline). SCAN should show no spike.",
        "keys_scanned": scanned,
        "scan_elapsed_sec": round(elapsed, 3),
        "scan_rate_keys_per_sec": round(scanned / elapsed),
        "traffic_results": rows,
        "slowlog": redis_cli("SLOWLOG", "GET", "10"),
    }


def check(data) -> Checks:
    c = Checks()
    if not isinstance(data, dict):
        return c
    seeded, limit = PARAMS["seed_keys"], THRESHOLDS["p99_max_ms"]
    scanned = data.get("keys_scanned", 0)
    rate = data.get("scan_rate_keys_per_sec", 0)
    c.add("All keys found by SCAN", scanned >= seeded, f"{scanned:,}", f">= {seeded:,}")
    c.add("SCAN rate recorded", rate > 0, f"{rate:,} keys/s", "> 0")
    g = find_cmd(data.get("traffic_results", []), "GET")
    if g:
        rps, p99 = g.get("rps", 0), g.get("p99_ms")
        c.add("GET rps during SCAN > 0", rps > 0, f"{rps:,.0f} req/s", "> 0")
        c.add(
            f"GET p99 during SCAN < {limit:g} ms (no blocking spike)",
            p99 is not None and p99 < limit,
            f"{p99} ms",
            f"< {limit} ms",
        )
    return c


def results_table(data) -> list:
    return [
        Note(data.get("note", ""), "tc-note"),
        KeyValues(
            [
                ("Keys scanned", f"{data.get('keys_scanned', 0):,}"),
                ("SCAN rate", f"{data.get('scan_rate_keys_per_sec', 0):,} keys/s"),
                ("Elapsed", f"{data.get('scan_elapsed_sec', 0)} s"),
            ]
        ),
        bench_table(data.get("traffic_results", [])),
    ]


def key_metric(data) -> str:
    g = find_cmd(data.get("traffic_results", []), "GET") or {}
    return f"SCAN {data.get('keys_scanned', 0):,} keys | GET p99 {g.get('p99_ms')} ms"
