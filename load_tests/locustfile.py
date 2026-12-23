"""
Locust user classes for the Locust test cases. run_all.py runs them headless (benchmark/locust_run.py) with the
users, run time, seed and session keys from each TC's PARAMS:

    WorkflowUser            TC-11  end-to-end workflow
    ProductionWorkloadUser  TC-24  realistic mixed production workload

To explore by hand with Locust's web UI:
    locust -f load_tests/locustfile.py
By hand nothing is seeded, so session reads miss unless the keys exist (the TCs seed them before the run).

--seed makes the keys reproducible per user and per operation: user k (in start order) draws the keys of each
operation from its own Random("<seed>:<k>:<operation>"), so the n-th session read of user k reads the same key in
every run, whatever other operations it ran before. What still depends on timing: the interleaving of users, how many
iterations each runs, and Locust's own task and wait-time picks (global random, seeded once at test start, best
effort). Two runs therefore read the same keys in the same order per user and operation, not the same global sequence.

--key-namespace puts every key and channel the users touch (sessions aside, which have their own prefix) under one namespace, so
a case can reset exactly its own keys. The test cases pass bench:<case>:; by hand the default is no namespace.
"""

import itertools
import os
import random
import time

import redis
from dotenv import load_dotenv
from locust import User, between, events, task

load_dotenv()

_HOST = os.getenv("REDIS_HOST", "127.0.0.1")
_PORT = int(os.getenv("REDIS_PORT", "6379"))
_PASSWORD = os.getenv("REDIS_PASSWORD") or None
_TLS = os.getenv("REDIS_TLS", "false").lower() == "true"

_user_index = itertools.count()


@events.init_command_line_parser.add_listener
def _add_data_options(parser):
    parser.add_argument("--seed", type=int, default=None, help="Base random seed; one stream per user and operation")
    parser.add_argument("--key-namespace", default="", help="Prefix of the cache, rate and leaderboard keys")
    parser.add_argument("--session-prefix", default="session:", help="Session key prefix (key = prefix + uid)")
    parser.add_argument("--session-keys", type=int, default=10_000, help="Session uids are 1..N")
    parser.add_argument("--session-field", default="data", help="Hash field read by HGET (hash sessions)")
    parser.add_argument("--sessions-seeded", action="store_true", help="Count a session read that finds nothing as a failure")


@events.test_start.add_listener
def _seed_shared_random(environment, **_kwargs):
    """Locust picks tasks and wait times from the global random: seed it once per test (best effort, see above)."""
    global _user_index
    _user_index = itertools.count()
    seed = getattr(environment.parsed_options, "seed", None)
    if seed is not None:
        random.seed(seed)


class RedisUser(User):
    abstract = True

    def on_start(self):
        opts = self.environment.parsed_options
        # Read directly, no defaults here: a wrong option name must fail, not send the keys outside the namespace.
        seed = opts.seed
        self._stream_base = None if seed is None else f"{seed}:{next(_user_index)}"
        self._streams: dict[str, random.Random] = {}
        self.ns = opts.key_namespace
        self.session_prefix = opts.session_prefix
        self.session_keys = opts.session_keys
        self.session_field = opts.session_field
        self.sessions_seeded = opts.sessions_seeded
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

    def rng(self, operation: str) -> random.Random:
        """This user's random stream for one operation (unseeded without --seed)."""
        if operation not in self._streams:
            self._streams[operation] = random.Random(None if self._stream_base is None else f"{self._stream_base}:{operation}")
        return self._streams[operation]

    def _timed(self, name: str, fn, *args, must_exist: bool = False, **kwargs):
        """Time one Redis call. With must_exist, a reply of None (no such key) is recorded as a failed request."""
        t0 = time.perf_counter()
        exc = None
        try:
            result = fn(*args, **kwargs)
            if must_exist and result is None:
                exc = LookupError("seeded key not found")
            return result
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
    read session (string) → check rate limit → write cache → publish event
    """

    wait_time = between(0.01, 0.05)

    @task
    def full_workflow(self):
        uid = self.rng("workflow").randint(1, self.session_keys)

        self._timed("1_read_session", self.r.get, f"{self.session_prefix}{uid}", must_exist=self.sessions_seeded)
        count = self._timed("2_rate_incr", self.r.incr, f"{self.ns}rate:{uid}")
        if count == 1:
            self._timed("2_rate_expire", self.r.expire, f"{self.ns}rate:{uid}", 60)
        self._timed("3_cache_write", self.r.setex, f"{self.ns}cache:{uid}", 300, f"result:{uid}")
        self._timed("4_event_publish", self.r.publish, f"{self.ns}events:user", f"uid:{uid}")


class ProductionWorkloadUser(RedisUser):
    """
    TC-24: Realistic production workload.
    Mix: 70% GET (cache read), 15% SET (cache write), 8% HGET (session hash),
         5% ZADD (leaderboard), 2% INCR (rate-limit counter).
    Measures p95/p99 per operation type across all user concurrency.
    """

    wait_time = between(0.005, 0.02)

    @task(70)
    def cache_read(self):
        uid = self.rng("GET_cache").randint(1, 50_000)
        self._timed("GET_cache", self.r.get, f"{self.ns}cache:{uid}")

    @task(15)
    def cache_write(self):
        uid = self.rng("SET_cache").randint(1, 50_000)
        self._timed("SET_cache", self.r.setex, f"{self.ns}cache:{uid}", 300, f"result:{uid}")

    @task(8)
    def session_read(self):
        uid = self.rng("HGET_session").randint(1, self.session_keys)
        key = f"{self.session_prefix}{uid}"
        self._timed("HGET_session", self.r.hget, key, self.session_field, must_exist=self.sessions_seeded)

    @task(5)
    def leaderboard_write(self):
        uid = self.rng("ZADD_leaderboard").randint(1, 10_000)
        score = self.rng("ZADD_leaderboard").randint(0, 1_000_000)
        self._timed("ZADD_leaderboard", self.r.zadd, f"{self.ns}leaderboard:global", {f"user:{uid}": score})

    @task(2)
    def rate_limit_increment(self):
        uid = self.rng("INCR_ratelimit").randint(1, 5_000)
        self._timed("INCR_ratelimit", self.r.incr, f"{self.ns}rate:{uid}")
