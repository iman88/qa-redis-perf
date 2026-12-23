"""TC-11 End-to-end workflow (Locust): read session, rate limit, write cache, publish event."""

from benchmark.case import Checks
from benchmark.locust_checks import check_locust, locust_blocks, locust_key_metric
from benchmark.locust_run import locust_command, run_locust_case
from benchmark.results import current_run

ID = 11
NAME = "End-to-End Sequential Workflow"
TYPE = "Scenario"
CATEGORY = "Realistic Scenarios"
DEFAULT = True

# 20 users keeps one Locust process below CPU saturation on a laptop (2026-11-30: throughput grew in step with
# users up to 20 and stalled at ~1,800 req/s from 50). On a bigger load machine raise users until the CPU gate trips.
# Every key this case touches lives under its own namespace, and only that namespace is removed before seeding: the
# Redis may hold other data, and TC-24 keeps hashes where this case keeps strings (one key, two types: WRONGTYPE).
# operations: the steps the run must show; one missing fails the case (a run that never read a session isn't TC-11).
PARAMS = {
    "user_class": "WorkflowUser",
    "users": 20,
    "spawn_rate": 10,
    "run_time": "60s",
    "seed": 42,
    "namespace": "bench:tc11:",
    "sessions": {"prefix": "bench:tc11:session:", "keys": 10_000, "value_bytes": 256},
    "operations": ["1_read_session", "2_rate_incr", "2_rate_expire", "3_cache_write", "4_event_publish"],
}
# p99 limit: client-side, includes the Python client; laptop baseline 2026-11-30 was 13 ms at 20 users.
THRESHOLDS = {"client_cpu_max_pct": 90, "max_failure_pct": 0, "p99_max_ms": 25}
COMMAND = locust_command(PARAMS)

DESCRIPTION = (
    "Full application flow per virtual user: read session → check rate limit → write cache → publish event, "
    "timed per step from the client, the way an application sees Redis. Runs Locust headless and keeps "
    "Locust's own HTML report next to this one. Before the run its own namespace (bench:tc11:) is removed and the session "
    "strings seeded, so no earlier TC changes the result; a session read that finds nothing is a failed request, and the "
    "namespace is removed again after the run. Users draw keys from a fixed "
    "seed, and the keyspace hit ratio over the run is reported. The Locust process CPU is sampled during the run: once one "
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
    return run_locust_case("TC-11", PARAMS, current_run() / "TC-11_locust")


def check(data) -> Checks:
    return check_locust(data, THRESHOLDS, PARAMS["operations"])


def results_table(data) -> list:
    return locust_blocks(data)


def key_metric(data) -> str:
    return locust_key_metric(data)
