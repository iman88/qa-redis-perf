"""TC-17 Tail latency repeatability: p99 variance across identical runs."""

import statistics

from benchmark.case import Checks, Table, benchmark_command
from benchmark.steps import bench

ID = 17
NAME = "Tail Latency Repeatability"
TYPE = "Latency"
CATEGORY = "Latency SLA Validation"
DEFAULT = True

PARAMS = {"commands": ["set", "get"], "requests": 100_000, "clients": 50, "pipeline": 1, "runs": 5}
THRESHOLDS = {"p99_cv_max_pct": 15}
COMMAND = benchmark_command(PARAMS, extra=f"(x {PARAMS['runs']} runs)")

DESCRIPTION = (
    "Runs the same baseline workload several times and measures the p99 coefficient of variation (CV). "
    "A predictable, production-ready Redis should show low variance across identical runs."
)
EXPECTED = (
    "p99 CV below the threshold per command = STABLE; above = UNSTABLE "
    "(noisy neighbour, GC, or scheduling jitter). Often UNSTABLE on a laptop where load generator and Redis share the CPU."
)
STAKEHOLDER = (
    "A system that is fast on average but wildly inconsistent is not production-ready — "
    "users will occasionally experience random slowness with no obvious cause. "
    "This test checks whether Redis delivers predictable response times or erratic ones. "
    "An UNSTABLE verdict means something in the environment (shared CPU, background processes, noisy neighbour) "
    "is interfering and needs to be resolved before go-live."
)


def run() -> dict:
    config = {k: PARAMS[k] for k in ("commands", "requests", "clients", "pipeline")}
    runs = []
    for i in range(PARAMS["runs"]):
        print(f"    run {i + 1}/{PARAMS['runs']}...")
        runs.append(bench(f"TC-17-run{i + 1}", **config))

    stats = {}
    for cmd in ("SET", "GET"):
        values = [r["p99_ms"] for run_rows in runs for r in run_rows if r.get("command") == cmd and r.get("p99_ms") is not None]
        if values:
            mean = statistics.mean(values)
            stdev = statistics.stdev(values) if len(values) > 1 else 0.0
            cv = (stdev / mean * 100) if mean > 0 else 0.0
            stats[cmd] = {
                "p99_values_ms": values,
                "p99_mean_ms": round(mean, 3),
                "p99_stdev_ms": round(stdev, 3),
                "p99_cv_pct": round(cv, 1),
                "verdict": "STABLE" if cv < THRESHOLDS["p99_cv_max_pct"] else "UNSTABLE",
            }
    return {"runs": runs, "stats": stats}


def check(data) -> Checks:
    c = Checks()
    if not isinstance(data, dict) or "stats" not in data:
        return c
    limit = THRESHOLDS["p99_cv_max_pct"]
    for cmd, s in data["stats"].items():
        cv = s.get("p99_cv_pct", 0)
        mean = s.get("p99_mean_ms")
        c.add(f"{cmd} p99 mean recorded", mean is not None, f"{mean} ms" if mean else "missing", "data present")
        c.add(f"{cmd} p99 CV < {limit}% (STABLE)", cv < limit, f"{cv}%", f"< {limit}%")
    return c


def results_table(data) -> list:
    rows = []
    for cmd, s in data.get("stats", {}).items():
        verdict = s.get("verdict", "")
        rows.append(
            [
                cmd,
                s.get("p99_mean_ms"),
                s.get("p99_stdev_ms"),
                s.get("p99_cv_pct"),
                (verdict, "val-pass" if verdict == "STABLE" else "val-fail"),
            ]
        )
    return [Table(["Command", "p99 mean ms", "p99 stdev ms", "CV %", "Verdict"], rows)]


def key_metric(data) -> str:
    return " | ".join(f"{c}: {s.get('verdict')}" for c, s in data.get("stats", {}).items())
