"""TC-24 Realistic production workload (Locust): mixed data structures across virtual users."""

from benchmark.case import Checks
from benchmark.locust_checks import check_locust, locust_blocks, locust_key_metric
from benchmark.locust_run import locust_command, run_locust_case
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
    "seed": 42,
    # Every key of the mix lives under this namespace, which alone is removed before the run: the cache starts empty
    # whatever ran before, and other data in the Redis is never touched. Sessions are hashes here, strings in TC-11.
    "namespace": "bench:tc24:",
    "sessions": {"prefix": "bench:tc24:session:", "keys": 10_000, "value_bytes": 256, "field": "data"},
    "operations": ["GET_cache", "SET_cache", "HGET_session", "ZADD_leaderboard", "INCR_ratelimit"],
}
# p99 limit: client-side, includes the Python client; laptop baseline 2026-11-30 was 13 ms at 20 users.
THRESHOLDS = {"client_cpu_max_pct": 90, "max_failure_pct": 0, "p99_max_ms": 25}
COMMAND = locust_command(PARAMS)

DESCRIPTION = (
    "Mixed data-structure load across virtual users: string cache reads and writes, session hashes, "
    "a leaderboard sorted set and rate-limit counters (mix in PARAMS), timed per operation from the client. "
    "Before the run its own namespace (bench:tc24:) is removed and the session hashes seeded, so no earlier TC changes "
    "the result; a session read that finds nothing is a failed request, and the namespace is removed again after the run. "
    "Users draw keys from a fixed seed, and the keyspace hit ratio over the run is reported (the cache "
    "starts empty and is only partly filled by the writes, so most cache reads miss). "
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
    return run_locust_case("TC-24", PARAMS, current_run() / "TC-24_locust")


def check(data) -> Checks:
    return check_locust(data, THRESHOLDS, PARAMS["operations"])


def results_table(data) -> list:
    return locust_blocks(data)


def key_metric(data) -> str:
    return locust_key_metric(data)
