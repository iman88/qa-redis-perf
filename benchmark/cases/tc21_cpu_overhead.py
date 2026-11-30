"""TC-21 CPU overhead per command type: INFO cpu before/after light and heavy workloads."""

from benchmark.case import Checks, Table
from benchmark.steps import bench, info_value, redis_cli

ID = 21
NAME = "CPU Overhead per Command Type"
TYPE = "Bottleneck Analysis"
CATEGORY = "Bottleneck Analysis"
DEFAULT = True

PARAMS = {
    "workloads": {
        "light_GET": {"commands": ["get"], "requests": 200_000, "clients": 50},  # server: 500_000
        "light_SET": {"commands": ["set"], "requests": 200_000, "clients": 50},  # server: 500_000
        "heavy_SET_10KB": {"commands": ["set"], "requests": 100_000, "clients": 50, "data_size": 10240},
    }
}
THRESHOLDS = {}
COMMAND = "redis-benchmark per workload + redis-cli INFO cpu snapshots (before/after)"
BENCHMARK_KEY = "key:__rand_int__"  # the key redis-benchmark uses when no -r keyspace is given
CPU_FIELDS = ("used_cpu_sys", "used_cpu_user", "used_cpu_sys_children", "used_cpu_user_children")

DESCRIPTION = (
    "Captures used_cpu_sys / used_cpu_user delta from INFO cpu before and after three workloads: "
    "light GET, light SET, and heavy SET with 10 KB payload. Computes CPU seconds per 1k operations."
)
EXPECTED = "Heavy payload shows higher cpu_sys per op than simple GET/SET. The ratio separates compute from I/O cost."
STAKEHOLDER = (
    "When Redis slows down under load, two very different problems can cause it: the CPU is overwhelmed (compute-bound), "
    "or the network is saturated (I/O-bound). The fix for each is completely different — "
    "a faster CPU versus a faster network. This test measures exactly how much CPU each operation consumes "
    "so the infrastructure team can diagnose the right bottleneck and invest in the right solution."
)


def _cpu_snapshot() -> dict:
    info = redis_cli("INFO", "cpu")  # used_cpu_* fields are in INFO cpu, not INFO server
    return {k: float(v) for k in CPU_FIELDS if (v := info_value(info, k)) is not None}


def run() -> dict:
    # Without -r, redis-benchmark reads and writes the single key "key:__rand_int__". An earlier TC can leave a
    # large value there (TC-20 leaves 100 KB), which turns the "light" GET into a 100 KB read. Reset it first so
    # every workload measures what its name says.
    redis_cli("SET", BENCHMARK_KEY, "xxx")
    results = {}
    for label, config in PARAMS["workloads"].items():
        print(f"    {label}...")
        before = _cpu_snapshot()
        rows = bench(f"TC-21-{label}", **config)
        after = _cpu_snapshot()
        delta = {k: round(after.get(k, 0) - before.get(k, 0), 4) for k in before}
        per_1k = {k: round(v / (config["requests"] / 1000), 6) for k, v in delta.items()}
        results[label] = {"benchmark": rows, "cpu_delta": delta, "cpu_per_1k_ops": per_1k}
    return results


def check(data) -> Checks:
    c = Checks()
    if not isinstance(data, dict):
        return c
    for workload in PARAMS["workloads"]:
        entry = data.get(workload, {})
        bench_rows = entry.get("benchmark", [{}])
        rps = bench_rows[0].get("rps", 0) if bench_rows else 0
        c.add(f"{workload} rps recorded", rps > 0, f"{rps:,.0f} req/s", "> 0")
        cpu_sys = entry.get("cpu_per_1k_ops", {}).get("used_cpu_sys")
        c.add(f"{workload} cpu_sys/1k recorded", cpu_sys is not None, str(cpu_sys), "data present")
    light = data.get("light_GET", {}).get("cpu_per_1k_ops", {}).get("used_cpu_sys") or 0
    heavy = data.get("heavy_SET_10KB", {}).get("cpu_per_1k_ops", {}).get("used_cpu_sys") or 0
    if light and heavy:
        c.add("heavy SET uses more cpu_sys/1k than light GET", heavy > light, f"GET {light} vs SET-10K {heavy}", "heavy > light")
    return c


def results_table(data) -> list:
    rows = []
    for label, entry in data.items():
        bench_rows = entry.get("benchmark", [{}])
        rps = bench_rows[0].get("rps", 0) if bench_rows else 0
        delta, per_1k = entry.get("cpu_delta", {}), entry.get("cpu_per_1k_ops", {})
        rows.append([label, f"{rps:,.0f}", delta.get("used_cpu_sys"), delta.get("used_cpu_user"), per_1k.get("used_cpu_sys")])
    return [Table(["Workload", "RPS", "cpu_sys delta", "cpu_user delta", "cpu_sys / 1k ops"], rows)]


def key_metric(data) -> str:
    def per_1k(workload: str):
        return data.get(workload, {}).get("cpu_per_1k_ops", {}).get("used_cpu_sys")

    return f"cpu_sys per 1k ops: light GET {per_1k('light_GET')} vs heavy SET {per_1k('heavy_SET_10KB')}"
