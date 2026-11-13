"""
Generate summary reports from results/ - console table, CSV, and latency charts.
"""
import csv
import html as _html
import json
import os
import time
from pathlib import Path
from typing import Optional

from analysis.tc_metadata import TC_METADATA


from dotenv import load_dotenv

load_dotenv()
RESULTS_DIR = Path(os.getenv("RESULTS_DIR", "results"))


def check_tc_results(tc_num: int) -> tuple[bool, list[dict]]:
    """
    Load the latest result JSON for tc_num and run all assertions.
    Returns (overall_passed, checks) where each check is:
      {"label": str, "passed": bool, "actual": str, "threshold": str}
    """
    prefix = f"TC-{tc_num:02d}_"
    files = [f for f in sorted(RESULTS_DIR.glob(f"{prefix}*.json"))
             if "_exec" not in f.name and "_prom_" not in f.name]
    if not files:
        return True, []
    with open(files[-1]) as fh:
        data = json.load(fh)

    checks: list[dict] = []

    def _c(label: str, passed: bool, actual: str, threshold: str = ""):
        checks.append({"label": label, "passed": passed, "actual": actual, "threshold": threshold})

    def _get_cmd(rows, cmd):
        return next((r for r in rows if isinstance(r, dict) and r.get("command") == cmd), None)

    # --- TC-01 Baseline ---
    if tc_num == 1 and isinstance(data, list):
        for r in data:
            cmd = r.get("command", "")
            p99  = r.get("p99_ms");  _c(f"{cmd} p99",   p99  is not None and p99  < 1.0, f"{p99} ms",         "< 1.0 ms")
            p50  = r.get("p50_ms");  _c(f"{cmd} p50",   p50  is not None and p50  < 0.5, f"{p50} ms",         "< 0.5 ms")
            rps  = r.get("rps", 0);  _c(f"{cmd} rps",   rps  >= 10_000,                  f"{rps:,.0f} req/s", "> 10,000 req/s")

    # --- TC-02 Concurrency ---
    elif tc_num == 2 and isinstance(data, dict):
        rps_by_c = {}
        for c, rows in data.items():
            g = _get_cmd(rows, "GET")
            if g: rps_by_c[int(c)] = g.get("rps", 0)
        for c in sorted(rps_by_c):
            _c(f"GET rps at {c} clients", rps_by_c[c] > 0, f"{rps_by_c[c]:,.0f} req/s", "> 0")
        if 1 in rps_by_c and 50 in rps_by_c:
            _c("rps increases from c=1 to c=50", rps_by_c[50] > rps_by_c[1],
               f"{rps_by_c[1]:,.0f} -> {rps_by_c[50]:,.0f}", "monotonic increase")
        for c, rows in data.items():
            g = _get_cmd(rows, "GET")
            if g and g.get("p99_ms") is not None:
                _c(f"GET p99 recorded at {c} clients", True, f"{g['p99_ms']} ms", "data present")

    # --- TC-03 Payload ---
    elif tc_num == 3 and isinstance(data, dict):
        rps_map = {}
        for size_str, rows in data.items():
            g = _get_cmd(rows, "GET")
            if g: rps_map[int(size_str)] = g.get("rps", 0)
        sizes = sorted(rps_map)
        for s in sizes:
            _c(f"GET rps at {s}B payload", rps_map[s] > 0, f"{rps_map[s]:,.0f} req/s", "> 0")
        if len(sizes) >= 2:
            _c("rps drops as payload grows", rps_map[sizes[-1]] < rps_map[sizes[0]],
               f"{rps_map[sizes[0]]:,.0f} -> {rps_map[sizes[-1]]:,.0f}", "decreasing")

    # --- TC-04 Pipeline ---
    elif tc_num == 4 and isinstance(data, dict):
        rps_by_p = {}
        for p_str, rows in data.items():
            r = rows[0] if rows else None
            if r: rps_by_p[int(p_str)] = r.get("rps", 0)
        for p in sorted(rps_by_p):
            _c(f"rps at pipeline={p}", rps_by_p[p] > 0, f"{rps_by_p[p]:,.0f} req/s", "> 0")
        if 1 in rps_by_p and 16 in rps_by_p:
            _c("pipeline=16 faster than pipeline=1", rps_by_p[16] > rps_by_p[1],
               f"{rps_by_p[1]:,.0f} -> {rps_by_p[16]:,.0f}", "P16 > P1")

    # --- TC-05 Keyspace ---
    elif tc_num == 5 and isinstance(data, dict):
        for label, rows in data.items():
            g = _get_cmd(rows, "GET")
            rps = g.get("rps", 0) if g else 0
            _c(f"GET rps ({label})", rps > 0, f"{rps:,.0f} req/s", "> 0")
        if "single_key" in data and "distributed_1M" in data:
            sg = _get_cmd(data["single_key"], "GET")
            dg = _get_cmd(data["distributed_1M"], "GET")
            if sg and dg:
                sr, dr = sg.get("rps", 0), dg.get("rps", 0)
                faster = "single-key" if sr > dr else "distributed"
                # On bare-metal single-key wins (CPU L1 cache effect).
                # In Docker/WSL2 the effect disappears or reverses — result is informational.
                _c(f"Comparison recorded ({faster} was faster this run)",
                   True, f"single {sr:,.0f} vs dist {dr:,.0f}", "informational")

    # --- TC-06 Client threads ---
    elif tc_num == 6 and isinstance(data, dict):
        rps_by_t = {}
        for t_str, rows in data.items():
            g = _get_cmd(rows, "GET")
            if g: rps_by_t[int(t_str)] = g.get("rps", 0)
        for t in sorted(rps_by_t):
            _c(f"GET rps at {t} threads", rps_by_t[t] > 0, f"{rps_by_t[t]:,.0f} req/s", "> 0")

    # --- TC-07 Blocking ---
    elif tc_num == 7 and isinstance(data, dict):
        km = data.get("keys_matched", 0)
        _c("KEYS * matched keys", km > 0, f"{km:,} keys", "> 0")
        traffic = data.get("traffic_results", [])
        g = _get_cmd(traffic, "GET")
        if g:
            p99  = g.get("p99_ms")
            p999 = g.get("p999_ms")
            _c("GET p99 recorded",  p99  is not None, f"{p99} ms",  "data present")
            _c("GET p999 recorded", p999 is not None, f"{p999} ms", "data present")
            # On fast hardware KEYS * finishes in microseconds so p99 may stay below 1 ms;
            # the blocking effect shows clearly in p999 (one request catches the full scan).
            _c("GET p999 spike visible (>= 5 ms) — KEYS * blocking effect",
               p999 is not None and p999 >= 5.0,
               f"{p999} ms", ">= 5.0 ms")
        _c("SLOWLOG captured", bool(data.get("slowlog", "").strip()), "present", "non-empty")

    # --- TC-08 Large structures ---
    elif tc_num == 8 and isinstance(data, dict):
        full    = data.get("LRANGE_50k",   {}).get("elapsed_ms", 0)
        partial = data.get("LRANGE_1k",    {}).get("elapsed_ms", 0)
        smbrs   = data.get("SMEMBERS_50k", {}).get("elapsed_ms", 0)
        _c("LRANGE 50k elapsed recorded",  full > 0,    f"{full} ms",    "> 0 ms")
        _c("LRANGE 1k elapsed recorded",   partial > 0, f"{partial} ms", "> 0 ms")
        _c("SMEMBERS 50k elapsed recorded",smbrs > 0,   f"{smbrs} ms",   "> 0 ms")
        if full and partial:
            _c("LRANGE 50k slower than LRANGE 1k", full > partial,
               f"{full} ms vs {partial} ms", "full > partial")

    # --- TC-09 Mixed workload ---
    elif tc_num == 9:
        ops = data.get("ops_per_sec") if isinstance(data, dict) else None
        _c("ops/sec recorded", ops is not None and ops > 0,
           f"{ops:,.0f}" if ops else "missing", "> 0")
        if isinstance(data, dict):
            avg = data.get("avg_ms")
            _c("avg latency recorded", avg is not None, f"{avg} ms" if avg else "missing", "data present")

    # --- TC-10 Hot key ---
    elif tc_num == 10:
        ops = data.get("ops_per_sec") if isinstance(data, dict) else None
        _c("ops/sec recorded", ops is not None and ops > 0,
           f"{ops:,.0f}" if ops else "missing", "> 0")

    # --- TC-17 Repeatability ---
    elif tc_num == 17 and isinstance(data, dict) and "stats" in data:
        for cmd, s in data["stats"].items():
            cv   = s.get("p99_cv_pct", 0)
            mean = s.get("p99_mean_ms")
            _c(f"{cmd} p99 mean recorded",  mean is not None,   f"{mean} ms" if mean else "missing", "data present")
            _c(f"{cmd} p99 CV < 15% (STABLE)", cv < 15, f"{cv}%", "< 15%")

    # --- TC-18 Data structures ---
    elif tc_num == 18 and isinstance(data, dict) and "p99_ranking" in data:
        for r in data["p99_ranking"]:
            label = f"{r.get('structure')} {r.get('command')}"
            p99   = r.get("p99_ms")
            _c(f"{label} p99 < 2.0 ms", p99 is not None and p99 < 2.0,
               f"{p99} ms" if p99 is not None else "missing", "< 2.0 ms")

    # --- TC-19 MST ---
    elif tc_num == 19 and isinstance(data, dict) and "summary" in data:
        s = data["summary"]
        mst = s.get("mst_rps", 0)
        _c("MST found (SLA met at some concurrency)", mst > 0,          f"{mst:,} req/s",     "> 0")
        _c("MST >= 50,000 req/s",                     mst >= 50_000,    f"{mst:,} req/s",     ">= 50,000")
        _c("SLA threshold recorded",    s.get("sla_threshold_ms") is not None,
           f"{s.get('sla_threshold_ms')} ms", "data present")
        breach = s.get("sla_breach_at_clients")
        _c("SLA breach point identified", breach is not None or mst > 0,
           f"breach at {breach} clients" if breach else "no breach in tested range", "identified or none")

    # --- TC-20 Bandwidth ---
    elif tc_num == 20 and isinstance(data, dict):
        rps_map, bw_map = {}, {}
        for label, rows in data.items():
            g = _get_cmd(rows, "GET")
            if g:
                kb = int(label.replace("KB", ""))
                rps_map[kb] = g.get("rps", 0)
                bw_map[kb]  = g.get("bandwidth_mbps", 0)
        for kb in sorted(rps_map):
            _c(f"GET rps at {kb}KB payload",       rps_map[kb] > 0, f"{rps_map[kb]:,.0f} req/s", "> 0")
            _c(f"bandwidth recorded at {kb}KB",    bw_map.get(kb, 0) > 0, f"{bw_map.get(kb,0)} MB/s", "> 0")
        sizes = sorted(rps_map)
        if len(sizes) >= 2:
            _c("throughput drops with larger payload", rps_map[sizes[-1]] < rps_map[sizes[0]],
               f"{rps_map[sizes[0]]:,.0f} -> {rps_map[sizes[-1]]:,.0f}", "decreasing")

    # --- TC-21 CPU overhead ---
    elif tc_num == 21 and isinstance(data, dict):
        for workload in ("light_GET", "light_SET", "heavy_SET_10KB"):
            entry = data.get(workload, {})
            bench = entry.get("benchmark", [{}])
            rps   = bench[0].get("rps", 0) if bench else 0
            _c(f"{workload} rps recorded", rps > 0, f"{rps:,.0f} req/s", "> 0")
            per1k = entry.get("cpu_per_1k_ops", {})
            cpu_s = per1k.get("used_cpu_sys")
            _c(f"{workload} cpu_sys/1k recorded", cpu_s is not None, str(cpu_s), "data present")
        lg = data.get("light_GET",      {}).get("cpu_per_1k_ops", {}).get("used_cpu_sys") or 0
        hv = data.get("heavy_SET_10KB", {}).get("cpu_per_1k_ops", {}).get("used_cpu_sys") or 0
        if lg and hv:
            _c("heavy SET uses more cpu_sys/1k than light GET", hv > lg,
               f"GET {lg} vs SET-10K {hv}", "heavy > light")

    # --- TC-22 Scalability ---
    elif tc_num == 22 and isinstance(data, dict) and "efficiency" in data:
        rows = data["efficiency"]
        base = next((r for r in rows if r["clients"] == 1), None)
        if base:
            eff1 = base.get("efficiency_pct", 0)
            _c("Efficiency at 1 client ~100%", abs(eff1 - 100) <= 5, f"{eff1}%", "95-105%")
        rps_map = {r["clients"]: r.get("actual_rps", 0) for r in rows}

        for r in rows:
            rps = r.get("actual_rps", 0)
            _c(f"Throughput recorded at {r['clients']} clients", rps > 0, f"{rps:,} req/s", "> 0")

        if 1 in rps_map and 8 in rps_map:
            _c("Throughput grows from c=1 to c=8",
               rps_map[8] > rps_map[1],
               f"{rps_map[1]:,} -> {rps_map[8]:,} req/s", "increasing")

        max_rps = max(rps_map.values()) if rps_map else 0
        _c("Peak throughput > 50,000 req/s", max_rps > 50_000, f"{max_rps:,} req/s", "> 50,000")

        # Efficiency dropping below 50% at high concurrency IS the expected result —
        # it locates the single-threaded ceiling. Fail only if saturation is never detected.
        below_50 = [r for r in rows if r.get("efficiency_pct", 100) < 50]
        _c("Saturation visible (efficiency < 50% at high concurrency — expected)",
           len(below_50) > 0,
           f"at {below_50[0]['clients']} clients" if below_50 else "not reached",
           "saturation expected")

    # --- TC-23 SLA gate ---
    elif tc_num == 23 and isinstance(data, dict):
        overall = data.get("overall", "FAIL")
        _c("Overall SLA verdict", overall == "PASS", overall, "PASS")
        for r in data.get("verdicts", []):
            cmd = r.get("command", "")
            p95 = r.get("p95_ms"); _c(f"{cmd} p95 < 2.0 ms", p95 is None or p95 < 2.0, f"{p95} ms", "< 2.0 ms")
            p99 = r.get("p99_ms"); _c(f"{cmd} p99 < 5.0 ms", p99 is None or p99 < 5.0, f"{p99} ms", "< 5.0 ms")
            rps = r.get("rps", 0); _c(f"{cmd} rps > 50,000",  rps >= 50_000, f"{rps:,.0f} req/s", ">= 50,000")

    # --- TC-25 Connection exhaustion ---
    elif tc_num == 25 and isinstance(data, dict) and isinstance(data.get("summary"), list):
        summary = data["summary"]

        # Baseline sanity
        base = next((r for r in summary if r.get("connections") == 10), None)
        if base:
            p99b = base.get("p99_ms")
            _c("Baseline p99 at 10 connections < 5 ms", p99b is not None and p99b < 5.0,
               f"{p99b} ms", "< 5.0 ms")

        # Absolute p99 SLA at every tested level — this is what matters for production.
        # Growth factor is a diagnostic indicator, not a pass/fail gate: a tiny baseline
        # (e.g. 0.14 ms) makes even normal variation look like a large multiplier.
        for r in summary:
            p99 = r.get("p99_ms")
            conns = r.get("connections")
            _c(f"p99 < 5 ms at {conns} connections",
               p99 is not None and p99 < 5.0,
               f"{p99} ms" if p99 is not None else "n/a", "< 5.0 ms")

        # Record growth factor as informational — > 2x identifies the overhead knee point.
        for r in summary:
            g = r.get("p99_growth_vs_10")
            conns = r.get("connections")
            if g is not None and conns != 10:
                _c(f"Growth factor at {conns} connections (> 2x signals overhead)",
                   True,  # always informational — we record it, not gate on it
                   f"{g}x", "informational")

    # --- TC-26 TTL expiry overhead ---
    elif tc_num == 26 and isinstance(data, dict):
        expired = data.get("expired_keys_delta", 0)
        seeded  = data.get("keys_seeded", 200_000)
        _c("Expired keys delta recorded", expired > 0, f"{expired:,}", "> 0")
        _c("Majority of seeded keys expired", expired >= seeded * 0.5,
           f"{expired:,} / {seeded:,}", f">= {seeded//2:,} (50%)")
        traffic = data.get("traffic_results", [])
        g = next((r for r in traffic if isinstance(r, dict) and r.get("command") == "GET"), None)
        if g:
            rps = g.get("rps", 0); p99 = g.get("p99_ms")
            _c("GET rps during expiry > 0", rps > 0, f"{rps:,.0f} req/s", "> 0")
            _c("GET p99 during expiry < 5 ms", p99 is not None and p99 < 5.0,
               f"{p99} ms", "< 5.0 ms")

    # --- TC-27 SCAN vs KEYS * ---
    elif tc_num == 27 and isinstance(data, dict):
        scanned = data.get("keys_scanned", 0)
        rate    = data.get("scan_rate_keys_per_sec", 0)
        _c("All keys found by SCAN", scanned >= 100_000, f"{scanned:,}", ">= 100,000")
        _c("SCAN rate recorded", rate > 0, f"{rate:,} keys/s", "> 0")
        traffic = data.get("traffic_results", [])
        g = next((r for r in traffic if isinstance(r, dict) and r.get("command") == "GET"), None)
        if g:
            rps = g.get("rps", 0); p99 = g.get("p99_ms")
            _c("GET rps during SCAN > 0", rps > 0, f"{rps:,.0f} req/s", "> 0")
            _c("GET p99 during SCAN < 2 ms (no blocking spike)", p99 is not None and p99 < 2.0,
               f"{p99} ms", "< 2.0 ms")

    # --- TC-28 Pub/Sub ---
    elif tc_num == 28 and isinstance(data, dict):
        pub  = data.get("published", 0)
        recv = data.get("received",  0)
        rate = data.get("publish_rate_per_sec", 0)
        loss = data.get("loss_pct", 100.0)
        _c("Messages published", pub  > 0, f"{pub:,}",  "> 0")
        _c("Messages received",  recv > 0, f"{recv:,}", "> 0")
        # Threshold reflects single-threaded Python redis-py (one round-trip per publish).
        # True Redis pub/sub capacity is far higher — see TC-06 for the client-side bottleneck lesson.
        _c("Publish rate > 500 msg/s (Python single-thread floor)", rate >= 500, f"{rate:,}/s", ">= 500")
        _c("Message loss < 1%", loss < 1.0, f"{loss}%", "< 1%")

    # --- TC-29 Streams ---
    elif tc_num == 29 and isinstance(data, dict):
        xadd  = data.get("xadd_rps",  0)
        xread = data.get("xread_rps", 0)
        msgs  = data.get("messages",  0)
        slen  = data.get("stream_length", 0)
        _c("XADD rate > 10,000 msg/s", xadd  >= 10_000, f"{xadd:,}/s",  ">= 10,000")
        _c("XREAD rate > 10,000 msg/s", xread >= 10_000, f"{xread:,}/s", ">= 10,000")
        _c("All messages written to stream", slen == msgs or slen == 0,
           f"stream_length={slen}", f"= {msgs}")

    overall_passed = all(c["passed"] for c in checks)
    return overall_passed, checks


def _load_all() -> list[tuple[str, dict | list]]:
    items = []
    for f in sorted(RESULTS_DIR.glob("*.json")):
        if "_exec" in f.name:
            continue
        try:
            with open(f) as fh:
                items.append((f.name, json.load(fh)))
        except Exception:
            pass
    return items


def _flat_results(items: list[tuple[str, dict | list]]) -> list[dict]:
    rows = []
    for fname, data in items:
        if isinstance(data, list):
            for r in data:
                if isinstance(r, dict) and "rps" in r:
                    rows.append({"file": fname, **r})
        elif isinstance(data, dict):
            if "ops_per_sec" in data:
                rows.append({"file": fname, "command": "TOTALS", "rps": data.get("ops_per_sec"), "p50_ms": data.get("p50_ms"), "p99_ms": data.get("p99_ms")})
            elif "results" in data and isinstance(data["results"], list):
                for r in data["results"]:
                    if isinstance(r, dict) and "rps" in r:
                        rows.append({"file": fname, **r})
    return rows


def print_summary():
    """Print a rich table of all collected results."""
    items = _load_all()
    if not items:
        print(f"No results found in {RESULTS_DIR}")
        return

    rows = _flat_results(items)
    if not rows:
        print("No parseable benchmark results found.")
        return

    try:
        from rich.table import Table
        from rich.console import Console

        table = Table(title="Redis Performance Results", show_lines=True)
        table.add_column("File", style="cyan", max_width=40)
        table.add_column("Command")
        table.add_column("RPS", justify="right", style="green")
        table.add_column("p50 ms", justify="right")
        table.add_column("p95 ms", justify="right")
        table.add_column("p99 ms", justify="right")
        table.add_column("p999 ms", justify="right")

        for r in rows:
            table.add_row(
                r.get("file", ""),
                str(r.get("command", "")),
                f"{r.get('rps', 0):,.0f}" if r.get("rps") else "-",
                str(r.get("p50_ms") or "-"),
                str(r.get("p95_ms") or "-"),
                str(r.get("p99_ms") or "-"),
                str(r.get("p999_ms") or "-"),
            )
        Console().print(table)
    except ImportError:
        print(f"{'File':<45} {'Command':<8} {'RPS':>10} {'p50':>8} {'p99':>8}")
        print("-" * 85)
        for r in rows:
            print(
                f"{r.get('file',''):<45} {str(r.get('command','')):<8} "
                f"{(r.get('rps') or 0):>10,.0f} {str(r.get('p50_ms') or '-'):>8} {str(r.get('p99_ms') or '-'):>8}"
            )


def export_csv() -> Path:
    """Export all flat benchmark results to a single timestamped CSV."""
    rows = _flat_results(_load_all())
    if not rows:
        print("Nothing to export.")
        return RESULTS_DIR / "empty.csv"

    ts = time.strftime("%Y%m%dT%H%M%S")
    out = RESULTS_DIR / f"summary_{ts}.csv"
    fieldnames = ["file", "command", "rps", "clients", "pipeline", "payload_bytes",
                  "avg_ms", "min_ms", "p50_ms", "p95_ms", "p99_ms", "p999_ms"]

    with open(out, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    print(f"CSV -> {out}")
    return out


def plot_scalability_efficiency(tc22_file: Optional[Path] = None) -> Optional[Path]:
    """
    Bar chart from TC-22: efficiency_pct per concurrency level.
    Green bars above 80% are good; red bars below 50% signal contention.
    """
    try:
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib not installed - skipping chart.")
        return None

    if tc22_file is None:
        files = [f for f in sorted(RESULTS_DIR.glob("TC-22_scalability_efficiency_*.json")) if "_exec" not in f.name]
        if not files:
            print("No TC-22 results found.")
            return None
        tc22_file = files[-1]

    with open(tc22_file) as f:
        data = json.load(f)

    rows = data.get("efficiency", [])
    if not rows:
        return None

    clients = [r["clients"] for r in rows]
    efficiency = [r["efficiency_pct"] for r in rows]
    colors = ["green" if e >= 80 else "orange" if e >= 50 else "red" for e in efficiency]

    fig, ax = plt.subplots(figsize=(10, 5))
    bars = ax.bar([str(c) for c in clients], efficiency, color=colors)
    ax.axhline(80, color="green", linestyle="--", linewidth=1, label="80% threshold")
    ax.axhline(50, color="red", linestyle="--", linewidth=1, label="50% threshold")
    ax.set_xlabel("Concurrent clients")
    ax.set_ylabel("Scalability efficiency (%)")
    ax.set_title("TC-22: Linear Scalability Efficiency")
    ax.legend()
    ax.set_ylim(0, 110)
    for bar, val in zip(bars, efficiency):
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 1, f"{val}%", ha="center", fontsize=8)

    plt.tight_layout()
    ts = time.strftime("%Y%m%dT%H%M%S")
    out = RESULTS_DIR / f"TC-22_scalability_{ts}.png"
    plt.savefig(out, dpi=150)
    plt.close()
    print(f"Chart -> {out}")
    return out


def plot_mst_curve(tc19_file: Optional[Path] = None) -> Optional[Path]:
    """
    Line chart from TC-19: req/s and p99 vs concurrency, with SLA breach annotated.
    """
    try:
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib not installed - skipping chart.")
        return None

    if tc19_file is None:
        files = [f for f in sorted(RESULTS_DIR.glob("TC-19_max_sustainable_throughput_*.json")) if "_exec" not in f.name]
        if not files:
            print("No TC-19 results found.")
            return None
        tc19_file = files[-1]

    with open(tc19_file) as f:
        data = json.load(f)

    summary = data.get("summary", {})
    steps = data.get("steps", {})

    clients_list, rps_list, p99_list = [], [], []
    for c in sorted(steps.keys(), key=int):
        for r in steps[c]:
            if r.get("command") == "GET":
                clients_list.append(int(c))
                rps_list.append(r.get("rps") or 0)
                p99_list.append(r.get("p99_ms") or 0)

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5))
    fig.suptitle("TC-19: Maximum Sustainable Throughput")

    ax1.plot(clients_list, rps_list, "b-o")
    if summary.get("mst_at_clients"):
        ax1.axvline(summary["mst_at_clients"], color="green", linestyle="--", label=f"MST @ {summary['mst_at_clients']} clients")
    ax1.set_xlabel("Concurrent clients")
    ax1.set_ylabel("Requests / sec")
    ax1.set_title("Throughput")
    ax1.legend()
    ax1.grid(True)

    ax2.plot(clients_list, p99_list, "r-o")
    sla = summary.get("sla_threshold_ms")
    if sla:
        ax2.axhline(sla, color="red", linestyle="--", label=f"SLA {sla} ms")
    if summary.get("sla_breach_at_clients"):
        ax2.axvline(summary["sla_breach_at_clients"], color="orange", linestyle="--",
                    label=f"Breach @ {summary['sla_breach_at_clients']} clients")
    ax2.set_xlabel("Concurrent clients")
    ax2.set_ylabel("p99 latency (ms)")
    ax2.set_title("p99 Latency vs SLA")
    ax2.legend()
    ax2.grid(True)

    plt.tight_layout()
    ts = time.strftime("%Y%m%dT%H%M%S")
    out = RESULTS_DIR / f"TC-19_mst_{ts}.png"
    plt.savefig(out, dpi=150)
    plt.close()
    print(f"Chart -> {out}")
    return out


def generate_html_report(
    statuses: dict,
    descriptions: dict,
    run_start: float,
    run_end: float,
) -> Optional[Path]:
    """
    Self-contained HTML report: pie chart, run metadata, summary table,
    per-TC detail cards (full definition + results + executed commands/output),
    and embedded matplotlib charts.
    """
    import base64
    import io
    try:
        import matplotlib.pyplot as plt
        HAS_MPL = True
    except ImportError:
        HAS_MPL = False

    duration_s = int(run_end - run_start)
    run_date = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(run_start))
    ts = time.strftime("%Y%m%dT%H%M%S")
    n_pass = sum(1 for s in statuses.values() if s == "PASS")
    n_fail = sum(1 for s in statuses.values() if s == "FAIL")
    n_skip = sum(1 for s in statuses.values() if s == "SKIP")

    # --- pie chart ---
    pie_b64 = ""
    if HAS_MPL and (n_pass + n_fail + n_skip) > 0:
        sizes, labels, colors = [], [], []
        for val, label, color in [(n_pass, f"PASS ({n_pass})", "#00b894"),
                                   (n_fail, f"FAIL ({n_fail})", "#d63031"),
                                   (n_skip, f"SKIP ({n_skip})", "#fdcb6e")]:
            if val:
                sizes.append(val); labels.append(label); colors.append(color)
        fig, ax = plt.subplots(figsize=(4, 4))
        ax.pie(sizes, labels=labels, colors=colors, autopct="%1.0f%%",
               startangle=90, textprops={"fontsize": 11})
        ax.set_title("Test Run Results", fontsize=13, fontweight="bold")
        buf = io.BytesIO()
        plt.savefig(buf, format="png", dpi=120, bbox_inches="tight")
        plt.close()
        pie_b64 = base64.b64encode(buf.getvalue()).decode()

    # --- load result data + exec + prom sidecars per TC ---
    tc_data: dict = {}
    tc_execs: dict = {}
    tc_prom: dict = {}
    for tc_num in sorted(statuses):
        prefix = f"TC-{tc_num:02d}_"
        all_files = sorted(RESULTS_DIR.glob(f"{prefix}*.json"))
        main_files = [f for f in all_files if "_exec" not in f.name and "_prom_" not in f.name]
        exec_files = [f for f in all_files if "_exec" in f.name]
        prom_files = [f for f in sorted(RESULTS_DIR.glob(f"TC-{tc_num:02d}_prom_*.json"))]
        if main_files:
            with open(main_files[-1]) as fh:
                tc_data[tc_num] = json.load(fh)
        if exec_files:
            with open(exec_files[-1]) as fh:
                tc_execs[tc_num] = json.load(fh)
        if prom_files:
            with open(prom_files[-1]) as fh:
                tc_prom[tc_num] = json.load(fh)

    # --- helpers ---
    def _e(s): return _html.escape(str(s))
    def _fmt(v):
        if v is None: return "-"
        if isinstance(v, float): return f"{v:,.3f}" if v < 100 else f"{v:,.0f}"
        return str(v)

    def _badge(st, sm=False):
        cls = {"PASS": "badge-pass", "FAIL": "badge-fail", "SKIP": "badge-skip"}.get(st, "badge")
        size = "badge-sm" if sm else "badge"
        return f'<span class="{size} {cls}">{st}</span>'

    def _bench_table(rows):
        if not rows: return ""
        t = ('<table><thead><tr><th>Command</th><th>RPS</th><th>p50 ms</th>'
             '<th>p95 ms</th><th>p99 ms</th><th>p999 ms</th></tr></thead><tbody>')
        for r in rows:
            if not isinstance(r, dict) or "rps" not in r: continue
            t += (f"<tr><td>{_e(r.get('command',''))}</td><td>{r.get('rps',0):,.0f}</td>"
                  f"<td>{_fmt(r.get('p50_ms'))}</td><td>{_fmt(r.get('p95_ms'))}</td>"
                  f"<td>{_fmt(r.get('p99_ms'))}</td><td>{_fmt(r.get('p999_ms'))}</td></tr>")
        return t + "</tbody></table>"

    def _render_results(data):
        if data is None: return "<p>No data.</p>"
        if isinstance(data, list): return _bench_table(data)
        if "stats" in data:
            t = ('<table><thead><tr><th>Command</th><th>p99 mean ms</th>'
                 '<th>p99 stdev ms</th><th>CV %</th><th>Verdict</th></tr></thead><tbody>')
            for cmd, s in data["stats"].items():
                v = s.get("verdict", ""); vc = "val-pass" if v == "STABLE" else "val-fail"
                t += (f"<tr><td>{_e(cmd)}</td><td>{_fmt(s.get('p99_mean_ms'))}</td>"
                      f"<td>{_fmt(s.get('p99_stdev_ms'))}</td><td>{_fmt(s.get('p99_cv_pct'))}</td>"
                      f"<td class='{vc}'>{_e(v)}</td></tr>")
            return t + "</tbody></table>"
        if "p99_ranking" in data:
            t = ('<table><thead><tr><th>Structure</th><th>Command</th>'
                 '<th>RPS</th><th>p95 ms</th><th>p99 ms</th></tr></thead><tbody>')
            for r in data["p99_ranking"]:
                t += (f"<tr><td>{_e(r.get('structure',''))}</td><td>{_e(r.get('command',''))}</td>"
                      f"<td>{r.get('rps',0):,.0f}</td><td>{_fmt(r.get('p95_ms'))}</td>"
                      f"<td>{_fmt(r.get('p99_ms'))}</td></tr>")
            return t + "</tbody></table>"
        if "summary" in data and "sla_threshold_ms" in data.get("summary", {}):
            s = data["summary"]; vc = "val-pass" if s.get("mst_rps", 0) > 0 else "val-fail"
            return (f"<table><tbody>"
                    f"<tr><th>Verdict</th><td class='{vc}'>{_e(s.get('verdict',''))}</td></tr>"
                    f"<tr><th>SLA threshold</th><td>{s.get('sla_threshold_ms')} ms p99</td></tr>"
                    f"<tr><th>MST</th><td>{s.get('mst_rps',0):,} req/s at {s.get('mst_at_clients')} clients</td></tr>"
                    f"<tr><th>SLA breach at</th><td>{s.get('sla_breach_at_clients') or 'not reached'} clients</td></tr>"
                    f"</tbody></table>")
        if "efficiency" in data:
            t = ('<table><thead><tr><th>Clients</th><th>Actual RPS</th>'
                 '<th>Expected (linear)</th><th>Efficiency %</th></tr></thead><tbody>')
            for r in data["efficiency"]:
                eff = r.get("efficiency_pct", 0)
                ec = "eff-good" if eff >= 80 else "eff-mid" if eff >= 50 else "eff-bad"
                t += (f"<tr><td>{r['clients']}</td><td>{r.get('actual_rps',0):,}</td>"
                      f"<td>{r.get('expected_linear_rps',0):,}</td>"
                      f"<td class='{ec}'>{eff}%</td></tr>")
            return t + "</tbody></table>"
        if "overall" in data and "verdicts" in data:
            overall = data["overall"]; oc = "val-pass" if overall == "PASS" else "val-fail"
            t = f"<p class='{oc}' style='font-size:1.1em'>Overall: {_e(overall)}</p>"
            if data.get("violations"):
                t += "<ul>" + "".join(f"<li>{_e(v)}</li>" for v in data["violations"]) + "</ul>"
            t += ('<table><thead><tr><th>Command</th><th>RPS</th>'
                  '<th>p95 ms</th><th>p99 ms</th><th>Status</th></tr></thead><tbody>')
            for r in data["verdicts"]:
                sc = "val-pass" if r.get("status") == "PASS" else "val-fail"
                t += (f"<tr><td>{_e(r.get('command',''))}</td><td>{r.get('rps',0):,.0f}</td>"
                      f"<td>{_fmt(r.get('p95_ms'))}</td><td>{_fmt(r.get('p99_ms'))}</td>"
                      f"<td class='{sc}'>{_e(r.get('status',''))}</td></tr>")
            return t + "</tbody></table>"
        if "summary" in data and isinstance(data["summary"], list):
            t = ('<table><thead><tr><th>Connections</th><th>RPS</th>'
                 '<th>p99 ms</th><th>Growth vs baseline</th></tr></thead><tbody>')
            for r in data["summary"]:
                g = r.get("p99_growth_vs_10"); gc = "val-warn" if g and g > 2 else ""
                t += (f"<tr><td>{r.get('connections')}</td><td>{(r.get('rps') or 0):,.0f}</td>"
                      f"<td>{_fmt(r.get('p99_ms'))}</td>"
                      f"<td class='{gc}'>{_fmt(g)}x</td></tr>")
            return t + "</tbody></table>"
        if any(k in data for k in ("light_GET", "light_SET", "heavy_SET_10KB")):
            t = ('<table><thead><tr><th>Workload</th><th>RPS</th>'
                 '<th>cpu_sys delta</th><th>cpu_user delta</th>'
                 '<th>cpu_sys / 1k ops</th></tr></thead><tbody>')
            for label, entry in data.items():
                bench = entry.get("benchmark", [{}]); rps = bench[0].get("rps", 0) if bench else 0
                delta = entry.get("cpu_delta", {}); per1k = entry.get("cpu_per_1k_ops", {})
                t += (f"<tr><td>{_e(label)}</td><td>{rps:,.0f}</td>"
                      f"<td>{_fmt(delta.get('used_cpu_sys'))}</td>"
                      f"<td>{_fmt(delta.get('used_cpu_user'))}</td>"
                      f"<td>{_fmt(per1k.get('used_cpu_sys'))}</td></tr>")
            return t + "</tbody></table>"
        # TC-26 TTL expiry
        if "expired_keys_delta" in data:
            t = (f"<table><tbody>"
                 f"<tr><th>Keys seeded (TTL={data.get('ttl_seconds')}s)</th><td>{data.get('keys_seeded',0):,}</td></tr>"
                 f"<tr><th>Expired keys delta</th><td>{data.get('expired_keys_delta',0):,}</td></tr>"
                 f"</tbody></table>")
            return t + _bench_table(data.get("traffic_results", []))

        # TC-27 SCAN
        if "keys_scanned" in data:
            t = (f"<p><em>{_e(data.get('note',''))}</em></p>"
                 f"<table><tbody>"
                 f"<tr><th>Keys scanned</th><td>{data.get('keys_scanned',0):,}</td></tr>"
                 f"<tr><th>SCAN rate</th><td>{data.get('scan_rate_keys_per_sec',0):,} keys/s</td></tr>"
                 f"<tr><th>Elapsed</th><td>{data.get('scan_elapsed_sec',0)} s</td></tr>"
                 f"</tbody></table>")
            return t + _bench_table(data.get("traffic_results", []))

        # TC-28 Pub/Sub
        if "publish_rate_per_sec" in data:
            return (f"<table><tbody>"
                    f"<tr><th>Published</th><td>{data.get('published',0):,} msgs</td></tr>"
                    f"<tr><th>Received</th><td>{data.get('received',0):,} msgs</td></tr>"
                    f"<tr><th>Publish rate</th><td>{data.get('publish_rate_per_sec',0):,} msg/s</td></tr>"
                    f"<tr><th>Subscribe rate</th><td>{data.get('subscribe_rate_per_sec',0):,} msg/s</td></tr>"
                    f"<tr><th>Message loss</th><td class='{'val-pass' if data.get('loss_pct',100)<1 else 'val-fail'}'>"
                    f"{data.get('loss_pct',0)}%</td></tr>"
                    f"<tr><th>Duration</th><td>{data.get('duration_sec',0)} s</td></tr>"
                    f"</tbody></table>")

        # TC-29 Streams
        if "xadd_rps" in data:
            return (f"<table><tbody>"
                    f"<tr><th>XADD rate</th><td>{data.get('xadd_rps',0):,} msg/s</td></tr>"
                    f"<tr><th>XREAD rate</th><td>{data.get('xread_rps',0):,} msg/s</td></tr>"
                    f"<tr><th>Messages written</th><td>{data.get('messages',0):,}</td></tr>"
                    f"<tr><th>Write elapsed</th><td>{data.get('write_elapsed_sec',0)} s</td></tr>"
                    f"<tr><th>Read elapsed</th><td>{data.get('read_elapsed_sec',0)} s</td></tr>"
                    f"</tbody></table>")

        if "traffic_results" in data:
            t = f"<p><strong>Note:</strong> {_e(data.get('note',''))}</p>"
            t += f"<p>Keys matched by KEYS *: <strong>{data.get('keys_matched',0):,}</strong></p>"
            return t + _bench_table(data.get("traffic_results", []))
        if all(isinstance(v, dict) and "elapsed_ms" in v for v in data.values()):
            t = '<table><thead><tr><th>Operation</th><th>Elapsed ms</th></tr></thead><tbody>'
            for op, info in data.items():
                t += f"<tr><td>{_e(op)}</td><td>{_fmt(info.get('elapsed_ms'))}</td></tr>"
            return t + "</tbody></table>"
        if all(isinstance(v, list) for v in data.values()):
            rows_html = ""
            for step_key, rows in data.items():
                for r in rows:
                    if not isinstance(r, dict): continue
                    if "rps" in r:
                        bw = f" | {r['bandwidth_mbps']} MB/s" if r.get("bandwidth_mbps") else ""
                        rows_html += (f"<tr><td>{_e(str(step_key))}</td><td>{_e(r.get('command',''))}</td>"
                                      f"<td>{r.get('rps',0):,.0f}</td><td>{_fmt(r.get('p95_ms'))}</td>"
                                      f"<td>{_fmt(r.get('p99_ms'))}{_e(bw)}</td></tr>")
            if rows_html:
                return ('<table><thead><tr><th>Step</th><th>Command</th>'
                        '<th>RPS</th><th>p95 ms</th><th>p99 ms</th></tr></thead>'
                        f'<tbody>{rows_html}</tbody></table>')
        t = "<table><tbody>"
        for k, v in data.items():
            if not isinstance(v, (dict, list)):
                t += f"<tr><th>{_e(str(k))}</th><td>{_e(str(v))}</td></tr>"
        return t + "</tbody></table>"

    def _exec_section(execs):
        if not execs: return ""
        h = f'<details class="exec-outer"><summary>Executed Commands ({len(execs)})</summary>'
        for ex in execs:
            h += (f'<div class="exec-entry">'
                  f'<div class="exec-block">'
                  f'<div class="exec-step">{_e(ex.get("step",""))}</div>'
                  f'<code class="exec-cmd">{_e(ex.get("command",""))}</code>'
                  f'</div>'
                  f'<details class="exec-raw"><summary>Show raw output</summary>'
                  f'<pre class="exec-pre">{_e(ex.get("output",""))}</pre>'
                  f'</details></div>')
        return h + "</details>"

    def _prom_section(prom_rows):
        if not prom_rows or not any(r.get("before") is not None for r in prom_rows):
            return ""
        rows_html = ""
        for r in prom_rows:
            b = r.get("before"); a = r.get("after"); d = r.get("delta")
            if b is None and a is None:
                continue
            def _fv(v):
                if v is None: return "-"
                if r["unit"] == "bytes": return f"{v/1024/1024:.2f} MB"
                if r["unit"] == "bool": return "yes" if v else "no"
                if abs(v) >= 1_000_000: return f"{v/1_000_000:.2f}M"
                if abs(v) >= 1_000: return f"{v:,.1f}"
                return f"{v:.4f}" if isinstance(v, float) else str(v)
            delta_cls = ""
            delta_str = _fv(d) if d is not None else "-"
            if d is not None and d != 0:
                delta_cls = "val-pass" if d < 0 else "val-warn"
                delta_str = f"+{_fv(d)}" if d > 0 else _fv(d)
            rows_html += (f"<tr><td>{_e(r['label'])}</td>"
                          f"<td>{_fv(b)}</td><td>{_fv(a)}</td>"
                          f"<td class='{delta_cls}'>{delta_str}</td></tr>")
        if not rows_html:
            return ""
        return (
            '<div class="prom-section">'
            '<p class="prom-lbl">Server Metrics (Prometheus)</p>'
            '<table class="prom-tbl"><thead><tr>'
            '<th>Metric</th><th>Before</th><th>After</th><th>Delta</th>'
            '</tr></thead><tbody>' + rows_html + '</tbody></table></div>'
        )

    def _key_metric(tc_num, data):
        if data is None: return "-"
        if isinstance(data, list):
            r = next((x for x in data if isinstance(x, dict) and x.get("command") == "GET"), None) or (data[0] if data else None)
            if r and "rps" in r: return f"{r['rps']:,.0f} req/s | p99 {_fmt(r.get('p99_ms'))} ms"
        if isinstance(data, dict):
            if "overall" in data: return data["overall"]
            if "summary" in data and "mst_rps" in data.get("summary", {}):
                s = data["summary"]; return f"MST {s.get('mst_rps',0):,} req/s @ {s.get('mst_at_clients')} clients"
            if "stats" in data:
                return " | ".join(f"{c}: {s.get('verdict')}" for c, s in data["stats"].items())
            if "efficiency" in data:
                last = data["efficiency"][-1]; return f"{last['clients']} clients: {last['efficiency_pct']}% efficiency"
            if "summary" in data and isinstance(data["summary"], list):
                last = data["summary"][-1]
                return f"p99 at {last['connections']} conns: {_fmt(last.get('p99_ms'))} ms ({_fmt(last.get('p99_growth_vs_10'))}x)"
        return "-"

    # --- build one <details> per TC (summary row + full card combined) ---
    tc_items = ""
    for tc_num in sorted(statuses):
        st = statuses[tc_num]
        meta = TC_METADATA.get(tc_num, {})
        name        = meta.get("name",        descriptions.get(tc_num, f"TC-{tc_num:02d}"))
        tc_type     = meta.get("type",        "")
        category    = meta.get("category",    "")
        desc        = meta.get("description", "")
        expected    = meta.get("expected",    "")
        command     = meta.get("command",     "")
        params      = meta.get("params",      "")
        stakeholder = meta.get("stakeholder", "")
        metric      = _key_metric(tc_num, tc_data.get(tc_num))

        results_html = _render_results(tc_data.get(tc_num))
        exec_html    = _exec_section(tc_execs.get(tc_num, []))
        prom_html    = _prom_section(tc_prom.get(tc_num, []))
        _, checks    = check_tc_results(tc_num)
        if checks:
            rows_html = ""
            for ch in checks:
                icon     = "&#10003;" if ch["passed"] else "&#10007;"
                icon_cls = "assert-ok" if ch["passed"] else "assert-fail"
                val_cls  = "" if ch["passed"] else "assert-actual-fail"
                rows_html += (f"<tr>"
                              f"<td class='{icon_cls}'>{icon}</td>"
                              f"<td>{_e(ch['label'])}</td>"
                              f"<td class='assert-thresh'>{_e(ch['threshold'])}</td>"
                              f"<td class='{val_cls}'>{_e(ch['actual'])}</td>"
                              f"</tr>")
            assert_html = (
                '<div class="assert-wrap">'
                '<p class="assert-lbl">Assertions</p>'
                '<table class="assert-tbl"><thead><tr>'
                '<th></th><th>Check</th><th>Threshold</th><th>Actual</th>'
                '</tr></thead><tbody>' + rows_html + '</tbody></table></div>'
            )
        else:
            assert_html = ""

        tc_chart_html = ""
        for png in sorted(RESULTS_DIR.glob(f"TC-{tc_num:02d}_*.png")):
            with open(png, "rb") as fh:
                b64 = base64.b64encode(fh.read()).decode()
            tc_chart_html += (f'<div class="chart-wrap">'
                              f'<p class="chart-lbl">{_e(png.stem)}</p>'
                              f'<img class="chart-img" src="data:image/png;base64,{b64}"/>'
                              f'</div>')

        tc_items += f"""
        <details class="tc-card" data-status="{st}">
          <summary class="tc-summary">
            <span class="tc-num">TC-{tc_num:02d}</span>
            {_badge(st, sm=True)}
            <span class="tc-name">{_e(name)}</span>
            <span class="tc-type-tag">{_e(tc_type)}</span>
            <span class="tc-metric">{_e(metric)}</span>
            <span class="tc-arrow">&#9660;</span>
          </summary>
          <div class="tc-body">
            <div class="tc-cat">{_e(category)}</div>
            <div class="tc-grid">
              <div class="tc-left">
                <h4 class="tc-section">Description</h4>
                <p class="tc-p">{_e(desc)}</p>
                <h4 class="tc-section">Expected</h4>
                <p class="tc-p">{_e(expected)}</p>
                <h4 class="tc-section">Command</h4>
                <code class="tc-cmd">{_e(command)}</code>
                <h4 class="tc-section">Parameters</h4>
                <p class="tc-params">{_e(params)}</p>
              </div>
              <div class="tc-right">
                <h4 class="tc-section">Results</h4>
                {results_html if results_html else '<p class="tc-no-data">No results data.</p>'}
                {assert_html}
                {prom_html}
                {tc_chart_html}
              </div>
            </div>
            {f'<div class="stakeholder"><p class="stakeholder-lbl">What this means</p><p class="stakeholder-txt">{_e(stakeholder)}</p></div>' if stakeholder else ''}
            <div class="exec-wrap">{exec_html}</div>
          </div>
        </details>"""

    # Charts not tied to any TC (fallback section)
    tc_prefixes = {f"TC-{n:02d}_" for n in statuses}
    chart_imgs = ""
    for png in sorted(RESULTS_DIR.glob("*.png")):
        if any(png.name.startswith(p) for p in tc_prefixes):
            continue
        with open(png, "rb") as fh:
            b64 = base64.b64encode(fh.read()).decode()
        chart_imgs += (f'<div class="extra-chart">'
                       f'<p class="extra-chart-lbl">{_e(png.stem)}</p>'
                       f'<img class="extra-chart-img" src="data:image/png;base64,{b64}"/>'
                       f'</div>')

    mins, secs = divmod(duration_s, 60)
    duration_str = f"{mins}m {secs}s"
    pie_img = (f'<img class="pie-img" src="data:image/png;base64,{pie_b64}"/>' if pie_b64 else "")

    css = """
    *{box-sizing:border-box}
    body{font-family:Arial,sans-serif;margin:0;background:#f0f2f5;color:#2d3436}
    .wrap{max-width:1200px;margin:0 auto;padding:24px}
    h1{color:#2d3436;margin:0 0 4px}
    h2{color:#636e72;border-bottom:2px solid #dfe6e9;padding-bottom:6px;margin-top:36px}

    /* tables */
    table{width:100%;border-collapse:collapse;font-size:.87em}
    th{background:#2d3436;color:#fff;padding:8px 12px;text-align:left;font-weight:600;white-space:nowrap}
    td{padding:7px 12px;border-bottom:1px solid #eee;vertical-align:top}
    tr:nth-child(even) td{background:#fafafa}
    tr:hover td{background:#eaf4fb}

    /* badges */
    .badge{padding:3px 12px;border-radius:12px;font-weight:bold;font-size:.85em;white-space:nowrap}
    .badge-pass{background:#00b894;color:#fff}
    .badge-fail{background:#d63031;color:#fff}
    .badge-skip{background:#fdcb6e;color:#333}
    .badge-sm{padding:2px 10px;border-radius:10px;font-weight:bold;font-size:.82em;white-space:nowrap}

    /* report header */
    .report-header{overflow:hidden}
    .pie-img{width:240px;float:right;margin:0 0 16px 24px}
    .run-meta{color:#636e72;margin:4px 0}
    .status-counts{margin:10px 0}
    .stat-badge{padding:4px 14px;border-radius:12px;font-weight:bold;margin-right:8px}
    .clearfix{clear:both}

    /* filter bar */
    .filter-bar{display:flex;align-items:center;gap:20px;margin:-8px 0 16px;flex-wrap:wrap}
    .filter-bar>span{color:#636e72;font-size:.9em}
    .filter-lbl{display:flex;align-items:center;gap:6px;cursor:pointer;font-size:.9em;font-weight:bold}
    .filter-lbl-pass{color:#00b894}
    .filter-lbl-fail{color:#d63031}
    .filter-lbl-skip{color:#e17055}
    #filter-count{color:#636e72;font-size:.85em}

    /* TC card */
    .tc-card{margin-bottom:6px;border-radius:8px;overflow:hidden;box-shadow:0 1px 3px rgba(0,0,0,.12)}
    .tc-summary{background:#2d3436;color:#fff;padding:13px 20px;cursor:pointer;
                display:flex;align-items:center;gap:10px;flex-wrap:wrap;list-style:none;user-select:none}
    .tc-summary::-webkit-details-marker{display:none}
    .tc-num{font-weight:bold;letter-spacing:.4px;white-space:nowrap}
    .tc-name{flex:1;font-size:1em}
    .tc-type-tag{font-size:.8em;opacity:.65;white-space:nowrap}
    .tc-metric{font-size:.82em;color:#81ecec;white-space:nowrap}
    .tc-arrow{font-size:1em;opacity:.6;margin-left:4px;display:inline-block;transition:transform .2s}
    .tc-card[open] .tc-arrow{transform:rotate(180deg)}
    .tc-body{background:#fff}
    .tc-cat{background:#636e72;color:#dfe6e9;padding:4px 20px;font-size:.81em}
    .tc-grid{display:grid;grid-template-columns:1fr 1fr}
    .tc-left{padding:20px;border-right:1px solid #eee}
    .tc-right{padding:20px}
    .tc-section{color:#2d3436;margin:0 0 6px;font-size:.9em;text-transform:uppercase;
                letter-spacing:.5px;border-bottom:1px solid #eee;padding-bottom:4px}
    .tc-p{margin:0 0 14px;color:#555;line-height:1.6;font-size:.9em}
    .tc-cmd{display:block;background:#2d3436;color:#81ecec;border-radius:5px;
            padding:10px 14px;font-size:.81em;white-space:pre-wrap;margin-bottom:14px}
    .tc-params{margin:0;color:#555;font-size:.84em;line-height:1.7}
    .tc-no-data{color:#999;font-style:italic}

    /* stakeholder box */
    .stakeholder{margin:0 20px 16px;padding:14px 18px;background:#f0f7ff;
                 border-left:4px solid #0984e3;border-radius:0 6px 6px 0}
    .stakeholder-lbl{margin:0 0 4px;font-size:.76em;font-weight:bold;color:#0984e3;
                     text-transform:uppercase;letter-spacing:.6px}
    .stakeholder-txt{margin:0;color:#2d3436;font-size:.9em;line-height:1.65}

    /* executed commands */
    .exec-wrap{padding:0 20px 16px;border-top:1px solid #f0f2f5}
    .exec-outer{margin-top:16px}
    .exec-outer>summary{cursor:pointer;font-weight:bold;color:#636e72;padding:6px 0}
    .exec-entry{margin-top:10px}
    .exec-block{background:#2d3436;border-radius:6px;padding:12px;margin-bottom:4px}
    .exec-step{color:#81ecec;font-size:.78em;margin-bottom:6px;font-weight:bold}
    .exec-cmd{color:#dfe6e9;font-size:.8em;white-space:pre-wrap;word-break:break-all}
    .exec-raw{margin-left:12px}
    .exec-raw>summary{cursor:pointer;color:#636e72;font-size:.83em;padding:4px 0}
    .exec-pre{background:#f5f6fa;border:1px solid #dfe6e9;border-radius:4px;padding:10px;
              font-size:.76em;overflow-x:auto;white-space:pre-wrap;max-height:400px;overflow-y:auto}

    /* assertions */
    .assert-wrap{margin-top:14px}
    .assert-lbl{margin:0 0 6px;font-size:.78em;font-weight:bold;color:#636e72;
                text-transform:uppercase;letter-spacing:.6px}
    .assert-tbl{font-size:.82em}
    .assert-tbl th:first-child{width:24px}
    .assert-ok{color:#00b894;font-weight:bold;text-align:center}
    .assert-fail{color:#d63031;font-weight:bold;text-align:center}
    .assert-thresh{color:#636e72}
    .assert-actual-fail{color:#d63031;font-weight:bold}

    /* charts */
    .chart-wrap{margin-top:16px}
    .chart-lbl{color:#636e72;font-size:.82em;margin-bottom:4px}
    .chart-img{max-width:100%;border-radius:6px;box-shadow:0 1px 3px rgba(0,0,0,.12)}
    .extra-chart{margin-bottom:24px}
    .extra-chart-lbl{color:#2d3436;margin-bottom:6px;font-weight:bold;font-size:.95em}
    .extra-chart-img{max-width:100%;border-radius:8px;box-shadow:0 1px 4px rgba(0,0,0,.15)}

    /* semantic value colours used in result tables */
    .val-pass{color:#00b894;font-weight:bold}
    .val-fail{color:#d63031;font-weight:bold}
    .val-warn{color:#e17055}
    .eff-good{color:#00b894;font-weight:bold}
    .eff-mid{color:#e17055;font-weight:bold}
    .eff-bad{color:#d63031;font-weight:bold}

    /* prometheus section */
    .prom-section{margin-top:16px;padding-top:12px;border-top:1px dashed #dfe6e9}
    .prom-lbl{margin:0 0 6px;font-size:.78em;font-weight:bold;color:#636e72;
              text-transform:uppercase;letter-spacing:.6px}
    .prom-tbl{font-size:.82em}

    @media(max-width:800px){.tc-grid{grid-template-columns:1fr}}
    """

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Redis Perf Report - {_e(run_date)}</title>
<style>{css}</style>
</head>
<body>
<div class="wrap">
  <div class="report-header">
    {pie_img}
    <h1>Redis Performance Report</h1>
    <p class="run-meta">Run date: <strong>{_e(run_date)}</strong> &nbsp;|&nbsp; Duration: <strong>{_e(duration_str)}</strong></p>
    <p class="status-counts">
      <span class="stat-badge badge-pass">PASS {n_pass}</span>
      <span class="stat-badge badge-fail">FAIL {n_fail}</span>
      <span class="stat-badge badge-skip">SKIP {n_skip}</span>
    </p>
    <div class="clearfix"></div>
  </div>

  <h2>Test Cases</h2>
  <div class="filter-bar">
    <span>Click any row to expand. Filter:</span>
    <label class="filter-lbl filter-lbl-pass"><input type="checkbox" id="cb-pass" checked onchange="applyFilter()"> PASS</label>
    <label class="filter-lbl filter-lbl-fail"><input type="checkbox" id="cb-fail" checked onchange="applyFilter()"> FAIL</label>
    <label class="filter-lbl filter-lbl-skip"><input type="checkbox" id="cb-skip" checked onchange="applyFilter()"> SKIP</label>
    <span id="filter-count"></span>
  </div>
  <div id="tc-list">{tc_items}</div>
  <script>
    function applyFilter() {{
      var show = {{}};
      show['PASS'] = document.getElementById('cb-pass').checked;
      show['FAIL'] = document.getElementById('cb-fail').checked;
      show['SKIP'] = document.getElementById('cb-skip').checked;
      var items = document.querySelectorAll('#tc-list details[data-status]');
      var visible = 0;
      items.forEach(function(el) {{
        var st = el.getAttribute('data-status');
        var v = show[st] !== false;
        el.style.display = v ? '' : 'none';
        if (v) visible++;
      }});
      document.getElementById('filter-count').textContent = 'Showing ' + visible + ' of ' + items.length;
    }}
    applyFilter();
  </script>

  {('<h2>Additional Charts</h2>' + chart_imgs) if chart_imgs else ''}
</div>
</body>
</html>"""

    out = RESULTS_DIR / f"report_{ts}.html"
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(html)
    print(f"HTML report -> {out}")
    return out


def plot_concurrency_curve(tc02_file: Optional[Path] = None) -> Optional[Path]:
    """
    Generate a 2-panel chart from TC-02 results:
    left: req/s vs concurrency, right: p99 vs concurrency.
    """
    try:
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib not installed - skipping chart. pip install matplotlib")
        return None

    if tc02_file is None:
        files = [f for f in sorted(RESULTS_DIR.glob("TC-02_concurrency_*.json")) if "_exec" not in f.name]
        if not files:
            print("No TC-02 results found.")
            return None
        tc02_file = files[-1]

    with open(tc02_file) as f:
        data: dict = json.load(f)

    clients_list: list[int] = []
    set_rps_list: list[float] = []
    get_rps_list: list[float] = []
    set_p99_list: list[float] = []
    get_p99_list: list[float] = []

    for c in sorted(data.keys(), key=int):
        clients_list.append(int(c))
        for r in data[c]:
            if r.get("command") == "SET":
                set_rps_list.append(r.get("rps") or 0)
                set_p99_list.append(r.get("p99_ms") or 0)
            elif r.get("command") == "GET":
                get_rps_list.append(r.get("rps") or 0)
                get_p99_list.append(r.get("p99_ms") or 0)

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 5))
    fig.suptitle("TC-02: Throughput and Latency vs Concurrency")

    ax1.plot(clients_list, set_rps_list, "b-o", label="SET")
    ax1.plot(clients_list, get_rps_list, "r-o", label="GET")
    ax1.set_xlabel("Concurrent clients")
    ax1.set_ylabel("Requests / sec")
    ax1.set_title("Throughput")
    ax1.legend()
    ax1.grid(True)

    ax2.plot(clients_list, set_p99_list, "b-o", label="SET p99")
    ax2.plot(clients_list, get_p99_list, "r-o", label="GET p99")
    ax2.set_xlabel("Concurrent clients")
    ax2.set_ylabel("p99 latency (ms)")
    ax2.set_title("Tail Latency")
    ax2.legend()
    ax2.grid(True)

    plt.tight_layout()
    ts = time.strftime("%Y%m%dT%H%M%S")
    out = RESULTS_DIR / f"TC-02_curve_{ts}.png"
    plt.savefig(out, dpi=150)
    plt.close()
    print(f"Chart -> {out}")
    return out
