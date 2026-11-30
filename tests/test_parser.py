"""Parsers turn raw tool output into numbers; every assertion in the suite depends on them."""

import pytest

from benchmark.parser import parse_locust_stats, parse_memtier, parse_redis_benchmark
from tests.conftest import raw


def test_redis_benchmark_output_from_a_real_run_gives_one_row_per_command():
    rows = parse_redis_benchmark(raw("redis_benchmark_set_get.txt"))

    assert [r.command for r in rows] == ["SET", "GET"]
    set_row = rows[0]
    assert set_row.requests_total == 100_000
    assert set_row.clients == 1
    assert set_row.payload_bytes == 3
    assert set_row.rps == pytest.approx(27909.57)
    assert (set_row.p50_ms, set_row.p95_ms, set_row.p99_ms) == (0.031, 0.047, 0.095)


def test_redis_7_summary_table_reads_the_last_column_as_max_latency():
    # Redis 7.2 prints "max" where older versions printed "p999"; the parser stores it as p999_ms.
    rows = parse_redis_benchmark(raw("redis_benchmark_set_get.txt"))

    assert rows[0].p999_ms == 2.615


def test_older_inline_latency_format_is_parsed():
    output = """====== GET ======
  100000 requests completed in 1.00 seconds
  50 parallel clients
  3 bytes payload
100000.00 requests per second
avg=0.250 min=0.100 p50=0.200 p95=0.400 p99=0.800 p999=1.600
"""
    (row,) = parse_redis_benchmark(output)

    assert (row.command, row.rps, row.clients, row.duration_sec) == ("GET", 100000.0, 50, 1.0)
    assert (row.avg_ms, row.p50_ms, row.p99_ms, row.p999_ms) == (0.25, 0.2, 0.8, 1.6)


def test_a_section_without_a_throughput_line_is_skipped():
    output = "====== SET ======\n  nothing useful here\n====== GET ======\n  1000.00 requests per second\n"

    rows = parse_redis_benchmark(output)

    assert [r.command for r in rows] == ["GET"]


def test_empty_or_failed_output_gives_no_rows():
    assert parse_redis_benchmark("") == []
    assert parse_memtier("Error: could not connect") == {}


def test_memtier_output_from_a_real_run_gives_totals_and_per_operation_metrics():
    metrics = parse_memtier(raw("memtier_mixed.txt"))

    assert metrics["ops_per_sec"] > 0
    assert metrics["p99_ms"] >= metrics["p50_ms"] > 0
    for op in ("sets", "gets"):
        assert metrics[f"{op}_ops_per_sec"] > 0
        assert metrics[f"{op}_p99_ms"] >= metrics[f"{op}_p50_ms"]
    assert metrics["gets_ops_per_sec"] == pytest.approx(4 * metrics["sets_ops_per_sec"], rel=0.05)  # --ratio=1:4


def test_memtier_sets_row_with_dashes_for_hits_and_misses_is_parsed():
    # memtier prints "---" in the Hits/Misses columns of the Sets row; this row was silently dropped before.
    metrics = parse_memtier(raw("memtier_mixed.txt"))

    assert metrics["sets_ops_per_sec"] == 26842.16
    assert (metrics["sets_avg_ms"], metrics["sets_p50_ms"], metrics["sets_p99_ms"]) == (22.79176, 1.415, 3.007)


def test_locust_stats_csv_from_a_real_run_gives_one_row_per_operation_plus_aggregated():
    rows = parse_locust_stats(raw("locust_stats.csv"))

    names = [r["name"] for r in rows]
    assert names[-1] == "Aggregated"
    assert set(names[:-1]) == {"1_read_session", "2_rate_expire", "2_rate_incr", "3_cache_write", "4_event_publish"}
    first = rows[0]
    assert (first["requests"], first["failures"]) == (11638, 0)
    assert (first["p50_ms"], first["p95_ms"], first["p99_ms"]) == (5.0, 12.0, 17.0)
    assert first["avg_ms"] == pytest.approx(5.457, abs=0.001)
    assert sum(r["requests"] for r in rows[:-1]) == rows[-1]["requests"]
