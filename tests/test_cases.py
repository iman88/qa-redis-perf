"""The test-case modules: every one is complete, and their checks give the verdicts they always gave."""

import copy
import json

import pytest

from benchmark.case import CATEGORIES, load_cases
from benchmark.parser import parse_locust_stats
from benchmark.results import load_all_results
from tests.conftest import RUN_2026_11_13, raw

RESULTS = load_all_results(RUN_2026_11_13)
ALL_IDS = list(load_cases())


def test_test_cases_are_numbered_without_gaps(cases):
    assert list(cases) == list(range(1, len(cases) + 1))


@pytest.mark.parametrize("n", ALL_IDS)
def test_every_case_has_its_prose_command_and_a_known_category(cases, n):
    case = cases[n]
    for field in ("name", "type", "description", "expected", "stakeholder", "command"):
        assert getattr(case, field).strip(), f"{case.code} has an empty {field}"
    assert case.category in CATEGORIES
    assert isinstance(case.params, dict) and isinstance(case.thresholds, dict)


@pytest.mark.parametrize("n", ALL_IDS)
def test_prose_does_not_repeat_threshold_numbers(cases, n):
    # Thresholds live in THRESHOLDS only; the report prints them. A copy in the prose drifts.
    case = cases[n]
    prose = f"{case.description} {case.expected}"
    for key, value in case.thresholds.items():
        if isinstance(value, (int, float)) and value not in (0, 1, 2):
            for text in {f"{value}", f"{value:,}", f"{value:g}"}:
                assert f"{text} ms" not in prose and f"{text} req/s" not in prose and f"{text}%" not in prose, (
                    f"{case.code}: '{text}' from THRESHOLDS[{key!r}] is repeated in the prose"
                )


def test_default_run_excludes_special_config_soak_and_failover_cases(cases):
    not_default = [n for n, c in cases.items() if not c.default]
    assert not_default == [12, 13, 14, 15, 16]


@pytest.mark.parametrize("n", sorted(RESULTS))
def test_checks_match_the_verdicts_of_the_pre_refactor_code(cases, golden, n):
    """Refactoring safety net: same labels, actual values, thresholds and pass/fail for the 2026-11-13 run.

    If you change a threshold on purpose, regenerate tests/fixtures/golden_checks.json and say why in the commit.
    """
    checks = cases[n].check(RESULTS[n])

    assert list(checks) == golden[str(n)]["checks"]
    assert checks.passed == golden[str(n)]["passed"]


def test_known_laptop_failures_are_still_tc17_and_tc21(cases):
    failed = [n for n in sorted(RESULTS) if not cases[n].check(RESULTS[n]).passed]
    assert failed == [17, 21]


# ---------------------------------------------------------------------------
# Every gate must be able to fail: break the data and the check must catch it.
# ---------------------------------------------------------------------------


def _broken(n: int, mutate) -> dict | list:
    data = copy.deepcopy(RESULTS[n])
    mutate(data)
    return data


def _set_get_p99(rows, value):
    next(r for r in rows if r["command"] == "GET")["p99_ms"] = value


BREAKAGES = {
    "TC-01 GET p99 over 1 ms": (1, lambda d: _set_get_p99(d, 1.5), "GET p99"),
    "TC-01 SET below 10k rps": (1, lambda d: d[0].update(rps=9_000), "SET rps"),
    "TC-02 no growth from 1 to 50 clients": (
        2,
        lambda d: next(r for r in d["50"] if r["command"] == "GET").update(rps=1),
        "rps increases from c=1 to c=50",
    ),
    "TC-03 rps grows with payload": (
        3,
        lambda d: next(r for r in d["10240"] if r["command"] == "GET").update(rps=10**9),
        "rps drops as payload grows",
    ),
    "TC-04 pipelining not faster": (4, lambda d: d["16"][0].update(rps=1), "pipeline=16 faster than pipeline=1"),
    "TC-07 no p999 spike": (
        7,
        lambda d: next(r for r in d["traffic_results"] if r["command"] == "GET").update(p999_ms=1.0),
        "GET p999 spike visible",
    ),
    "TC-07 empty slowlog": (7, lambda d: d.update(slowlog=""), "SLOWLOG captured"),
    "TC-08 full read not slower": (8, lambda d: d["LRANGE_50k"].update(elapsed_ms=0.01), "LRANGE 50k slower than LRANGE 1k"),
    "TC-09 no throughput": (9, lambda d: d.update(ops_per_sec=0), "ops/sec recorded"),
    "TC-18 slow sorted set": (18, lambda d: d["p99_ranking"][0].update(p99_ms=2.5), "p99 < 2.0 ms"),
    "TC-19 MST below 50k": (19, lambda d: d["summary"].update(mst_rps=40_000), "MST >= 50,000 req/s"),
    "TC-20 no bandwidth": (
        20,
        lambda d: next(r for r in d["1KB"] if r["command"] == "GET").update(bandwidth_mbps=0),
        "bandwidth recorded at 1KB",
    ),
    "TC-22 never saturates": (22, lambda d: [r.update(efficiency_pct=90) for r in d["efficiency"]], "Saturation visible"),
    "TC-23 SLA failed": (23, lambda d: d.update(overall="FAIL"), "Overall SLA verdict"),
    "TC-23 p99 over SLA": (23, lambda d: d["verdicts"][0].update(p99_ms=6.0), "p99 < 5.0 ms"),
    "TC-25 p99 over 5 ms at 500": (25, lambda d: d["summary"][-1].update(p99_ms=7.0), "p99 < 5 ms at 500 connections"),
    "TC-26 keys did not expire": (26, lambda d: d.update(expired_keys_delta=1_000), "Majority of seeded keys expired"),
    "TC-27 SCAN missed keys": (27, lambda d: d.update(keys_scanned=99_000), "All keys found by SCAN"),
    "TC-28 lost messages": (28, lambda d: d.update(loss_pct=5.0), "Message loss < 1%"),
    "TC-29 stream incomplete": (29, lambda d: d.update(stream_length=0), "All messages written to stream"),
}


@pytest.mark.parametrize("name", list(BREAKAGES))
def test_a_gate_fails_when_the_data_breaks_it(cases, name):
    n, mutate, label = BREAKAGES[name]
    assert cases[n].check(RESULTS[n]).passed or n in (17, 21), "fixture must pass before breaking it"

    checks = cases[n].check(_broken(n, mutate))

    failing = [c["label"] for c in checks if not c["passed"]]
    assert any(label in f for f in failing), f"no failing check matching {label!r}: {json.dumps(failing)}"
    assert not checks.passed


TC08_WITH_SERVER_TIME = {
    "LRANGE_50k": {"elements": 50_000, "server_ms": 2.1, "elapsed_ms": 9.0},
    "LRANGE_1k": {"elements": 1_000, "server_ms": 0.05, "elapsed_ms": 0.4},
    "SMEMBERS_50k": {"elements": 50_000, "server_ms": 3.0, "elapsed_ms": 11.0},
}


def test_tc08_server_time_gate_passes_when_the_full_read_blocks_longer(cases):
    checks = cases[8].check(TC08_WITH_SERVER_TIME)

    assert checks.passed
    assert "LRANGE 50k blocks the server longer than LRANGE 1k" in [c["label"] for c in checks]


@pytest.mark.parametrize(
    "op, field, value, label",
    [
        ("LRANGE_50k", "server_ms", 0.01, "LRANGE 50k blocks the server longer than LRANGE 1k"),
        ("SMEMBERS_50k", "server_ms", None, "SMEMBERS 50k server time recorded"),
    ],
)
def test_tc08_server_time_gates_fail_when_the_data_breaks_them(cases, op, field, value, label):
    data = copy.deepcopy(TC08_WITH_SERVER_TIME)
    data[op][field] = value

    failing = [c["label"] for c in cases[8].check(data) if not c["passed"]]

    assert label in failing


def _locust_data() -> dict:
    rows = parse_locust_stats(raw("locust_stats.csv"))
    return {
        "user_class": "WorkflowUser",
        "users": 20,
        "run_time": "30s",
        "operations": rows[:-1],
        "aggregated": rows[-1],
        "client_cpu_median_pct": 55.0,
        "client_cpu_avg_pct": 54.0,
        "client_cpu_max_pct": 70.0,
        "html_report": "TC-11_locust.html",
        "exit_code": 0,
    }


@pytest.mark.parametrize("n", [11, 24])
def test_locust_cases_pass_on_a_healthy_run(cases, n):
    checks = cases[n].check(_locust_data())

    assert checks.passed, [c for c in checks if not c["passed"]]


LOCUST_BREAKAGES = {
    "client saturated": (lambda d: d.update(client_cpu_median_pct=97.0), "Load generator not saturated"),
    "cpu not measured": (lambda d: d.update(client_cpu_median_pct=None), "Load generator not saturated"),
    "cpu read as zero": (lambda d: d.update(client_cpu_median_pct=0.0), "Load generator not saturated"),
    "a failed request": (lambda d: d["operations"][0].update(failures=1), "1_read_session: failed requests"),
    "slow step": (lambda d: d["operations"][2].update(p99_ms=40.0), "2_rate_incr: p99 < 25 ms"),
    "step never ran": (lambda d: d["operations"][3].update(requests=0), "3_cache_write: requests sent"),
}


@pytest.mark.parametrize("name", list(LOCUST_BREAKAGES))
def test_a_locust_gate_fails_when_the_data_breaks_it(cases, name):
    mutate, label = LOCUST_BREAKAGES[name]
    data = _locust_data()
    mutate(data)

    failing = [c["label"] for c in cases[11].check(data) if not c["passed"]]

    assert any(label in f for f in failing), failing


def test_informational_checks_never_fail(cases):
    for n, data in RESULTS.items():
        for c in cases[n].check(data):
            if c["threshold"] == "informational":
                assert c["passed"], f"TC-{n:02d} {c['label']}"
