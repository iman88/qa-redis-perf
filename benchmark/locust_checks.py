"""Checks and report blocks shared by the Locust test cases (TC-11, TC-24). Limits come from each TC's THRESHOLDS."""

from __future__ import annotations

from benchmark.case import Checks, KeyValues, Link, Table


def check_locust(data: dict, thresholds: dict, expected_operations: list[str]) -> Checks:
    """Hard gates: Locust ran to the end, every operation of the case ran, the client was not saturated, nothing
    failed, p99 per operation within limit."""
    c = Checks()
    if not isinstance(data, dict) or "operations" not in data:
        return c
    exit_code = data.get("exit_code")
    c.add("Locust finished cleanly (exit code 0)", exit_code == 0, f"{exit_code}", "0")
    # A Locust stopped early (SIGTERM) still writes its stats and exits with 0.
    planned, duration = data.get("run_time_s"), data.get("duration_s")
    c.add(
        "Locust ran for its whole run time",
        bool(planned and duration) and duration >= planned,
        f"{duration} s" if duration else "not measured",
        f">= {planned} s",
    )
    # Only the operations in the CSV get per-operation gates below, so one that never ran would leave no trace.
    seen = {op["name"] for op in data["operations"]}
    missing = [name for name in expected_operations if name not in seen]
    c.add(
        "Every operation of the case ran",
        not missing,
        f"missing: {', '.join(missing)}" if missing else f"all {len(expected_operations)}",
        ", ".join(expected_operations),
    )
    cpu_limit, p99_limit = thresholds["client_cpu_max_pct"], thresholds["p99_max_ms"]
    max_failures = thresholds["max_failure_pct"]

    # The median of the 1 s samples, not the average: ramp-up seconds pull the average down (a saturated run averaged
    # 85% while its median was 97%). 0% means the sampling missed the working process, so it counts as not measured.
    cpu = data.get("client_cpu_median_pct")
    measured = bool(cpu)
    c.add(
        f"Load generator not saturated (Locust CPU median < {cpu_limit}% of one core)",
        measured and cpu < cpu_limit,
        f"{cpu}%" if measured else f"not measured ({cpu})",
        f"0 < CPU < {cpu_limit}%",
    )
    for op in data["operations"]:
        name = op["name"]
        c.add(f"{name}: requests sent", op["requests"] > 0, f"{op['requests']:,}", "> 0")
        failure_pct = op["failures"] / op["requests"] * 100 if op["requests"] else 100.0
        c.add(
            f"{name}: failed requests <= {max_failures:g}%",
            failure_pct <= max_failures,
            f"{op['failures']:,} ({failure_pct:.2f}%)",
            f"<= {max_failures:g}%",
        )
        c.add(f"{name}: p99 < {p99_limit:g} ms", op["p99_ms"] < p99_limit, f"{op['p99_ms']:g} ms", f"< {p99_limit:g} ms")
    c.add("Keyspace hit ratio over the run (INFO stats, whole server)", True, hit_ratio_text(data), "informational")
    return c


def hit_ratio_text(data: dict) -> str:
    """keyspace_hits / (hits + misses) over the run, from the INFO stats delta run() recorded."""
    hits, misses = data.get("keyspace_hits"), data.get("keyspace_misses")
    if hits is None or misses is None:
        return "not measured"
    if hits + misses == 0:
        return "no reads"
    return f"{hits / (hits + misses):.1%} ({hits:,} hits, {misses:,} misses)"


def locust_blocks(data: dict) -> list:
    total = data.get("aggregated", {})
    return [
        KeyValues(
            [
                ("Users / run time", f"{data.get('users')} users, {data.get('run_time')}"),
                ("Throughput (all operations)", f"{total.get('rps', 0):,.0f} req/s"),
                (
                    "Locust CPU (median / avg / max, % of one core)",
                    f"{data.get('client_cpu_median_pct')} / {data.get('client_cpu_avg_pct')} / {data.get('client_cpu_max_pct')}",
                ),
                (
                    "Seed / session keys seeded / keys reset",
                    f"{data.get('seed')} / {data.get('sessions_seeded')} / {data.get('keys_reset')}",
                ),
                ("Keyspace hit ratio (whole server)", hit_ratio_text(data)),
            ]
        ),
        Table(
            ["Operation", "Requests", "Failures", "RPS", "avg ms", "p50 ms", "p95 ms", "p99 ms", "max ms"],
            [
                [
                    o["name"],
                    f"{o['requests']:,}",
                    o["failures"],
                    o["rps"],
                    o["avg_ms"],
                    o["p50_ms"],
                    o["p95_ms"],
                    o["p99_ms"],
                    o["max_ms"],
                ]
                for o in [*data.get("operations", []), *([total] if total else [])]
            ],
        ),
        Link("Open Locust's own report (charts over time)", data.get("html_report", "")),
    ]


def locust_key_metric(data: dict) -> str:
    total = data.get("aggregated", {})
    slowest = max(data.get("operations", []), key=lambda o: o["p99_ms"], default={})
    return f"{total.get('rps', 0):,.0f} req/s | worst p99 {slowest.get('p99_ms', 0):g} ms ({slowest.get('name', '-')})"
