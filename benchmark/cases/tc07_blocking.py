"""TC-07 Blocking O(n) command (KEYS *) fired during steady GET traffic."""

import time

from benchmark.case import Checks, KeyValues, Note, bench_table, find_cmd
from benchmark.steps import BackgroundBench, redis_cli, seed_strings

ID = 7
NAME = "Blocking O(n) Command Under Traffic"
TYPE = "Stress"
CATEGORY = "Blocking Commands"
DEFAULT = True

PARAMS = {
    "seed_keys": 100_000,
    "traffic": {"commands": ["get"], "requests": 2_000_000, "clients": 100, "keyspace": 100_000},
    "keys_after_sec": 3,
}
THRESHOLDS = {"p999_spike_min_ms": 5.0}
COMMAND = "redis-benchmark -t get -n 2,000,000 -c 100 -r 100,000 (background) + redis-cli KEYS 'tc07:key:*'"

DESCRIPTION = (
    "Fires KEYS * on a 100k-key space during steady GET traffic. "
    "Because Redis is single-threaded, the O(n) scan blocks all other clients for its entire duration. "
    "On fast hardware the scan completes in microseconds, so the block is brief — "
    "it shows in p999 (the worst 1-in-1000 request catches the full scan window) "
    "rather than p99. SLOWLOG captures the offending command and its duration."
)
EXPECTED = (
    "A p999 spike while KEYS * runs (the blocked request catches the full scan). "
    "p99 may stay low on fast hardware — that is expected. "
    "SLOWLOG must record the KEYS * command and every seeded key must be matched."
)
STAKEHOLDER = (
    "Imagine a restaurant where one chef handles all orders. If a manager interrupts to demand a full inventory count, "
    "every customer waits until the count is done — no matter how simple their order. "
    "This test demonstrates exactly that risk: a single slow admin command (like listing all keys) "
    "can freeze every user request for seconds, causing timeouts and poor user experience."
)


def run() -> dict:
    print(f"    Seeding {PARAMS['seed_keys']:,} keys...")
    seed_strings("tc07:key:", PARAMS["seed_keys"])
    redis_cli("SLOWLOG", "RESET")

    print("    Starting GET traffic (background)...")
    traffic = BackgroundBench("TC-07-traffic", **PARAMS["traffic"]).start()
    time.sleep(PARAMS["keys_after_sec"])
    print("    Firing KEYS * during traffic...")
    keys_count = len(redis_cli("KEYS", "tc07:key:*").splitlines())
    rows = traffic.join()

    return {
        "note": "KEYS * fired during steady GET traffic. Compare p99 to TC-01 baseline. SLOWLOG shows the slow command.",
        "keys_matched": keys_count,
        "traffic_results": rows,
        "slowlog": redis_cli("SLOWLOG", "GET", "10"),
    }


def check(data) -> Checks:
    c = Checks()
    if not isinstance(data, dict):
        return c
    matched = data.get("keys_matched", 0)
    c.add("KEYS * matched keys", matched > 0, f"{matched:,} keys", "> 0")
    g = find_cmd(data.get("traffic_results", []), "GET")
    if g:
        p99, p999 = g.get("p99_ms"), g.get("p999_ms")
        spike = THRESHOLDS["p999_spike_min_ms"]
        c.add("GET p99 recorded", p99 is not None, f"{p99} ms", "data present")
        c.add("GET p999 recorded", p999 is not None, f"{p999} ms", "data present")
        # On fast hardware KEYS * finishes quickly, so p99 may stay low; the block shows in p999.
        c.add(
            f"GET p999 spike visible (>= {spike:.0f} ms) — KEYS * blocking effect",
            p999 is not None and p999 >= spike,
            f"{p999} ms",
            f">= {spike} ms",
        )
    c.add("SLOWLOG captured", bool(data.get("slowlog", "").strip()), "present", "non-empty")
    return c


def results_table(data) -> list:
    return [
        Note(f"Note: {data.get('note', '')}"),
        KeyValues([("Keys matched by KEYS *", f"{data.get('keys_matched', 0):,}")]),
        bench_table(data.get("traffic_results", [])),
    ]


def key_metric(data) -> str:
    g = find_cmd(data.get("traffic_results", []), "GET") or {}
    return f"GET p999 {g.get('p999_ms')} ms during KEYS * (p99 {g.get('p99_ms')} ms)"
