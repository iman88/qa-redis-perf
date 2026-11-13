"""
All 25 Redis performance test cases.
Each function maps to one TC from the conversation design.
Run individually or via run_all.py.
"""
import json
import os
import statistics
import threading
import time
from pathlib import Path

import redis as _redis_lib
from dotenv import load_dotenv

from .parser import parse_redis_benchmark, parse_memtier
from .runner import (
    BenchmarkConfig,
    REDIS_HOST,
    REDIS_PASSWORD,
    REDIS_PORT,
    pop_run_log,
    redis_cli,
    run_in_container,
    run_memtier,
)

load_dotenv()
RESULTS_DIR = Path(os.getenv("RESULTS_DIR", "results"))
RESULTS_DIR.mkdir(exist_ok=True)


def _save(test_id: str, data: dict | list) -> dict | list:
    ts = time.strftime("%Y%m%dT%H%M%S")
    out = RESULTS_DIR / f"{test_id}_{ts}.json"
    with open(out, "w") as f:
        json.dump(data, f, indent=2, default=str)
    exec_log = pop_run_log()
    if exec_log:
        exec_out = RESULTS_DIR / f"{test_id}_{ts}_exec.json"
        with open(exec_out, "w") as f:
            json.dump(exec_log, f, indent=2, default=str)
    print(f"  Saved -> {out}")
    return data


def _redis_client() -> _redis_lib.Redis:
    return _redis_lib.Redis(
        host=REDIS_HOST,
        port=REDIS_PORT,
        password=REDIS_PASSWORD or None,
        decode_responses=True,
    )


# ---------------------------------------------------------------------------
# A. Baseline & throughput
# ---------------------------------------------------------------------------

def tc01_baseline() -> list:
    """
    TC-01 | Type: Baseline
    Establishes reference latency/throughput: single connection, no pipelining.
    Expected: p50 < 0.5 ms, p99 < 1 ms on localhost. Records the baseline req/s.
    Command: redis-benchmark -t set,get -n 100000 -c 1 -P 1
    """
    cfg = BenchmarkConfig(
        test_id="TC-01",
        commands=["set", "get"],
        requests=100_000,
        clients=1,
        pipeline=1,
        description="Baseline latency — single connection, no pipeline",
    )
    raw = run_in_container(cfg)
    results = parse_redis_benchmark(raw)
    return _save("TC-01_baseline", [r.to_dict() for r in results])


def tc02_concurrency() -> dict:
    """
    TC-02 | Type: Scalability
    Finds the concurrency level where throughput plateaus and p99 climbs sharply.
    Expected: req/s rises then flattens; p99 stable until a knee point.
    Command: redis-benchmark -t get,set -n 500000 -c {1,10,50,100,500}
    """
    all_results: dict = {}
    for c in [1, 10, 50, 100, 500]:
        print(f"    clients={c}...")
        cfg = BenchmarkConfig(
            test_id=f"TC-02-c{c}",
            commands=["set", "get"],
            requests=500_000,
            clients=c,
        )
        raw = run_in_container(cfg)
        all_results[str(c)] = [r.to_dict() for r in parse_redis_benchmark(raw)]
    return _save("TC-02_concurrency", all_results)


def tc03_payload() -> dict:
    """
    TC-03 | Type: Load
    Measures how value size affects throughput and latency.
    Expected: throughput decreases as payload grows; document the drop per size.
    Command: redis-benchmark -t set,get -n 100000 -c 50 -d {64,512,1024,10240}
    """
    all_results: dict = {}
    for d in [64, 512, 1024, 10240]:
        print(f"    payload={d}b...")
        cfg = BenchmarkConfig(
            test_id=f"TC-03-d{d}",
            commands=["set", "get"],
            requests=100_000,
            clients=50,
            data_size=d,
        )
        raw = run_in_container(cfg)
        all_results[str(d)] = [r.to_dict() for r in parse_redis_benchmark(raw)]
    return _save("TC-03_payload", all_results)


# ---------------------------------------------------------------------------
# B. Calibration (capcane)
# ---------------------------------------------------------------------------

def tc04_pipeline() -> dict:
    """
    TC-04 | Type: Calibration
    Quantifies the artificial throughput boost from pipelining.
    Expected: -P 16 shows multi-x higher req/s; -P 1 is the honest baseline.
    Command: redis-benchmark -t set -n 100000 -c 50 -P {1,8,16}
    """
    all_results: dict = {}
    for p in [1, 8, 16]:
        print(f"    pipeline={p}...")
        cfg = BenchmarkConfig(
            test_id=f"TC-04-P{p}",
            commands=["set"],
            requests=100_000,
            clients=50,
            pipeline=p,
        )
        raw = run_in_container(cfg)
        all_results[str(p)] = [r.to_dict() for r in parse_redis_benchmark(raw)]
    return _save("TC-04_pipeline", all_results)


def tc05_keyspace() -> dict:
    """
    TC-05 | Type: Calibration
    Compares a hot single-key run vs a realistic distributed keyspace.
    Expected: distributed run is slightly slower and more realistic.
    Command: redis-benchmark -t set,get -n 100000 -c 50 [without -r | -r 1000000]
    """
    results: dict = {}
    for label, keyspace in [("single_key", None), ("distributed_1M", 1_000_000)]:
        print(f"    keyspace={label}...")
        cfg = BenchmarkConfig(
            test_id=f"TC-05-{label}",
            commands=["set", "get"],
            requests=100_000,
            clients=50,
            keyspace=keyspace,
        )
        raw = run_in_container(cfg)
        results[label] = [r.to_dict() for r in parse_redis_benchmark(raw)]
    return _save("TC-05_keyspace", results)


def tc06_client_threads() -> dict:
    """
    TC-06 | Type: Calibration
    Confirms the server is the limit, not the benchmark client.
    Expected: if req/s rises with more client threads, the tool was the bottleneck.
    Command: redis-benchmark -t get -n 1000000 -c 100 --threads {1,4,8}
    """
    all_results: dict = {}
    for t in [1, 4, 8]:
        print(f"    threads={t}...")
        cfg = BenchmarkConfig(
            test_id=f"TC-06-t{t}",
            commands=["get"],
            requests=1_000_000,
            clients=100,
            threads=t,
        )
        raw = run_in_container(cfg)
        all_results[str(t)] = [r.to_dict() for r in parse_redis_benchmark(raw)]
    return _save("TC-06_threads", all_results)


# ---------------------------------------------------------------------------
# C. Blocking commands (single-threaded risk)
# ---------------------------------------------------------------------------

def tc07_blocking_command() -> dict:
    """
    TC-07 | Type: Stress
    Triggers KEYS * during steady GET traffic and measures the p99 spike.
    Expected: visible latency increase during KEYS * due to single-threaded execution.
    Tool: redis-benchmark (background thread) + KEYS * via redis-py
    """
    r = _redis_client()
    print("    Seeding 100k keys...")
    pipe = r.pipeline(transaction=False)
    for i in range(100_000):
        pipe.set(f"tc07:key:{i}", f"value:{i}")
        if (i + 1) % 10_000 == 0:
            pipe.execute()
            pipe = r.pipeline(transaction=False)
    pipe.execute()
    r.close()

    redis_cli("SLOWLOG", "RESET")

    traffic_raw: list = [None]

    def _run_traffic():
        cfg = BenchmarkConfig(
            test_id="TC-07-traffic",
            commands=["get"],
            requests=2_000_000,
            clients=100,
            keyspace=100_000,
        )
        traffic_raw[0] = run_in_container(cfg)

    print("    Starting GET traffic (background)...")
    thread = threading.Thread(target=_run_traffic, daemon=True)
    thread.start()

    time.sleep(3)
    print("    Firing KEYS * during traffic...")
    keys_out = redis_cli("KEYS", "tc07:key:*")
    keys_count = len(keys_out.splitlines())

    thread.join()

    traffic_results = parse_redis_benchmark(traffic_raw[0]) if traffic_raw[0] else []
    slowlog = redis_cli("SLOWLOG", "GET", "10")

    data = {
        "note": "KEYS * fired during steady GET traffic. Compare p99 to TC-01 baseline. SLOWLOG shows the slow command.",
        "keys_matched": keys_count,
        "traffic_results": [r.to_dict() for r in traffic_results],
        "slowlog": slowlog,
    }
    return _save("TC-07_blocking", data)


def tc08_large_structures() -> dict:
    """
    TC-08 | Type: Stress
    Tests O(n) read latency on large collections (LRANGE, SMEMBERS).
    Expected: latency grows with collection size; server may block during the call.
    Command: LRANGE tc08:biglist 0 -1 / SMEMBERS tc08:bigset (timed)
    """
    r = _redis_client()
    print("    Seeding 50k-element list and set...")
    r.delete("tc08:biglist", "tc08:bigset")
    pipe = r.pipeline(transaction=False)
    for i in range(50_000):
        pipe.rpush("tc08:biglist", f"item:{i}")
        pipe.sadd("tc08:bigset", f"member:{i}")
        if (i + 1) % 5_000 == 0:
            pipe.execute()
            pipe = r.pipeline(transaction=False)
    pipe.execute()
    r.close()

    results: dict = {}
    for op, args in [
        ("LRANGE_50k",  ["LRANGE", "tc08:biglist", "0", "-1"]),
        ("LRANGE_1k",   ["LRANGE", "tc08:biglist", "0", "999"]),
        ("SMEMBERS_50k", ["SMEMBERS", "tc08:bigset"]),
    ]:
        t0 = time.perf_counter()
        redis_cli(*args)
        results[op] = {"elapsed_ms": round((time.perf_counter() - t0) * 1000, 2)}

    return _save("TC-08_large_structures", results)


# ---------------------------------------------------------------------------
# D. Realistic scenarios
# ---------------------------------------------------------------------------

def tc09_mixed_workload() -> dict:
    """
    TC-09 | Type: Load
    Mixed 80/20 read-write workload via memtier — simulates a real cache pattern.
    Expected: combined p50/p95/p99 and req/s representative of production traffic.
    Command: memtier_benchmark --ratio=1:4 -c 50 -t 4 --test-time=60
    """
    raw = run_memtier("TC-09", [
        "--ratio=1:4",
        "-c", "50",
        "-t", "4",
        "--test-time=60",
        "--key-pattern=R:R",
        "--key-maximum=100000",
    ])
    metrics = parse_memtier(raw)
    metrics["raw_tail"] = raw[-2000:]
    return _save("TC-09_mixed_workload", metrics)


def tc10_hot_key() -> dict:
    """
    TC-10 | Type: Stress
    Heavy concurrent access concentrated on 2 keys — simulates hot-key contention.
    Expected: throughput may cap; latency higher than distributed access.
    Command: memtier_benchmark --key-maximum=2 -c 50 -t 4 --test-time=60
    """
    raw = run_memtier("TC-10", [
        "--ratio=1:4",
        "-c", "50",
        "-t", "4",
        "--test-time=60",
        "--key-maximum=2",
    ])
    metrics = parse_memtier(raw)
    metrics["raw_tail"] = raw[-2000:]
    return _save("TC-10_hot_key", metrics)


def tc11_workflow():
    """
    TC-11 | Type: Scenario / Integration
    End-to-end workflow: read session → check rate limit → write cache → publish event.
    Expected: full-flow p95/p99 per simulated user under concurrency.
    Run: locust -f load_tests/locustfile.py WorkflowUser --headless -u 50 -r 10 --run-time 60s
    """
    raise NotImplementedError(
        "TC-11 uses Locust. Run:\n"
        "  locust -f load_tests/locustfile.py WorkflowUser --headless -u 50 -r 10 --run-time 60s\n"
        "Or open the web UI:\n"
        "  locust -f load_tests/locustfile.py"
    )


# ---------------------------------------------------------------------------
# E. Memory & persistence
# ---------------------------------------------------------------------------

def tc12_eviction() -> dict:
    """
    TC-12 | Type: Stress
    Tests latency when maxmemory is reached and LRU eviction kicks in.
    Expected: latency rises; evicted_keys increments in INFO stats.
    Requires: restart Redis with docker/redis-eviction.conf (maxmemory 64mb, allkeys-lru)
    """
    info_before = redis_cli("INFO", "stats")

    print("    Filling memory past maxmemory limit...")
    cfg = BenchmarkConfig(
        test_id="TC-12-fill",
        commands=["set"],
        requests=500_000,
        clients=50,
        keyspace=500_000,
        data_size=512,
    )
    raw = run_in_container(cfg)
    results = parse_redis_benchmark(raw)

    info_after = redis_cli("INFO", "stats")

    data = {
        "note": "Restart Redis with docker/redis-eviction.conf before this TC. Check evicted_keys delta.",
        "benchmark_results": [r.to_dict() for r in results],
        "info_before": info_before,
        "info_after": info_after,
    }
    return _save("TC-12_eviction", data)


def tc13_rdb_snapshot() -> dict:
    """
    TC-13 | Type: Load (during persistence)
    Measures the latency spike caused by BGSAVE (fork + snapshot).
    Expected: visible p99 spike at BGSAVE moment; check rdb_last_bgsave_status.
    Requires: restart Redis with docker/redis-rdb.conf
    Tip: in a parallel terminal run: docker exec redis-perf redis-cli --latency-history
    """
    traffic_raw: list = [None]

    def _run_traffic():
        cfg = BenchmarkConfig(
            test_id="TC-13-traffic",
            commands=["set", "get"],
            requests=500_000,
            clients=50,
            keyspace=100_000,
        )
        traffic_raw[0] = run_in_container(cfg)

    thread = threading.Thread(target=_run_traffic, daemon=True)
    thread.start()

    time.sleep(2)
    print("    Triggering BGSAVE during traffic...")
    bgsave = redis_cli("BGSAVE")

    thread.join()

    traffic_results = parse_redis_benchmark(traffic_raw[0]) if traffic_raw[0] else []
    persistence_info = redis_cli("INFO", "persistence")

    data = {
        "note": "Restart Redis with docker/redis-rdb.conf. For live spike: run `docker exec redis-perf redis-cli --latency-history` in a parallel terminal.",
        "bgsave_response": bgsave.strip(),
        "persistence_info": persistence_info,
        "traffic_results": [r.to_dict() for r in traffic_results],
    }
    return _save("TC-13_rdb_snapshot", data)


def tc14_aof_comparison() -> dict:
    """
    TC-14 | Type: Configuration Comparison
    Compares throughput/latency between appendfsync always and everysec.
    Expected: always = lower throughput + higher latency than everysec.
    Requires: run once with redis-aof-always.conf, once with redis-aof-everysec.conf.
    """
    cfg = BenchmarkConfig(
        test_id="TC-14",
        commands=["set"],
        requests=200_000,
        clients=50,
    )
    raw = run_in_container(cfg)
    results = parse_redis_benchmark(raw)

    aof_info = redis_cli("CONFIG", "GET", "appendfsync")

    data = {
        "note": "Run this TC twice: once with redis-aof-always.conf and once with redis-aof-everysec.conf. Compare the saved JSON files.",
        "current_appendfsync": aof_info.strip(),
        "results": [r.to_dict() for r in results],
    }
    return _save("TC-14_aof", data)


# ---------------------------------------------------------------------------
# F. Stability
# ---------------------------------------------------------------------------

def tc15_soak() -> dict:
    """
    TC-15 | Type: Endurance
    Sustained traffic for 1 hour — detects memory leaks or latency drift.
    Expected: stable latency and flat used_memory over the full run.
    Command: memtier_benchmark --test-time=3600 -c 50 -t 4
    WARNING: This test takes ~1 hour. Use --test-time=300 for a quick smoke version.
    """
    raw = run_memtier("TC-15", [
        "--ratio=1:4",
        "-c", "50",
        "-t", "4",
        "--test-time=3600",
        "--key-maximum=100000",
    ])
    metrics = parse_memtier(raw)
    metrics["raw_tail"] = raw[-3000:]
    return _save("TC-15_soak", metrics)


def tc16_failover():
    """
    TC-16 | Type: Resilience
    Measures error rate and recovery time during a Sentinel/Cluster failover.
    Expected: bounded error window; failover duration and post-failover latency recorded.
    Requires: Redis Sentinel or Cluster setup (not available in single-container local setup).
    Steps:
      1. Run traffic: memtier_benchmark or locust -f load_tests/locustfile.py
      2. Trigger failover: redis-cli SHUTDOWN on master, or SENTINEL failover <name>
      3. Observe errors in client output and note recovery time
    """
    raise NotImplementedError(
        "TC-16 requires a Redis Sentinel or Cluster. "
        "Single-node local setup does not support this test case."
    )


# ---------------------------------------------------------------------------
# G. Latency SLA Validation (P95/P99 focus)
# ---------------------------------------------------------------------------

def tc17_tail_latency_repeatability() -> dict:
    """
    TC-17 | Type: Latency
    Runs the baseline config (50 clients, no pipeline) five times and measures p99 variance.
    A predictable, production-ready Redis should show p99 coefficient of variation < 15%.
    Expected: p99 CV < 15% per command; STABLE/UNSTABLE verdict per command.
    Command: redis-benchmark -t set,get -n 100000 -c 50 -P 1  (x5)
    """
    runs = []
    for i in range(5):
        print(f"    run {i + 1}/5...")
        cfg = BenchmarkConfig(
            test_id=f"TC-17-run{i + 1}",
            commands=["set", "get"],
            requests=100_000,
            clients=50,
            pipeline=1,
        )
        raw = run_in_container(cfg)
        runs.append([r.to_dict() for r in parse_redis_benchmark(raw)])

    stats: dict = {}
    for cmd in ["SET", "GET"]:
        p99_values = [
            r["p99_ms"]
            for run in runs
            for r in run
            if r.get("command") == cmd and r.get("p99_ms") is not None
        ]
        if p99_values:
            mean = statistics.mean(p99_values)
            stdev = statistics.stdev(p99_values) if len(p99_values) > 1 else 0.0
            cv = (stdev / mean * 100) if mean > 0 else 0.0
            stats[cmd] = {
                "p99_values_ms": p99_values,
                "p99_mean_ms": round(mean, 3),
                "p99_stdev_ms": round(stdev, 3),
                "p99_cv_pct": round(cv, 1),
                "verdict": "STABLE" if cv < 15 else "UNSTABLE",
            }

    return _save("TC-17_tail_latency_repeatability", {"runs": runs, "stats": stats})


def tc18_data_structure_latency() -> dict:
    """
    TC-18 | Type: Latency
    Measures p95/p99 for STRING, HASH, LIST, SORTED SET, and INCR under identical load.
    Identifies which data structure produces the worst tail latency.
    Expected: all p99 < 2 ms on localhost; relative ranking documents per-structure cost.
    Commands: redis-benchmark -t {set,get | hset | lpush,lrange_100 | zadd,zpopmin | incr}
    """
    structure_cmds = {
        "STRING":      ["set", "get"],
        "HASH":        ["hset"],
        "LIST":        ["lpush", "lrange_100"],
        "SORTED_SET":  ["zadd", "zpopmin"],
        "INCR":        ["incr"],
    }
    results: dict = {}
    for label, cmds in structure_cmds.items():
        print(f"    {label}...")
        cfg = BenchmarkConfig(
            test_id=f"TC-18-{label}",
            commands=cmds,
            requests=100_000,
            clients=50,
        )
        raw = run_in_container(cfg)
        results[label] = [r.to_dict() for r in parse_redis_benchmark(raw)]

    # Build p99 ranking across all ops
    ranking = sorted(
        [
            {"structure": label, "command": r["command"], "p99_ms": r.get("p99_ms"), "p95_ms": r.get("p95_ms"), "rps": r.get("rps")}
            for label, ops in results.items()
            for r in ops
            if r.get("p99_ms") is not None
        ],
        key=lambda x: x["p99_ms"],
        reverse=True,
    )
    return _save("TC-18_data_structure_latency", {"results": results, "p99_ranking": ranking})


# ---------------------------------------------------------------------------
# H. Throughput Ceiling
# ---------------------------------------------------------------------------

def tc19_max_sustainable_throughput(p99_sla_ms: float = 5.0) -> dict:
    """
    TC-19 | Type: Throughput
    Incrementally increases concurrency until GET p99 exceeds the SLA threshold.
    Reports the Maximum Sustainable Throughput (MST): the highest req/s where the SLA is still met.
    Expected: MST and knee-point concurrency clearly identified.
    SLA default: p99 < 5 ms (override via p99_sla_ms parameter).
    Command: redis-benchmark -t set,get -n 200000 -c {1,5,10,25,50,75,100,150,200,300,500}
    """
    # server: steps = [1, 5, 10, 25, 50, 75, 100, 150, 200, 300, 500]
    steps = [1, 5, 10, 25, 50, 75, 100, 150]
    mst_rps = 0.0
    mst_clients = 0
    knee_clients = None
    step_results: dict = {}

    for c in steps:
        print(f"    clients={c}...")
        cfg = BenchmarkConfig(
            test_id=f"TC-19-c{c}",
            commands=["set", "get"],
            requests=200_000,
            clients=c,
            keyspace=100_000,
        )
        raw = run_in_container(cfg)
        parsed = parse_redis_benchmark(raw)
        step_results[str(c)] = [r.to_dict() for r in parsed]

        get_r = next((r for r in parsed if r.command == "GET"), None)
        if get_r and get_r.p99_ms is not None:
            if get_r.p99_ms <= p99_sla_ms:
                mst_rps = get_r.rps
                mst_clients = c
            elif knee_clients is None:
                knee_clients = c

    summary = {
        "sla_threshold_ms": p99_sla_ms,
        "mst_rps": round(mst_rps),
        "mst_at_clients": mst_clients,
        "sla_breach_at_clients": knee_clients,
        "verdict": "MST FOUND" if mst_rps > 0 else "SLA NEVER MET",
    }
    print(f"  MST: {summary['mst_rps']:,} req/s at {mst_clients} clients; SLA breach at {knee_clients} clients")
    return _save("TC-19_max_sustainable_throughput", {"summary": summary, "steps": step_results})


def tc20_bandwidth_saturation() -> dict:
    """
    TC-20 | Type: Throughput / Bottleneck
    Increases payload from 1 KB to 100 KB and tracks effective bandwidth (MB/s).
    Finds the payload size where network or memory bandwidth — not CPU — becomes the bottleneck.
    Expected: throughput (req/s) drops; effective MB/s plateaus at the bandwidth ceiling.
    Command: redis-benchmark -t set,get -n 50000 -c 50 -d {1024,4096,10240,51200,102400}
    """
    results: dict = {}
    for d in [1024, 4096, 10240, 51200, 102400]:
        label = f"{d // 1024}KB"
        print(f"    payload={label}...")
        cfg = BenchmarkConfig(
            test_id=f"TC-20-{label}",
            commands=["set", "get"],
            requests=50_000,
            clients=50,
            data_size=d,
        )
        raw = run_in_container(cfg)
        parsed = [r.to_dict() for r in parse_redis_benchmark(raw)]
        for r in parsed:
            if r.get("rps") and r.get("payload_bytes"):
                r["bandwidth_mbps"] = round(r["rps"] * r["payload_bytes"] / 1024 / 1024, 2)
        results[label] = parsed

    return _save("TC-20_bandwidth_saturation", results)


# ---------------------------------------------------------------------------
# I. Bottleneck Analysis
# ---------------------------------------------------------------------------

def tc21_cpu_overhead() -> dict:
    """
    TC-21 | Type: Bottleneck Analysis
    Captures used_cpu_sys/used_cpu_user delta from INFO server before and after three workloads:
    light GET, light SET, and heavy SET with a 10 KB payload.
    CPU-per-1k-ops ratio shows whether the bottleneck is compute or I/O.
    Expected: heavy payload shows higher cpu_sys delta per op than light commands.
    Metrics: INFO cpu (used_cpu_sys, used_cpu_user) + BenchmarkResult per workload.
    """
    def _cpu_snapshot() -> dict:
        raw = redis_cli("INFO", "cpu")  # used_cpu_* fields are in INFO cpu, not INFO server
        snap = {}
        for line in raw.splitlines():
            for key in ("used_cpu_sys", "used_cpu_user", "used_cpu_sys_children", "used_cpu_user_children"):
                if line.startswith(f"{key}:"):
                    _, val = line.split(":", 1)
                    snap[key] = float(val.strip())
        return snap

    workloads = [
        # requests: 200_000 for laptop, 500_000 for server
        ("light_GET",       {"commands": ["get"],  "requests": 200_000, "clients": 50}),
        ("light_SET",       {"commands": ["set"],  "requests": 200_000, "clients": 50}),
        ("heavy_SET_10KB",  {"commands": ["set"],  "requests": 100_000, "clients": 50, "data_size": 10240}),
    ]
    results: dict = {}
    for label, kwargs in workloads:
        print(f"    {label}...")
        before = _cpu_snapshot()
        cfg = BenchmarkConfig(test_id=f"TC-21-{label}", **kwargs)
        raw = run_in_container(cfg)
        after = _cpu_snapshot()

        parsed = [r.to_dict() for r in parse_redis_benchmark(raw)]
        cpu_delta = {k: round(after.get(k, 0) - before.get(k, 0), 4) for k in before}
        n_ops = kwargs["requests"]
        cpu_per_1k = {k: round(v / (n_ops / 1000), 6) for k, v in cpu_delta.items()}

        results[label] = {
            "benchmark": parsed,
            "cpu_delta": cpu_delta,
            "cpu_per_1k_ops": cpu_per_1k,
        }

    return _save("TC-21_cpu_overhead", results)


# ---------------------------------------------------------------------------
# J. Scalability Validation
# ---------------------------------------------------------------------------

def tc22_scalability_efficiency() -> dict:
    """
    TC-22 | Type: Scalability Validation
    Doubles concurrency at each step (1→2→4→…→128) and computes efficiency ratio:
    efficiency = actual_rps / (baseline_rps * clients) × 100%
    Efficiency > 80% = good scalability; < 50% indicates contention or a Redis CPU ceiling.
    Expected: near-linear scaling until saturation; efficiency curve locates the sweet spot.
    Command: redis-benchmark -t get -n 300000 -c {1,2,4,8,16,32,64,128} --keyspace 100000
    """
    steps = [1, 2, 4, 8, 16, 32, 64, 128]
    step_results: dict = {}
    rps_map: dict[int, float] = {}

    for c in steps:
        print(f"    clients={c}...")
        cfg = BenchmarkConfig(
            test_id=f"TC-22-c{c}",
            commands=["get"],
            requests=300_000,
            clients=c,
            keyspace=100_000,
        )
        raw = run_in_container(cfg)
        parsed = parse_redis_benchmark(raw)
        step_results[str(c)] = [r.to_dict() for r in parsed]
        get_r = next((r for r in parsed if r.command == "GET"), None)
        if get_r:
            rps_map[c] = get_r.rps

    baseline = rps_map.get(1, 1.0)
    efficiency = [
        {
            "clients": c,
            "actual_rps": round(rps_map.get(c, 0)),
            "expected_linear_rps": round(baseline * c),
            "efficiency_pct": round(rps_map.get(c, 0) / (baseline * c) * 100, 1) if baseline > 0 else 0,
        }
        for c in steps
    ]

    return _save("TC-22_scalability_efficiency", {"efficiency": efficiency, "steps": step_results})


# ---------------------------------------------------------------------------
# K. Production Readiness
# ---------------------------------------------------------------------------

def tc23_sla_gate(
    p95_sla_ms: float = 2.0,
    p99_sla_ms: float = 5.0,
    min_rps: float = 50_000.0,
) -> dict:
    """
    TC-23 | Type: Production Readiness
    Pass/fail gate: runs a standard 50-client SET/GET workload and checks all results against
    configurable SLA thresholds. Designed to be the final CI gate before a release.
    Default SLAs: p95 < 2 ms, p99 < 5 ms, throughput > 50k req/s.
    Command: redis-benchmark -t set,get -n 200000 -c 50 --keyspace 100000
    """
    cfg = BenchmarkConfig(
        test_id="TC-23",
        commands=["set", "get"],
        requests=200_000,
        clients=50,
        keyspace=100_000,
    )
    raw = run_in_container(cfg)
    parsed = parse_redis_benchmark(raw)

    violations: list[str] = []
    verdicts: list[dict] = []
    for r in parsed:
        v: dict = {"command": r.command, "rps": r.rps, "p95_ms": r.p95_ms, "p99_ms": r.p99_ms, "violations": []}
        if r.p95_ms is not None and r.p95_ms > p95_sla_ms:
            msg = f"{r.command}: p95 {r.p95_ms} ms > SLA {p95_sla_ms} ms"
            v["violations"].append(msg); violations.append(msg)
        if r.p99_ms is not None and r.p99_ms > p99_sla_ms:
            msg = f"{r.command}: p99 {r.p99_ms} ms > SLA {p99_sla_ms} ms"
            v["violations"].append(msg); violations.append(msg)
        if r.rps < min_rps:
            msg = f"{r.command}: {r.rps:.0f} req/s < SLA {min_rps:.0f} req/s"
            v["violations"].append(msg); violations.append(msg)
        v["status"] = "PASS" if not v["violations"] else "FAIL"
        verdicts.append(v)

    overall = "PASS" if not violations else "FAIL"
    if overall == "FAIL":
        print(f"  [SLA FAIL]")
        for viol in violations:
            print(f"    - {viol}")
    else:
        print(f"  [SLA PASS] p95<{p95_sla_ms}ms / p99<{p99_sla_ms}ms / rps>{min_rps:.0f}")

    return _save("TC-23_sla_gate", {
        "sla_config": {"p95_sla_ms": p95_sla_ms, "p99_sla_ms": p99_sla_ms, "min_rps": min_rps},
        "overall": overall,
        "violations": violations,
        "verdicts": verdicts,
    })


def tc24_production_workload():
    """
    TC-24 | Type: Production Readiness / Scenario
    Realistic mixed data-structure workload:
    70% GET (string cache), 15% SET (string cache), 8% HGET (session),
    5% ZADD (leaderboard), 2% INCR (rate-limit counter).
    Expected: holistic p95/p99 per operation type across all 100 virtual users.
    Run: locust -f load_tests/locustfile.py ProductionWorkloadUser --headless -u 100 -r 20 --run-time 120s
    """
    raise NotImplementedError(
        "TC-24 uses Locust. Run:\n"
        "  locust -f load_tests/locustfile.py ProductionWorkloadUser "
        "--headless -u 100 -r 20 --run-time 120s\n"
        "Or open the web UI:\n"
        "  locust -f load_tests/locustfile.py"
    )


def tc25_connection_exhaustion() -> dict:
    """
    TC-25 | Type: Scalability / Bottleneck
    Ramps active connections from 10 → 2000 and tracks p99 growth factor vs 10-connection baseline.
    Finds where OS scheduler overhead and Redis client-tracking cost become visible in latency.
    Expected: p99 stable until ~500 connections; growth factor > 2x signals overhead.
    Command: redis-benchmark -t get -n <c*1000> -c {10,50,100,250,500,1000,2000}
    """
    # server: levels = [10, 50, 100, 250, 500, 1000, 2000]
    levels = [10, 50, 100, 250, 500]
    step_results: dict = {}

    for c in levels:
        print(f"    connections={c}...")
        cfg = BenchmarkConfig(
            test_id=f"TC-25-c{c}",
            commands=["get"],
            requests=max(c * 1000, 100_000),
            clients=c,
            keyspace=100_000,
        )
        raw = run_in_container(cfg)
        step_results[str(c)] = [r.to_dict() for r in parse_redis_benchmark(raw)]

    baseline_p99: float | None = None
    summary = []
    for c in levels:
        ops = step_results.get(str(c), [])
        get_op = next((r for r in ops if r.get("command") == "GET"), None)
        if get_op:
            p99 = get_op.get("p99_ms")
            if c == 10:
                baseline_p99 = p99
            growth = round(p99 / baseline_p99, 2) if (baseline_p99 and p99) else None
            summary.append({
                "connections": c,
                "rps": get_op.get("rps"),
                "p99_ms": p99,
                "p99_growth_vs_10": growth,
            })

    return _save("TC-25_connection_exhaustion", {"summary": summary, "steps": step_results})


# ---------------------------------------------------------------------------
# L. Key Expiry & Safe Iteration
# ---------------------------------------------------------------------------

def tc26_ttl_expiry_overhead() -> dict:
    """
    TC-26 | Type: Bottleneck Analysis
    Seeds 200k keys with a 3-second TTL, then runs concurrent GET traffic
    while the active expiry cycle is deleting those keys. Captures expired_keys
    delta and CPU overhead so the cost of TTL churn becomes visible.
    Expected: p99 stays < 2 ms; expired_keys_delta approaches 200,000.
    Relevant for: session caches, rate limiters, OTP tokens.
    """
    r = _redis_client()
    print("    Seeding 200k keys with TTL=3s...")
    pipe = r.pipeline(transaction=False)
    for i in range(200_000):
        pipe.setex(f"tc26:ttl:{i}", 3, f"value:{i}")
        if (i + 1) % 10_000 == 0:
            pipe.execute()
            pipe = r.pipeline(transaction=False)
    pipe.execute()
    r.close()

    info_before = redis_cli("INFO", "stats")
    cpu_before  = redis_cli("INFO", "cpu")

    print("    Running GET traffic while keys expire (~3s window)...")
    cfg = BenchmarkConfig(
        test_id="TC-26-traffic",
        commands=["get"],
        requests=500_000,
        clients=50,
        keyspace=200_000,
    )
    raw = run_in_container(cfg)
    traffic_results = parse_redis_benchmark(raw)

    info_after = redis_cli("INFO", "stats")
    cpu_after  = redis_cli("INFO", "cpu")

    def _stat(info: str, key: str) -> int:
        for line in info.splitlines():
            if line.startswith(f"{key}:"):
                return int(line.split(":", 1)[1].strip())
        return 0

    expired_delta = _stat(info_after, "expired_keys") - _stat(info_before, "expired_keys")
    print(f"    Expired keys delta: {expired_delta:,}")

    return _save("TC-26_ttl_expiry_overhead", {
        "keys_seeded": 200_000,
        "ttl_seconds": 3,
        "expired_keys_delta": expired_delta,
        "traffic_results": [r.to_dict() for r in traffic_results],
    })


def tc27_scan_vs_keys_star() -> dict:
    """
    TC-27 | Type: Stress / Calibration
    Runs SCAN cursor iteration over 100k keys during live GET traffic and
    records the impact on concurrent request p99. Contrasts with TC-07 (KEYS *)
    to show that SCAN is the production-safe alternative with negligible disruption.
    Expected: p99 during SCAN < 2x TC-01 baseline; no slowlog entries from SCAN.
    """
    r = _redis_client()
    print("    Seeding 100k keys...")
    pipe = r.pipeline(transaction=False)
    for i in range(100_000):
        pipe.set(f"tc27:key:{i}", f"value:{i}")
        if (i + 1) % 10_000 == 0:
            pipe.execute()
            pipe = r.pipeline(transaction=False)
    pipe.execute()
    r.close()

    redis_cli("SLOWLOG", "RESET")

    traffic_raw: list = [None]

    def _run_traffic():
        cfg = BenchmarkConfig(
            test_id="TC-27-traffic",
            commands=["get"],
            requests=2_000_000,
            clients=100,
            keyspace=100_000,
        )
        traffic_raw[0] = run_in_container(cfg)

    print("    Starting GET traffic (background)...")
    thread = threading.Thread(target=_run_traffic, daemon=True)
    thread.start()
    time.sleep(2)

    print("    Running SCAN cursor iteration over full keyspace...")
    r2 = _redis_client()
    t0 = time.perf_counter()
    scanned = 0
    cursor = 0
    while True:
        cursor, keys = r2.scan(cursor, match="tc27:key:*", count=200)
        scanned += len(keys)
        if cursor == 0:
            break
    scan_elapsed = time.perf_counter() - t0
    r2.close()

    thread.join()
    traffic_results = parse_redis_benchmark(traffic_raw[0]) if traffic_raw[0] else []
    slowlog = redis_cli("SLOWLOG", "GET", "10")

    print(f"    SCAN: {scanned:,} keys in {scan_elapsed:.2f}s ({scanned/scan_elapsed:,.0f} keys/s)")

    return _save("TC-27_scan_vs_keys_star", {
        "note": "Compare traffic p99 with TC-07 (KEYS *) and TC-01 (baseline). SCAN should show no spike.",
        "keys_scanned": scanned,
        "scan_elapsed_sec": round(scan_elapsed, 3),
        "scan_rate_keys_per_sec": round(scanned / scan_elapsed),
        "traffic_results": [r.to_dict() for r in traffic_results],
        "slowlog": slowlog,
    })


# ---------------------------------------------------------------------------
# M. Pub/Sub & Streams
# ---------------------------------------------------------------------------

def tc28_pubsub_throughput() -> dict:
    """
    TC-28 | Type: Throughput
    Runs a publisher and subscriber on the same Redis instance for 10 seconds.
    Measures publish rate, delivery rate, and message loss percentage.
    Expected: delivery_pct ~100%; publish_rate > 50,000 msg/s on localhost.
    Relevant for: real-time notifications, cache invalidation, chat.
    """
    CHANNEL  = "tc28:events"
    DURATION = 10
    PAYLOAD  = b"x" * 64

    published: list[int] = [0]
    received:  list[int] = [0]
    running:   list[bool] = [True]

    r_pub = _redis_client()
    r_sub = _redis_client()

    def _subscriber():
        ps = r_sub.pubsub()
        ps.subscribe(CHANNEL)
        while running[0]:
            msg = ps.get_message(timeout=0.001)
            if msg and msg["type"] == "message":
                received[0] += 1
        ps.unsubscribe()

    def _publisher():
        t_end = time.time() + DURATION
        while time.time() < t_end:
            r_pub.publish(CHANNEL, PAYLOAD)
            published[0] += 1

    print(f"    Running {DURATION}s pub/sub test...")
    sub_thread = threading.Thread(target=_subscriber, daemon=True)
    sub_thread.start()
    time.sleep(0.1)

    t0 = time.time()
    pub_thread = threading.Thread(target=_publisher)
    pub_thread.start()
    pub_thread.join()
    elapsed = time.time() - t0

    running[0] = False
    sub_thread.join(timeout=2)
    r_pub.close()
    r_sub.close()

    pub_rate  = round(published[0] / elapsed)
    sub_rate  = round(received[0]  / elapsed)
    loss_pct  = round((1 - received[0] / published[0]) * 100, 2) if published[0] else 100.0

    print(f"    Published: {published[0]:,}  Received: {received[0]:,}  "
          f"Rate: {pub_rate:,}/s  Loss: {loss_pct}%")

    return _save("TC-28_pubsub_throughput", {
        "duration_sec":         round(elapsed, 2),
        "message_size_bytes":   len(PAYLOAD),
        "published":            published[0],
        "received":             received[0],
        "publish_rate_per_sec": pub_rate,
        "subscribe_rate_per_sec": sub_rate,
        "loss_pct":             loss_pct,
    })


def tc29_stream_throughput() -> dict:
    """
    TC-29 | Type: Throughput
    Appends 100k messages to a Redis Stream (XADD) via a pipeline, then reads
    them back sequentially (XREAD) and measures throughput for both operations.
    Expected: XADD > 50,000 msg/s; XREAD > 100,000 msg/s on localhost.
    Relevant for: event sourcing, audit logs, lightweight Kafka replacement.
    """
    STREAM    = "tc29:events"
    N         = 100_000
    BATCH     = 5_000
    PAYLOAD   = "x" * 64

    r = _redis_client()
    r.delete(STREAM)

    print(f"    XADD: writing {N:,} messages...")
    t0 = time.perf_counter()
    pipe = r.pipeline(transaction=False)
    for i in range(N):
        pipe.xadd(STREAM, {"data": PAYLOAD, "seq": str(i)})
        if (i + 1) % BATCH == 0:
            pipe.execute()
            pipe = r.pipeline(transaction=False)
    pipe.execute()
    write_sec = time.perf_counter() - t0
    xadd_rps = round(N / write_sec)

    print(f"    XREAD: reading {N:,} messages...")
    t0 = time.perf_counter()
    read_count = 0
    last_id = "0"
    while read_count < N:
        entries = r.xread({STREAM: last_id}, count=1_000)
        if not entries:
            break
        for _, msgs in entries:
            read_count += len(msgs)
            if msgs:
                last_id = msgs[-1][0]
    read_sec = time.perf_counter() - t0
    xread_rps = round(read_count / read_sec) if read_sec > 0 else 0

    try:
        stream_len = r.xlen(STREAM)
    except Exception:
        stream_len = 0
    r.delete(STREAM)
    r.close()

    print(f"    XADD: {xadd_rps:,}/s  XREAD: {xread_rps:,}/s")

    return _save("TC-29_stream_throughput", {
        "messages":         N,
        "message_size_bytes": len(PAYLOAD),
        "xadd_rps":         xadd_rps,
        "xread_rps":        xread_rps,
        "write_elapsed_sec": round(write_sec, 3),
        "read_elapsed_sec":  round(read_sec,  3),
        "stream_length":    stream_len,
    })
