"""Checks and report blocks shared by the Locust test cases (TC-11, TC-24). Limits come from each TC's THRESHOLDS."""

from __future__ import annotations

from benchmark.case import Checks, KeyValues, Link, Table


def check_locust(data: dict, thresholds: dict) -> Checks:
    """Hard gates: the client was not saturated, every operation ran, nothing failed, p99 per operation within limit."""
    c = Checks()
    if not isinstance(data, dict) or "operations" not in data:
        return c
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
    return c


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
