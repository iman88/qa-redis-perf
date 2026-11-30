"""TC-28 Pub/Sub throughput: one publisher, one subscriber, message loss."""

import threading
import time

from benchmark.case import Checks, KeyValues
from benchmark.steps import redis_client

ID = 28
NAME = "Pub/Sub Throughput"
TYPE = "Throughput"
CATEGORY = "Pub/Sub & Streams"
DEFAULT = True

PARAMS = {"duration_sec": 10, "message_size_bytes": 64, "channel": "tc28:events"}
# The publish-rate floor reflects one Python thread doing one round-trip per PUBLISH; it measures the
# client, not Redis (see TC-06 for the client-side bottleneck lesson).
THRESHOLDS = {"min_publish_rate": 500, "max_loss_pct": 1.0}
COMMAND = "redis-py r.publish() + r.pubsub().get_message() (1 publisher, 1 subscriber, 10 s)"

DESCRIPTION = (
    "Runs a publisher and subscriber on the same Redis instance for a fixed time. "
    "Measures how many messages per second Redis can publish and deliver, "
    "and whether any messages are lost in transit."
)
EXPECTED = (
    "Near-zero message loss. The publish rate from a single Python thread is a client-side bottleneck, "
    "not a Redis limit: true Redis pub/sub capacity is orders of magnitude higher with pipelined or "
    "multi-threaded publishers."
)
STAKEHOLDER = (
    "Pub/Sub is how Redis delivers real-time notifications — "
    "a price change, a cache invalidation signal, a chat message. "
    "Unlike queues, messages are not stored: if a subscriber is slow or offline, "
    "it misses them. This test measures how fast Redis can relay messages "
    "and whether any are dropped, giving the team a ceiling for real-time event throughput."
)


def run() -> dict:
    channel, duration = PARAMS["channel"], PARAMS["duration_sec"]
    payload = b"x" * PARAMS["message_size_bytes"]
    counts = {"published": 0, "received": 0}
    running = threading.Event()
    running.set()
    r_pub, r_sub = redis_client(), redis_client()

    def subscriber():
        ps = r_sub.pubsub()
        ps.subscribe(channel)
        while running.is_set():
            msg = ps.get_message(timeout=0.001)
            if msg and msg["type"] == "message":
                counts["received"] += 1
        ps.unsubscribe()

    def publisher():
        t_end = time.time() + duration
        while time.time() < t_end:
            r_pub.publish(channel, payload)
            counts["published"] += 1

    print(f"    Running {duration}s pub/sub test...")
    sub = threading.Thread(target=subscriber, daemon=True)
    sub.start()
    time.sleep(0.1)
    t0 = time.time()
    pub = threading.Thread(target=publisher)
    pub.start()
    pub.join()
    elapsed = time.time() - t0
    running.clear()
    sub.join(timeout=2)
    r_pub.close()
    r_sub.close()

    published, received = counts["published"], counts["received"]
    pub_rate, sub_rate = round(published / elapsed), round(received / elapsed)
    loss = round((1 - received / published) * 100, 2) if published else 100.0
    print(f"    Published: {published:,}  Received: {received:,}  Rate: {pub_rate:,}/s  Loss: {loss}%")
    return {
        "duration_sec": round(elapsed, 2),
        "message_size_bytes": len(payload),
        "published": published,
        "received": received,
        "publish_rate_per_sec": pub_rate,
        "subscribe_rate_per_sec": sub_rate,
        "loss_pct": loss,
    }


def check(data) -> Checks:
    c = Checks()
    if not isinstance(data, dict):
        return c
    t = THRESHOLDS
    published, received = data.get("published", 0), data.get("received", 0)
    rate, loss = data.get("publish_rate_per_sec", 0), data.get("loss_pct", 100.0)
    c.add("Messages published", published > 0, f"{published:,}", "> 0")
    c.add("Messages received", received > 0, f"{received:,}", "> 0")
    c.add(
        f"Publish rate > {t['min_publish_rate']} msg/s (Python single-thread floor)",
        rate >= t["min_publish_rate"],
        f"{rate:,}/s",
        f">= {t['min_publish_rate']}",
    )
    c.add(f"Message loss < {t['max_loss_pct']:g}%", loss < t["max_loss_pct"], f"{loss}%", f"< {t['max_loss_pct']:g}%")
    return c


def results_table(data) -> list:
    loss_class = "val-pass" if data.get("loss_pct", 100) < THRESHOLDS["max_loss_pct"] else "val-fail"
    return [
        KeyValues(
            [
                ("Published", f"{data.get('published', 0):,} msgs"),
                ("Received", f"{data.get('received', 0):,} msgs"),
                ("Publish rate", f"{data.get('publish_rate_per_sec', 0):,} msg/s"),
                ("Subscribe rate", f"{data.get('subscribe_rate_per_sec', 0):,} msg/s"),
                ("Message loss", (f"{data.get('loss_pct', 0)}%", loss_class)),
                ("Duration", f"{data.get('duration_sec', 0)} s"),
            ]
        )
    ]


def key_metric(data) -> str:
    return f"{data.get('publish_rate_per_sec', 0):,} msg/s published | loss {data.get('loss_pct')}%"
