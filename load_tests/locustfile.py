"""
Locust load test scenarios for Redis.

Run all user classes (web UI):
    locust -f load_tests/locustfile.py

TC-11 — End-to-end workflow (headless):
    locust -f load_tests/locustfile.py WorkflowUser --headless -u 50 -r 10 --run-time 60s

TC-10 — Hot key contention (headless):
    locust -f load_tests/locustfile.py HotKeyUser --headless -u 100 -r 20 --run-time 60s

TC-24 — Realistic production workload (headless):
    locust -f load_tests/locustfile.py ProductionWorkloadUser --headless -u 100 -r 20 --run-time 120s
"""
import os
import random
import time

import redis
from dotenv import load_dotenv
from locust import User, between, task

load_dotenv()

_HOST = os.getenv("REDIS_HOST", "127.0.0.1")
_PORT = int(os.getenv("REDIS_PORT", "6379"))
_PASSWORD = os.getenv("REDIS_PASSWORD") or None
_TLS = os.getenv("REDIS_TLS", "false").lower() == "true"


class RedisUser(User):
    abstract = True

    def on_start(self):
        self.r = redis.Redis(
            host=_HOST,
            port=_PORT,
            password=_PASSWORD,
            ssl=_TLS,
            decode_responses=True,
            socket_timeout=5,
        )

    def on_stop(self):
        self.r.close()

    def _timed(self, name: str, fn, *args, **kwargs):
        t0 = time.perf_counter()
        exc = None
        try:
            return fn(*args, **kwargs)
        except Exception as e:
            exc = e
            raise
        finally:
            self.environment.events.request.fire(
                request_type="redis",
                name=name,
                response_time=(time.perf_counter() - t0) * 1000,
                response_length=0,
                exception=exc,
            )


class WorkflowUser(RedisUser):
    """
    TC-11: Simulates a realistic user flow.
    read session → check rate limit → write cache → publish event
    """
    wait_time = between(0.01, 0.05)

    @task
    def full_workflow(self):
        uid = random.randint(1, 10_000)

        self._timed("1_read_session",    self.r.get,    f"session:{uid}")
        count = self._timed("2_rate_incr", self.r.incr, f"rate:{uid}")
        if count == 1:
            self._timed("2_rate_expire",   self.r.expire, f"rate:{uid}", 60)
        self._timed("3_cache_write",     self.r.setex,  f"cache:{uid}", 300, f"result:{uid}")
        self._timed("4_event_publish",   self.r.publish, "events:user", f"uid:{uid}")


class HotKeyUser(RedisUser):
    """
    TC-10: Concentrated access on 2 hot keys — simulates hot-key contention.
    """
    wait_time = between(0.001, 0.01)
    _HOT_KEYS = ["hot:key:1", "hot:key:2"]

    @task(4)
    def read_hot(self):
        self._timed("hot_GET", self.r.get, random.choice(self._HOT_KEYS))

    @task(1)
    def write_hot(self):
        key = random.choice(self._HOT_KEYS)
        self._timed("hot_SET", self.r.set, key, f"v:{time.time()}", ex=300)


class ProductionWorkloadUser(RedisUser):
    """
    TC-24: Realistic production workload.
    Mix: 70% GET (cache read), 15% SET (cache write), 8% HGET (session),
         5% ZADD (leaderboard), 2% INCR (rate-limit counter).
    Measures p95/p99 per operation type across all user concurrency.
    """
    wait_time = between(0.005, 0.02)

    @task(70)
    def cache_read(self):
        uid = random.randint(1, 50_000)
        self._timed("GET_cache", self.r.get, f"cache:{uid}")

    @task(15)
    def cache_write(self):
        uid = random.randint(1, 50_000)
        self._timed("SET_cache", self.r.setex, f"cache:{uid}", 300, f"result:{uid}")

    @task(8)
    def session_read(self):
        uid = random.randint(1, 10_000)
        self._timed("HGET_session", self.r.hget, f"session:{uid}", "data")

    @task(5)
    def leaderboard_write(self):
        uid = random.randint(1, 10_000)
        score = random.randint(0, 1_000_000)
        self._timed("ZADD_leaderboard", self.r.zadd, "leaderboard:global", {f"user:{uid}": score})

    @task(2)
    def rate_limit_increment(self):
        uid = random.randint(1, 5_000)
        self._timed("INCR_ratelimit", self.r.incr, f"rate:{uid}")
