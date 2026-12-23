"""The test-case modules: every one is complete, and their checks give the verdicts they always gave."""

import copy
import json

import pytest

from benchmark.case import CATEGORIES, load_cases
from benchmark.parser import parse_locust_stats
from benchmark.results import load_all_results
from tests.conftest import FIXTURES, RUN_2026_11_13, raw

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


def test_tc08_server_time_is_the_slowlog_duration_of_the_exact_command_in_ms():
    from benchmark.cases.tc08_large_structures import _server_ms

    slowlog = [
        {"command": b"LRANGE big 0 -1", "duration": 2_500},  # SLOWLOG reports microseconds
        {"command": "LRANGE big 0 999", "duration": 400},
    ]

    assert _server_ms(slowlog, ["LRANGE", "big", "0", "999"]) == 0.4
    assert _server_ms(slowlog, ["LRANGE", "big", "0", "-1"]) == 2.5
    assert _server_ms(slowlog, ["LRANGE", "big", "0", "10"]) is None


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
        "run_time_s": 30,
        "duration_s": 33.4,
    }


def _locust_data_for(case) -> dict:
    """The recorded TC-11 run, with its rows renamed to the case's own operations (TC-24 has five, like TC-11)."""
    data = _locust_data()
    names = case.params["operations"]
    assert len(names) == len(data["operations"])
    data["operations"] = [{**row, "name": name} for row, name in zip(data["operations"], names, strict=True)]
    return data


@pytest.mark.parametrize("n", [11, 24])
def test_locust_cases_pass_on_a_healthy_run(cases, n):
    checks = cases[n].check(_locust_data_for(cases[n]))

    assert checks.passed, [c for c in checks if not c["passed"]]


@pytest.mark.parametrize("n", [11, 24])
def test_a_locust_case_fails_when_one_of_its_operations_never_ran(cases, n):
    data = _locust_data_for(cases[n])
    gone = data["operations"].pop(2)["name"]

    failing = [c for c in cases[n].check(data) if not c["passed"]]

    assert [c["label"] for c in failing] == ["Every operation of the case ran"]
    assert gone in failing[0]["actual"]


LOCUST_BREAKAGES = {
    "client saturated": (lambda d: d.update(client_cpu_median_pct=97.0), "Load generator not saturated"),
    "cpu not measured": (lambda d: d.update(client_cpu_median_pct=None), "Load generator not saturated"),
    "cpu read as zero": (lambda d: d.update(client_cpu_median_pct=0.0), "Load generator not saturated"),
    "a failed request": (lambda d: d["operations"][0].update(failures=1), "1_read_session: failed requests"),
    "slow step": (lambda d: d["operations"][2].update(p99_ms=40.0), "2_rate_incr: p99 < 25 ms"),
    "step never ran": (lambda d: d["operations"][3].update(requests=0), "3_cache_write: requests sent"),
    "step missing from the stats": (lambda d: d["operations"].pop(0), "Every operation of the case ran"),
    "no operations at all": (lambda d: d.update(operations=[]), "Every operation of the case ran"),
    "Locust exited with an error": (lambda d: d.update(exit_code=1), "Locust finished cleanly"),
    "Locust stopped early": (lambda d: d.update(duration_s=15.0), "Locust ran for its whole run time"),
    "run length not measured": (lambda d: d.pop("duration_s"), "Locust ran for its whole run time"),
    "Locust exit code unknown": (lambda d: d.update(exit_code=None), "Locust finished cleanly"),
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


# ---------------------------------------------------------------------------
# Special-config cases (TC-12..15): not in the default run. TC-12..14 use real runs from 2026-12-16, each on its
# own config file; TC-15 (1-hour soak) has no saved run, so its data is synthetic, shaped like parse_memtier().
# Each hard gate must fail when its data breaks it.

SPECIAL = FIXTURES / "special-2026-12-16"


def _fixture(name: str) -> dict:
    return json.loads((SPECIAL / name).read_text(encoding="utf-8"))


SPECIAL_HEALTHY = {
    12: _fixture("TC-12_eviction.json"),
    13: _fixture("TC-13_rdb_snapshot.json"),
    14: _fixture("TC-14_aof_everysec.json"),
    15: {"ops_per_sec": 95_000.0, "p99_ms": 1.4},
}


def test_tc14_always_run_passes(cases):
    checks = cases[14].check(_fixture("TC-14_aof_always.json"))

    assert checks.passed, [c for c in checks if not c["passed"]]


# Canaries: real runs of TC-12..14 on redis-base.conf, the wrong config. Each must fail on the gate that proves the
# config, so a run on the wrong setup can never report PASS.
CANARIES = {
    12: ("canary-TC-12_base.json", "Keys were evicted (evicted_keys rose)"),
    13: ("canary-TC-13_base.json", "RDB save rules are on (CONFIG GET save not empty)"),
    14: ("canary-TC-14_base.json", "AOF is on (appendonly yes)"),
}


@pytest.mark.parametrize("n", sorted(CANARIES))
def test_a_run_on_the_base_config_fails_on_its_config_gate(cases, n):
    name, label = CANARIES[n]

    checks = cases[n].check(_fixture(name))

    assert label in [c["label"] for c in checks if not c["passed"]]
    assert not checks.passed


@pytest.mark.parametrize("n", sorted(SPECIAL_HEALTHY))
def test_special_config_case_passes_on_a_healthy_run(cases, n):
    checks = cases[n].check(SPECIAL_HEALTHY[n])

    assert checks.passed, [c for c in checks if not c["passed"]]


@pytest.mark.parametrize(
    "n, field, value, label",
    [
        (12, "info_after", "evicted_keys:0\r\n", "Keys were evicted (evicted_keys rose)"),  # base config: noeviction
        (12, "benchmark_results", [], "SET rps under eviction"),
        (13, "bgsave_response", "ERR Background save already in progress", "BGSAVE started during traffic"),
        (13, "persistence_info", "rdb_last_save_time:1765870012\r\nrdb_last_bgsave_status:err\r\n", "Snapshot finished ok"),
        (
            13,
            "persistence_info",
            "rdb_last_save_time:1765870000\r\nrdb_last_bgsave_status:ok\r\n",
            "A new snapshot was saved (rdb_last_save_time moved)",
        ),
        (12, "info_before", "evicted_keys:400000\r\n", "Keys were evicted (evicted_keys rose)"),  # counter fell (reset)
        (12, "info_before", "evicted_keys:327759\r\n", "Keys were evicted (evicted_keys rose)"),  # unchanged, nonzero
        (
            13,
            "traffic_results",
            [{"command": "SET", "rps": 0.0, "duration_sec": 1.0}, {"command": "GET", "rps": 9.0, "duration_sec": 0.5}],
            "SET rps during BGSAVE",
        ),
        (
            13,
            "traffic_results",
            [{"command": "SET", "rps": 9.0, "duration_sec": 0.9}, {"command": "GET", "rps": 9.0, "duration_sec": 0.9}],
            "Traffic still running when BGSAVE was sent",
        ),
        (
            13,
            "persistence_info",
            "rdb_bgsave_in_progress:1\r\nrdb_last_save_time:1797404379\r\nrdb_last_bgsave_status:ok\r\n",
            "Snapshot finished before the status was read",
        ),
        (
            13,
            "persistence_info",
            "rdb_bgsave_in_progress:0\r\nrdb_last_save_time:1797404335\r\nrdb_last_bgsave_status:ok\r\n",
            "A new snapshot was saved (rdb_last_save_time moved)",
        ),  # unchanged
        (13, "traffic_results", [], "GET rps during BGSAVE"),
        (14, "current_appendonly", "appendonly\nno", "AOF is on (appendonly yes)"),  # base config
        (14, "current_appendfsync", "appendfsync\nno", "appendfsync is one of the compared modes"),
        (14, "results", [], "SET traffic ran (rps > 0)"),
        (13, "current_save", "save", "RDB save rules are on (CONFIG GET save not empty)"),  # base config: save ""
        (13, "current_save", None, "RDB save rules are on (CONFIG GET save not empty)"),  # not read
        (15, "ops_per_sec", 0.0, "Traffic ran (memtier Totals ops/sec; duration not checked)"),
        (15, "p99_ms", None, "p99 over the soak recorded"),
    ],
)
def test_special_config_gates_fail_when_the_data_breaks_them(cases, n, field, value, label):
    data = copy.deepcopy(SPECIAL_HEALTHY[n])
    data[field] = value

    checks = cases[n].check(data)

    assert label in [c["label"] for c in checks if not c["passed"]]
    assert not checks.passed


def test_every_case_with_a_check_has_at_least_one_gate(cases):
    """No case may report PASS by checking nothing: each needs a check that can fail, not only informational ones."""
    healthy = {**RESULTS, **SPECIAL_HEALTHY}
    ungated = [
        n for n, data in sorted(healthy.items()) if not [c for c in cases[n].check(data) if c["threshold"] != "informational"]
    ]
    assert ungated == [], "these cases would verify nothing; each run must be gated (or skipped)"


def test_a_verdict_over_zero_checks_is_a_fail():
    from benchmark.case import Checks

    assert not Checks().passed


def test_run_all_reports_fail_for_a_case_that_records_no_checks(cases, capsys):
    import run_all
    from benchmark.case import Checks

    class NoChecks:
        code = "TC-99"

        def check(self, data):
            return Checks()

    assert run_all.evaluate(NoChecks(), {}) == "FAIL"
    assert "no checks recorded" in capsys.readouterr().out


@pytest.fixture
def fake_redis_env(monkeypatch):
    """Non-default connection settings, a recorded subprocess.run and a private run log."""
    import subprocess

    from benchmark import runner

    seen = []
    monkeypatch.setattr(runner, "REDIS_HOST", "redis.example")
    monkeypatch.setattr(runner, "REDIS_PORT", 6390)
    monkeypatch.setattr(runner, "REDIS_PASSWORD", "s3cret-Pw")
    monkeypatch.setattr(runner, "REDIS_CONTAINER", "rc")
    monkeypatch.setattr(runner, "_run_log", [])
    monkeypatch.setattr(
        runner.subprocess, "run", lambda cmd, **k: seen.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", "")
    )
    return runner, seen


def test_redis_cli_reaches_the_same_server_as_redis_benchmark(fake_redis_env):
    """redis-cli used to ignore REDIS_HOST/REDIS_PORT, so it could read INFO from another server than the one
    redis-benchmark loaded."""
    runner, seen = fake_redis_env

    runner.redis_cli("INFO", "stats")
    runner.run_in_container(runner.BenchmarkConfig(test_id="x", commands=["set"]))

    cli, bench = seen
    assert cli == [
        "docker",
        "exec",
        "rc",
        "redis-cli",
        "-h",
        "redis.example",
        "-p",
        "6390",
        "-a",
        "s3cret-Pw",
        "--no-auth-warning",
        "INFO",
        "stats",
    ]
    assert bench[:3] == ["docker", "exec", "rc"]
    assert bench[bench.index("-h") + 1 : bench.index("-h") + 4] == ["redis.example", "-p", "6390"]


def test_the_password_never_reaches_the_run_log(fake_redis_env):
    runner, _ = fake_redis_env

    runner.redis_cli("PING")
    runner.run_in_container(runner.BenchmarkConfig(test_id="x", commands=["set"]))
    runner.run_memtier("y", ["--test-time=1"])
    logged = " ".join(entry["command"] for entry in runner.pop_run_log())

    assert "s3cret-Pw" not in logged
    assert logged.count("***") == 3


def test_a_redis_benchmark_error_exit_fails_the_run(monkeypatch):
    """Refused writes can't pass as rps: on Redis 7.2 redis-benchmark exits non-zero at the first OOM reply
    (live canary 2026-12-16: maxmemory 1mb, noeviction), and the runner must turn that into an error."""
    import subprocess

    from benchmark import runner

    oom = subprocess.CompletedProcess([], 1, "", "Error from server: OOM command not allowed when used memory > 'maxmemory'.\n")
    monkeypatch.setattr(runner.subprocess, "run", lambda *a, **k: oom)

    with pytest.raises(RuntimeError, match="OOM command not allowed"):
        runner.run_in_container(runner.BenchmarkConfig(test_id="TC-12-fill", commands=["set"]))


@pytest.mark.parametrize(
    "reply, value",
    [("appendonly\nyes", "yes"), ("save\n900 1 300 10 60 10000", "900 1 300 10 60 10000"), ("save", ""), ("", None)],
)
def test_config_value_reads_the_whole_value(reply, value):
    from benchmark.case import config_value

    assert config_value(reply) == value
