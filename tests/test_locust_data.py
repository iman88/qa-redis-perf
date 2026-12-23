"""Test data of the Locust cases (TC-11, TC-24): seeded session keys, a known start state limited to the case's own
namespace, a fixed seed per user and operation, and a hit ratio that says "not measured" instead of guessing."""

import argparse
import fnmatch
import subprocess
import sys
import time
import types

import psutil
import pytest
import redis

from benchmark import steps
from benchmark.locust_checks import hit_ratio_text
from benchmark.locust_run import LOCUSTFILE, _kill_tree, data_args, reset_patterns, run_time_seconds

LOCUST_CASES = [11, 24]


class FakeRedis:
    """Just enough of redis.Redis for the seeding and reset helpers. Pipelines buffer their commands and apply them
    only on execute(), like the real ones, so a missing execute() loses data here too."""

    def __init__(self, keys=None):
        self.data = dict(keys or {})
        self.unlink_calls: list[int] = []

    def pipeline(self, transaction=False):
        return FakePipeline(self)

    def scan_iter(self, match, count):
        return [k for k in list(self.data) if fnmatch.fnmatchcase(k, match)]

    def unlink(self, *keys):
        self.unlink_calls.append(len(keys))
        return sum(self.data.pop(k, None) is not None for k in keys)

    def close(self):
        pass


class FakePipeline:
    def __init__(self, r):
        self.r, self.buffer = r, []

    def set(self, key, value):
        self.buffer.append(lambda: self.r.data.__setitem__(key, value))

    def hset(self, key, field, value):
        self.buffer.append(lambda: self.r.data.setdefault(key, {}).__setitem__(field, value))

    def execute(self):
        for apply in self.buffer:
            apply()
        self.buffer = []


@pytest.fixture
def fake(monkeypatch):
    r = FakeRedis(
        {
            "bench:tc11:session:1": "old",
            "bench:tc11:rate:3": "1",
            "bench:tc24:cache:7": "x",
            "cache:product:123": "someone else's",
            "rate:login:alice": "someone else's",
            "leaderboard:monthly": "someone else's",
        }
    )
    monkeypatch.setattr(steps, "redis_client", lambda: r)
    return r


# ---------- seeding ----------


@pytest.mark.parametrize("n", LOCUST_CASES)
def test_every_session_uid_locust_draws_is_seeded_with_the_right_shape_and_size(cases, fake, n):
    s = cases[n].params["sessions"]

    steps.seed_sessions(s["prefix"], s["keys"], s["value_bytes"], s.get("field"))

    seeded = {k: v for k, v in fake.data.items() if k.startswith(s["prefix"])}
    assert len(seeded) == s["keys"]  # Locust draws uids 1..keys
    for uid in (1, s["keys"]):
        value = seeded[f"{s['prefix']}{uid}"]
        value = value[s["field"]] if s.get("field") else value
        assert len(value) == s["value_bytes"]


@pytest.mark.parametrize("count", [6, 7, 8])
def test_seeding_flushes_every_batch_including_the_last_partial_one(fake, count):
    steps.seed_sessions("bench:t:session:", count, 8, batch=3)

    assert sorted(k for k in fake.data if k.startswith("bench:t:session:")) == sorted(
        f"bench:t:session:{uid}" for uid in range(1, count + 1)
    )


def test_seeding_refuses_a_value_size_the_longest_uid_does_not_fit(fake):
    before = dict(fake.data)

    with pytest.raises(ValueError, match="too small"):
        steps.seed_sessions("bench:t:session:", 10_000, 5)

    assert fake.data == before


# ---------- reset: only the case's own namespace ----------


def test_reset_removes_the_case_namespace_and_nothing_else(fake):
    removed = steps.reset_keys(["bench:tc11:*"])

    assert removed == 2
    assert "bench:tc24:cache:7" in fake.data
    assert {"cache:product:123", "rate:login:alice", "leaderboard:monthly"} <= set(fake.data)


@pytest.mark.parametrize(
    "pattern",
    [
        "*",
        "",
        "cache:*",
        "rate:*",
        "leaderboard:*",
        "bench:*",
        "bench:",
        "*bench:tc11:*",
        "bench?tc11:*",
        "bench:tc11",
        "bench:[t:]*",
        "bench:tc[12]1:*",
        "bench:tc?1:*",
        "bench:tc\\11:*",
        "bench::*",
        "bench:tc11:*:*",
        "bench:tc11:*\n",
    ],
)
def test_reset_refuses_a_pattern_outside_a_case_namespace_before_deleting_anything(fake, pattern):
    before = dict(fake.data)

    with pytest.raises(ValueError, match="outside a case namespace"):
        steps.reset_keys(["bench:tc11:*", pattern])

    assert fake.data == before


def test_reset_unlinks_in_batches_and_the_last_partial_batch_too(fake):
    for i in range(7):
        fake.data[f"bench:tc99:k{i}"] = "v"

    removed = steps.reset_keys(["bench:tc99:*"], batch=3)

    assert removed == 7
    assert fake.unlink_calls == [3, 3, 1]


@pytest.mark.parametrize("n", LOCUST_CASES)
def test_each_locust_case_keeps_every_key_under_its_own_namespace(cases, n):
    p = cases[n].params
    ns = p["namespace"]

    assert p["sessions"]["prefix"].startswith(ns)
    assert reset_patterns(p) == [f"{ns}*"]
    steps.check_reset_pattern(reset_patterns(p)[0])  # accepted
    assert f"--key-namespace {ns}" in cases[n].command


def test_the_two_cases_never_share_a_key(cases):
    """TC-11 keeps strings (GET) where TC-24 keeps hashes (HGET): a shared key fails with WRONGTYPE."""
    a, b = (cases[n].params["namespace"] for n in LOCUST_CASES)

    assert not a.startswith(b) and not b.startswith(a)


# ---------- the Locust users ----------


class RecordingRedis:
    """Records each call; ``session`` is what a session read returns (None = no such key)."""

    def __init__(self, session="value"):
        self.calls, self.session = [], session

    def __getattr__(self, command):
        def call(*args):
            self.calls.append((command.upper(), *args))
            return {"get": self.session, "hget": self.session, "incr": 1}.get(command)

        return call


@pytest.fixture
def start_users(monkeypatch):
    """Start users the way Locust does, without a Locust run: the real command-line options, the real test-start
    listener and the real on_start; only the Redis connection is replaced. Returns (user, Redis calls, requests fired)."""
    monkeypatch.syspath_prepend(str(LOCUSTFILE.parent))
    import locustfile

    def start(params, count=1, session="value", args=None):
        parser = argparse.ArgumentParser()
        locustfile._add_data_options(parser)
        fired = []
        request = types.SimpleNamespace(fire=lambda **kw: fired.append((kw["name"], kw["exception"])))
        env = types.SimpleNamespace(
            parsed_options=parser.parse_args(data_args(params) if args is None else args),
            events=types.SimpleNamespace(request=request),
        )
        locustfile._seed_shared_random(env)
        users = []
        for _ in range(count):
            r = RecordingRedis(session)
            monkeypatch.setattr(locustfile.redis, "Redis", lambda r=r, **kw: r)
            cls = getattr(locustfile, params["user_class"])
            u = cls.__new__(cls)
            u.environment = env
            u.on_start()
            users.append((u, r.calls, fired))
        return users

    return start


def _run_every_task(u):
    for task in dict.fromkeys(type(u).tasks):
        task(u)


@pytest.mark.parametrize("n, command", [(11, "GET"), (24, "HGET")])
def test_session_reads_draw_exactly_the_seeded_uids_with_the_seeded_type(start_users, cases, n, command):
    p = cases[n].params
    s = p["sessions"]
    [(u, calls, _)] = start_users(p)
    # Record the range it draws from, and return each end once: random draws may never come near the ends.
    ranges, ends = [], iter([1, s["keys"]])
    u.rng = lambda operation: types.SimpleNamespace(randint=lambda low, high: ranges.append((low, high)) or next(ends))
    read = u.full_workflow if n == 11 else u.session_read

    read()
    read()

    field = (s["field"],) if s.get("field") else ()
    assert ranges == [(1, s["keys"])] * 2  # exactly the seeded 1..keys, both ends included
    assert [c for c in calls if c[0] == command] == [(command, f"{s['prefix']}{uid}", *field) for uid in (1, s["keys"])]


@pytest.mark.parametrize("n", LOCUST_CASES)
def test_every_key_and_channel_stays_in_the_case_namespace(start_users, cases, n):
    p = cases[n].params
    [(u, calls, _)] = start_users(p)

    _run_every_task(u)

    assert calls and all(c[1].startswith(p["namespace"]) for c in calls), calls


@pytest.mark.parametrize("n", LOCUST_CASES)
def test_the_users_run_exactly_the_operations_the_case_expects(start_users, cases, n):
    p = cases[n].params
    [(u, _, fired)] = start_users(p)

    _run_every_task(u)

    assert sorted(name for name, _ in fired) == sorted(p["operations"])
    assert all(exc is None for _, exc in fired), fired


@pytest.mark.parametrize("n, operation", [(11, "1_read_session"), (24, "HGET_session")])
def test_a_seeded_session_that_is_not_found_is_a_failed_request(start_users, cases, n, operation):
    [(u, _, fired)] = start_users(cases[n].params, session=None)

    _run_every_task(u)

    assert [name for name, exc in fired if exc] == [operation]  # a cache miss is normal, a missing session isn't


def test_by_hand_nothing_is_seeded_so_a_missing_session_is_not_a_failure(start_users, cases):
    [(u, _, fired)] = start_users(cases[11].params, session=None, args=[])

    _run_every_task(u)

    assert fired and all(exc is None for _, exc in fired)


def _sessions(calls):
    return [c[1] for c in calls if c[0] == "HGET"]


def test_the_same_seed_gives_each_operation_the_same_keys_whatever_ran_before(start_users, cases):
    [(a, calls_a, _)] = start_users(cases[24].params)
    [(b, calls_b, _)] = start_users(cases[24].params)

    # Different task orders: the session keys must still be the same sequence.
    for _ in range(5):
        a.session_read()
    for _ in range(5):
        b.leaderboard_write()
        b.cache_read()
        b.session_read()

    assert len(_sessions(calls_a)) == 5
    assert _sessions(calls_a) == _sessions(calls_b)


def test_another_seed_or_user_draws_other_keys(start_users, cases):
    p = cases[24].params

    def draws(params, index=0):
        u, calls, _ = start_users(params, count=index + 1)[index]
        for _ in range(20):
            u.session_read()
        return _sessions(calls)

    base = draws(p)
    assert draws({**p, "seed": p["seed"] + 1}) != base
    assert draws(p, index=1) != base


@pytest.mark.parametrize("n", LOCUST_CASES)
def test_locustfile_accepts_the_data_options(cases, n, tmp_path):
    p = cases[n].params
    cmd = [sys.executable, "-m", "locust", "-f", str(LOCUSTFILE), *data_args(p), "--list"]

    # A file and a tree kill, not subprocess.run(timeout=): on Windows that kills only the venv launcher, then waits
    # without limit for the pipes its child still holds.
    log = tmp_path / "list.txt"
    with open(log, "w", encoding="utf-8") as out:
        proc = subprocess.Popen(cmd, stdout=out, stderr=subprocess.STDOUT)
        try:
            proc.wait(timeout=60)
        finally:
            _kill_tree(proc)
    output = log.read_text(encoding="utf-8", errors="replace")

    assert proc.returncode == 0, output[-1000:]
    assert p["user_class"] in output


# ---------- the run and its measurements ----------


@pytest.mark.parametrize("n", LOCUST_CASES)
def test_command_shows_the_seed_and_data_options_run_passes(cases, n):
    assert " ".join(data_args(cases[n].params)) in cases[n].command
    assert f"--seed {cases[n].params['seed']}" in cases[n].command


@pytest.mark.parametrize("n", LOCUST_CASES)
def test_run_resets_seeds_measures_only_the_run_and_cleans_up_after_it(cases, monkeypatch, tmp_path, n):
    from benchmark import locust_run

    calls, counters = [], iter([{"keyspace_hits": 100, "keyspace_misses": 50}, {"keyspace_hits": 900, "keyspace_misses": 60}])
    monkeypatch.setattr(locust_run, "reset_keys", lambda patterns: calls.append(("reset", patterns)) or 5)
    monkeypatch.setattr(locust_run, "seed_sessions", lambda *a: calls.append(("seed", a)))
    monkeypatch.setattr(locust_run, "keyspace_stats", lambda: calls.append(("stats",)) or next(counters))
    monkeypatch.setattr(locust_run, "run_locust", lambda *a: calls.append(("locust", a[-1])) or {"rows": []})
    p, s = cases[n].params, cases[n].params["sessions"]

    data = locust_run.run_locust_case(f"TC-{n}", p, tmp_path / "x")

    assert calls == [
        ("reset", [f"{p['namespace']}*"]),
        ("seed", (s["prefix"], s["keys"], s["value_bytes"], s.get("field"))),
        ("stats",),
        ("locust", data_args(p)),
        ("stats",),
        ("reset", [f"{p['namespace']}*"]),
    ]
    assert (data["keyspace_hits"], data["keyspace_misses"], data["seed"]) == (800, 10, p["seed"])
    assert data["run_time_s"] == run_time_seconds(p["run_time"])


def test_the_keys_are_removed_even_when_locust_fails(cases, monkeypatch, tmp_path):
    from benchmark import locust_run

    resets = []

    def fail(*args):
        raise RuntimeError("Locust failed")

    monkeypatch.setattr(locust_run, "reset_keys", lambda patterns: resets.append(patterns) or 0)
    monkeypatch.setattr(locust_run, "seed_sessions", lambda *a: None)
    monkeypatch.setattr(locust_run, "keyspace_stats", lambda: None)
    monkeypatch.setattr(locust_run, "run_locust", fail)

    with pytest.raises(RuntimeError, match="Locust failed"):
        locust_run.run_locust_case("TC-11", cases[11].params, tmp_path / "x")

    assert len(resets) == 2


def test_a_mistyped_run_time_stops_the_case_before_any_key_is_touched(cases, monkeypatch, tmp_path):
    from benchmark import locust_run

    monkeypatch.setattr(locust_run, "reset_keys", lambda patterns: pytest.fail("keys were reset"))

    with pytest.raises(ValueError, match="run time"):
        locust_run.run_locust_case("TC-11", {**cases[11].params, "run_time": "1m30"}, tmp_path / "x")


class FakeInfo:
    def __init__(self, info):
        self._info = info

    def info(self, section):
        if isinstance(self._info, Exception):
            raise self._info
        return self._info

    def close(self):
        pass


@pytest.mark.parametrize(
    "info, expected",
    [
        ({"keyspace_hits": 5, "keyspace_misses": 2, "other": 1}, {"keyspace_hits": 5, "keyspace_misses": 2}),
        ({"keyspace_hits": 5}, None),  # a missing counter is not 0
        (redis.ConnectionError("down"), None),  # Redis unreachable
        ({"keyspace_hits": "n/a", "keyspace_misses": 2}, None),
    ],
)
def test_keyspace_stats_reads_info_through_the_client_and_never_turns_a_failure_into_zero(monkeypatch, info, expected):
    monkeypatch.setattr(steps, "redis_client", lambda: FakeInfo(info))

    assert steps.keyspace_stats() == expected


@pytest.mark.parametrize(
    "before, after, expected",
    [
        (
            {"keyspace_hits": 100, "keyspace_misses": 50},
            {"keyspace_hits": 900, "keyspace_misses": 60},
            {"keyspace_hits": 800, "keyspace_misses": 10},
        ),
        (None, {"keyspace_hits": 900, "keyspace_misses": 60}, None),  # first read failed: no cumulative counters
        ({"keyspace_hits": 100, "keyspace_misses": 50}, None, None),
        ({"keyspace_hits": 100, "keyspace_misses": 50}, {"keyspace_hits": 0, "keyspace_misses": 50}, None),  # reset
    ],
)
def test_the_hit_delta_is_none_when_a_read_failed_or_a_counter_went_down(before, after, expected):
    assert steps.keyspace_delta(before, after) == expected


def test_the_redis_client_uses_tls_like_the_locust_users(monkeypatch):
    seen = {}
    monkeypatch.setattr(steps, "REDIS_TLS", True)
    monkeypatch.setattr(steps.redis, "Redis", lambda **kw: seen.update(kw))

    steps.redis_client()

    assert seen["ssl"] is True


@pytest.mark.parametrize("text, seconds", [("60s", 60), ("2m", 120), ("1h30m", 5400), ("90", 90)])
def test_run_time_is_read_in_seconds_for_the_deadline(text, seconds):
    assert run_time_seconds(text) == seconds


@pytest.mark.parametrize("text", ["two minutes", "", "1m30", "1s2m", "1m2m", "60 s", "-5s"])
def test_a_run_time_locust_would_refuse_is_refused(text):
    with pytest.raises(ValueError, match="run time"):
        run_time_seconds(text)


@pytest.fixture
def hung_locust(monkeypatch, tmp_path):
    """run_locust() starts a process that sleeps instead of Locust; it stops by itself after 60 s whatever happens."""
    from benchmark import locust_run

    pid_file = tmp_path / "pid"
    code = f"import os, time; open({str(pid_file)!r}, 'w').write(str(os.getpid())); time.sleep(60)"
    # Keep the real Popen: locust_run.subprocess is this same module, so subprocess.Popen inside the lambda would be
    # the lambda itself, calling itself without end.
    real_popen = subprocess.Popen
    monkeypatch.setattr(locust_run, "LOCUST_GRACE_S", 2)
    monkeypatch.setattr(locust_run.subprocess, "Popen", lambda cmd, **kw: real_popen([sys.executable, "-c", code], **kw))
    return locust_run, pid_file


def test_a_hung_locust_is_killed_at_the_deadline_and_the_case_fails(hung_locust, tmp_path):
    locust_run, pid_file = hung_locust
    start = time.monotonic()

    with pytest.raises(RuntimeError, match="; killed"):
        locust_run.run_locust("TC-x", "WorkflowUser", 1, 1, "1s", tmp_path / "x")

    assert time.monotonic() - start < 30
    # The interpreter itself: on Windows it is a child of the venv launcher Popen started.
    assert not psutil.pid_exists(int(pid_file.read_text()))


def test_a_locust_that_survives_the_kill_is_reported_as_alive(hung_locust, monkeypatch, tmp_path):
    locust_run, _ = hung_locust
    monkeypatch.setattr(locust_run, "_kill_tree", lambda proc: _kill_tree(proc) or [4242])

    with pytest.raises(RuntimeError, match=r"could NOT be killed \(still alive: \[4242\]\)"):
        locust_run.run_locust("TC-x", "WorkflowUser", 1, 1, "1s", tmp_path / "x")


@pytest.mark.parametrize(
    "data, text",
    [
        ({"keyspace_hits": 750, "keyspace_misses": 250}, "75.0% (750 hits, 250 misses)"),
        ({"keyspace_hits": 0, "keyspace_misses": 0}, "no reads"),
        ({"keyspace_hits": None, "keyspace_misses": None}, "not measured"),
        ({}, "not measured"),
    ],
)
def test_hit_ratio_is_reported_from_the_info_delta(data, text):
    assert hit_ratio_text(data) == text


@pytest.mark.parametrize("n", LOCUST_CASES)
def test_hit_ratio_is_informational_even_when_every_read_misses(cases, n):
    from tests.test_cases import _locust_data_for

    data = {**_locust_data_for(cases[n]), "keyspace_hits": 0, "keyspace_misses": 10_000}

    checks = cases[n].check(data)

    ratio = next(c for c in checks if c["label"].startswith("Keyspace hit ratio"))
    assert ratio["threshold"] == "informational" and ratio["passed"]
    assert ratio["actual"].startswith("0.0%")
    assert checks.passed
