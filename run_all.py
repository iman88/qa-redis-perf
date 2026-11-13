#!/usr/bin/env python3
"""
Redis Performance Test Suite - main entry point.

Usage:
    python run_all.py                    # run default TCs (1-10, 17-23, 25)
    python run_all.py --tc 1 2 5         # run specific test cases
    python run_all.py --tc 1 2 --report  # run then generate report
    python run_all.py --report           # report from existing results only
    python run_all.py --list             # show all available TCs

Prerequisites:
    1. docker compose -f docker/docker-compose.yml up -d
    2. pip install -r requirements.txt
    3. cp .env.example .env  (edit if needed)
"""
import argparse
import json
import shutil
import sys
import textwrap
import time
import traceback
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from benchmark.prometheus import snapshot as prom_snapshot, delta as prom_delta

from benchmark.test_cases import (
    tc26_ttl_expiry_overhead,
    tc27_scan_vs_keys_star,
    tc28_pubsub_throughput,
    tc29_stream_throughput,
    tc01_baseline,
    tc02_concurrency,
    tc03_payload,
    tc04_pipeline,
    tc05_keyspace,
    tc06_client_threads,
    tc07_blocking_command,
    tc08_large_structures,
    tc09_mixed_workload,
    tc10_hot_key,
    tc11_workflow,
    tc12_eviction,
    tc13_rdb_snapshot,
    tc14_aof_comparison,
    tc15_soak,
    tc16_failover,
    tc17_tail_latency_repeatability,
    tc18_data_structure_latency,
    tc19_max_sustainable_throughput,
    tc20_bandwidth_saturation,
    tc21_cpu_overhead,
    tc22_scalability_efficiency,
    tc23_sla_gate,
    tc24_production_workload,
    tc25_connection_exhaustion,
)
from analysis.report import (
    check_tc_results,
    export_csv,
    generate_html_report,
    plot_concurrency_curve,
    plot_mst_curve,
    plot_scalability_efficiency,
    print_summary,
)

TC_MAP: dict = {
    1:  (tc01_baseline,                    "Baseline latency - single connection"),
    2:  (tc02_concurrency,                 "Concurrency saturation point"),
    3:  (tc03_payload,                     "Payload size impact on throughput"),
    4:  (tc04_pipeline,                    "Pipelining effect (calibration)"),
    5:  (tc05_keyspace,                    "Single-key vs distributed keyspace"),
    6:  (tc06_client_threads,              "Client-side bottleneck check"),
    7:  (tc07_blocking_command,            "Blocking O(n) command under traffic"),
    8:  (tc08_large_structures,            "Large data structure O(n) reads"),
    9:  (tc09_mixed_workload,              "Mixed 80/20 read-write workload"),
    10: (tc10_hot_key,                     "Hot key contention"),
    11: (tc11_workflow,                    "End-to-end workflow [Locust]"),
    12: (tc12_eviction,                    "Eviction under maxmemory [needs redis-eviction.conf]"),
    13: (tc13_rdb_snapshot,               "RDB snapshot latency spike [needs redis-rdb.conf]"),
    14: (tc14_aof_comparison,             "AOF fsync always vs everysec [needs aof config]"),
    15: (tc15_soak,                        "Soak / endurance test (~1 hour)"),
    16: (tc16_failover,                    "Failover resilience [needs Sentinel/Cluster]"),
    17: (tc17_tail_latency_repeatability,  "Tail latency repeatability - p99 variance across 5 runs"),
    18: (tc18_data_structure_latency,      "Per-structure p95/p99 - STRING, HASH, LIST, ZSET, INCR"),
    19: (tc19_max_sustainable_throughput,  "Maximum sustainable throughput below p99 SLA"),
    20: (tc20_bandwidth_saturation,        "Bandwidth saturation - 1KB to 100KB payload ceiling"),
    21: (tc21_cpu_overhead,               "CPU overhead analysis - light vs heavy commands"),
    22: (tc22_scalability_efficiency,      "Linear scalability efficiency - doubling concurrency"),
    23: (tc23_sla_gate,                    "SLA gate - pass/fail: p95<2ms, p99<5ms, rps>50k"),
    24: (tc24_production_workload,         "Realistic production workload [Locust]"),
    25: (tc25_connection_exhaustion,       "Connection exhaustion - p99 growth at 10->2000 connections"),
    26: (tc26_ttl_expiry_overhead,         "TTL expiry overhead - CPU and p99 during active key expiry"),
    27: (tc27_scan_vs_keys_star,           "SCAN vs KEYS * - safe iteration with minimal traffic impact"),
    28: (tc28_pubsub_throughput,           "Pub/Sub throughput - publish rate and delivery latency"),
    29: (tc29_stream_throughput,           "Redis Streams - XADD producer and XREAD consumer throughput"),
}

# TCs that run without special setup or very long duration
DEFAULT_TCS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 17, 18, 19, 20, 21, 22, 23, 25, 26, 27, 28, 29]


def _list_tcs():
    print(f"\n{'TC':<5} {'Description':<55} {'Default'}")
    print("-" * 70)
    for n, (_, desc) in TC_MAP.items():
        flag = "✓" if n in DEFAULT_TCS else " "
        print(f"TC-{n:02d}  {desc:<55} {flag}")
    print()


def main():
    parser = argparse.ArgumentParser(
        description="Redis Performance Test Suite",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent(__doc__),
    )
    parser.add_argument("--tc", nargs="+", type=int, metavar="N",
                        help="TC numbers to run (e.g. --tc 1 2 5)")
    parser.add_argument("--report", action="store_true",
                        help="Generate report from existing results")
    parser.add_argument("--no-plot", action="store_true",
                        help="Skip matplotlib chart generation")
    parser.add_argument("--list", action="store_true",
                        help="List all available test cases and exit")
    parser.add_argument("--save-as", metavar="LABEL",
                        help="Archive results to results/<label>/ after the run for later comparison")
    args = parser.parse_args()

    if args.list:
        _list_tcs()
        return

    if args.report:
        print_summary()
        export_csv()
        if not args.no_plot:
            plot_concurrency_curve()
            plot_mst_curve()
            plot_scalability_efficiency()
        return

    tcs_to_run = args.tc if args.tc else DEFAULT_TCS

    results_dir = Path("results")
    for ext in ("*.json", "*.csv", "*.png", "*.html"):
        for f in results_dir.glob(ext):
            f.unlink()
    for f in results_dir.glob("*_prom_*.json"):
        f.unlink()
    print("Previous results cleared.")

    passed, failed, skipped = [], [], []
    statuses: dict = {}
    run_start = time.time()

    for n in tcs_to_run:
        entry = TC_MAP.get(n)
        if not entry:
            print(f"[SKIP] TC-{n:02d} - unknown test case number")
            skipped.append(n)
            statuses[n] = "SKIP"
            continue

        fn, desc = entry
        sep = "=" * 60
        print(f"\n{sep}")
        print(f"TC-{n:02d}: {desc}")
        print(sep)

        try:
            prom_before = prom_snapshot()
            fn()
            prom_after = prom_snapshot()

            # Save Prometheus delta as _prom.json sidecar alongside the result JSON
            prom_rows = prom_delta(prom_before, prom_after)
            if any(r["before"] is not None for r in prom_rows):
                ts_tag = time.strftime("%Y%m%dT%H%M%S")
                prom_path = results_dir / f"TC-{n:02d}_prom_{ts_tag}.json"
                with open(prom_path, "w") as f:
                    json.dump(prom_rows, f, indent=2)

            ok, checks = check_tc_results(n)
            if ok:
                print(f"[PASS] TC-{n:02d}")
                passed.append(n)
                statuses[n] = "PASS"
            else:
                print(f"[FAIL] TC-{n:02d} - assertion violations:")
                for c in checks:
                    if not c["passed"]:
                        print(f"  - {c['label']}: {c['actual']} (expected {c['threshold']})")
                failed.append(n)
                statuses[n] = "FAIL"
        except NotImplementedError as e:
            print(f"[SKIP] TC-{n:02d}: {e}")
            skipped.append(n)
            statuses[n] = "SKIP"
        except Exception as e:
            print(f"[FAIL] TC-{n:02d}: {e}")
            traceback.print_exc()
            failed.append(n)
            statuses[n] = "FAIL"

    run_end = time.time()

    print(f"\n{'=' * 60}")
    print(f"Passed: {len(passed)}  Failed: {len(failed)}  Skipped: {len(skipped)}")
    if failed:
        print(f"Failed TCs: {failed}")
    print("=" * 60)

    print_summary()
    export_csv()
    if not args.no_plot:
        plot_concurrency_curve()
        plot_mst_curve()
        plot_scalability_efficiency()

    descriptions = {n: desc for n, (_, desc) in TC_MAP.items()}
    generate_html_report(statuses, descriptions, run_start, run_end)

    if args.save_as:
        label = args.save_as.strip().replace(" ", "_")
        archive = results_dir / label
        archive.mkdir(exist_ok=True)
        copied = 0
        for f in results_dir.iterdir():
            if f.is_file() and f.name != ".gitkeep":
                shutil.copy2(f, archive / f.name)
                copied += 1
        print(f"Results archived -> results/{label}/  ({copied} files)")
        print(f"Compare later with: python -m analysis.compare {label} <other-label>")

    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
