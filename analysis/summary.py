"""Console table and CSV export of every benchmark row in a run folder."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from benchmark.results import load_all_results

CSV_FIELDS = [
    "tc", "command", "rps", "clients", "pipeline", "payload_bytes",
    "avg_ms", "min_ms", "p50_ms", "p95_ms", "p99_ms", "p999_ms",
]  # fmt: skip


def flat_rows(results: dict[int, Any]) -> list[dict]:
    """One row per benchmark result found at the top level of a TC's data (lists, memtier totals, results)."""
    rows = []
    for n, data in sorted(results.items()):
        tc = f"TC-{n:02d}"
        if isinstance(data, list):
            rows += [{"tc": tc, **r} for r in data if isinstance(r, dict) and "rps" in r]
        elif isinstance(data, dict):
            if "ops_per_sec" in data:
                rows.append({
                    "tc": tc, "command": "TOTALS", "rps": data.get("ops_per_sec"),
                    "p50_ms": data.get("p50_ms"), "p99_ms": data.get("p99_ms"),
                })  # fmt: skip
            elif isinstance(data.get("results"), list):
                rows += [{"tc": tc, **r} for r in data["results"] if isinstance(r, dict) and "rps" in r]
    return rows


def print_summary(run_dir: Path) -> None:
    rows = flat_rows(load_all_results(run_dir))
    if not rows:
        print("No parseable benchmark results found.")
        return
    from rich.console import Console
    from rich.table import Table

    table = Table(title=f"Redis Performance Results - {run_dir.name}", show_lines=True)
    for col, justify in (("TC", "left"), ("Command", "left"), ("RPS", "right"), ("p50 ms", "right"),
                         ("p95 ms", "right"), ("p99 ms", "right"), ("p999 ms", "right")):  # fmt: skip
        table.add_column(col, justify=justify)
    for r in rows:
        table.add_row(
            r["tc"],
            str(r.get("command", "")),
            f"{r['rps']:,.0f}" if r.get("rps") else "-",
            *(str(r.get(k) or "-") for k in ("p50_ms", "p95_ms", "p99_ms", "p999_ms")),
        )
    Console().print(table)


def export_csv(run_dir: Path) -> Path | None:
    rows = flat_rows(load_all_results(run_dir))
    if not rows:
        return None
    out = run_dir / "summary.csv"
    with open(out, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    print(f"CSV -> {out}")
    return out
