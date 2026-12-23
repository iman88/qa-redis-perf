# Redis Performance Test Suite — Claude Instructions

> **Claude skills** — `/run-tc` (`.claude/commands/run-tc.md`): run TCs, list them, rebuild the report, guide to
> adding a TC. `maintain` (`.claude/skills/maintain/`): periodic dependency and image updates.
>
> **Proof of concept:** maintained and used to try out ideas; no new test cases or refactors unless the owner asks.

## Stack
Python 3.11+ · redis-py · Locust · redis-benchmark (via Docker exec) · memtier_benchmark (via Docker image) ·
matplotlib for charts · pytest + ruff for the unit tests

## Prerequisites
- Docker Desktop running
- `pip install -r requirements-dev.txt` (runtime + pytest + ruff)
- `.env` file present (copy from `.env.example`, defaults work for local Docker)

## Start / Stop Redis

```bash
docker compose -f docker/docker-compose.yml up -d     # Redis + redis-exporter + Prometheus + Grafana
docker compose -f docker/docker-compose.yml down
docker exec redis-perf redis-cli ping                 # -> PONG
```

Container name is `redis-perf` (used by runner.py for `docker exec`).
Docker network is `docker_redis-net` (used by memtier to reach Redis directly — avoids Windows host-gateway issues).

## Run Tests

```bash
python run_all.py                     # default set (python run_all.py --list shows which), ~10 min on a laptop
python run_all.py --tc 1 2 5          # specific TCs
python run_all.py --save-as baseline  # name the run folder instead of a timestamp
python run_all.py --report            # rebuild the report of the latest run (--report <run> for a named one)
pytest                                # unit tests, no Redis needed (also run by GitHub Actions)
ruff check . && ruff format --check .
```

Every run writes into its own folder `results/<timestamp|label>/` (never cleared): per-TC JSON, `_exec.json`
(commands + raw output), `TC-NN_prom.json`, charts, `summary.csv`, `run.json` (statuses) and `report.html`.
Exit code 1 if any TC fails. TC-11 and TC-24 run Locust headless (`benchmark/locust_run.py`) and keep Locust's
HTML report as `TC-NN_locust.html`. Every key they use lives under the case's own namespace (`bench:tc11:`,
`bench:tc24:`); before Locust starts, only that namespace is removed and the session keys are seeded (strings for
TC-11, hashes for TC-24), and it is removed again after the run. `reset_keys()` accepts only `bench:<case>:*`, because
the Redis may hold other data. Gates: Locust exits with 0 after its whole run time, every operation in PARAMS ran, a
session read that finds nothing is a failed request, and the Locust process CPU stays under the limit,
because a saturated client turns every latency into client queueing (on a laptop, at ~20-50 users). A Locust still
running 60 s after its run time is killed and the case fails.

## Where things live

| Path | Purpose |
|------|---------|
| `benchmark/cases/tcNN_<name>.py` | **One file per TC**: ID, NAME, TYPE, CATEGORY, DEFAULT, PARAMS, THRESHOLDS, COMMAND, DESCRIPTION, EXPECTED, STAKEHOLDER, `run()`, `check(data)`; optional `results_table`, `key_metric`, `chart` |
| `benchmark/case.py` | The module contract, `load_cases()`, `Checks`, report blocks (`Table`, `KeyValues`, `Note`), command builders |
| `benchmark/steps.py` | Shared workload steps: `bench()`, `BackgroundBench`, `seed_strings()`, `seed_sessions()`, `reset_keys()`, `info_value()` |
| `benchmark/results.py` | Run folders: `new_run`, `save_result`, `load_result`, `run.json` |
| `benchmark/runner.py` / `parser.py` / `prometheus.py` | Tool execution + log, output parsers, Prometheus snapshots |
| `analysis/report.py` + `analysis/templates/` | HTML report rendering only |
| `analysis/catalogue.py` | Generates `docs/test-cases.md` from the case modules |
| `tests/` | pytest; fixtures from the 2026-11-13 run (`tests/fixtures/run-2026-11-13`, raw tool output, `golden_checks.json`) |

## Rules for test cases

- **Every fact once.** Numbers live in PARAMS and THRESHOLDS; `run()` and `check()` read them; COMMAND is built
  from PARAMS with `benchmark_command()` / `memtier_command()`; the report prints PARAMS and THRESHOLDS. The prose
  (DESCRIPTION, EXPECTED, STAKEHOLDER) must not repeat threshold numbers — a test enforces it.
- **No hardcoded counts** of test cases anywhere (docs, report, tests): derive them from `load_cases()` or the run.
- **Each TC sets its own preconditions**: never rely on what an earlier TC left in Redis. redis-benchmark without
  `-r` uses the single key `key:__rand_int__`; TC-20 leaves a 100 KB value there, which silently made TC-21's
  "light GET" a 100 KB read until TC-21 reset the key itself. Seed or reset the keys a TC reads.
- **`check(data)` is pure**: no I/O, only the data `run()` returned. Hard gates use a real condition;
  informational checks pass `True` with threshold `"informational"` (environment-dependent values).
- **Prove each gate can fail**: add a breakage to `BREAKAGES` in `tests/test_cases.py` for every new hard gate
  (special-config TCs 12-15: `SPECIAL_HEALTHY` plus the special-config breakage list). A TC with no checks fails.
- **Threshold changes are deliberate**: `golden_checks.json` holds the verdicts of the 2026-11-13 run; if a
  threshold changes on purpose, regenerate it and say why in the commit.
- After adding or changing a TC: `python -m analysis.catalogue` (regenerates `docs/test-cases.md`), then `pytest`.
- Laptop vs server: large sweeps carry a `# server: ...` comment next to the PARAMS value (TC-19, TC-21, TC-25).

## Adding a test case

1. Copy the closest `benchmark/cases/tcNN_*.py`, give it the next free number (file name and `ID` must match).
2. Fill PARAMS/THRESHOLDS, the prose, `run()` and `check()`. `DEFAULT = True` only if it needs no special config
   and runs in under ~5 min.
3. `python -m analysis.catalogue`, add breakages for its gates in `tests/test_cases.py`, run `pytest`.

Nothing else needs registering: `load_cases()` discovers the file.

## TCs That Need Special Docker Config

```bash
# TC-12 — eviction
docker run -d --name redis-perf -p 6379:6379 \
  -v "$PWD/docker/redis-eviction.conf:/usr/local/etc/redis/redis.conf" \
  redis:7.2-alpine redis-server /usr/local/etc/redis/redis.conf
# TC-13 — docker/redis-rdb.conf;  TC-14 — run twice: redis-aof-always.conf, then redis-aof-everysec.conf
```

Not in the default run: TC-12–14 (special config), TC-15 (1-hour soak),
TC-16 (needs Sentinel/Cluster).

## Environment Variables (.env)

| Variable | Default | Description |
|----------|---------|-------------|
| `REDIS_HOST` | `127.0.0.1` | Redis host |
| `REDIS_PORT` | `6379` | Redis port |
| `REDIS_PASSWORD` | _(empty)_ | Auth password (leave empty for local Docker) |
| `REDIS_TLS` | `false` | Enable TLS (set `true` for remote/prod) |
| `REDIS_CONTAINER` | `redis-perf` | Container name used for `docker exec` |
| `DOCKER_NETWORK` | `docker_redis-net` | Docker network for memtier (find with `docker inspect redis-perf`) |
| `RESULTS_DIR` | `results` | Root folder for run folders |

## Observability During Tests

- **Grafana** `http://localhost:3000` (admin/admin) → Redis Perf: 26 panels, 5 s refresh. Open it before a long run.
- **Prometheus** `http://localhost:9090`: e.g. `rate(redis_commands_processed_total[10s])`,
  `histogram_quantile(0.99, rate(redis_commands_latencies_usec_bucket[10s]))`, `redis_slowlog_length`.
  The suite snapshots Prometheus before/after each TC into `TC-NN_prom.json` ("Server Metrics" in the report).
- **redis-cli**: `docker exec redis-perf redis-cli --latency-history`, `INFO memory`, `SLOWLOG GET 10`, `--stat`.

## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

Rules:
- For codebase questions, first run `graphify query "<question>"` when graphify-out/graph.json exists. Use `graphify path "<A>" "<B>"` for relationships and `graphify explain "<concept>"` for focused concepts. These return a scoped subgraph, usually much smaller than GRAPH_REPORT.md or raw grep output.
- If graphify-out/wiki/index.md exists, use it for broad navigation instead of raw source browsing.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.
- After modifying code, run `graphify update .` to keep the graph current (AST-only, no API cost).
