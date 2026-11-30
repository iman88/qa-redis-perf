"""TC-29 Redis Streams: XADD producer and XREAD consumer throughput."""

import time

from benchmark.case import Checks, KeyValues
from benchmark.steps import redis_client

ID = 29
NAME = "Redis Streams Throughput"
TYPE = "Throughput"
CATEGORY = "Pub/Sub & Streams"
DEFAULT = True

PARAMS = {"messages": 100_000, "message_size_bytes": 64, "pipeline_batch": 5_000, "xread_count": 1_000, "stream": "tc29:events"}
THRESHOLDS = {"min_xadd_rate": 10_000, "min_xread_rate": 10_000}
COMMAND = "redis-py r.xadd() pipeline (100,000 messages) + r.xread() cursor loop"

DESCRIPTION = (
    "Appends messages to a Redis Stream with XADD using a pipeline, "
    "then reads them back sequentially with XREAD. "
    "Measures producer throughput (XADD rate) and consumer throughput (XREAD rate) separately."
)
EXPECTED = "Both rates above their floors and the stream holds every message written."
STAKEHOLDER = (
    "Redis Streams are a persistent, replayable event log — a lightweight alternative to Kafka. "
    "Unlike Pub/Sub, messages are stored and can be re-read by multiple consumer groups. "
    "This test answers: how fast can we append events, and how fast can a consumer catch up? "
    "The gap between XADD and XREAD rates shows whether the bottleneck is "
    "writing or reading — which determines whether to scale producers, consumers, or both."
)


def run() -> dict:
    stream, n, batch = PARAMS["stream"], PARAMS["messages"], PARAMS["pipeline_batch"]
    payload = "x" * PARAMS["message_size_bytes"]
    r = redis_client()
    r.delete(stream)

    print(f"    XADD: writing {n:,} messages...")
    t0 = time.perf_counter()
    pipe = r.pipeline(transaction=False)
    for i in range(n):
        pipe.xadd(stream, {"data": payload, "seq": str(i)})
        if (i + 1) % batch == 0:
            pipe.execute()
            pipe = r.pipeline(transaction=False)
    pipe.execute()
    write_sec = time.perf_counter() - t0

    print(f"    XREAD: reading {n:,} messages...")
    t0 = time.perf_counter()
    read_count, last_id = 0, "0"
    while read_count < n:
        entries = r.xread({stream: last_id}, count=PARAMS["xread_count"])
        if not entries:
            break
        for _, msgs in entries:
            read_count += len(msgs)
            if msgs:
                last_id = msgs[-1][0]
    read_sec = time.perf_counter() - t0

    stream_len = r.xlen(stream)
    r.delete(stream)
    r.close()

    xadd_rps = round(n / write_sec)
    xread_rps = round(read_count / read_sec) if read_sec > 0 else 0
    print(f"    XADD: {xadd_rps:,}/s  XREAD: {xread_rps:,}/s")
    return {
        "messages": n,
        "message_size_bytes": len(payload),
        "xadd_rps": xadd_rps,
        "xread_rps": xread_rps,
        "write_elapsed_sec": round(write_sec, 3),
        "read_elapsed_sec": round(read_sec, 3),
        "stream_length": stream_len,
    }


def check(data) -> Checks:
    c = Checks()
    if not isinstance(data, dict):
        return c
    t = THRESHOLDS
    xadd, xread = data.get("xadd_rps", 0), data.get("xread_rps", 0)
    messages, length = data.get("messages", 0), data.get("stream_length", 0)
    c.add(f"XADD rate > {t['min_xadd_rate']:,} msg/s", xadd >= t["min_xadd_rate"], f"{xadd:,}/s", f">= {t['min_xadd_rate']:,}")
    c.add(
        f"XREAD rate > {t['min_xread_rate']:,} msg/s", xread >= t["min_xread_rate"], f"{xread:,}/s", f">= {t['min_xread_rate']:,}"
    )
    c.add("All messages written to stream", length == messages, f"stream_length={length}", f"= {messages}")
    return c


def results_table(data) -> list:
    return [
        KeyValues(
            [
                ("XADD rate", f"{data.get('xadd_rps', 0):,} msg/s"),
                ("XREAD rate", f"{data.get('xread_rps', 0):,} msg/s"),
                ("Messages written", f"{data.get('messages', 0):,}"),
                ("Stream length", f"{data.get('stream_length', 0):,}"),
                ("Write elapsed", f"{data.get('write_elapsed_sec', 0)} s"),
                ("Read elapsed", f"{data.get('read_elapsed_sec', 0)} s"),
            ]
        )
    ]


def key_metric(data) -> str:
    return f"XADD {data.get('xadd_rps', 0):,}/s | XREAD {data.get('xread_rps', 0):,}/s"
