"""TC-13 RDB snapshot (BGSAVE) latency spike during traffic (needs docker/redis-rdb.conf)."""

import time

from benchmark.case import Checks, benchmark_command, config_value, find_cmd
from benchmark.steps import BackgroundBench, info_value, redis_cli

ID = 13
NAME = "RDB Snapshot Latency Spike"
TYPE = "Load"
CATEGORY = "Memory & Persistence"
DEFAULT = False

PARAMS = {
    "traffic": {"commands": ["set", "get"], "requests": 500_000, "clients": 50, "keyspace": 100_000},
    "bgsave_after_sec": 2,
    "bgsave_retries": 20,  # an automatic save (save 60 10000) may be running; wait for it, then ask again
    "finish_wait_sec": 60,
    "poll_sec": 0.5,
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
    before = redis_cli("INFO", "persistence")
    traffic = BackgroundBench("TC-13-traffic", **PARAMS["traffic"]).start()
    time.sleep(PARAMS["bgsave_after_sec"])
    print("    Triggering BGSAVE during traffic...")
    bgsave = redis_cli("BGSAVE")
    for _ in range(PARAMS["bgsave_retries"]):
        if "already in progress" not in bgsave:
            break
        time.sleep(PARAMS["poll_sec"])
        bgsave = redis_cli("BGSAVE")
    rows = traffic.join()
    after = redis_cli("INFO", "persistence")
    deadline = time.monotonic() + PARAMS["finish_wait_sec"]
    while info_value(after, "rdb_bgsave_in_progress") == "1" and time.monotonic() < deadline:
        time.sleep(PARAMS["poll_sec"])  # let the snapshot finish, so its status is the one we read
        after = redis_cli("INFO", "persistence")
    return {
        "note": "Restart Redis with docker/redis-rdb.conf. For live spike: run "
        "`docker exec redis-perf redis-cli --latency-history` in a parallel terminal.",
        "current_save": redis_cli("CONFIG", "GET", "save").strip(),
        "bgsave_response": bgsave.strip(),
        "persistence_before": before,
        "persistence_info": after,
        "traffic_results": rows,
    }


def check(data) -> Checks:
    c = Checks()
    if not isinstance(data, dict):
        return c
    # A manual BGSAVE works on any config, so only the save rules prove this ran on redis-rdb.conf (base: save "").
    save = config_value(data.get("current_save"))
    shown = save or ("empty" if save == "" else "not read")
    c.add("RDB save rules are on (CONFIG GET save not empty)", bool(save), shown, "not empty")
    response = str(data.get("bgsave_response", ""))
    c.add(
        "BGSAVE started during traffic",
        response.startswith("Background saving started"),
        response or "none",
        "Background saving started",
    )
    rows = data.get("traffic_results")
    seconds = sum(r.get("duration_sec") or 0 for r in rows if isinstance(r, dict)) if isinstance(rows, list) else 0
    after = PARAMS["bgsave_after_sec"]
    c.add("Traffic still running when BGSAVE was sent", seconds > after, f"{seconds:.1f} s", f"> {after} s")
    info = data.get("persistence_info") if isinstance(data.get("persistence_info"), str) else ""
    progress = info_value(info, "rdb_bgsave_in_progress")
    c.add("Snapshot finished before the status was read", progress == "0", str(progress), "0")
    status = info_value(info, "rdb_last_bgsave_status")
    c.add("Snapshot finished ok", status == "ok", str(status), "ok")
    before = data.get("persistence_before") if isinstance(data.get("persistence_before"), str) else ""
    t0, t1 = info_value(before, "rdb_last_save_time"), info_value(info, "rdb_last_save_time")
    c.add(
        "A new snapshot was saved (rdb_last_save_time moved)",
        bool(t0 and t1 and int(t1) > int(t0)),
        f"{t0} -> {t1}",
        "later than before",
    )
    for cmd in ("SET", "GET"):
        row = find_cmd(data.get("traffic_results"), cmd)
        rps = row.get("rps", 0) if row else 0
        c.add(f"{cmd} rps during BGSAVE", rps > 0, f"{rps:,.0f} req/s", "> 0")
        if row and row.get("p99_ms") is not None:
            c.add(f"{cmd} p99 during BGSAVE recorded", True, f"{row['p99_ms']} ms", "informational")
    return c
