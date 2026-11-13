# Redis Performance Test Suite — Claude Instructions

> **Claude skills** — slash commands defined in `.claude/commands/`. Type them in Claude Code:
>
> | Skill | What it does |
> |-------|-------------|
> | `/run-tc` | Run TCs, list all available, generate report, get add-a-new-TC guide |
> | `/compare` | Compare two archived result sets and detect regressions |
>
> The `.md` files in `.claude/commands/` are the authoritative reference for each skill.

## Stack
Python 3.11+ · redis-py · Locust · redis-benchmark (via Docker exec) · memtier_benchmark (via Docker image) · pandas/matplotlib for analysis

## Prerequisites
- Docker Desktop running
- `pip install -r requirements.txt`
- `.env` file present (copy from `.env.example`, defaults work for local Docker)

## Start / Stop Redis

```bash
# Start (Redis + redis-exporter + Prometheus + Grafana)
docker compose -f docker/docker-compose.yml up -d

# Stop
docker compose -f docker/docker-compose.yml down

# Verify Redis is up
docker exec redis-perf redis-cli ping   # -> PONG
```

Container name is `redis-perf` (used by runner.py for `docker exec`).
Docker network is `docker_redis-net` (used by memtier to reach Redis directly — avoids Windows host-gateway issues).

## Run Tests

```bash
# Default set — TCs 1-10, 17-23, 25-29, no special config required (~35 min on laptop)
python run_all.py

# Specific TCs
python run_all.py --tc 1 2 5

# List all 25 TCs with descriptions
python run_all.py --list

# Report only (from already-saved results, no re-run)
python run_all.py --report --no-plot

# TC-11 (Locust end-to-end workflow)
locust -f load_tests/locustfile.py WorkflowUser --headless -u 50 -r 10 --run-time 60s

# TC-24 (Locust production workload)
locust -f load_tests/locustfile.py ProductionWorkloadUser --headless -u 100 -r 20 --run-time 120s
```

Each run **clears the results/ folder first** (JSON, CSV, PNG, HTML), then saves fresh results.

## Key Files

| File | Purpose |
|------|---------|
| `benchmark/test_cases.py` | All TC implementations — edit here to tune parameters |
| `benchmark/runner.py` | `run_in_container()`, `run_memtier()`, `redis_cli()` — logs every command to `_run_log` |
| `benchmark/parser.py` | Parses raw redis-benchmark and memtier output into `BenchmarkResult` dicts |
| `load_tests/locustfile.py` | Locust user classes: `WorkflowUser` (TC-11), `HotKeyUser` (TC-10), `ProductionWorkloadUser` (TC-24) |
| `analysis/report.py` | HTML report generation, CSV export, matplotlib charts, `check_tc_results()` assertions |
| `analysis/tc_metadata.py` | `TC_METADATA` dict — test names, descriptions, expected results, stakeholder text |
| `monitor/redis_monitor.py` | Periodic INFO snapshot collector (run in a separate terminal during soak) |
| `run_all.py` | CLI entry point — `TC_MAP` + `DEFAULT_TCS`, runs assertions after each TC |
| `results/` | JSON output per TC, `_exec.json` sidecars (executed commands + raw output), gitignored |

## Output Per Run

After each run the `results/` folder contains:
- `TC-NN_<name>_<timestamp>.json` — parsed results for each TC
- `TC-NN_<name>_<timestamp>_exec.json` — every command executed + raw output (used in HTML report)
- `summary_<timestamp>.csv` — flat CSV of all benchmark rows
- `TC-02_curve_*.png`, `TC-19_mst_*.png`, `TC-22_scalability_*.png` — matplotlib charts
- `report_<timestamp>.html` — self-contained HTML report (open in browser)

## HTML Report Features

- Pie chart + run metadata header
- Expandable TC rows (click to open/close, PASS/FAIL/SKIP filter checkboxes)
- Each TC card: description, expected, command, parameters | results table + assertion checks + chart
- "What this means" panel (plain-English stakeholder explanation)
- Executed Commands section: exact `docker exec` command + collapsible raw output per step
- Assertion table: every check with threshold and actual value, colour-coded pass/fail

## Assertions

`check_tc_results(tc_num)` in `analysis/report.py` loads the latest JSON for a TC and runs
per-TC assertions. Returns `(passed, checks)` where each check has `{label, passed, actual, threshold}`.

`run_all.py` calls this after every TC and marks the TC FAIL if any check fails.
Assertion failures print to console: `[FAIL] TC-NN: label: actual (expected threshold)`.

When writing assertions, distinguish:
- **Hard gates** — things that must be true (e.g. `p99 < 5ms`, `ops/sec > 0`)
- **Informational** — diagnostic indicators that are recorded but don't fail the TC
  (e.g. growth factor, comparison between environments)

## TCs That Need Special Docker Config

Restart Redis with a different conf before running these:

```bash
# TC-12 — eviction
docker run -d --name redis-perf -p 6379:6379 \
  -v "$PWD/docker/redis-eviction.conf:/usr/local/etc/redis/redis.conf" \
  redis:7.2-alpine redis-server /usr/local/etc/redis/redis.conf

# TC-13 — RDB snapshot
# use docker/redis-rdb.conf

# TC-14 — AOF (run twice, once per file)
# use docker/redis-aof-always.conf then docker/redis-aof-everysec.conf
```

## TCs Not in Default Flow

| TC | Reason | How to run |
|----|--------|-----------|
| TC-11 | Locust only — raises NotImplementedError if called programmatically | `locust -f load_tests/locustfile.py WorkflowUser ...` |
| TC-15 | 1-hour soak — excluded to keep default run fast | `python run_all.py --tc 15` |
| TC-16 | Requires Redis Sentinel/Cluster | Needs separate cluster setup |
| TC-24 | Locust only | `locust -f load_tests/locustfile.py ProductionWorkloadUser ...` |

## Environment Variables (.env)

| Variable | Default | Description |
|----------|---------|-------------|
| `REDIS_HOST` | `127.0.0.1` | Redis host |
| `REDIS_PORT` | `6379` | Redis port |
| `REDIS_PASSWORD` | _(empty)_ | Auth password (leave empty for local Docker) |
| `REDIS_TLS` | `false` | Enable TLS (set `true` for remote/prod) |
| `REDIS_CONTAINER` | `redis-perf` | Container name used for `docker exec` |
| `DOCKER_NETWORK` | `docker_redis-net` | Docker network for memtier (find with `docker inspect redis-perf`) |
| `RESULTS_DIR` | `results` | Output directory for result files |

## Comparing Runs (Before / After)

Archive a run to a named snapshot, then compare two archives:

```bash
# Save baseline before a change
python run_all.py --save-as baseline

# Make a change (different Redis config, server parameters, etc.)
# then run again
python run_all.py --save-as after-aof

# Compare — shows per-TC, per-command RPS and p99 delta with regression flags
python -m analysis.compare baseline after-aof

# List all available archives
python -m analysis.compare --list
```

Or use the `/compare` Claude skill: `/compare baseline after-aof`

Archives are saved under `results/<label>/` and are **never cleared** by subsequent runs.
The main `results/` folder is still cleared on every `python run_all.py` call.

## Laptop vs Server Parameters

Three TCs have commented-out server values in `benchmark/test_cases.py`:

| TC | Laptop (active) | Server (in comment) |
|----|----------------|---------------------|
| TC-19 | `steps = [1,5,10,25,50,75,100,150]` | `+200,300,500` |
| TC-21 | `requests=200_000` for light workloads | `requests=500_000` |
| TC-25 | `levels = [10,50,100,250,500]` | `+1000,2000` |

## Adding a New Test Case

1. **Implement** — add `tcNN_name() -> dict` in `benchmark/test_cases.py`.
   - Follow the existing docstring format: `TC-NN | Type: ... | Expected: ... | Command: ...`
   - Call `_save("TC-NN_<name>", result_dict)` at the end — this saves the JSON and pops
     the execution log into a `_exec.json` sidecar automatically.
   - For laptop safety: add a `# server: <higher_value>` comment next to any large parameter.

2. **Register** — in `run_all.py`:
   - Import the function at the top.
   - Add `NN: (tcNN_name, "Short description")` to `TC_MAP`.
   - Add `NN` to `DEFAULT_TCS` only if it needs no special config and runs under ~5 min.

3. **Metadata** — add an entry to `analysis/tc_metadata.py`:
   ```python
   NN: {
       "name": "...",
       "type": "...",          # Baseline / Scalability / Stress / Load / etc.
       "category": "...",      # Match a category name from README (e.g. "Scalability Validation")
       "description": "...",  # What the test measures and how
       "expected": "...",     # Concrete expected outcomes / thresholds
       "command": "...",      # The tool command (redis-benchmark / memtier / locust)
       "params": "...",       # Key parameters as a readable string
       "stakeholder": "...",  # Plain-English explanation for non-technical readers
   }
   ```

4. **Assertions** — add a `elif tc_num == NN:` block in `check_tc_results()` in `analysis/report.py`.
   - Use `_c(label, passed, actual, threshold)` for each check.
   - Distinguish hard gates from informational checks (see Assertions section above).

## Observability During Tests

### Grafana (recommended — visual, auto-refresh)

**`http://localhost:3000`** (admin / admin) → Redis Perf → Redis Performance Test Suite

Pre-built dashboard with 26 panels covering throughput, p50/p95/p99 latency, memory,
keyspace hits/misses, evictions, connected clients, RDB persistence, slowlog, and error rate.
Refreshes every 5 seconds. Open this before starting a long TC run.

### Prometheus (raw queries)

**`http://localhost:9090`** → Graph tab → enter a query → Execute

Useful queries to run during a test:

| What | Query |
|------|-------|
| Live throughput | `rate(redis_commands_processed_total[10s])` |
| Memory used | `redis_memory_used_bytes` |
| p99 latency (µs) | `histogram_quantile(0.99, rate(redis_commands_latencies_usec_bucket[10s]))` |
| Connected clients | `redis_connected_clients` |
| Evictions/sec | `rate(redis_evicted_keys_total[10s])` |
| Cache hit rate % | `100 * rate(redis_keyspace_hits_total[1m]) / (rate(redis_keyspace_hits_total[1m]) + rate(redis_keyspace_misses_total[1m]))` |
| BGSAVE in progress | `redis_rdb_bgsave_in_progress` |
| Slowlog length | `redis_slowlog_length` |

Prometheus is most useful for ad-hoc investigation. Grafana is better for watching during a run.
The test suite also auto-queries Prometheus before/after each TC and stores the delta in a
`TC-NN_prom_*.json` sidecar, which appears as a "Server Metrics" table in the HTML report.

### redis-cli (command-line, no browser required)

```bash
# Live latency (updates continuously)
docker exec redis-perf redis-cli --latency

# Latency snapshots every 15s (good for spotting BGSAVE spikes)
docker exec redis-perf redis-cli --latency-history

# Memory and eviction
docker exec redis-perf redis-cli INFO memory
docker exec redis-perf redis-cli INFO stats | findstr evicted

# Slow command log
docker exec redis-perf redis-cli SLOWLOG GET 10

# All metrics, live refresh
docker exec redis-perf redis-cli --stat
```

## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

Rules:
- For codebase questions, first run `graphify query "<question>"` when graphify-out/graph.json exists. Use `graphify path "<A>" "<B>"` for relationships and `graphify explain "<concept>"` for focused concepts. These return a scoped subgraph, usually much smaller than GRAPH_REPORT.md or raw grep output.
- If graphify-out/wiki/index.md exists, use it for broad navigation instead of raw source browsing.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.
- After modifying code, run `graphify update .` to keep the graph current (AST-only, no API cost).
