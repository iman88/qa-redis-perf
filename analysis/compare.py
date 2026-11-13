"""
Compare two archived result sets.

Usage:
    python -m analysis.compare <label_a> <label_b>
    python -m analysis.compare --list

Archives are created with:
    python run_all.py --save-as <label>

They live under results/<label>/ and are never auto-cleared.
"""
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()
RESULTS_DIR = Path(os.getenv("RESULTS_DIR", "results"))


# ---------------------------------------------------------------------------
# Archive helpers
# ---------------------------------------------------------------------------

def list_archives() -> list[str]:
    """Return all saved archive labels (subdirectories of results/)."""
    return sorted(d.name for d in RESULTS_DIR.iterdir() if d.is_dir())


def _load_archive(label: str) -> dict[int, dict | list]:
    """
    Load each TC's main result JSON from an archive.
    Returns {tc_num: data} for every TC found.
    Excludes _exec, _prom sidecars.
    """
    path = RESULTS_DIR / label
    if not path.exists():
        raise FileNotFoundError(f"Archive '{label}' not found in {RESULTS_DIR}/")
    tc_data: dict[int, dict | list] = {}
    for f in sorted(path.glob("TC-*.json")):
        if "_exec" in f.name or "_prom_" in f.name:
            continue
        try:
            tc_num = int(f.name.split("_")[0].replace("TC-", ""))
        except ValueError:
            continue
        with open(f) as fh:
            tc_data[tc_num] = json.load(fh)
    return tc_data


# ---------------------------------------------------------------------------
# Metric extraction
# ---------------------------------------------------------------------------

def _extract_metrics(data: dict | list) -> list[dict]:
    """
    Pull (command, rps, p99_ms) tuples from any TC result structure.
    Works for list results, step dicts (TC-02 style), and nested structures.
    """
    rows = []

    def _add(cmd, rps, p99):
        if rps and rps > 0:
            rows.append({"command": cmd, "rps": rps, "p99_ms": p99})

    if isinstance(data, list):
        for r in data:
            if isinstance(r, dict) and "rps" in r:
                _add(r.get("command", "?"), r.get("rps"), r.get("p99_ms"))
        return rows

    if isinstance(data, dict):
        # TC-23 verdicts
        if "verdicts" in data:
            for r in data["verdicts"]:
                _add(r.get("command", "?"), r.get("rps"), r.get("p99_ms"))
            return rows
        # TC-09/10 memtier (ops_per_sec at top level)
        if "ops_per_sec" in data:
            _add("TOTALS", data.get("ops_per_sec"), data.get("p99_ms"))
            return rows
        # Step dict: {clients/payload/pipeline/... -> list[BenchmarkResult]}
        if all(isinstance(v, list) for v in data.values()):
            for step_key, step_rows in data.items():
                for r in step_rows:
                    if isinstance(r, dict) and "rps" in r:
                        label = f"{r.get('command','?')}@{step_key}"
                        _add(label, r.get("rps"), r.get("p99_ms"))
            return rows

    return rows


# ---------------------------------------------------------------------------
# Comparison
# ---------------------------------------------------------------------------

def compare(label_a: str, label_b: str) -> list[dict]:
    """
    Load two archives and compute per-TC, per-command deltas.
    Returns rows with rps/p99 before/after and delta %.
    """
    data_a = _load_archive(label_a)
    data_b = _load_archive(label_b)
    all_tcs = sorted(set(data_a) | set(data_b))
    rows = []

    for tc_num in all_tcs:
        metrics_a = _extract_metrics(data_a[tc_num]) if tc_num in data_a else []
        metrics_b = _extract_metrics(data_b[tc_num]) if tc_num in data_b else []
        by_cmd_a = {r["command"]: r for r in metrics_a}
        by_cmd_b = {r["command"]: r for r in metrics_b}
        all_cmds = sorted(set(by_cmd_a) | set(by_cmd_b))

        for cmd in all_cmds:
            ra = by_cmd_a.get(cmd, {})
            rb = by_cmd_b.get(cmd, {})
            rps_a = ra.get("rps") or 0
            rps_b = rb.get("rps") or 0
            p99_a = ra.get("p99_ms")
            p99_b = rb.get("p99_ms")

            rps_delta = round((rps_b - rps_a) / rps_a * 100, 1) if rps_a else None
            p99_delta = round((p99_b - p99_a) / p99_a * 100, 1) if p99_a and p99_b else None

            regression = ""
            if p99_delta is not None and p99_delta > 20:
                regression = f"p99 +{p99_delta}%"
            if rps_delta is not None and rps_delta < -10:
                regression += ("  " if regression else "") + f"rps {rps_delta}%"
            regression = regression.strip()

            rows.append({
                "tc":           f"TC-{tc_num:02d}",
                "command":      cmd,
                "rps_a":        round(rps_a) if rps_a else "-",
                "rps_b":        round(rps_b) if rps_b else "-",
                "rps_delta_%":  f"{rps_delta:+.1f}%" if rps_delta is not None else "-",
                "p99_a_ms":     p99_a if p99_a is not None else "-",
                "p99_b_ms":     p99_b if p99_b is not None else "-",
                "p99_delta_%":  f"{p99_delta:+.1f}%" if p99_delta is not None else "-",
                "regression":   regression,
            })

    return rows


def detect_regressions(rows: list[dict]) -> list[str]:
    return [
        f"{r['tc']} {r['command']}: {r['regression']}"
        for r in rows if r.get("regression")
    ]


# ---------------------------------------------------------------------------
# Display
# ---------------------------------------------------------------------------

def print_comparison(rows: list[dict], label_a: str, label_b: str):
    if not rows:
        print("No comparable results found.")
        return

    # Rename columns to include label names for clarity
    renamed = []
    for r in rows:
        renamed.append({
            "TC":             r["tc"],
            "Command":        r["command"],
            f"RPS ({label_a})":  r["rps_a"],
            f"RPS ({label_b})":  r["rps_b"],
            "RPS delta":      r["rps_delta_%"],
            f"p99 ms ({label_a})": r["p99_a_ms"],
            f"p99 ms ({label_b})": r["p99_b_ms"],
            "p99 delta":      r["p99_delta_%"],
            "Regression":     r["regression"],
        })

    try:
        from rich.table import Table
        from rich.console import Console
        from rich.style import Style

        t = Table(title=f"[bold]{label_a}[/]  vs  [bold]{label_b}[/]", show_lines=True)
        for col in renamed[0]:
            t.add_column(col, no_wrap=True)
        for row in renamed:
            style = Style(color="red", bold=True) if row["Regression"] else None
            t.add_row(*[str(v) for v in row.values()], style=style)
        Console().print(t)
    except ImportError:
        cols = list(renamed[0].keys())
        print(" | ".join(f"{c:22}" for c in cols))
        print("-" * (24 * len(cols)))
        for row in renamed:
            print(" | ".join(f"{str(v):22}" for v in row.values()))

    regressions = detect_regressions(rows)
    if regressions:
        print(f"\n[!] REGRESSIONS DETECTED ({len(regressions)}):")
        for r in regressions:
            print(f"    - {r}")
    else:
        print("\nNo regressions detected.")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    args = sys.argv[1:]

    if not args or "--list" in args:
        archives = list_archives()
        if archives:
            print("Available archives:")
            for a in archives:
                files = list((RESULTS_DIR / a).glob("TC-*.json"))
                tc_count = len([f for f in files
                                 if "_exec" not in f.name and "_prom_" not in f.name])
                print(f"  {a:<30} ({tc_count} TCs)")
        else:
            print("No archives yet. Run with:  python run_all.py --save-as <label>")
        sys.exit(0)

    if len(args) != 2:
        print("Usage: python -m analysis.compare <label_a> <label_b>")
        print("       python -m analysis.compare --list")
        sys.exit(1)

    label_a, label_b = args
    try:
        rows = compare(label_a, label_b)
        print_comparison(rows, label_a, label_b)
    except FileNotFoundError as e:
        print(f"Error: {e}")
        sys.exit(1)
