"""TC-16 Failover resilience (needs Redis Sentinel or Cluster)."""

from benchmark.case import Checks

ID = 16
NAME = "Failover Resilience"
TYPE = "Resilience"
CATEGORY = "Stability"
DEFAULT = False

PARAMS = {"requires": "Redis Sentinel or Cluster"}
THRESHOLDS = {}
COMMAND = "Run traffic + redis-cli SHUTDOWN on master / SENTINEL failover <name>"

DESCRIPTION = (
    "Measures error rate and recovery time during a Sentinel or Cluster failover triggered under live traffic. "
    "Requires Redis Sentinel or Cluster — not available in the single-container local setup. "
    "Steps: run traffic (memtier or Locust), trigger the failover, observe client errors and recovery time."
)
EXPECTED = "Bounded error window; failover duration and post-failover latency recorded."
STAKEHOLDER = (
    "When the primary Redis server fails, how quickly does the system recover, and how many user requests fail "
    "during that window? This test deliberately kills the primary and measures the outage duration and error rate. "
    "The result directly informs the availability SLA: if failover takes 10 seconds, "
    "that is 10 seconds of errors for every user during an incident."
)


def run():
    raise NotImplementedError(
        "TC-16 requires a Redis Sentinel or Cluster. Single-node local setup does not support this test case."
    )


def check(data) -> Checks:
    return Checks()
