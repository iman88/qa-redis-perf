"""
Self-contained HTML report for one run folder.

The page layout and styles are in analysis/templates/. Everything about a test case (description,
parameters, thresholds, checks, how its results are shown) comes from its module in benchmark/cases/,
so this file only turns that into HTML.
"""

from __future__ import annotations

import base64
import html
import time
from pathlib import Path
from string import Template
from typing import Any

from benchmark.case import NO_THRESHOLDS, Block, KeyValues, Link, Note, PerfCase, Table, bench_table, format_params
from benchmark.results import load_exec, load_prometheus, load_result

TEMPLATES = Path(__file__).parent / "templates"


def _e(value: Any) -> str:
    return html.escape(str(value))


def _fmt(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:,.3f}" if value < 100 else f"{value:,.0f}"
    return str(value)


def _cell(value: Any, tag: str = "td") -> str:
    if isinstance(value, tuple):
        text, css = value
        return f"<{tag} class='{_e(css)}'>{_e(_fmt(text))}</{tag}>" if css else f"<{tag}>{_e(_fmt(text))}</{tag}>"
    return f"<{tag}>{_e(_fmt(value))}</{tag}>"


# ---------------------------------------------------------------------------
# Result blocks
# ---------------------------------------------------------------------------


def render_block(block: Block) -> str:
    if isinstance(block, Link):
        return f'<p class="tc-link"><a href="{_e(block.href)}" target="_blank" rel="noopener">{_e(block.text)}</a></p>'
    if isinstance(block, Note):
        css = f" class='{_e(block.css_class)}'" if block.css_class else ""
        return f"<p{css}>{_e(block.text)}</p>"
    if isinstance(block, KeyValues):
        rows = "".join(f"<tr><th>{_e(label)}</th>{_cell(value)}</tr>" for label, value in block.items)
        return f"<table><tbody>{rows}</tbody></table>"
    if isinstance(block, Table):
        if not block.rows:
            return ""
        head = "".join(f"<th>{_e(h)}</th>" for h in block.headers)
        body = "".join("<tr>" + "".join(_cell(v) for v in row) + "</tr>" for row in block.rows)
        return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"
    raise TypeError(f"unknown block {block!r}")


def default_blocks(data: Any) -> list[Block]:
    """Results view for TCs without their own results_table(): benchmark rows, step sweeps, or key/values."""
    if isinstance(data, list):
        return [bench_table(data)]
    if not isinstance(data, dict):
        return []
    if data and all(isinstance(v, list) for v in data.values()):
        rows = [
            [step, r.get("command", ""), f"{r.get('rps', 0):,.0f}", r.get("p95_ms"), r.get("p99_ms")]
            for step, step_rows in data.items()
            for r in step_rows
            if isinstance(r, dict) and "rps" in r
        ]
        return [Table(["Step", "Command", "RPS", "p95 ms", "p99 ms"], rows)]
    blocks: list[Block] = [
        KeyValues([(k, v) for k, v in data.items() if not isinstance(v, (dict, list)) and not k.startswith("raw_")])
    ]
    for key in ("results", "benchmark_results", "traffic_results"):
        if isinstance(data.get(key), list):
            blocks.append(bench_table(data[key]))
    return blocks


def default_key_metric(data: Any) -> str:
    rows = data if isinstance(data, list) else None
    if rows:
        r = next((x for x in rows if isinstance(x, dict) and x.get("command") == "GET"), rows[0])
        if isinstance(r, dict) and "rps" in r:
            return f"{r['rps']:,.0f} req/s | p99 {_fmt(r.get('p99_ms'))} ms"
    if isinstance(data, dict) and "ops_per_sec" in data:
        return f"{data['ops_per_sec']:,.0f} ops/s | p99 {_fmt(data.get('p99_ms'))} ms"
    return "-"


# ---------------------------------------------------------------------------
# Card sections
# ---------------------------------------------------------------------------


def checks_html(checks: list[dict]) -> str:
    if not checks:
        return ""
    rows = ""
    for c in checks:
        ok = c["passed"]
        rows += (
            f"<tr><td class='{'assert-ok' if ok else 'assert-fail'}'>{'&#10003;' if ok else '&#10007;'}</td>"
            f"<td>{_e(c['label'])}</td><td class='assert-thresh'>{_e(c['threshold'])}</td>"
            f"<td class='{'' if ok else 'assert-actual-fail'}'>{_e(c['actual'])}</td></tr>"
        )
    return (
        '<p class="block-lbl">Assertions</p><table class="assert-tbl"><thead><tr>'
        "<th></th><th>Check</th><th>Threshold</th><th>Actual</th></tr></thead>"
        f"<tbody>{rows}</tbody></table>"
    )


def _prom_value(value: float | None, unit: str) -> str:
    if value is None:
        return "-"
    if unit == "bytes":
        return f"{value / 1024 / 1024:.2f} MB"
    if unit == "bool":
        return "yes" if value else "no"
    if abs(value) >= 1_000_000:
        return f"{value / 1_000_000:.2f}M"
    if abs(value) >= 1_000:
        return f"{value:,.1f}"
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.4f}"


def prometheus_html(rows: list[dict]) -> str:
    body = ""
    for r in rows:
        before, after, delta = r.get("before"), r.get("after"), r.get("delta")
        if before is None and after is None:
            continue
        css, text = "", _prom_value(delta, r["unit"])
        if delta:
            css = "val-pass" if delta < 0 else "val-warn"
            text = f"+{text}" if delta > 0 else text
        body += (
            f"<tr><td>{_e(r['label'])}</td><td>{_prom_value(before, r['unit'])}</td>"
            f"<td>{_prom_value(after, r['unit'])}</td><td class='{css}'>{_e(text)}</td></tr>"
        )
    if not body:
        return ""
    return (
        '<div class="prom-section"><p class="block-lbl">Server Metrics (Prometheus)</p>'
        '<table class="prom-tbl"><thead><tr><th>Metric</th><th>Before</th><th>After</th><th>Delta</th></tr></thead>'
        f"<tbody>{body}</tbody></table></div>"
    )


def executed_html(entries: list[dict]) -> str:
    if not entries:
        return ""
    items = "".join(
        f'<div class="exec-entry"><div class="exec-block"><div class="exec-step">{_e(x.get("step", ""))}</div>'
        f'<code class="exec-cmd">{_e(x.get("command", ""))}</code></div>'
        f'<details class="exec-raw"><summary>Show raw output</summary>'
        f'<pre class="exec-pre">{_e(x.get("output", ""))}</pre></details></div>'
        for x in entries
    )
    return f'<details class="exec-outer"><summary>Executed Commands ({len(entries)})</summary>{items}</details>'


def charts_html(run_dir: Path, code: str) -> str:
    out = ""
    for png in sorted(run_dir.glob(f"{code}_*.png")):
        b64 = base64.b64encode(png.read_bytes()).decode()
        out += f'<div class="chart-wrap"><img class="chart-img" alt="{_e(png.stem)}" src="data:image/png;base64,{b64}"/></div>'
    return out


def _badge(status: str) -> str:
    css = {"PASS": "badge-pass", "FAIL": "badge-fail", "SKIP": "badge-skip"}.get(status, "")
    return f'<span class="badge-sm {css}">{_e(status)}</span>'


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


def fail_reason(status: str, checks: list[dict], error: str | None) -> str:
    """Why a TC failed, for the collapsed row: the run error, or the first failing check."""
    if status != "FAIL":
        return ""
    if error:
        return f"error: {error}"
    failing = [c for c in checks if not c["passed"]]
    if failing:
        c = failing[0]
        more = f" (+{len(failing) - 1} more)" if len(failing) > 1 else ""
        return f"{c['label']}: {c['actual']}, expected {c['threshold']}{more}"
    return "failed: see the console output"


def tc_card(case: PerfCase, status: str, run_dir: Path, error: str | None = None) -> str:
    data = load_result(run_dir, case.code)
    if data is None:
        results = '<p class="tc-no-data">No results data.</p>'
        checks, metric = [], ""
    else:
        blocks = case.results_table(data) or default_blocks(data)
        results = "".join(render_block(b) for b in blocks) or '<p class="tc-no-data">No results data.</p>'
        checks = case.check(data)
        metric = case.key_metric(data) or default_key_metric(data)
    card = Template((TEMPLATES / "tc_card.html").read_text(encoding="utf-8"))
    return card.substitute(
        status=_e(status),
        code=case.code,
        badge=_badge(status),
        name=_e(case.name),
        type=_e(case.type),
        fail_reason=_e(fail_reason(status, checks, error)),
        metric=_e(metric),
        category=_e(case.category),
        description=_e(case.description),
        expected=_e(case.expected),
        command=_e(case.command),
        params=_e(format_params(case.params)),
        thresholds=_e(format_params(case.thresholds) or NO_THRESHOLDS),
        results=results,
        checks=checks_html(checks),
        prometheus=prometheus_html(load_prometheus(run_dir, case.code)),
        charts=charts_html(run_dir, case.code),
        stakeholder=_e(case.stakeholder),
        executed=executed_html(load_exec(run_dir, case.code)),
    )


def generate_html_report(run_dir: Path, cases: dict[int, PerfCase], run_info: dict) -> Path:
    """Write report.html into the run folder.

    run_info: id, start, end, statuses {"1": "PASS", ...} and optional errors {"7": "message"}.
    """
    statuses = {int(k): v for k, v in run_info.get("statuses", {}).items()}
    errors = {int(k): v for k, v in run_info.get("errors", {}).items()}
    counts = {s: sum(1 for v in statuses.values() if v == s) for s in ("PASS", "FAIL", "SKIP")}
    start, end = run_info.get("start", 0), run_info.get("end", 0)
    minutes, seconds = divmod(int(end - start), 60)
    cards = "".join(tc_card(cases[n], statuses[n], run_dir, errors.get(n)) for n in sorted(statuses) if n in cases)

    page = Template((TEMPLATES / "report.html").read_text(encoding="utf-8")).substitute(
        run_id=_e(run_info.get("id", run_dir.name)),
        run_date=_e(time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(start)) if start else "unknown"),
        duration=f"{minutes}m {seconds}s" if start and end else "unknown",
        n_total=len(statuses),
        n_pass=counts["PASS"],
        n_fail=counts["FAIL"],
        n_skip=counts["SKIP"],
        tc_cards=cards,
    )
    out = run_dir / "report.html"
    out.write_text(page, encoding="utf-8")
    print(f"HTML report -> {out}")
    return out
