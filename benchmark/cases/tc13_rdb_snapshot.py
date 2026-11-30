"""TC-13 RDB snapshot (BGSAVE) latency spike during traffic (needs docker/redis-rdb.conf)."""

import time

from benchmark.case import Checks, benchmark_command
from benchmark.steps import BackgroundBench, redis_cli

ID = 13
NAME = "RDB Snapshot Latency Spike"
TYPE = "Load"
CATEGORY = "Memory & Persistence"
DEFAULT = False

PARAMS = {
    "traffic": {"commands": ["set", "get"], "requests": 500_000, "clients": 50, "keyspace": 100_000},
    "bgsave_after_sec": 2,
}
THRESHOLDS = {}
COMMAND = benchmark_command(PARAMS["traffic"], extra="(background) + redis-cli BGSAVE")

DESCRIPTION = (
    "Measures the latency spike caused by BGSAVE (fork + snapshot) during active traffic. "
    "Redis forks a child process, briefly doubling memory usage via copy-on-write. "
    "Requires Redis restarted with docker/redis-rdb.conf. "
    "For the live spike run `docker exec redis-perf redis-cli --latency-history` in a parallel terminal."
)
EXPECTED = "Visible p99 spike at the BGSAVE moment; rdb_last_bgsave_status=ok in INFO persistence."
STAKEHOLDER = (
    "When Redis takes a backup snapshot, it briefly creates a copy of its entire memory. "
    "On a busy server this causes a noticeable latency spike for all users — like a database doing a full backup "
    "during peak hours. This test measures exactly how large that spike is and whether it falls within "
    "acceptable SLA limits. If it does not, we need to schedule snapshots during off-peak hours."
)


def run() -> dict:
    traffic = BackgroundBench("TC-13-traffic", **PARAMS["traffic"]).start()
    time.sleep(PARAMS["bgsave_after_sec"])
    print("    Triggering BGSAVE during traffic...")
    bgsave = redis_cli("BGSAVE")
    rows = traffic.join()
    return {
        "note": "Restart Redis with docker/redis-rdb.conf. For live spike: run "
        "`docker exec redis-perf redis-cli --latency-history` in a parallel terminal.",
        "bgsave_response": bgsave.strip(),
        "persistence_info": redis_cli("INFO", "persistence"),
        "traffic_results": rows,
    }


def check(data) -> Checks:
    return Checks()
