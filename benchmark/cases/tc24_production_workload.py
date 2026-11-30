"""TC-24 Realistic production workload (Locust): mixed data structures across 100 users."""

from benchmark.case import Checks

ID = 24
NAME = "Realistic Production Workload"
TYPE = "Production Readiness / Scenario"
CATEGORY = "Production Readiness"
DEFAULT = False

PARAMS = {
    "user_class": "ProductionWorkloadUser",
    "users": 100,
    "spawn_rate": 20,
    "run_time": "120s",
    "mix_pct": {"GET cache": 70, "SET cache": 15, "HGET session": 8, "ZADD leaderboard": 5, "INCR rate limit": 2},
}
THRESHOLDS = {}
COMMAND = (
    f"locust -f load_tests/locustfile.py {PARAMS['user_class']} --headless "
    f"-u {PARAMS['users']} -r {PARAMS['spawn_rate']} --run-time {PARAMS['run_time']}"
)

DESCRIPTION = (
    "Mixed data-structure load across many virtual users: string cache reads and writes, session hashes, "
    "a leaderboard sorted set and rate-limit counters (mix in PARAMS). Measures p95/p99 per operation type."
)
EXPECTED = "Holistic p95/p99 across all operation types. Identifies the slowest path in a realistic app profile."
STAKEHOLDER = (
    "100 virtual users simultaneously reading cache, managing sessions, updating leaderboards, and counting rate limits "
    "— exactly as your real users will. "
    "The result shows which feature is slowest under combined load and gives the closest approximation "
    "to the actual user experience in production. "
    "This is the test to present to stakeholders as the definitive 'is the system ready?' answer."
)


def run():
    raise NotImplementedError(f"TC-24 uses Locust. Run:\n  {COMMAND}\nOr open the web UI:\n  locust -f load_tests/locustfile.py")


def check(data) -> Checks:
    return Checks()
