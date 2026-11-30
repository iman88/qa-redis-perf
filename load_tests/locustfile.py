"""
Locust user classes for the Locust test cases. run_all.py runs them headless (benchmark/locust_run.py) with the
users and run time from each TC's PARAMS:

    WorkflowUser            TC-11  end-to-end workflow
    ProductionWorkloadUser  TC-24  realistic mixed production workload

To explore by hand with Locust's web UI:
    locust -f load_tests/locustfile.py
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

        self._timed("1_read_session", self.r.get, f"session:{uid}")
        count = self._timed("2_rate_incr", self.r.incr, f"rate:{uid}")
        if count == 1:
            self._timed("2_rate_expire", self.r.expire, f"rate:{uid}", 60)
        self._timed("3_cache_write", self.r.setex, f"cache:{uid}", 300, f"result:{uid}")
        self._timed("4_event_publish", self.r.publish, "events:user", f"uid:{uid}")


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
