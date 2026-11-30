"""
Run folders. Every execution of run_all.py writes into its own folder, so a report never mixes
results from different runs:

    results/<run-id>/              run-id = timestamp (20261201T101500) or the --save-as label
        run.json                   run metadata: id, start, end, status per TC
        TC-01_baseline.json        result data returned by run()
        TC-01_baseline_exec.json   every command executed + raw output
        TC-01_prom.json            Prometheus before/after delta
        TC-02_chart.png            chart, for TCs that define chart()
        summary.csv, report.html

Loading also accepts the older flat layout (TC-01_baseline_<timestamp>.json), so archives made
before run folders existed can still be compared.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from benchmark.runner import pop_run_log

RUN_FILE = "run.json"
_current_run: Path | None = None


def set_current_run(path: Path) -> None:
    """The run folder TCs write extra artefacts into (e.g. Locust's HTML report). Set by run_all.py."""
    global _current_run
    _current_run = path


def current_run() -> Path:
    """The current run folder; a fresh temporary folder when a TC runs outside run_all.py."""
    global _current_run
    if _current_run is None:
        import tempfile

        _current_run = Path(tempfile.mkdtemp(prefix="redis-perf-"))
    return _current_run


def results_root() -> Path:
    return Path(os.getenv("RESULTS_DIR", "results"))


def new_run(label: str | None = None) -> Path:
    """Create the folder for a new run. A label must not exist yet; a timestamp never does."""
    run_id = label.strip().replace(" ", "_") if label else time.strftime("%Y%m%dT%H%M%S")
    path = results_root() / run_id
    if path.exists():
        raise FileExistsError(f"results/{run_id}/ already exists; choose another --save-as label")
    path.mkdir(parents=True)
    return path


def list_runs() -> list[Path]:
    """Every run folder, oldest first."""
    root = results_root()
    if not root.exists():
        return []
    return sorted((d for d in root.iterdir() if d.is_dir()), key=lambda d: d.stat().st_mtime)


def latest_run() -> Path | None:
    """The run that started last (start time in run.json; folder age only breaks ties)."""
    runs = [d for d in list_runs() if (d / RUN_FILE).exists()]
    return max(runs, key=lambda d: (read_run_info(d).get("start") or 0, d.stat().st_mtime_ns), default=None)


def write_run_info(run_dir: Path, info: dict) -> None:
    (run_dir / RUN_FILE).write_text(json.dumps(info, indent=2), encoding="utf-8")


def read_run_info(run_dir: Path) -> dict:
    path = run_dir / RUN_FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")


def save_result(run_dir: Path, code: str, slug: str, data: Any) -> Path:
    """Save a TC's result data plus the execution log collected by the runner since the last save."""
    out = run_dir / f"{code}_{slug}.json"
    _write_json(out, data)
    exec_log = pop_run_log()
    if exec_log:
        _write_json(run_dir / f"{code}_{slug}_exec.json", exec_log)
    print(f"  Saved -> {out}")
    return out


def save_prometheus(run_dir: Path, code: str, rows: list[dict]) -> None:
    _write_json(run_dir / f"{code}_prom.json", rows)


def _is_sidecar(name: str) -> bool:
    """TC-01_baseline_exec.json, TC-01_prom.json, and the older TC-01_prom_<timestamp>.json."""
    stem = name.removesuffix(".json")
    parts = stem.split("_")
    return stem.endswith("_exec") or (len(parts) > 1 and parts[1] == "prom")


def _tc_files(run_dir: Path, code: str) -> list[Path]:
    return sorted(run_dir.glob(f"{code}_*.json"))


def load_result(run_dir: Path, code: str) -> Any | None:
    files = [f for f in _tc_files(run_dir, code) if not _is_sidecar(f.name)]
    return json.loads(files[-1].read_text(encoding="utf-8")) if files else None


def load_exec(run_dir: Path, code: str) -> list[dict]:
    files = [f for f in _tc_files(run_dir, code) if "_exec" in f.name]
    return json.loads(files[-1].read_text(encoding="utf-8")) if files else []


def load_prometheus(run_dir: Path, code: str) -> list[dict]:
    files = [f for f in _tc_files(run_dir, code) if "_prom" in f.name]
    return json.loads(files[-1].read_text(encoding="utf-8")) if files else []


def load_all_results(run_dir: Path) -> dict[int, Any]:
    """{tc_number: data} for every TC result in a run folder (either layout)."""
    out: dict[int, Any] = {}
    for f in sorted(run_dir.glob("TC-*.json")):
        if _is_sidecar(f.name):
            continue
        try:
            n = int(f.name.split("_")[0].removeprefix("TC-"))
        except ValueError:
            continue
        out[n] = json.loads(f.read_text(encoding="utf-8"))
    return out
