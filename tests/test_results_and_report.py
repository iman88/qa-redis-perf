"""Run folders, the report and the CSV, built from the 2026-11-13 run (no Redis needed)."""

import html
import json

import pytest

from analysis.report import default_key_metric, generate_html_report
from analysis.summary import export_csv
from benchmark.results import (
    _is_sidecar,
    latest_run,
    list_runs,
    load_all_results,
    load_result,
    new_run,
    read_run_info,
    write_run_info,
)
from tests.conftest import RUN_2026_11_13


@pytest.mark.parametrize(
    "name, sidecar",
    [
        ("TC-01_baseline.json", False),
        ("TC-01_baseline_exec.json", True),
        ("TC-01_prom.json", True),
        ("TC-01_baseline_20261113T110808.json", False),  # layout before run folders
        ("TC-01_baseline_20261113T110808_exec.json", True),
        ("TC-01_prom_20261113T110808.json", True),
        ("TC-24_production_workload.json", False),
    ],
)
def test_sidecar_files_are_told_apart_from_result_files(name, sidecar):
    assert _is_sidecar(name) is sidecar


def test_each_run_gets_its_own_folder_and_a_label_cannot_be_reused(results_dir):
    first = new_run("baseline")

    assert first == results_dir / "baseline"
    with pytest.raises(FileExistsError):
        new_run("baseline")


def test_latest_run_is_the_newest_folder_with_run_info(results_dir):
    older, newer = new_run("older"), new_run("newer")
    write_run_info(newer, {"id": "newer", "start": 2_000})
    write_run_info(older, {"id": "older", "start": 1_000})  # written last, still older

    assert latest_run() == newer
    assert {p.name for p in list_runs()} >= {"older", "newer", "run-2026-11-13"}


def test_results_load_by_tc_code(results_dir):
    run = results_dir / "run-2026-11-13"

    assert load_result(run, "TC-23")["overall"] == "PASS"
    assert load_result(run, "TC-11") is None
    assert len(load_all_results(run)) == 22


def test_report_shows_every_tc_with_its_status_thresholds_and_checks(results_dir, cases):
    run = results_dir / "run-2026-11-13"
    statuses = {str(n): "PASS" for n in load_all_results(run)} | {"17": "FAIL", "21": "FAIL", "11": "SKIP"}
    info = {"id": run.name, "start": 1_700_000_000, "end": 1_700_000_754, "statuses": statuses}

    page = generate_html_report(run, cases, info).read_text(encoding="utf-8")

    counts = {s: list(statuses.values()).count(s) for s in ("PASS", "FAIL", "SKIP")}
    assert page.count('class="tc-card"') == len(statuses)
    for status, n in counts.items():
        assert f"{status} {n}</span>" in page
    assert "Duration: <strong>12m 34s</strong>" in page
    assert "p95_max_ms=2.0 | p99_max_ms=5.0 | min_rps=50,000" in page  # TC-23 thresholds, printed from THRESHOLDS
    assert "MST &gt;= 50,000 req/s" in page  # a check label
    assert "No results data." in page  # TC-11 was skipped
    assert "$" not in page.split("<body>")[1].split("<script>")[0]  # no unfilled template placeholders


def test_a_failed_tc_shows_why_in_its_collapsed_row(results_dir, cases, golden):
    run = results_dir / "run-2026-11-13"
    info = {
        "id": run.name,
        "start": 1,
        "end": 2,
        "statuses": {"17": "FAIL", "7": "FAIL", "1": "PASS"},
        "errors": {"7": "RuntimeError: boom"},
    }

    page = generate_html_report(run, cases, info).read_text(encoding="utf-8")

    first_failing = next(c for c in golden["17"]["checks"] if not c["passed"])
    reason = f"{first_failing['label']}: {first_failing['actual']}, expected {first_failing['threshold']}"
    assert f'<span class="tc-fail-reason">{html.escape(reason)}</span>' in page
    assert '<span class="tc-fail-reason">error: RuntimeError: boom</span>' in page
    assert page.count('<span class="tc-fail-reason"></span>') == 1  # TC-01 passed: empty, hidden by CSS


@pytest.mark.parametrize("n", sorted(load_all_results(RUN_2026_11_13)))
def test_every_tc_with_results_has_a_headline(cases, n):
    data = load_all_results(RUN_2026_11_13)[n]

    headline = cases[n].key_metric(data) or default_key_metric(data)

    assert headline and headline != "-", f"TC-{n:02d} has no headline in the collapsed report row"
    assert "None" not in headline, f"TC-{n:02d}: {headline}"


def test_csv_has_one_row_per_top_level_benchmark_result(results_dir):
    out = export_csv(results_dir / "run-2026-11-13")

    lines = out.read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("tc,command,rps")
    assert any(line.startswith("TC-09,TOTALS,") for line in lines)


def test_run_info_round_trips(tmp_path):
    write_run_info(tmp_path, {"id": "x", "statuses": {"1": "PASS"}})

    assert read_run_info(tmp_path) == {"id": "x", "statuses": {"1": "PASS"}}
    assert json.loads((tmp_path / "run.json").read_text(encoding="utf-8"))["id"] == "x"
