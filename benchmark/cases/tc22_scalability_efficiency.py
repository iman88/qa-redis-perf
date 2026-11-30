"""TC-22 Linear scalability efficiency: doubling concurrency 1 -> 128."""

from benchmark.case import Checks, Table, benchmark_command, find_cmd
from benchmark.steps import bench

ID = 22
NAME = "Linear Scalability Efficiency"
TYPE = "Scalability Validation"
CATEGORY = "Scalability Validation"
DEFAULT = True

PARAMS = {"commands": ["get"], "requests": 300_000, "clients": [1, 2, 4, 8, 16, 32, 64, 128], "keyspace": 100_000}
THRESHOLDS = {
    "efficiency_at_1_client_pct": [95, 105],
    "throughput_grows_between_clients": [1, 8],
    "min_peak_rps": 50_000,
    "saturation_below_pct": 50,
    "good_efficiency_pct": 80,  # chart colour only
}
COMMAND = benchmark_command(PARAMS)

DESCRIPTION = (
    "Doubles concurrency at each step and computes efficiency: "
    "actual_rps / (baseline_rps x clients) x 100%. "
    "Finds how well Redis scales and where the single-threaded ceiling appears."
)
EXPECTED = "High efficiency at low concurrency, then a drop once Redis saturates. Bar chart: green / orange / red per level."
STAKEHOLDER = (
    "Doubling the number of app servers should roughly double the throughput. "
    "If efficiency is 50%, doubling the fleet only gives 50% more capacity — wasteful and expensive. "
    "This test shows exactly how efficiently Redis scales with load and identifies the concurrency level "
    "where adding more application instances stops delivering proportional gains. "
    "Green bars mean your infrastructure investment scales well; red bars mean you are hitting a ceiling."
)


def run() -> dict:
    steps, rps = {}, {}
    for clients in PARAMS["clients"]:
        print(f"    clients={clients}...")
        rows = bench(
            f"TC-22-c{clients}",
            commands=PARAMS["commands"],
            requests=PARAMS["requests"],
            clients=clients,
            keyspace=PARAMS["keyspace"],
        )
        steps[str(clients)] = rows
        get = find_cmd(rows, "GET")
        if get:
            rps[clients] = get["rps"]

    baseline = rps.get(1, 1.0)
    efficiency = [
        {
            "clients": n,
            "actual_rps": round(rps.get(n, 0)),
            "expected_linear_rps": round(baseline * n),
            "efficiency_pct": round(rps.get(n, 0) / (baseline * n) * 100, 1) if baseline > 0 else 0,
        }
        for n in PARAMS["clients"]
    ]
    return {"efficiency": efficiency, "steps": steps}


def check(data) -> Checks:
    c = Checks()
    if not isinstance(data, dict) or "efficiency" not in data:
        return c
    t = THRESHOLDS
    rows = data["efficiency"]
    base = next((r for r in rows if r["clients"] == 1), None)
    if base:
        eff1 = base.get("efficiency_pct", 0)
        low, high = t["efficiency_at_1_client_pct"]
        c.add("Efficiency at 1 client ~100%", low <= eff1 <= high, f"{eff1}%", f"{low}-{high}%")
    rps = {r["clients"]: r.get("actual_rps", 0) for r in rows}
    for r in rows:
        value = r.get("actual_rps", 0)
        c.add(f"Throughput recorded at {r['clients']} clients", value > 0, f"{value:,} req/s", "> 0")
    a, b = t["throughput_grows_between_clients"]
    if a in rps and b in rps:
        c.add(f"Throughput grows from c={a} to c={b}", rps[b] > rps[a], f"{rps[a]:,} -> {rps[b]:,} req/s", "increasing")
    peak = max(rps.values()) if rps else 0
    c.add(
        f"Peak throughput > {t['min_peak_rps']:,} req/s", peak > t["min_peak_rps"], f"{peak:,} req/s", f"> {t['min_peak_rps']:,}"
    )
    # Efficiency dropping below the limit at high concurrency IS the expected result: it locates the
    # single-threaded ceiling. Fail only if saturation is never reached.
    limit = t["saturation_below_pct"]
    below = [r for r in rows if r.get("efficiency_pct", 100) < limit]
    c.add(
        f"Saturation visible (efficiency < {limit}% at high concurrency — expected)",
        len(below) > 0,
        f"at {below[0]['clients']} clients" if below else "not reached",
        "saturation expected",
    )
    return c


def _efficiency_class(pct: float) -> str:
    if pct >= THRESHOLDS["good_efficiency_pct"]:
        return "eff-good"
    return "eff-mid" if pct >= THRESHOLDS["saturation_below_pct"] else "eff-bad"


def results_table(data) -> list:
    rows = [
        [
            r["clients"],
            f"{r.get('actual_rps', 0):,}",
            f"{r.get('expected_linear_rps', 0):,}",
            (f"{r.get('efficiency_pct', 0)}%", _efficiency_class(r.get("efficiency_pct", 0))),
        ]
        for r in data.get("efficiency", [])
    ]
    return [Table(["Clients", "Actual RPS", "Expected (linear)", "Efficiency %"], rows)]


def key_metric(data) -> str:
    last = data["efficiency"][-1]
    return f"{last['clients']} clients: {last['efficiency_pct']}% efficiency"


def chart(data, path) -> bool:
    import matplotlib.pyplot as plt

    rows = data.get("efficiency", [])
    if not rows:
        return False
    good, low = THRESHOLDS["good_efficiency_pct"], THRESHOLDS["saturation_below_pct"]
    values = [r["efficiency_pct"] for r in rows]
    colors = ["green" if e >= good else "orange" if e >= low else "red" for e in values]
    _fig, ax = plt.subplots(figsize=(10, 5))
    bars = ax.bar([str(r["clients"]) for r in rows], values, color=colors)
    ax.axhline(good, color="green", linestyle="--", linewidth=1, label=f"{good}% threshold")
    ax.axhline(low, color="red", linestyle="--", linewidth=1, label=f"{low}% threshold")
    ax.set(xlabel="Concurrent clients", ylabel="Scalability efficiency (%)", title="TC-22: Linear Scalability Efficiency")
    ax.legend()
    ax.set_ylim(0, 110)
    for bar, val in zip(bars, values, strict=True):
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 1, f"{val}%", ha="center", fontsize=8)
    plt.tight_layout()
    plt.savefig(path, dpi=150)
    plt.close()
    return True
