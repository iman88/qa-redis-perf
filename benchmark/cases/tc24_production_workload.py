"""TC-24 Realistic production workload (Locust): mixed data structures across virtual users."""

from benchmark.case import Checks
from benchmark.locust_checks import check_locust, locust_blocks, locust_key_metric
from benchmark.locust_run import run_locust
from benchmark.results import current_run

ID = 24
NAME = "Realistic Production Workload"
TYPE = "Production Readiness / Scenario"
CATEGORY = "Production Readiness"
DEFAULT = True

# 20 users keeps one Locust process below CPU saturation on a laptop (2026-11-30: at 100 users every operation
# showed the same 14 ms p50 and throughput stalled at ~1,800 req/s: the client, not Redis). Raise on a bigger machine.
PARAMS = {
    "user_class": "ProductionWorkloadUser",
    "users": 20,
    "spawn_rate": 10,
    "run_time": "120s",
    "mix_pct": {"GET cache": 70, "SET cache": 15, "HGET session": 8, "ZADD leaderboard": 5, "INCR rate limit": 2},
}
# p99 limit: client-side, includes the Python client; laptop baseline 2026-11-30 was 13 ms at 20 users.
THRESHOLDS = {"client_cpu_max_pct": 90, "max_failure_pct": 0, "p99_max_ms": 25}
COMMAND = (
    f"locust -f load_tests/locustfile.py {PARAMS['user_class']} --headless "
    f"-u {PARAMS['users']} -r {PARAMS['spawn_rate']} --run-time {PARAMS['run_time']} --csv ... --html ..."
)

DESCRIPTION = (
    "Mixed data-structure load across virtual users: string cache reads and writes, session hashes, "
    "a leaderboard sorted set and rate-limit counters (mix in PARAMS), timed per operation from the client. "
    "Runs Locust headless, keeps Locust's own HTML report, and samples the Locust process CPU so a saturated "
    "load generator is reported as a failed calibration instead of as slow Redis."
)
EXPECTED = (
    "No failed requests, every operation's p99 under the limit, and the load generator below saturation. "
    "The slowest operation type is the one to optimise first."
)
STAKEHOLDER = (
    "Virtual users simultaneously reading cache, managing sessions, updating leaderboards, and counting rate limits "
    "— exactly as your real users will. "
    "The result shows which feature is slowest under combined load and gives the closest approximation "
    "to the actual user experience in production. "
    "This is the test to present to stakeholders as the definitive 'is the system ready?' answer."
)


def run() -> dict:
    p = PARAMS
    out = run_locust("TC-24", p["user_class"], p["users"], p["spawn_rate"], p["run_time"], current_run() / "TC-24_locust")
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
