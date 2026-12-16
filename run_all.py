#!/usr/bin/env python3
"""
Redis Performance Test Suite - main entry point.

Usage:
    python run_all.py                     # run the default TCs (see --list)
    python run_all.py --tc 1 2 5          # run specific test cases
    python run_all.py --save-as baseline  # name the run folder instead of a timestamp
    python run_all.py --report            # rebuild the report of the latest run
    python run_all.py --report baseline   # rebuild the report of a named run
    python run_all.py --list              # show all TCs

Every run writes into its own folder, results/<timestamp or label>/, so results from
different runs are never mixed. Exit code 1 if any TC fails.

Prerequisites:
    1. docker compose -f docker/docker-compose.yml up -d
    2. pip install -r requirements.txt
    3. cp .env.example .env  (edit if needed)
"""

from __future__ import annotations

import argparse
import sys
import textwrap
import time
import traceback
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from analysis.report import generate_html_report  # noqa: E402
from analysis.summary import export_csv, print_summary  # noqa: E402
from benchmark.case import PerfCase, load_cases  # noqa: E402
from benchmark.prometheus import delta as prom_delta  # noqa: E402
from benchmark.prometheus import snapshot as prom_snapshot  # noqa: E402
from benchmark.results import (  # noqa: E402
    latest_run,
    load_result,
    new_run,
    read_run_info,
    results_root,
    save_prometheus,
    save_result,
    set_current_run,
    write_run_info,
)


def list_cases(cases: dict[int, PerfCase]) -> None:
    print(f"\n{'TC':<6} {'Name':<40} {'Category':<28} Default")
    print("-" * 84)
    for case in cases.values():
        print(f"{case.code:<6} {case.name:<40} {case.category:<28} {'yes' if case.default else ''}")
    print()


def run_case(case: PerfCase, run_dir: Path) -> tuple[str, str | None]:
    """Run one TC, save its data and Prometheus delta. Returns (PASS / FAIL / SKIP, error message or None)."""
    print(f"\n{'=' * 60}\n{case.code}: {case.name}\n{'=' * 60}")
    try:
        before = prom_snapshot()
        data = case.run()
        after = prom_snapshot()
        save_result(run_dir, case.code, case.slug, data)
        prom_rows = prom_delta(before, after)
        if any(r["before"] is not None for r in prom_rows):
            save_prometheus(run_dir, case.code, prom_rows)
    except NotImplementedError as e:
        print(f"[SKIP] {case.code}: {e}")
        return "SKIP", None
    except Exception as e:  # a crashing TC must not stop the run
        print(f"[FAIL] {case.code}: {e}")
        traceback.print_exc()
        return "FAIL", f"{type(e).__name__}: {e}"
    return evaluate(case, data), None


def evaluate(case: PerfCase, data) -> str:
    checks = case.check(data)
    if not checks:
        print(f"[FAIL] {case.code} - no checks recorded, nothing was verified")
        return "FAIL"
    if checks.passed:
        print(f"[PASS] {case.code}")
        return "PASS"
    print(f"[FAIL] {case.code} - assertion violations:")
    for c in checks:
        if not c["passed"]:
            print(f"  - {c['label']}: {c['actual']} (expected {c['threshold']})")
    return "FAIL"


def build_outputs(run_dir: Path, cases: dict[int, PerfCase], info: dict, plots: bool) -> None:
    print_summary(run_dir)
    export_csv(run_dir)
    if plots:
        for n in info["statuses"]:
            case = cases.get(int(n))
            data = load_result(run_dir, case.code) if case else None
            if data is not None and case.chart(data, run_dir / f"{case.code}_chart.png"):
                print(f"Chart -> {run_dir / f'{case.code}_chart.png'}")
    generate_html_report(run_dir, cases, info)


def report_only(name: str | None, cases: dict[int, PerfCase], plots: bool) -> int:
    run_dir = results_root() / name if name else latest_run()
    if run_dir is None or not run_dir.is_dir():
        print(f"No run folder found ({name or 'latest'}). Run the suite first.")
        return 1
    info = read_run_info(run_dir)
    if not info:  # an archive from before run folders: re-evaluate whatever results it holds
        info = {"id": run_dir.name, "start": 0, "end": 0, "statuses": {}}
        for n, case in cases.items():
            data = load_result(run_dir, case.code)
            if data is not None:
                info["statuses"][str(n)] = "PASS" if case.check(data).passed else "FAIL"
    build_outputs(run_dir, cases, info, plots)
    return 1 if "FAIL" in info["statuses"].values() else 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Redis Performance Test Suite",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent(__doc__),
    )
    parser.add_argument("--tc", nargs="+", type=int, metavar="N", help="TC numbers to run (e.g. --tc 1 2 5)")
    parser.add_argument("--report", nargs="?", const="", metavar="RUN", help="rebuild the report of a run (default: latest)")
    parser.add_argument("--no-plot", action="store_true", help="skip matplotlib charts")
    parser.add_argument("--list", action="store_true", help="list all test cases and exit")
    parser.add_argument("--save-as", metavar="LABEL", help="name the run folder results/<LABEL>/ instead of a timestamp")
    args = parser.parse_args()

    cases = load_cases()
    if args.list:
        list_cases(cases)
        return 0
    if args.report is not None:
        return report_only(args.report or None, cases, plots=not args.no_plot)

    selected = args.tc or [n for n, c in cases.items() if c.default]
    unknown = [n for n in selected if n not in cases]
    if unknown:
        parser.error(f"unknown TC number(s): {unknown}. See --list.")

    run_dir = new_run(args.save_as)
    set_current_run(run_dir)
    print(f"Run folder: {run_dir}")
    info = {"id": run_dir.name, "start": time.time(), "end": None, "statuses": {}, "errors": {}}
    for n in selected:
        status, error = run_case(cases[n], run_dir)
        info["statuses"][str(n)] = status
        if error:
            info["errors"][str(n)] = error
        write_run_info(run_dir, info)
    info["end"] = time.time()
    write_run_info(run_dir, info)

    statuses = info["statuses"].values()
    failed = [f"TC-{int(n):02d}" for n, s in info["statuses"].items() if s == "FAIL"]
    print(f"\n{'=' * 60}")
    print(f"Passed: {sum(s == 'PASS' for s in statuses)}  Failed: {len(failed)}  Skipped: {sum(s == 'SKIP' for s in statuses)}")
    if failed:
        print(f"Failed TCs: {', '.join(failed)}")
    print("=" * 60)

    build_outputs(run_dir, cases, info, plots=not args.no_plot)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
