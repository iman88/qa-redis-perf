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

# 4. Run the default set (TCs 1-10, 17-23, 25-29 — no special config required, ~35 min on laptop)
python run_all.py

# 5. Run specific TCs
python run_all.py --tc 1 2 5

# 6. List all TCs with descriptions
python run_all.py --list

# 7. Report only (from already-saved results, no re-run)
python run_all.py --report --no-plot
```

For Locust-based TCs (TC-11, TC-24):

```bash
locust -f load_tests/locustfile.py WorkflowUser --headless -u 50 -r 10 --run-time 60s     # TC-11
locust -f load_tests/locustfile.py ProductionWorkloadUser --headless -u 100 -r 20 --run-time 120s  # TC-24
```

Each run clears `results/` first, then saves per-TC JSON + execution sidecars (`_exec.json`) + Prometheus snapshots (`_prom.json`).
After all TCs finish: CSV summary, matplotlib charts, and a self-contained HTML report.

Add `--save-as <label>` to archive the run for later comparison:

```bash
python run_all.py --save-as baseline
# ... make a change ...
python run_all.py --save-as after-change
python -m analysis.compare baseline after-change   # or /compare skill
```

Archives live under `results/<label>/` and are never auto-cleared.

**Sample output** (`/compare run1 run2` — two back-to-back identical runs, no config change):

```
                          run1  vs  run2
TC     Command        RPS(run1)  RPS(run2)  RPS delta  p99 ms(run1)  p99 ms(run2)  p99 delta  Regression
TC-01  GET             23,491     22,994      -2.1%       0.095         0.095         +0.0%
TC-01  SET             23,458     22,701      -3.2%       0.095         0.103         +8.4%
TC-02  GET@50 clients 173,400    170,700      -1.6%       0.439         0.463         +5.5%
TC-02  SET@50 clients 175,100    162,400      -7.2%       0.415         0.631        +52.0%    p99 +52.0%
TC-20  GET@4KB        127,800    144,500     +13.1%       0.799         0.455        -43.1%
TC-20  SET@10KB       131,500    151,900     +15.5%       0.775         0.455        -41.3%
...

[!] REGRESSIONS DETECTED (1):
    - TC-02 SET@50: p99 +52.0%
```

**How to read this:**
- The one flagged regression (TC-02 SET p99 +52%) is 0.415 ms → 0.631 ms — still well under 1 ms and within normal Docker/laptop run-to-run noise. Not a real problem.
- The +13–15% throughput improvements in TC-20 are similarly just scheduler variance between runs.
- This comparison is most useful when there is a **real change** between runs — a different Redis config, `maxmemory` setting, or server vs laptop hardware. Identical runs like this establish the noise floor: any delta smaller than ~15% is background variance, not a meaningful signal.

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

| Category | TCs | Purpose |
|----------|-----|---------|
| Baseline & Throughput | 1–3 | Establish reference numbers: latency, throughput, payload impact |
| Calibration | 4–6 | Validate that benchmark results are honest, not inflated |
| Blocking Commands | 7–8 | Demonstrate the single-threaded execution risk |
| Realistic Scenarios | 9–11 | Mixed workloads and end-to-end application flows |
| Memory & Persistence | 12–14 | Eviction, RDB snapshots, AOF fsync modes |
| Stability | 15–16 | Soak test and failover resilience |
| Latency SLA Validation | 17–18 | p99 variance across runs; per data-structure tail latency |
| Throughput Ceiling | 19–20 | Maximum sustainable throughput; bandwidth saturation |
| Bottleneck Analysis | 21 | CPU seconds per operation — compute vs I/O bottleneck |
| Scalability Validation | 22, 25 | Linear efficiency doubling clients; connection overhead |
| Production Readiness | 23–24 | Pass/fail SLA gate; realistic mixed workload |
| Key Expiry & Safe Iteration | 26–27 | TTL expiry overhead; SCAN as the safe KEYS * replacement |
| Pub/Sub & Streams | 28–29 | Pub/Sub delivery rate; Redis Streams XADD/XREAD throughput |

---

### Baseline & Throughput

| ID | Test Name | Type | Description | Expected Metrics | Command / Tool |
|----|-----------|------|-------------|------------------|----------------|
| TC-01 | SET/GET Baseline Latency | Baseline | Establishes a reference latency/throughput for basic operations with no pipelining and a single connection. | p50 < 0.5 ms, p99 < 1 ms on localhost. Record req/s as the baseline for all subsequent comparisons. | `redis-benchmark -t set,get -n 100000 -c 1 -P 1 -q` |
| TC-02 | Concurrency Saturation Point | Scalability | Finds the concurrency level where throughput plateaus and p99 latency climbs sharply. | req/s rises then flattens; p99 stable until a knee point, then climbs sharply. Identifies the optimal concurrency ceiling. | `redis-benchmark -t get,set -n 500000 -c {1,10,50,100,500} -q` (one run per value) |
| TC-03 | Payload Size Impact | Load | Measures how value size affects throughput and latency across 64 B → 10 KB. | Throughput decreases as payload grows. Document the percentage drop at each size relative to TC-01. | `redis-benchmark -t set,get -n 100000 -c 50 -d {64,512,1024,10240} -q` |

---

### Calibration

| ID | Test Name | Type | Description | Expected Metrics | Command / Tool |
|----|-----------|------|-------------|------------------|----------------|
| TC-04 | Pipelining Effect | Calibration | Quantifies the artificial throughput boost from pipelining vs. a single command per round-trip. | `-P 16` shows multi-x higher req/s than `-P 1`. Use `-P 1` as the honest baseline unless the application pipelines. | `redis-benchmark -t set -n 100000 -c 50 -P {1,8,16} -q` |
| TC-05 | Single-Key vs Distributed Keyspace | Calibration | Shows the latency difference between hitting one hot key and a realistic 1M-key distribution. | Distributed run is slightly slower and more realistic. Single-key run is over-optimistic due to CPU cache effects. | `redis-benchmark -t set,get -n 100000 -c 50 [-r 1000000] -q` |
| TC-06 | Client-Side Bottleneck Check | Calibration | Confirms the Redis server is the limiting factor, not the benchmark tool itself. | If req/s rises with more client threads, the single-thread client was the bottleneck — not Redis. | `redis-benchmark -t get -n 1000000 -c 100 --threads {1,4,8} -q` |

---

### Blocking Commands

| ID | Test Name | Type | Description | Expected Metrics | Command / Tool |
|----|-----------|------|-------------|------------------|----------------|
| TC-07 | Blocking O(n) Command Under Load | Stress | Fires `KEYS *` on a large keyspace during steady GET traffic to demonstrate how one slow command stalls all clients. | Visible p99 spike on normal GET commands while `KEYS *` runs. `SLOWLOG` captures the offending command with duration. | `redis-benchmark` (background) + `redis-cli KEYS '*'` in parallel; monitor with `redis-cli --latency` |
| TC-08 | Large Data Structure O(n) Reads | Stress | Tests latency of `LRANGE` (full list) and `SMEMBERS` on 50K-element collections. | Latency grows linearly with collection size. Full `LRANGE` visibly blocks the server longer than a partial range. | `redis-cli LRANGE biglist 0 -1` / `redis-cli SMEMBERS bigset` (timed) |

---

### Realistic Scenarios

| ID | Test Name | Type | Description | Expected Metrics | Command / Tool |
|----|-----------|------|-------------|------------------|----------------|
| TC-09 | Mixed 80/20 Read-Write Workload | Load | Simulates a realistic cache pattern (4 GETs per SET) instead of isolated commands. | Combined p50/p95/p99 and req/s representative of production read-heavy cache traffic. | `memtier_benchmark --ratio=1:4 -c 50 -t 4 --test-time=60 --key-pattern=R:R` |
| TC-10 | Hot Key Contention | Stress | Heavy concurrent access concentrated on 2 keys — simulates hot-key contention. | Throughput may cap lower than distributed access; p99 increases under contention. | `memtier_benchmark --key-maximum=2 -c 50 -t 4 --test-time=60` |
| TC-11 | End-to-End Sequential Workflow | Scenario | Measures full-flow latency: read session → check rate limit → write cache → publish event. Reproduces real application behavior rather than isolated commands. | Per-step and end-to-end p95/p99 per virtual user under 50 concurrent users. | Locust: `locust -f load_tests/locustfile.py WorkflowUser --headless -u 50 -r 10 --run-time 60s` |

---

### Memory & Persistence

| ID | Test Name | Type | Description | Expected Metrics | Command / Tool |
|----|-----------|------|-------------|------------------|----------------|
| TC-12 | Eviction Under maxmemory | Stress | Fills memory past the configured limit and measures latency while LRU eviction is active. | Latency rises when eviction triggers; `evicted_keys` increments in `INFO stats`. | `redis-benchmark -t set` (fill) + `redis-cli INFO stats`; requires `docker/redis-eviction.conf` |
| TC-13 | RDB Snapshot Latency Spike | Load | Measures the latency spike caused by `BGSAVE` (fork + snapshot) during active traffic. | Visible p99 spike at `BGSAVE` moment; `rdb_last_bgsave_status ok` and fork duration logged in `INFO persistence`. | Steady traffic via `redis-benchmark` + `redis-cli BGSAVE`; monitor with `redis-cli --latency-history`; requires `docker/redis-rdb.conf` |
| TC-14 | AOF fsync: always vs everysec | Configuration Comparison | Compares throughput and latency between `appendfsync always` and `appendfsync everysec`. | `always` shows lower throughput and higher latency than `everysec`; quantify the trade-off in req/s and p99. | `redis-benchmark -t set -n 200000 -c 50 -q`; run once per config (`docker/redis-aof-always.conf` and `docker/redis-aof-everysec.conf`) |

---

### Latency SLA Validation

| ID | Test Name | Type | Description | Expected Metrics | Command / Tool |
|----|-----------|------|-------------|------------------|----------------|
| TC-17 | Tail Latency Repeatability | Latency | Runs the same baseline workload five times and measures p99 coefficient of variation (CV). Predictable Redis has low variance. | p99 CV < 15% per command → verdict STABLE. CV ≥ 15% → UNSTABLE, indicating noisy neighbour or GC interference. | `redis-benchmark -t set,get -n 100000 -c 50 -P 1` × 5 |
| TC-18 | Per Data-Structure Latency Profile | Latency | Measures p95/p99 for STRING, HASH, LIST, SORTED SET, and INCR under identical 50-client load. Identifies which structure produces the worst tail latency. | All p99 < 2 ms on localhost. Ranked table shows relative per-structure latency cost. | `redis-benchmark -t {set,get \| hset \| lpush,lrange_100 \| zadd,zpopmin \| incr} -n 100000 -c 50` |

---

### Throughput Ceiling

| ID | Test Name | Type | Description | Expected Metrics | Command / Tool |
|----|-----------|------|-------------|------------------|----------------|
| TC-19 | Maximum Sustainable Throughput | Throughput | Incrementally increases concurrency until GET p99 exceeds the SLA threshold (default 5 ms). Reports the MST — the highest req/s at which the SLA is still met — and the concurrency knee point. | MST and knee-point concurrency clearly identified. Chart generated: p99 vs concurrency with SLA line annotated. | `redis-benchmark -t set,get -n 200000 -c {1,5,10,25,50,75,100,150,200,300,500}` |
| TC-20 | Bandwidth Saturation | Throughput / Bottleneck | Ramps payload from 1 KB to 100 KB and tracks effective throughput (req/s) and bandwidth (MB/s). Finds the size at which network or memory bandwidth — not CPU — becomes the bottleneck. | req/s drops with payload; effective MB/s plateaus at the bandwidth ceiling. The plateau identifies the bottleneck type. | `redis-benchmark -t set,get -n 50000 -c 50 -d {1024,4096,10240,51200,102400}` |

---

### Bottleneck Analysis

| ID | Test Name | Type | Description | Expected Metrics | Command / Tool |
|----|-----------|------|-------------|------------------|----------------|
| TC-21 | CPU Overhead per Command Type | Bottleneck Analysis | Captures `used_cpu_sys` / `used_cpu_user` delta from `INFO server` before and after three workloads: light GET, light SET, and heavy SET with 10 KB payload. Computes CPU seconds per 1k operations. | Heavy payload shows higher `cpu_sys` per op than simple GET/SET. Ratio quantifies whether the bottleneck is compute or I/O. | `redis-benchmark` for each workload + `redis-cli INFO server` snapshots |

---

### Scalability Validation

| ID | Test Name | Type | Description | Expected Metrics | Command / Tool |
|----|-----------|------|-------------|------------------|----------------|
| TC-22 | Linear Scalability Efficiency | Scalability Validation | Doubles concurrency at each step (1 → 2 → 4 → … → 128) and computes efficiency: `actual_rps / (baseline_rps × clients) × 100%`. Finds how well Redis scales and where the single-threaded ceiling appears. | Efficiency > 80% = good scalability. < 50% = contention or CPU ceiling. Bar chart generated: green/orange/red per level. | `redis-benchmark -t get -n 300000 -c {1,2,4,8,16,32,64,128} -r 100000` |
| TC-25 | Connection Exhaustion | Scalability / Bottleneck | Ramps active connections from 10 → 2 000 and tracks p99 growth factor vs the 10-connection baseline. Finds where OS scheduler overhead and Redis client-tracking cost become visible in latency. | p99 stable up to ~500 connections; growth factor > 2× signals overhead. | `redis-benchmark -t get -n {c×1000} -c {10,50,100,250,500,1000,2000} -r 100000` |

---

### Production Readiness

| ID | Test Name | Type | Description | Expected Metrics | Command / Tool |
|----|-----------|------|-------------|------------------|----------------|
| TC-23 | SLA Gate (Pass/Fail) | Production Readiness | Configurable pass/fail gate: runs a standard 50-client SET/GET workload and checks each result against SLA thresholds. Designed as the final CI check before a release. Defaults: p95 < 2 ms, p99 < 5 ms, throughput > 50k req/s. | PASS: all thresholds met. FAIL: lists every breach with the actual vs allowed value. Exit code 1 on failure (CI-friendly). | `redis-benchmark -t set,get -n 200000 -c 50 -r 100000` |
| TC-24 | Realistic Production Workload | Production Readiness / Scenario | Mixed data-structure load across 100 virtual users: 70% GET (string cache), 15% SET (string cache), 8% HGET (session), 5% ZADD (leaderboard), 2% INCR (rate-limit counter). Measures p95/p99 per operation type. | Holistic p95/p99 across all operation types. Identifies the slowest path in a realistic app profile. | Locust: `locust -f load_tests/locustfile.py ProductionWorkloadUser --headless -u 100 -r 20 --run-time 120s` |

---

### Stability

| ID | Test Name | Type | Description | Expected Metrics | Command / Tool |
|----|-----------|------|-------------|------------------|----------------|
| TC-15 | Soak / Endurance Test | Endurance | Sustained 80/20 traffic for 1 hour to detect memory leaks or gradual latency degradation. | Stable p99 and flat `used_memory` over the full run. Any upward drift in latency or memory indicates a leak. | `memtier_benchmark --test-time=3600 -c 50 -t 4 --key-maximum=100000` (use `--test-time=300` for smoke) |
| TC-16 | Failover Resilience | Resilience | Measures error rate and recovery time during a Sentinel or Cluster failover triggered under live traffic. | Bounded error window; failover duration and post-failover latency recorded. Requires Redis Sentinel or Cluster. | Run traffic, then `redis-cli SHUTDOWN` on master or `SENTINEL failover <name>`; observe errors in client output |

---

## Where to Read Results

| Source | What it Shows | How to Access |
|--------|---------------|---------------|
| **HTML report** | Full per-TC results with assertions, charts, server metrics, executed commands | `results/report_*.html` — auto-generated after every run |
| **Compare** | Per-TC, per-command RPS and p99 delta between two runs, regression detection | `python -m analysis.compare <label_a> <label_b>` or `/compare` skill |
| **Grafana** | Live throughput, latency, memory, evictions, connections — 26 panels, 5s refresh | `http://localhost:3000` (admin/admin) → Redis Perf folder |
| **Prometheus** | Raw metric queries, ad-hoc investigation | `http://localhost:9090` → Graph tab |
| Console (redis-benchmark) | req/s and full percentile table at test end | Printed to stdout during the run |
| Saved JSON | Parsed results per TC | `results/TC-NN_<name>_*.json` |
| Execution log | Exact `docker exec` command + raw tool output per TC step | `results/TC-NN_*_exec.json` |
| Server metrics delta | Prometheus snapshot before/after each TC | `results/TC-NN_prom_*.json` |
| Summary CSV | All benchmark rows in one file | `results/summary_*.csv` |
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
`results/TC-NN_prom_*.json` for every TC and displayed as a "Server Metrics" table in the HTML report.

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
│   ├── test_cases.py      # All 25 TC implementations
│   ├── runner.py          # run_in_container(), run_memtier(), redis_cli() + execution log
│   ├── parser.py          # Parses redis-benchmark and memtier output into BenchmarkResult dicts
│   └── prometheus.py      # Prometheus snapshot/delta helpers (before/after each TC)
├── load_tests/
│   ├── locustfile.py      # WorkflowUser (TC-11), HotKeyUser (TC-10), ProductionWorkloadUser (TC-24)
│   └── config.py          # Shared Locust config
├── monitor/
│   └── redis_monitor.py   # Periodic INFO snapshot collector (run in separate terminal)
├── analysis/
│   ├── report.py          # HTML report, CSV export, matplotlib charts, check_tc_results() assertions
│   ├── tc_metadata.py     # TC_METADATA dict — names, descriptions, expected, stakeholder text
│   └── compare.py         # Load two archives, compute RPS/p99 deltas, flag regressions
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
│       ├── run-tc.md      # /run-tc skill — run TCs, list, report, add new TC guide
│       └── compare.md     # /compare skill — compare two archives, detect regressions
├── scripts/
│   └── ssh_tunnel.ps1     # SSH tunnel helper for remote Redis
├── results/               # Per-run output — cleared on every run (git-ignored):
│   │                      #   TC-NN_<name>_*.json       — parsed results
│   │                      #   TC-NN_*_exec.json         — executed commands + raw output
│   │                      #   TC-NN_prom_*.json         — Prometheus before/after snapshot
│   │                      #   TC-NN_*.png               — matplotlib charts
│   │                      #   summary_*.csv             — flat benchmark rows
│   │                      #   report_*.html             — self-contained HTML report
│   └── <label>/           # Named archives (--save-as) — never auto-cleared
├── run_all.py             # Main CLI entry point — TC_MAP, DEFAULT_TCS, assertion runner
├── requirements.txt
└── .env.example           # All environment variables with defaults and descriptions
```

---

## Planned Test Cases (TODO)

The following TCs are identified as valuable additions but not yet implemented.
Use `/run-tc add` in Claude Code for step-by-step implementation guidance.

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
| memtier_benchmark | 2.6.1, pinned by digest in `benchmark/runner.py` | — | Before/after on 2026-11-13 vs the old `:latest`: TC-09 +25% req/s (p99 3.84 → 2.99 ms), TC-10 +26% (p99 4.26 → 3.02 ms). Always compare a new version with `--save-as` + `/compare` | Next quarterly update |
| Redis server | `redis:7.2-alpine` | 7.2 supported until Dec 2029 (latest 7.2.17) | Pin the digest. Redis 8.x is current (8.10): benchmark it as a new, labelled baseline (`--save-as`), never as a silent swap | Plan |
| Python | 3.11+ (local 3.15.2) | 3.11 until Oct 2027, 3.12 until Oct 2028 | Require 3.12+ in README and CLAUDE.md | Before Oct 2027 |
| Python packages | redis-py 8.1.0, Locust 2.47.0, pandas 3.1.1, matplotlib 3.11.2, rich 15.0.0, python-dotenv 1.2.4 | — | Bumped on 2026-11-13 so they install on Python 3.15 (the old pins had no 3.15 wheels); TC-01 to TC-29 default set and the report run on them | Next quarterly update |
| Known flaky checks | TC-17 (p99 CV < 15%) and TC-21 (heavy SET uses more `cpu_sys` than light GET) | — | On a laptop, TC-17 failed in 2 of 3 runs (CV 15.8-29.1%) and TC-21 in all 3 (GET 0.013-0.019 vs SET-10K 0.004-0.005 per 1k). Neither uses memtier. Review the TC-21 assumption under Docker on Windows, and give TC-17 a quiet machine or a looser limit | Plan |
