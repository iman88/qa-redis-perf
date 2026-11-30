"""TC-11 End-to-end workflow (Locust): read session, rate limit, write cache, publish event."""

from benchmark.case import Checks

ID = 11
NAME = "End-to-End Sequential Workflow"
TYPE = "Scenario"
CATEGORY = "Realistic Scenarios"
DEFAULT = False

PARAMS = {"user_class": "WorkflowUser", "users": 50, "spawn_rate": 10, "run_time": "60s"}
THRESHOLDS = {}
COMMAND = (
    f"locust -f load_tests/locustfile.py {PARAMS['user_class']} --headless "
    f"-u {PARAMS['users']} -r {PARAMS['spawn_rate']} --run-time {PARAMS['run_time']}"
)

DESCRIPTION = (
    "Full application flow: read session → check rate limit → write cache → publish event. "
    "Reproduces real multi-step behaviour under concurrency. Requires Locust."
)
EXPECTED = "Per-step and end-to-end p95/p99 under concurrent virtual users."
STAKEHOLDER = (
    "Instead of measuring a single Redis operation in isolation, this test simulates a complete user journey "
    "— exactly the sequence of Redis calls your application makes to serve one request. "
    "The result tells you the real end-to-end latency a user experiences, not just a component average."
)


def run():
    raise NotImplementedError(f"TC-11 uses Locust. Run:\n  {COMMAND}\nOr open the web UI:\n  locust -f load_tests/locustfile.py")


def check(data) -> Checks:
    return Checks()
