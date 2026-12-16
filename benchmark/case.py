"""
The test-case model.

Every test case is one module in ``benchmark/cases/`` named ``tcNN_<slug>.py``. The module holds
everything about that test case, typed once:

    ID, NAME, TYPE, CATEGORY, DEFAULT       identity and whether it is in the default run
    DESCRIPTION, EXPECTED, STAKEHOLDER      prose for the report (no numbers: those live in PARAMS
                                            and THRESHOLDS and the report prints them from there)
    PARAMS                                  workload parameters, used by run() and shown in the report
    THRESHOLDS                              pass/fail limits, used by check() and shown in the report
    COMMAND                                 the tool command, built from PARAMS
    run() -> data                           executes the workload and returns JSON-serialisable data
    check(data) -> Checks                   pure function: assertions on the data, no I/O

Optional:
    results_table(data) -> list[Block]      how the results are shown in the report
    key_metric(data) -> str                 one-line headline for the report summary row
    chart(data, path) -> bool               writes a PNG chart, returns True if written
"""

from __future__ import annotations

import importlib
import pkgutil
from dataclasses import dataclass, field
from types import ModuleType
from typing import Any

CATEGORIES = (
    "Baseline & Throughput",
    "Calibration",
    "Blocking Commands",
    "Realistic Scenarios",
    "Memory & Persistence",
    "Stability",
    "Latency SLA Validation",
    "Throughput Ceiling",
    "Bottleneck Analysis",
    "Scalability Validation",
    "Production Readiness",
    "Key Expiry & Safe Iteration",
    "Pub/Sub & Streams",
)

REQUIRED = (
    "ID",
    "NAME",
    "TYPE",
    "CATEGORY",
    "DEFAULT",
    "DESCRIPTION",
    "EXPECTED",
    "STAKEHOLDER",
    "COMMAND",
    "PARAMS",
    "THRESHOLDS",
    "run",
    "check",
)


class Checks(list):
    """Assertion results of one test case: a list of {label, passed, actual, threshold} dicts.

    Hard gates use a real condition. Informational checks (recorded, never failing) pass
    ``passed=True`` and ``threshold="informational"``.
    """

    def add(self, label: str, passed: bool, actual: str, threshold: str = "") -> None:
        self.append({"label": label, "passed": bool(passed), "actual": actual, "threshold": threshold})

    @property
    def passed(self) -> bool:
        """True when every check passed. No checks at all is a FAIL: nothing was verified."""
        return bool(self) and all(c["passed"] for c in self)


@dataclass(frozen=True)
class Table:
    """A results table for the report. A cell is a value or a (value, css_class) tuple."""

    headers: list[str]
    rows: list[list[Any]]


@dataclass(frozen=True)
class KeyValues:
    """A two-column table: label -> value. A value may be a (value, css_class) tuple."""

    items: list[tuple[str, Any]]


@dataclass(frozen=True)
class Note:
    text: str
    css_class: str = ""


@dataclass(frozen=True)
class Link:
    """A link to a file in the same run folder (e.g. Locust's own HTML report)."""

    text: str
    href: str


Block = Table | KeyValues | Note | Link


@dataclass(frozen=True)
class PerfCase:
    """A loaded test case module with typed access to its attributes."""

    module: ModuleType = field(repr=False)

    @property
    def id(self) -> int:
        return self.module.ID

    @property
    def code(self) -> str:
        return f"TC-{self.id:02d}"

    @property
    def slug(self) -> str:
        return self.module.__name__.rsplit(".", 1)[-1].split("_", 1)[1]

    def __getattr__(self, name: str) -> Any:
        # NAME, TYPE, CATEGORY, ... are read straight from the module: name -> NAME
        upper = name.upper()
        if upper in REQUIRED:
            return getattr(self.module, upper)
        raise AttributeError(name)

    def run(self) -> Any:
        return self.module.run()

    def check(self, data: Any) -> Checks:
        return self.module.check(data)

    def results_table(self, data: Any) -> list[Block] | None:
        fn = getattr(self.module, "results_table", None)
        return fn(data) if fn else None

    def key_metric(self, data: Any) -> str | None:
        fn = getattr(self.module, "key_metric", None)
        return fn(data) if fn else None

    def chart(self, data: Any, path) -> bool:
        fn = getattr(self.module, "chart", None)
        return bool(fn(data, path)) if fn else False


def load_cases() -> dict[int, PerfCase]:
    """Import every ``benchmark/cases/tcNN_*.py`` module, validate it, and return them by ID."""
    from benchmark import cases as pkg

    found: dict[int, PerfCase] = {}
    for info in sorted(pkgutil.iter_modules(pkg.__path__), key=lambda i: i.name):
        if not info.name.startswith("tc"):
            continue
        module = importlib.import_module(f"{pkg.__name__}.{info.name}")
        missing = [a for a in REQUIRED if not hasattr(module, a)]
        if missing:
            raise TypeError(f"{info.name}: missing {', '.join(missing)}")
        expected_prefix = f"tc{module.ID:02d}_"
        if not info.name.startswith(expected_prefix):
            raise ValueError(f"{info.name}: ID {module.ID} does not match the file name")
        if module.CATEGORY not in CATEGORIES:
            raise ValueError(f"{info.name}: unknown category {module.CATEGORY!r}")
        if module.ID in found:
            raise ValueError(f"{info.name}: duplicate ID {module.ID}")
        found[module.ID] = PerfCase(module)
    return dict(sorted(found.items()))


# ---------------------------------------------------------------------------
# Text helpers used by the case modules to build COMMAND and to format values
# ---------------------------------------------------------------------------


def _fmt_value(v: Any) -> str:
    """Readable value: 100,000 · {1,10,50} for a numeric sweep · set,get for names · (k: v, ...) for nested dicts."""
    if isinstance(v, dict):
        return "(" + ", ".join(f"{k}: {_fmt_value(x)}" for k, x in v.items()) + ")"
    if isinstance(v, (list, tuple)):
        if all(isinstance(x, str) for x in v):
            return ",".join(v)
        return "{" + ",".join(_fmt_value(x) for x in v) + "}"
    if v is None:
        return "none"
    if isinstance(v, int) and not isinstance(v, bool):
        return f"{v:,}"
    return str(v)


def benchmark_command(params: dict, extra: str = "") -> str:
    """redis-benchmark command line built from PARAMS (list values are shown as a sweep: {a,b,c})."""
    flags = [
        ("commands", "-t"),
        ("requests", "-n"),
        ("clients", "-c"),
        ("pipeline", "-P"),
        ("data_size", "-d"),
        ("threads", "--threads"),
        ("keyspace", "-r"),
    ]
    parts = ["redis-benchmark"]
    for key, flag in flags:
        if key not in params:
            continue
        value = params[key]
        parts.append(f"{flag} {_fmt_value(value)}")
    if extra:
        parts.append(extra)
    return " ".join(parts)


def memtier_args(params: dict) -> list[str]:
    """memtier_benchmark arguments from PARAMS (ratio, clients, threads, test_time, key_pattern, key_maximum)."""
    args = []
    if "ratio" in params:
        args.append(f"--ratio={params['ratio']}")
    if "clients" in params:
        args += ["-c", str(params["clients"])]
    if "threads" in params:
        args += ["-t", str(params["threads"])]
    if "test_time" in params:
        args.append(f"--test-time={params['test_time']}")
    if "key_pattern" in params:
        args.append(f"--key-pattern={params['key_pattern']}")
    if "key_maximum" in params:
        args.append(f"--key-maximum={params['key_maximum']}")
    return args


def memtier_command(params: dict) -> str:
    return " ".join(["memtier_benchmark", *memtier_args(params)])


NO_THRESHOLDS = "no fixed limits: the checks look for data and compare values within the run"


def format_params(params: dict) -> str:
    """One-line readable form of PARAMS or THRESHOLDS: ``requests=100,000 | clients={1,10}``."""
    return " | ".join(f"{key}={_fmt_value(value)}" for key, value in params.items())


def bench_table(rows: Any) -> Table:
    """The standard redis-benchmark results table: one row per command."""
    body = [
        [r.get("command", ""), f"{r.get('rps', 0):,.0f}", r.get("p50_ms"), r.get("p95_ms"), r.get("p99_ms"), r.get("p999_ms")]
        for r in rows or []
        if isinstance(r, dict) and "rps" in r
    ]
    return Table(["Command", "RPS", "p50 ms", "p95 ms", "p99 ms", "p999 ms"], body)


def find_cmd(rows: Any, command: str) -> dict | None:
    """First benchmark row for ``command`` (e.g. "GET") in a list of result dicts."""
    if not isinstance(rows, list):
        return None
    return next((r for r in rows if isinstance(r, dict) and r.get("command") == command), None)


def config_value(reply: Any) -> str | None:
    """Value from a redis-cli `CONFIG GET name` reply ("name\\nvalue"): "" for an empty value, None if not read."""
    lines = str(reply or "").splitlines()
    if not lines:
        return None
    return lines[1].strip() if len(lines) >= 2 else ""
