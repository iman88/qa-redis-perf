# Redis Performance Test Suite

Python framework for Redis performance testing using `redis-benchmark`, `memtier_benchmark`, and Locust.
Test cases covering latency, throughput, scalability, bottleneck analysis, pub/sub, streams, and production readiness.
Orchestrated by `run_all.py` with assertion-driven PASS/FAIL verdicts and a self-contained HTML report.
Run `python run_all.py --list` to see all available test cases.

---

## Quick Start

```bash
# 1. Start Redis (and optional Prometheus)
docker compose -f docker/docker-compose.yml up -d

# 2. Install dependencies
pip install -r requirements.txt

# 3. Configure connection (optional — defaults to localhost:6379)
cp .env.example .env

# 4. Run the default set (no special config required, ~10 min on a laptop)
python run_all.py

# 5. Run specific TCs
python run_all.py --tc 1 2 5

# 6. List all TCs and which ones are in the default set
python run_all.py --list

# 7. Rebuild the report of the latest run (or of a named one: --report baseline)
python run_all.py --report --no-plot
```

Every run writes into its own folder, `results/<timestamp>/` (or `results/<label>/` with `--save-as <label>`),
so a report never mixes results from different runs. The folder holds per-TC JSON, the executed commands with
raw output (`_exec.json`), Prometheus before/after snapshots (`_prom.json`), charts, `summary.csv`, `run.json`
and a self-contained `report.html`. The exit code is 1 if any TC fails, so a run can gate a pipeline.

TC-11 and TC-24 run Locust headless from the same command. Their card in the report links to Locust's own HTML
report (charts over time), saved in the run folder as `TC-NN_locust.html`. The suite samples the Locust process CPU
during the run: one Locust process uses one core, and once it is saturated extra users only queue inside the
client. That run fails as a calibration error instead of reporting client queueing as Redis latency.

## Development

The suite has unit tests that need no Redis or Docker: parsers against real tool output, every check against
the saved results of a real run (including proof that each gate fails when the data breaks it), the report
and the generated test-case catalogue. GitHub Actions runs them with ruff on every push.

```bash
pip install -r requirements-dev.txt
pytest
ruff check . && ruff format --check .
```

---

## Connecting to a Remote Redis (client environment)

If Redis is on the client's internal network, use an SSH tunnel so your tools treat it as localhost:

```bash
# Keep this terminal open — the tunnel stays alive while the session is open
ssh -L 6379:<redis-internal-host>:6379 <user>@<bastion-host>

# In a second terminal — connect through the tunnel
redis-cli -h 127.0.0.1 -p 6379 -a <password> --tls

# Run benchmarks through the tunnel the same way
redis-benchmark -h 127.0.0.1 -p 6379 -a <password> -t get,set -n 100000 -q
```

Background tunnel (no shell prompt):

```bash
ssh -f -N -L 6379:<redis-internal-host>:6379 <user>@<bastion-host>
```

> **Note:** Latency measured through a tunnel includes network round-trip to the bastion.
> For representative benchmark numbers, run the tool from a machine inside the client's infrastructure.

A PowerShell helper is available at `scripts/ssh_tunnel.ps1`.

---

## Test Cases

The full catalogue, with every test case's description, expected outcome, command, parameters and thresholds,
is in [docs/test-cases.md](docs/test-cases.md). It is generated from the test-case files, so it always matches
the code. `python run_all.py --list` prints the same list in the terminal.

| Category | Purpose |
|----------|---------|
| Baseline & Throughput | Establish reference numbers: latency, throughput, payload impact |
| Calibration | Validate that benchmark results are honest, not inflated |
| Blocking Commands | Demonstrate the single-threaded execution risk |
| Realistic Scenarios | Mixed workloads and end-to-end application flows |
| Memory & Persistence | Eviction, RDB snapshots, AOF fsync modes |
| Stability | Soak test and failover resilience |
| Latency SLA Validation | p99 variance across runs; per data-structure tail latency |
| Throughput Ceiling | Maximum sustainable throughput; bandwidth saturation |
| Bottleneck Analysis | CPU seconds per operation: compute vs I/O bottleneck |
| Scalability Validation | Linear efficiency doubling clients; connection overhead |
| Production Readiness | Pass/fail SLA gate; realistic mixed workload |
| Key Expiry & Safe Iteration | TTL expiry overhead; SCAN as the safe KEYS * replacement |
| Pub/Sub & Streams | Pub/Sub delivery rate; Redis Streams XADD/XREAD throughput |

### How a test case is built

Each test case is one file, `benchmark/cases/tcNN_<name>.py`, and every fact about it is typed once:

```python
ID = 23
NAME = "SLA Gate (Pass/Fail)"
CATEGORY = "Production Readiness"
DEFAULT = True  # part of `python run_all.py`

PARAMS = {"commands": ["set", "get"], "requests": 200_000, "clients": 50, "keyspace": 100_000}
THRESHOLDS = {"p95_max_ms": 2.0, "p99_max_ms": 5.0, "min_rps": 50_000}
COMMAND = benchmark_command(PARAMS)  # the command shown in the report is built from PARAMS

DESCRIPTION, EXPECTED, STAKEHOLDER = ...  # prose only; numbers come from PARAMS and THRESHOLDS


def run() -> dict: ...  # executes the workload, returns the data to save
def check(data) -> Checks: ...  # pure assertions on that data, using THRESHOLDS
```

Optional: `results_table(data)`, `key_metric(data)` and `chart(data, path)` control how the report shows it.
To add a test case, copy the closest existing file, give it the next number, run `python -m analysis.catalogue`
and `pytest`. Nothing else needs registering.

Checks are either **hard gates** (a real condition, the TC fails when it is false) or **informational**
(recorded with `passed=True` and threshold `informational`, for values that depend on the environment).
A TC with no checks fails: nothing was verified, and each TC needs at least one hard gate. The special-config TCs
(12-15) first check that the run really happened under their config (keys evicted, save rules on, AOF on), so a run
on the wrong config fails. Real canary runs on `redis-base.conf` are kept as fixtures and must fail on that gate.
A refused write can't pass as throughput: redis-benchmark exits at the first OOM reply and the run fails.

---

## Where to Read Results

| Source | What it Shows | How to Access |
|--------|---------------|---------------|
| **HTML report** | Full per-TC results with thresholds, assertions, charts, server metrics, executed commands | `results/<run>/report.html` — generated after every run |
| **Grafana** | Live throughput, latency, memory, evictions, connections — 26 panels, 5s refresh | `http://localhost:3000` (admin/admin) → Redis Perf folder |
| **Prometheus** | Raw metric queries, ad-hoc investigation | `http://localhost:9090` → Graph tab |
| Console (redis-benchmark) | req/s and full percentile table at test end | Printed to stdout during the run |
| Saved JSON | Parsed results per TC | `results/<run>/TC-NN_<name>.json` |
| Execution log | Exact `docker exec` command + raw tool output per TC step | `results/<run>/TC-NN_<name>_exec.json` |
| Server metrics delta | Prometheus snapshot before/after each TC | `results/<run>/TC-NN_prom.json` |
| Summary CSV | All benchmark rows in one file | `results/<run>/summary.csv` |
| Run status | Start, end and PASS/FAIL/SKIP per TC | `results/<run>/run.json` |
| redis-cli live | Latency, memory, slow commands in terminal | `docker exec redis-perf redis-cli --latency` |

## Prometheus & Grafana

The Docker stack includes **redis-exporter → Prometheus → Grafana**. All three start automatically with `docker compose up`.

**Grafana** at `http://localhost:3000` loads a pre-configured dashboard (Redis Perf folder) with panels for:
throughput (cmd/s), server-side p50/p95/p99 latency, memory usage and fragmentation,
keyspace hit/miss rate, eviction rate, connected and blocked clients, RDB BGSAVE activity, slowlog length, error rate.

**Prometheus** at `http://localhost:9090` accepts raw PromQL queries. Useful ones:

```promql
rate(redis_commands_processed_total[10s])                       -- cmd/s
redis_memory_used_bytes                                         -- memory
histogram_quantile(0.99, rate(redis_commands_latencies_usec_bucket[10s]))  -- p99 latency (µs)
redis_connected_clients                                         -- active connections
rate(redis_evicted_keys_total[10s])                             -- evictions/s
redis_rdb_bgsave_in_progress                                    -- 1 during BGSAVE (TC-13)
redis_slowlog_length                                            -- slow command count (TC-07)
```

The test suite also queries Prometheus automatically — a before/after snapshot is saved as
`results/<run>/TC-NN_prom.json` for every TC and displayed as a "Server Metrics" table in the HTML report.

---

## Docker Configurations

| File | Purpose | Used by |
|------|---------|---------|
| `docker/redis-base.conf` | Default — no persistence, no memory limit | TC-01 → TC-11 |
| `docker/redis-eviction.conf` | `maxmemory 64mb`, `allkeys-lru` | TC-12 |
| `docker/redis-rdb.conf` | RDB snapshots enabled | TC-13 |
| `docker/redis-aof-always.conf` | `appendfsync always` | TC-14 (run 1) |
| `docker/redis-aof-everysec.conf` | `appendfsync everysec` | TC-14 (run 2) |

To switch configuration, restart the container with the relevant config file:

```bash
docker compose -f docker/docker-compose.yml down
docker run -d --name redis-perf -p 6379:6379 \
  -v "$PWD/docker/redis-eviction.conf:/usr/local/etc/redis/redis.conf" \
  redis redis-server /usr/local/etc/redis/redis.conf
```

---

## Performance Terms Glossary

### Latency

**Latency** is the time elapsed from when a client sends a command to when it receives the response. Measured in milliseconds (ms) or microseconds (µs). Lower is better.

**Percentile latency (p50, p95, p99, p999)** — percentiles describe the distribution of latency across all requests, not just the average:

| Percentile | Meaning |
|------------|---------|
| p50 | 50% of requests completed within this time. The median — half were faster, half were slower. |
| p95 | 95% of requests completed within this time. 1 in 20 requests was slower. |
| p99 | 99% of requests completed within this time. 1 in 100 requests was slower. |
| p999 | 99.9% of requests completed within this time. 1 in 1000 requests was slower. |

**Why p99 matters more than average:** The average hides outliers. If 99 requests take 1 ms and 1 takes 500 ms, the average is ~6 ms — which looks fine. But that one slow request causes a timeout or a bad user experience. Production SLAs are always defined on percentiles, not averages.

**Tail latency** refers to the high-percentile values (p99, p999). These are the requests that take longest. In Redis, tail latency spikes are almost always caused by slow commands blocking the single-threaded execution loop (e.g. `KEYS *`, large `LRANGE`).

**Latency variance / Coefficient of Variation (CV)** — measures how consistent latency is across repeated runs. CV = (standard deviation / mean) × 100%. A low CV (< 15%) means Redis behaves predictably. A high CV indicates interference: other processes competing for CPU, background saves, or network jitter.

---

### Throughput

**Throughput** is the number of operations (requests) Redis can process per second. Measured in **req/s** or **ops/sec**. Higher is better, but only meaningful when latency SLAs are also met.

**Maximum Sustainable Throughput (MST)** — the highest throughput at which p99 latency still stays within the agreed SLA. Beyond this point, adding more load increases latency faster than it increases throughput. The MST is the number you report to the client, not the theoretical peak.

**Bandwidth (MB/s)** — the volume of data transferred per second (requests × payload size). Relevant when testing large values. When bandwidth plateaus while req/s is still dropping, the bottleneck has shifted from CPU to network or memory bus.

**Pipelining** — sending multiple commands to Redis in a single network round-trip before waiting for replies. Dramatically increases throughput (10–30×) but is only valid if the application actually uses pipelining. Always run benchmarks with `-P 1` (no pipeline) as the honest baseline.

---

### Concurrency & Connections

**Concurrency / clients** — the number of simultaneous connections actively sending commands. Increasing concurrency increases throughput up to the saturation point, then causes latency to climb.

**Saturation point (knee point)** — the concurrency level where the throughput curve flattens and the latency curve starts rising sharply. Adding more clients beyond this point hurts latency without gaining throughput. TC-02 and TC-19 locate this point.

**Scalability efficiency** — measures how well throughput scales with concurrency: `actual_rps / (baseline_rps × clients) × 100%`. 100% = perfect linear scaling. Redis is single-threaded for command execution, so efficiency naturally degrades as clients compete for the one execution slot. TC-22 quantifies this degradation.

**Connection overhead** — each TCP connection consumes OS resources (file descriptors, memory, scheduler slots). At very high connection counts (1000+), the overhead of managing connections itself adds latency even for idle clients. TC-25 measures where this becomes visible.

---

### Bottleneck Analysis

**Bottleneck** — the component that limits overall throughput. In Redis it is usually one of: CPU (command execution), network bandwidth (large payloads), memory bandwidth (very large datasets), or the client tool itself.

**CPU-bound** — the Redis server CPU is the limiting factor. Identified when `used_cpu_sys` rises steeply during load and adding more network bandwidth does not improve throughput. Typical cause: complex commands, large Lua scripts, or too many small commands.

**I/O-bound / Network-bound** — the network link between the client and server is saturated. Identified when throughput (req/s) drops proportionally with payload size but effective bandwidth (MB/s) stays flat. TC-20 detects this.

**O(n) complexity** — a command whose execution time grows linearly with the size of the data structure (n = number of elements). Examples: `KEYS *`, `LRANGE 0 -1`, `SMEMBERS` on a large set. Because Redis is single-threaded, a single O(n) command blocks every other client for the entire duration. TC-07 and TC-08 demonstrate this effect.

**Hot key** — a single key that receives a disproportionate share of traffic. Because Redis serialises all commands, concurrent access to a hot key does not parallelise — every client queues behind the previous one. TC-10 measures the contention cost.

---

### Keyspace & Data

**Keyspace** — the full set of keys stored in Redis. `-r N` in redis-benchmark distributes operations across N random keys instead of writing and reading the same key repeatedly. Always use `-r` to simulate a realistic access pattern; without it, all operations hit a single key that stays warm in CPU cache, giving unrealistically low latency.

**Payload / value size** — the size of the data stored per key. The default in redis-benchmark is 3 bytes — unrealistically small. Always set `-d` to match the actual value size in your application.

**TTL (Time To Live)** — an expiry time set on a key. When the TTL reaches zero, Redis deletes the key. Mass expiry of many keys in a short window consumes CPU and can cause a brief latency spike.

**Eviction** — when `maxmemory` is reached, Redis removes existing keys (according to the eviction policy, e.g. `allkeys-lru`) to make room for new writes. Active eviction adds overhead to every write command and increases p99. TC-12 measures this effect.

---

### Persistence

**RDB (Redis Database Backup)** — a point-in-time snapshot of all data, written to disk via `BGSAVE`. Redis forks a child process to write the snapshot, which briefly doubles memory usage (copy-on-write) and can cause a p99 spike on the parent. TC-13 measures the spike.

**AOF (Append-Only File)** — every write command is appended to a log file. `appendfsync always` flushes to disk after every command (safest, slowest). `appendfsync everysec` flushes once per second (recommended trade-off). TC-14 quantifies the throughput and latency difference between the two modes.

---

### Stability & Resilience

**Soak test / endurance test** — a test that runs at sustained load for an extended period (1+ hours) to detect problems that only appear over time: memory leaks (steadily rising `used_memory`), gradual latency drift, connection pool exhaustion, or log file growth.

**Latency drift** — a slow, steady increase in p99 over the course of a soak test. Often indicates a memory leak, increasing garbage collection pressure (in client-side code), or a growing internal data structure in Redis (e.g. an unbounded list or sorted set).

**Failover** — the process of promoting a replica to become the new primary after the primary fails. During failover there is a window of unavailability (typically 1–30 seconds in Sentinel, sub-second in Cluster). TC-16 measures the error rate and recovery time during this window.

**SLA (Service Level Agreement)** — a contractual commitment on performance: e.g. "p99 latency < 5 ms and throughput > 50k req/s". TC-23 implements a pass/fail gate that checks results against configurable SLA thresholds — fail means the system is not production-ready under those conditions.

---

## Project Structure

```
.
├── benchmark/
│   ├── cases/             # One file per test case: tcNN_<name>.py (params, thresholds, run, check, prose)
│   ├── case.py            # The test-case contract, loader, Checks and report building blocks
│   ├── steps.py           # Shared workload steps: bench(), background traffic, key seeding, INFO fields
│   ├── results.py         # Run folders: save and load results, sidecars, run.json
│   ├── runner.py          # run_in_container(), run_memtier(), redis_cli() + execution log
│   ├── parser.py          # Parses redis-benchmark and memtier output into BenchmarkResult dicts
│   └── prometheus.py      # Prometheus snapshot/delta helpers (before/after each TC)
├── load_tests/
│   └── locustfile.py      # WorkflowUser (TC-11), HotKeyUser (TC-10), ProductionWorkloadUser (TC-24)
├── monitor/
│   └── redis_monitor.py   # Periodic INFO snapshot collector (run in separate terminal)
├── analysis/
│   ├── report.py          # Renders the HTML report from the case modules and a run folder
│   ├── templates/         # report.html and tc_card.html (layout and styles)
│   ├── summary.py         # Console table and summary.csv
│   └── catalogue.py       # Generates docs/test-cases.md from the case modules
├── docs/
│   └── test-cases.md      # Generated test-case catalogue
├── tests/                 # Unit tests (pytest) + fixtures from a real run; no Redis needed
├── .github/workflows/
│   └── ci.yml             # ruff + pytest on Python 3.11 and 3.13
├── docker/
│   ├── docker-compose.yml # Redis + redis-exporter + Prometheus + Grafana
│   ├── prometheus.yml     # Prometheus scrape config (5s interval)
│   ├── redis-base.conf    # Default Redis config (no persistence, no memory limit)
│   ├── redis-eviction.conf    # maxmemory 64mb + allkeys-lru (TC-12)
│   ├── redis-rdb.conf         # RDB snapshots enabled (TC-13)
│   ├── redis-aof-always.conf  # appendfsync always (TC-14 run 1)
│   ├── redis-aof-everysec.conf# appendfsync everysec (TC-14 run 2)
│   └── grafana/
│       ├── provisioning/  # Auto-loaded datasource + dashboard config
│       └── dashboards/
│           └── redis-perf.json  # Pre-built 26-panel Grafana dashboard
├── .claude/
│   └── commands/
│       └── run-tc.md      # /run-tc skill — run TCs, list, report, add new TC guide
├── scripts/
│   └── ssh_tunnel.ps1     # SSH tunnel helper for remote Redis
├── results/               # git-ignored; one folder per run, never cleared:
│   └── <timestamp|label>/ #   TC-NN_<name>.json, _exec.json, TC-NN_prom.json, TC-NN_chart.png,
│                          #   summary.csv, run.json, report.html
├── run_all.py             # CLI entry point: loads the cases, runs them, checks, report, exit code
├── pyproject.toml         # pytest and ruff settings
├── requirements.txt       # runtime dependencies (pinned)
├── requirements-dev.txt   # + pytest, ruff (pinned)
└── .env.example           # All environment variables with defaults and descriptions
```

---

## Planned Test Cases (TODO)

The following TCs are identified as valuable additions but not yet implemented.
See "How a test case is built" above, or use `/run-tc add` in Claude Code.

| ID | Name | Category | What it measures | Why useful |
|----|------|----------|-----------------|------------|
| TC-30 | MULTI/EXEC Transaction Overhead | Production Readiness | Compare atomic `MULTI/EXEC` block vs equivalent pipelined commands. Measures the latency cost of Redis transactions. | Many apps use transactions for atomicity — knowing the overhead helps decide whether to use them or accept the race condition. |
| TC-31 | Memory Fragmentation Under Churn | Memory & Persistence | Write 500k keys with short TTLs, let them expire, measure `mem_fragmentation_ratio` before and after. | High-churn caches accumulate allocator fragmentation over time. Shows whether a `MEMORY PURGE` or restart is needed after heavy expiry workloads. |

## License

Created by **Ionut Man** ([github.com/iman88](https://github.com/iman88)) to show his work in performance
testing.

Open to use under the [Apache License 2.0](LICENSE): use it, change it, build on it, including
commercially. If you redistribute it or something based on it, keep the [`NOTICE`](NOTICE) file,
which credits the author:

> Based on qa-redis-perf by Ionut Man (https://github.com/iman88)

## 🔄 Maintenance & planned updates

> Versions in this repo are pinned or locked, so nothing changes by itself, but pinned versions age. The table
> says when each component needs a look. Checked on 2026-11-13. To run the maintenance, ask Claude to "run maintenance"
> (the `maintain` skill).

| Component | Current version | End of life / event | Action needed | Urgency |
|---|---|---|---|---|
| Monitoring images | redis_exporter v1.97.0, prometheus v3.16.0, grafana 13.3.1, each pinned by digest in `docker/docker-compose.yml` | — | Move up together, check the Grafana provisioning still loads | Next quarterly update |
| memtier_benchmark | 2.6.1, pinned by digest in `benchmark/runner.py` | — | Before/after on 2026-11-13 vs the old `:latest`: TC-09 +25% req/s (p99 3.84 → 2.99 ms), TC-10 +26% (p99 4.26 → 3.02 ms). Always benchmark a new version before and after with `--save-as` and compare the two reports | Next quarterly update |
| Redis server | `redis:7.2-alpine` | 7.2 supported until Dec 2029 (latest 7.2.17) | Pin the digest. Redis 8.x is current (8.10): benchmark it as a new, labelled baseline (`--save-as`), never as a silent swap | Plan |
| Python | 3.11+ (local 3.15.2) | 3.11 until Oct 2027, 3.12 until Oct 2028 | Require 3.12+ in README and CLAUDE.md | Before Oct 2027 |
| Python packages | redis-py 8.1.0, Locust 2.47.0, psutil 7.2.2 (Locust CPU gate), matplotlib 3.11.2, rich 15.0.0, python-dotenv 1.2.4; dev: pytest 9.2.0, ruff 0.17.6 | — | Bumped on 2026-11-13 so they install on Python 3.15; pandas removed 2026-11-30 (never imported); CI runs the unit tests on 3.11 and 3.13 | Next quarterly update |
| GitHub Actions | actions/checkout v7.0.1, actions/setup-python v7.1.0, pinned by commit SHA in `.github/workflows/ci.yml` | — | Move to new releases by SHA | Next quarterly update |
| Known flaky checks | TC-17 (p99 CV < 15%) | — | On a laptop TC-17 fails most runs (CV 15.8-29.1%): load generator and Redis share the CPU. Give it a quiet machine or a looser limit. TC-21 was listed here too, but it was a test bug, not noise: its "light GET" read the 100 KB value TC-20 leaves in `key:__rand_int__`. Fixed 2026-11-30 (TC-21 resets the key first); it then passed 3 of 3 runs | Plan |
