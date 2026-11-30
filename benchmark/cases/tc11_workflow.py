"""TC-11 End-to-end workflow (Locust): read session, rate limit, write cache, publish event."""

from benchmark.case import Checks
from benchmark.locust_checks import check_locust, locust_blocks, locust_key_metric
from benchmark.locust_run import run_locust
from benchmark.results import current_run

ID = 11
NAME = "End-to-End Sequential Workflow"
TYPE = "Scenario"
CATEGORY = "Realistic Scenarios"
DEFAULT = True

# 20 users keeps one Locust process below CPU saturation on a laptop (2026-11-30: throughput grew in step with
# users up to 20 and stalled at ~1,800 req/s from 50). On a bigger load machine raise users until the CPU gate trips.
PARAMS = {"user_class": "WorkflowUser", "users": 20, "spawn_rate": 10, "run_time": "60s"}
# p99 limit: client-side, includes the Python client; laptop baseline 2026-11-30 was 13 ms at 20 users.
THRESHOLDS = {"client_cpu_max_pct": 90, "max_failure_pct": 0, "p99_max_ms": 25}
COMMAND = (
    f"locust -f load_tests/locustfile.py {PARAMS['user_class']} --headless "
    f"-u {PARAMS['users']} -r {PARAMS['spawn_rate']} --run-time {PARAMS['run_time']} --csv ... --html ..."
)

DESCRIPTION = (
    "Full application flow per virtual user: read session → check rate limit → write cache → publish event, "
    "timed per step from the client, the way an application sees Redis. Runs Locust headless and keeps "
    "Locust's own HTML report next to this one. The Locust process CPU is sampled during the run: once one "
    "Python process is saturated, extra users only queue inside the client and the latencies stop meaning anything."
)
EXPECTED = (
    "No failed requests, every step's p99 under the limit, and the load generator below saturation. "
    "Locust stores response times in whole milliseconds, so its percentiles are integers."
)
STAKEHOLDER = (
    "Instead of measuring a single Redis operation in isolation, this test simulates a complete user journey "
    "— exactly the sequence of Redis calls your application makes to serve one request. "
    "The result tells you the real end-to-end latency a user experiences, not just a component average."
)


def run() -> dict:
    p = PARAMS
    out = run_locust("TC-11", p["user_class"], p["users"], p["spawn_rate"], p["run_time"], current_run() / "TC-11_locust")
    rows = out.pop("rows")
    return {
        "user_class": p["user_class"],
        "users": p["users"],
        "run_time": p["run_time"],
        "operations": [r for r in rows if r["name"] != "Aggregated"],
        "aggregated": next((r for r in rows if r["name"] == "Aggregated"), {}),
        **out,
    }


def check(data) -> Checks:
    return check_locust(data, THRESHOLDS)


def results_table(data) -> list:
    return locust_blocks(data)


def key_metric(data) -> str:
    return locust_key_metric(data)
