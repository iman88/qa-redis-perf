import csv
import io
import re
from dataclasses import asdict, dataclass


@dataclass
class BenchmarkResult:
    command: str
    requests_total: int
    duration_sec: float
    rps: float
    clients: int
    payload_bytes: int
    pipeline: int
    avg_ms: float | None = None
    min_ms: float | None = None
    p50_ms: float | None = None
    p95_ms: float | None = None
    p99_ms: float | None = None
    p999_ms: float | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def parse_redis_benchmark(raw: str) -> list[BenchmarkResult]:
    """Parse full redis-benchmark stdout (without -q) into BenchmarkResult list."""
    results = []
    # Split on section headers like "====== SET ======"
    blocks = re.split(r"={6,}\s+(\S+)\s+={6,}", raw)

    i = 1
    while i < len(blocks) - 1:
        command = blocks[i].strip()
        block = blocks[i + 1]
        result = _parse_block(command, block)
        if result:
            results.append(result)
        i += 2

    return results


def _parse_block(command: str, block: str) -> BenchmarkResult | None:
    def _float(pattern: str) -> float | None:
        m = re.search(pattern, block, re.IGNORECASE)
        return float(m.group(1)) if m else None

    def _int(pattern: str) -> int | None:
        m = re.search(pattern, block, re.IGNORECASE)
        return int(m.group(1)) if m else None

    rps = _float(r"([\d.]+)\s+requests per second")
    if rps is None:
        return None

    requests = _int(r"(\d+)\s+requests completed")
    duration = _float(r"in\s+([\d.]+)\s+seconds?")
    clients = _int(r"(\d+)\s+parallel clients")
    payload = _int(r"(\d+)\s+bytes payload")
    pipeline = _int(r"pipeline:\s*(\d+)") or 1

    # Redis >= 7 summary table: "avg   min   p50   p95   p99   max" (or p999 on older builds)
    summary = re.search(
        r"avg\s+min\s+p50\s+p95\s+p99\s+(?:p999|max)\s*\n\s*([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)",
        block,
    )
    if summary:
        avg, min_ms, p50, p95, p99, p999 = [float(x) for x in summary.groups()]
    else:
        # Older inline format: p50=X msec
        avg = _float(r"avg=([\d.]+)")
        min_ms = _float(r"min=([\d.]+)")
        p50 = _float(r"p50=([\d.]+)")
        p95 = _float(r"p95=([\d.]+)")
        p99 = _float(r"p99=([\d.]+)")
        p999 = _float(r"p999=([\d.]+)")

    return BenchmarkResult(
        command=command,
        requests_total=requests or 0,
        duration_sec=duration or 0.0,
        rps=rps,
        clients=clients or 0,
        payload_bytes=payload or 3,
        pipeline=pipeline,
        avg_ms=avg,
        min_ms=min_ms,
        p50_ms=p50,
        p95_ms=p95,
        p99_ms=p99,
        p999_ms=p999,
    )


def parse_memtier(raw: str) -> dict:
    """Extract key metrics from memtier_benchmark stdout."""
    metrics: dict = {}

    totals = re.search(
        r"Totals\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)",
        raw,
    )
    if totals:
        for label, val in zip(
            ["ops_per_sec", "hits_per_sec", "misses_per_sec", "avg_ms", "p50_ms", "p99_ms"],
            totals.groups(),
            strict=False,
        ):
            metrics[label] = float(val)

    for op in ("Sets", "Gets"):
        # Columns: Ops/sec, Hits/sec, Misses/sec, Avg, p50, p99. memtier prints "---" for hits and
        # misses on the Sets row, so those two columns accept dashes.
        m = re.search(
            rf"{op}\s+([\d.]+)\s+([\d.]+|-+)\s+([\d.]+|-+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)",
            raw,
        )
        if m:
            key = op.lower()
            metrics[f"{key}_ops_per_sec"] = float(m.group(1))
            metrics[f"{key}_avg_ms"] = float(m.group(4))
            metrics[f"{key}_p50_ms"] = float(m.group(5))
            metrics[f"{key}_p99_ms"] = float(m.group(6))

    return metrics


def parse_locust_stats(text: str) -> list[dict]:
    """Rows of a Locust ``<prefix>_stats.csv``: one per operation plus the "Aggregated" row.

    Locust keeps response times in whole-millisecond buckets, so its percentiles are integers;
    min, average and max are exact.
    """
    rows = []
    for r in csv.DictReader(io.StringIO(text.strip())):
        if not r.get("Name"):
            continue
        rows.append(
            {
                "name": r["Name"],
                "requests": int(r["Request Count"]),
                "failures": int(r["Failure Count"]),
                "rps": round(float(r["Requests/s"]), 1),
                "avg_ms": round(float(r["Average Response Time"]), 3),
                "min_ms": round(float(r["Min Response Time"] or 0), 3),
                "max_ms": round(float(r["Max Response Time"] or 0), 3),
                "p50_ms": int(float(r["50%"])),
                "p95_ms": int(float(r["95%"])),
                "p99_ms": int(float(r["99%"])),
            }
        )
    return rows
