"""TC-08 O(n) reads on large collections (LRANGE, SMEMBERS)."""

import time

from benchmark.case import Checks, Table
from benchmark.steps import redis_client

ID = 8
NAME = "Large Data Structure O(n) Reads"
TYPE = "Stress"
CATEGORY = "Blocking Commands"
DEFAULT = True

PARAMS = {"elements": 50_000, "partial_range": 1_000, "seed_batch": 5_000}
THRESHOLDS = {}
COMMAND = (
    "redis-py LRANGE tc08:biglist 0 -1 / LRANGE tc08:biglist 0 999 / SMEMBERS tc08:bigset, "
    "timed in-process + server time from SLOWLOG (slowlog-log-slower-than 0 for the duration)"
)

DESCRIPTION = (
    "Tests O(n) read latency on large collections: LRANGE on a large list (full and partial) "
    "and SMEMBERS on a large set. Records two times per read: the server time from SLOWLOG, which is how long "
    "Redis was blocked for every other client, and the client round trip including the transfer of the reply."
)
EXPECTED = (
    "Full LRANGE/SMEMBERS on the whole collection block the server visibly longer than a partial LRANGE; "
    "server time grows with the number of elements returned."
)
STAKEHOLDER = (
    "Like asking a librarian to bring every single book in a section versus just the top 10. "
    "The more elements in a Redis list or set, the longer one read takes — and while it runs, "
    "every other user is blocked. This test quantifies that risk and validates that "
    "application code only reads what it needs, not entire collections."
)


def run() -> dict:
    n, batch = PARAMS["elements"], PARAMS["seed_batch"]
    print(f"    Seeding {n:,}-element list and set...")
    r = redis_client()
    r.delete("tc08:biglist", "tc08:bigset")
    pipe = r.pipeline(transaction=False)
    for i in range(n):
        pipe.rpush("tc08:biglist", f"item:{i}")
        pipe.sadd("tc08:bigset", f"member:{i}")
        if (i + 1) % batch == 0:
            pipe.execute()
            pipe = r.pipeline(transaction=False)
    pipe.execute()

    # Timed in-process: timing a `docker exec redis-cli` call would add ~100 ms of process start to every read.
    # Every command is logged to SLOWLOG while the threshold is 0, which gives the exact server-side time.
    full, part = _sizes()
    previous = r.config_get("slowlog-log-slower-than")["slowlog-log-slower-than"]
    out = {}
    try:
        r.config_set("slowlog-log-slower-than", 0)
        for op, args in [
            (f"LRANGE_{full}", ["LRANGE", "tc08:biglist", "0", "-1"]),
            (f"LRANGE_{part}", ["LRANGE", "tc08:biglist", "0", str(PARAMS["partial_range"] - 1)]),
            (f"SMEMBERS_{full}", ["SMEMBERS", "tc08:bigset"]),
        ]:
            r.slowlog_reset()
            t0 = time.perf_counter()
            reply = r.execute_command(*args)
            elapsed_ms = (time.perf_counter() - t0) * 1000
            out[op] = {
                "elements": len(reply),
                "server_ms": _server_ms(r.slowlog_get(10), args),
                "elapsed_ms": round(elapsed_ms, 2),
            }
    finally:
        r.config_set("slowlog-log-slower-than", previous)
        r.close()
    return out


def _server_ms(entries: list[dict], args: list[str]) -> float | None:
    """Server-side duration of the SLOWLOG entry for this exact command, in ms."""
    wanted = " ".join(args)
    for entry in entries:
        command = entry.get("command")
        command = command.decode() if isinstance(command, bytes) else str(command)
        if command == wanted:
            return round(entry["duration"] / 1000, 3)
    return None


def _sizes() -> tuple[str, str]:
    return f"{PARAMS['elements'] // 1000}k", f"{PARAMS['partial_range'] // 1000}k"


def check(data) -> Checks:
    c = Checks()
    if not isinstance(data, dict):
        return c
    k_full, k_part = _sizes()
    full = data.get(f"LRANGE_{k_full}", {}).get("elapsed_ms", 0)
    partial = data.get(f"LRANGE_{k_part}", {}).get("elapsed_ms", 0)
    smembers = data.get(f"SMEMBERS_{k_full}", {}).get("elapsed_ms", 0)
    c.add(f"LRANGE {k_full} elapsed recorded", full > 0, f"{full} ms", "> 0 ms")
    c.add(f"LRANGE {k_part} elapsed recorded", partial > 0, f"{partial} ms", "> 0 ms")
    c.add(f"SMEMBERS {k_full} elapsed recorded", smembers > 0, f"{smembers} ms", "> 0 ms")
    if full and partial:
        c.add(f"LRANGE {k_full} slower than LRANGE {k_part}", full > partial, f"{full} ms vs {partial} ms", "full > partial")

    # Server-side time (runs since 2026-11-30): how long Redis was blocked for everyone else.
    server = {op: v.get("server_ms") for op, v in data.items() if isinstance(v, dict) and "server_ms" in v}
    if server:
        for op, ms in server.items():
            c.add(f"{op.replace('_', ' ')} server time recorded", ms is not None, f"{ms} ms", "SLOWLOG entry found")
        s_full, s_part = server.get(f"LRANGE_{k_full}"), server.get(f"LRANGE_{k_part}")
        if s_full is not None and s_part is not None:
            c.add(
                f"LRANGE {k_full} blocks the server longer than LRANGE {k_part}",
                s_full > s_part,
                f"{s_full} ms vs {s_part} ms",
                "full > partial",
            )
    return c


def results_table(data) -> list:
    rows = [[op, v.get("elements", "-"), v.get("server_ms", "-"), v.get("elapsed_ms")] for op, v in data.items()]
    return [Table(["Operation", "Elements", "Server ms (SLOWLOG)", "Round trip ms"], rows)]


def key_metric(data) -> str:
    full, part = _sizes()
    key = "server_ms" if "server_ms" in data.get(f"LRANGE_{full}", {}) else "elapsed_ms"
    label = "server" if key == "server_ms" else "elapsed"
    return (
        f"LRANGE {full}: {data.get(f'LRANGE_{full}', {}).get(key)} ms vs {part}: "
        f"{data.get(f'LRANGE_{part}', {}).get(key)} ms ({label})"
    )
