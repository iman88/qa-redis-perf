"""TC-23 SLA gate: pass/fail on p95, p99 and throughput for a standard workload."""

from benchmark.case import Checks, Note, Table, benchmark_command
from benchmark.steps import bench

ID = 23
NAME = "SLA Gate (Pass/Fail)"
TYPE = "Production Readiness"
CATEGORY = "Production Readiness"
DEFAULT = True

PARAMS = {"commands": ["set", "get"], "requests": 200_000, "clients": 50, "keyspace": 100_000}
THRESHOLDS = {"p95_max_ms": 2.0, "p99_max_ms": 5.0, "min_rps": 50_000}
COMMAND = benchmark_command(PARAMS)

DESCRIPTION = (
    "Configurable pass/fail gate: runs a standard 50-client SET/GET workload and checks each result "
    "against the SLA thresholds. Designed as the final CI check before a release. Exit code 1 on failure."
)
EXPECTED = "PASS: all thresholds met. FAIL: lists every breach with actual vs allowed value."
STAKEHOLDER = (
    "This is the release quality gate: a simple PASS or FAIL verdict against the agreed performance SLA. "
    "No technical knowledge is needed to interpret it. "
    "A FAIL means the system does not meet its contractual obligations and must not be deployed. "
    "A PASS confirms the performance contract is met and the release is cleared from a Redis perspective."
)


def run() -> dict:
    t = THRESHOLDS
    violations, verdicts = [], []
    for r in bench("TC-23", **PARAMS):
        v = {"command": r["command"], "rps": r["rps"], "p95_ms": r.get("p95_ms"), "p99_ms": r.get("p99_ms"), "violations": []}
        if v["p95_ms"] is not None and v["p95_ms"] > t["p95_max_ms"]:
            v["violations"].append(f"{v['command']}: p95 {v['p95_ms']} ms > SLA {t['p95_max_ms']} ms")
        if v["p99_ms"] is not None and v["p99_ms"] > t["p99_max_ms"]:
            v["violations"].append(f"{v['command']}: p99 {v['p99_ms']} ms > SLA {t['p99_max_ms']} ms")
        if v["rps"] < t["min_rps"]:
            v["violations"].append(f"{v['command']}: {v['rps']:.0f} req/s < SLA {t['min_rps']:.0f} req/s")
        v["status"] = "PASS" if not v["violations"] else "FAIL"
        violations += v["violations"]
        verdicts.append(v)

    overall = "PASS" if not violations else "FAIL"
    if violations:
        print("  [SLA FAIL]")
        for line in violations:
            print(f"    - {line}")
    else:
        print(f"  [SLA PASS] p95<{t['p95_max_ms']}ms / p99<{t['p99_max_ms']}ms / rps>{t['min_rps']:.0f}")
    return {
        "sla_config": {"p95_sla_ms": t["p95_max_ms"], "p99_sla_ms": t["p99_max_ms"], "min_rps": t["min_rps"]},
        "overall": overall,
        "violations": violations,
        "verdicts": verdicts,
    }


def check(data) -> Checks:
    c = Checks()
    if not isinstance(data, dict):
        return c
    t = THRESHOLDS
    overall = data.get("overall", "FAIL")
    c.add("Overall SLA verdict", overall == "PASS", overall, "PASS")
    for r in data.get("verdicts", []):
        cmd = r.get("command", "")
        p95 = r.get("p95_ms")
        c.add(f"{cmd} p95 < {t['p95_max_ms']} ms", p95 is None or p95 < t["p95_max_ms"], f"{p95} ms", f"< {t['p95_max_ms']} ms")
        p99 = r.get("p99_ms")
        c.add(f"{cmd} p99 < {t['p99_max_ms']} ms", p99 is None or p99 < t["p99_max_ms"], f"{p99} ms", f"< {t['p99_max_ms']} ms")
        rps = r.get("rps", 0)
        c.add(f"{cmd} rps > {t['min_rps']:,}", rps >= t["min_rps"], f"{rps:,.0f} req/s", f">= {t['min_rps']:,}")
    return c


def results_table(data) -> list:
    overall = data.get("overall", "")
    blocks = [Note(f"Overall: {overall}", "val-pass" if overall == "PASS" else "val-fail")]
    blocks += [Note(f"• {v}") for v in data.get("violations", [])]
    rows = [
        [
            r.get("command", ""),
            f"{r.get('rps', 0):,.0f}",
            r.get("p95_ms"),
            r.get("p99_ms"),
            (r.get("status", ""), "val-pass" if r.get("status") == "PASS" else "val-fail"),
        ]
        for r in data.get("verdicts", [])
    ]
    blocks.append(Table(["Command", "RPS", "p95 ms", "p99 ms", "Status"], rows))
    return blocks


def key_metric(data) -> str:
    return data.get("overall", "-")
