"""
TC_METADATA — static definitions for all test cases.
Each entry drives the "Test Definition" panel in the HTML report.
"""

TC_METADATA: dict[int, dict] = {
    1: {
        "name": "SET/GET Baseline Latency",
        "type": "Baseline",
        "category": "Baseline & Throughput",
        "description": (
            "Establishes a reference latency/throughput for basic SET and GET operations "
            "using a single connection and no pipelining. All other TCs are compared against this baseline."
        ),
        "expected": "p50 < 0.5 ms, p99 < 1 ms on localhost. Records the baseline req/s for all subsequent comparisons.",
        "command": "redis-benchmark -t set,get -n 100,000 -c 1 -P 1",
        "params": "requests=100,000 | clients=1 | pipeline=1 | payload=3 B",
        "stakeholder": (
            "This measures a single connection sending requests one at a time — "
            "the simplest possible workload and the reference point every other test is compared against. "
            "If this number drops between runs, the server itself has regressed, not the workload."
        ),
    },
    2: {
        "name": "Concurrency Saturation Point",
        "type": "Scalability",
        "category": "Baseline & Throughput",
        "description": (
            "Finds the concurrency level where throughput plateaus and p99 latency climbs sharply. "
            "Runs the same workload at 1, 10, 50, 100, and 500 clients and plots the curve."
        ),
        "expected": "req/s rises then flattens; p99 stable until a knee point, then climbs sharply. Identifies the optimal concurrency ceiling.",
        "command": "redis-benchmark -t set,get -n 500,000 -c {1,10,50,100,500}",
        "params": "requests=500,000 | clients: 1 / 10 / 50 / 100 / 500",
        "stakeholder": (
            "Like opening additional service windows at a bank — at some point adding more windows stops helping "
            "because requests arrive faster than any new window can clear them. "
            "This test finds exactly where that point is for Redis, directly answering how many "
            "application servers can connect to a single Redis node before response times begin to degrade."
        ),
    },
    3: {
        "name": "Payload Size Impact on Throughput",
        "type": "Load",
        "category": "Baseline & Throughput",
        "description": (
            "Measures how value size affects throughput and latency across 64 B to 10 KB. "
            "Reveals where serialisation or network bandwidth becomes the bottleneck."
        ),
        "expected": "Throughput decreases as payload grows. Document the percentage drop at each size relative to TC-01.",
        "command": "redis-benchmark -t set,get -n 100,000 -c 50 -d {64,512,1024,10240}",
        "params": "requests=100,000 | clients=50 | payloads: 64 B / 512 B / 1 KB / 10 KB",
        "stakeholder": (
            "A delivery system can move many small packages per hour, but throughput drops when packages are large and heavy. "
            "If the application stores large objects such as images or JSON documents, "
            "the real throughput will be much lower than benchmarks that use tiny values. "
            "This test reveals the true capacity for the actual data sizes used in production."
        ),
    },
    4: {
        "name": "Pipelining Effect (Calibration)",
        "type": "Calibration",
        "category": "Calibration",
        "description": (
            "Quantifies the artificial throughput boost from pipelining. "
            "Pipelining sends multiple commands in one round-trip and inflates req/s — "
            "only valid if the application actually pipelines."
        ),
        "expected": "-P 16 shows 10-30x higher req/s than -P 1. Always use -P 1 as the honest baseline.",
        "command": "redis-benchmark -t set -n 100,000 -c 50 -P {1,8,16}",
        "params": "requests=100,000 | clients=50 | pipeline: 1 / 8 / 16",
        "stakeholder": (
            "Some vendors quote impressive benchmark numbers using a 'bulk order' shortcut that most applications never use. "
            "This test shows how much those numbers are inflated. "
            "We always benchmark with pipelining disabled (P=1) to report honest, comparable figures — "
            "the kind you will actually see in production."
        ),
    },
    5: {
        "name": "Single-Key vs Distributed Keyspace",
        "type": "Calibration",
        "category": "Calibration",
        "description": (
            "Compares a hot single-key workload against a realistic 1M-key distribution. "
            "On bare-metal, single-key benefits from CPU L1 cache effects and is artificially fast. "
            "In Docker or virtualised environments (WSL2, Hyper-V) that cache advantage disappears — "
            "distributed can equal or outperform single-key because 50 clients serialising on one key "
            "creates more internal contention than spreading across many keys."
        ),
        "expected": (
            "Bare-metal: single-key faster (CPU cache effect). "
            "Docker/VM: distributed may be equal or faster (cache effect absent, single-key contention visible). "
            "Both keyspace modes must produce results; the comparison is recorded informationally."
        ),
        "command": "redis-benchmark -t set,get -n 100,000 -c 50 [-r 1,000,000]",
        "params": "requests=100,000 | clients=50 | keyspace: single key / 1,000,000 keys",
        "stakeholder": (
            "This test compares two scenarios: everyone requesting the exact same record (unrealistic) "
            "versus requests spread across a million different records (realistic). "
            "On a dedicated server the single-record scenario is artificially fast due to CPU caching. "
            "In a Docker or cloud VM environment that advantage disappears — which is actually the honest result. "
            "The key finding is that both scenarios complete successfully and the gap between them is documented."
        ),
    },
    6: {
        "name": "Client-Side Bottleneck Check",
        "type": "Calibration",
        "category": "Calibration",
        "description": (
            "Confirms the Redis server is the limiting factor, not the benchmark client tool. "
            "If req/s rises with more client threads, the single-thread client was the bottleneck."
        ),
        "expected": "Throughput flat across thread counts = Redis is the limit. Rising = client was the bottleneck.",
        "command": "redis-benchmark -t get -n 1,000,000 -c 100 --threads {1,4,8}",
        "params": "requests=1,000,000 | clients=100 | threads: 1 / 4 / 8",
        "stakeholder": (
            "Before blaming the server for slow numbers, we verify the measuring instrument itself is not the problem. "
            "This test is like calibrating a stopwatch before timing a race. "
            "If adding more benchmark threads increases throughput, our numbers were limited by the test tool, not Redis — "
            "meaning we were under-reporting the server's true capacity."
        ),
    },
    7: {
        "name": "Blocking O(n) Command Under Traffic",
        "type": "Stress",
        "category": "Blocking Commands",
        "description": (
            "Fires KEYS * on a 100k-key space during steady GET traffic. "
            "Because Redis is single-threaded, the O(n) scan blocks all other clients for its entire duration. "
            "On fast hardware the scan completes in microseconds, so the block is brief — "
            "it shows in p999 (the worst 1-in-1000 request catches the full scan window) "
            "rather than p99. SLOWLOG captures the offending command and its duration."
        ),
        "expected": (
            "p999 spike >= 5 ms while KEYS * runs (the blocked request catches the full scan). "
            "p99 may stay low on fast hardware — that is expected. "
            "SLOWLOG must record the KEYS * command. 100,000 keys must be matched."
        ),
        "command": "redis-benchmark -t get (background) + redis-cli KEYS 'tc07:key:*'",
        "params": "traffic: 2,000,000 GETs at 100 clients | keyspace=100,000",
        "stakeholder": (
            "Imagine a restaurant where one chef handles all orders. If a manager interrupts to demand a full inventory count, "
            "every customer waits until the count is done — no matter how simple their order. "
            "This test demonstrates exactly that risk: a single slow admin command (like listing all keys) "
            "can freeze every user request for seconds, causing timeouts and poor user experience."
        ),
    },
    8: {
        "name": "Large Data Structure O(n) Reads",
        "type": "Stress",
        "category": "Blocking Commands",
        "description": (
            "Tests O(n) read latency on large collections: LRANGE on a 50k-element list (full and partial) "
            "and SMEMBERS on a 50k-element set. Latency grows linearly with collection size."
        ),
        "expected": "Full LRANGE/SMEMBERS on 50k elements visibly slower than partial LRANGE on 1k elements.",
        "command": "redis-cli LRANGE biglist 0 -1 / LRANGE biglist 0 999 / SMEMBERS bigset (timed)",
        "params": "list size=50,000 elements | set size=50,000 elements",
        "stakeholder": (
            "Like asking a librarian to bring every single book in a section versus just the top 10. "
            "The more elements in a Redis list or set, the longer one read takes — and while it runs, "
            "every other user is blocked. This test quantifies that risk and validates that "
            "application code only reads what it needs, not entire collections."
        ),
    },
    9: {
        "name": "Mixed 80/20 Read-Write Workload",
        "type": "Load",
        "category": "Realistic Scenarios",
        "description": (
            "Simulates a realistic cache pattern with 4 GETs per SET using memtier_benchmark. "
            "More representative of production traffic than isolated single-command benchmarks."
        ),
        "expected": "Combined p50/p95/p99 and req/s representative of production read-heavy cache traffic.",
        "command": "memtier_benchmark --ratio=1:4 -c 50 -t 4 --test-time=60 --key-pattern=R:R",
        "params": "ratio GET:SET=4:1 | clients=50 | threads=4 | duration=60 s | keyspace=100,000",
        "stakeholder": (
            "Most real applications read far more than they write — a typical web cache is 80% reads, 20% writes. "
            "This test simulates that realistic mix and produces the numbers closest to what end users actually experience: "
            "how fast the system responds under everyday load, not just one operation at a time."
        ),
    },
    10: {
        "name": "Hot Key Contention",
        "type": "Stress",
        "category": "Realistic Scenarios",
        "description": (
            "Heavy concurrent access concentrated on just 2 keys. "
            "Simulates a hot-key anti-pattern where all clients compete for the same data."
        ),
        "expected": "Throughput lower than distributed access; p99 increases due to serialised contention.",
        "command": "memtier_benchmark --key-maximum=2 -c 50 -t 4 --test-time=60",
        "params": "keyspace=2 keys | clients=50 | threads=4 | duration=60 s",
        "stakeholder": (
            "When many users simultaneously request the same piece of data, Redis must serve them one at a time — "
            "each request queues behind the previous one. "
            "This test shows how much slower the system becomes under that concentrated pressure, "
            "and whether the architecture needs measures to distribute the load, such as local caches or read replicas."
        ),
    },
    11: {
        "name": "End-to-End Sequential Workflow",
        "type": "Scenario",
        "category": "Realistic Scenarios",
        "description": (
            "Full application flow: read session → check rate limit → write cache → publish event. "
            "Reproduces real multi-step behaviour under concurrency. Requires Locust."
        ),
        "expected": "Per-step and end-to-end p95/p99 under 50 concurrent virtual users.",
        "command": "locust -f load_tests/locustfile.py WorkflowUser --headless -u 50 -r 10 --run-time 60s",
        "params": "users=50 | spawn-rate=10/s | duration=60 s",
        "stakeholder": (
            "Instead of measuring a single Redis operation in isolation, this test simulates a complete user journey "
            "— exactly the sequence of Redis calls your application makes to serve one request. "
            "The result tells you the real end-to-end latency a user experiences, not just a component average."
        ),
    },
    12: {
        "name": "Eviction Under maxmemory",
        "type": "Stress",
        "category": "Memory & Persistence",
        "description": (
            "Fills memory past the configured limit and measures latency while LRU eviction is active. "
            "Requires Redis restarted with redis-eviction.conf (maxmemory 64 MB, allkeys-lru)."
        ),
        "expected": "Latency rises when eviction triggers; evicted_keys increments in INFO stats.",
        "command": "redis-benchmark -t set -n 500,000 -c 50 -r 500,000 -d 512",
        "params": "requires docker/redis-eviction.conf | requests=500,000 | clients=50 | payload=512 B",
        "stakeholder": (
            "When Redis runs out of memory it starts silently deleting old data to make room for new writes. "
            "This test measures the performance cost of that clean-up happening at the same time as live traffic. "
            "For any deployment with a memory cap, this test answers: "
            "'How much does latency degrade when we are running at full capacity?'"
        ),
    },
    13: {
        "name": "RDB Snapshot Latency Spike",
        "type": "Load",
        "category": "Memory & Persistence",
        "description": (
            "Measures the latency spike caused by BGSAVE (fork + snapshot) during active traffic. "
            "Redis forks a child process, briefly doubling memory usage via copy-on-write."
        ),
        "expected": "Visible p99 spike at BGSAVE moment; rdb_last_bgsave_status=ok in INFO persistence.",
        "command": "redis-benchmark (background) + redis-cli BGSAVE",
        "params": "requires docker/redis-rdb.conf | traffic=500,000 requests | clients=50",
        "stakeholder": (
            "When Redis takes a backup snapshot, it briefly creates a copy of its entire memory. "
            "On a busy server this causes a noticeable latency spike for all users — like a database doing a full backup "
            "during peak hours. This test measures exactly how large that spike is and whether it falls within "
            "acceptable SLA limits. If it does not, we need to schedule snapshots during off-peak hours."
        ),
    },
    14: {
        "name": "AOF fsync: always vs everysec",
        "type": "Configuration Comparison",
        "category": "Memory & Persistence",
        "description": (
            "Compares throughput and latency between appendfsync always and appendfsync everysec. "
            "Run once per config file. 'always' flushes after every command; 'everysec' flushes once per second."
        ),
        "expected": "'always' shows lower throughput and higher latency than 'everysec'. Quantify the trade-off.",
        "command": "redis-benchmark -t set -n 200,000 -c 50",
        "params": "requires redis-aof-always.conf then redis-aof-everysec.conf | requests=200,000 | clients=50",
        "stakeholder": (
            "This test quantifies a business trade-off between data safety and speed. "
            "'Always' mode writes every change to disk immediately — zero data loss risk, but slower. "
            "'Every second' mode is faster but could lose up to one second of writes if the server crashes. "
            "The results give the business the exact cost of the safer option so an informed decision can be made."
        ),
    },
    15: {
        "name": "Soak / Endurance Test",
        "type": "Endurance",
        "category": "Stability",
        "description": (
            "Sustained 80/20 traffic for 1 hour to detect memory leaks or gradual latency degradation. "
            "Use --test-time=300 for a quick smoke test."
        ),
        "expected": "Stable p99 and flat used_memory over the full run. Any upward drift indicates a leak.",
        "command": "memtier_benchmark --ratio=1:4 -c 50 -t 4 --test-time=3600",
        "params": "duration=3600 s (1 hour) | clients=50 | threads=4 | keyspace=100,000",
        "stakeholder": (
            "A system can pass every short benchmark but slowly degrade over hours. "
            "This test runs at sustained load for an hour to catch problems that only appear over time: "
            "memory that is never released (leaks), response times that creep upward, or connection pools that exhaust. "
            "Think of it as a long-haul road test rather than a sprint — it validates the system for continuous production use."
        ),
    },
    16: {
        "name": "Failover Resilience",
        "type": "Resilience",
        "category": "Stability",
        "description": (
            "Measures error rate and recovery time during a Sentinel or Cluster failover triggered under live traffic. "
            "Requires Redis Sentinel or Cluster — not available in the single-container local setup."
        ),
        "expected": "Bounded error window; failover duration and post-failover latency recorded.",
        "command": "Run traffic + redis-cli SHUTDOWN on master / SENTINEL failover <name>",
        "params": "requires Redis Sentinel or Cluster",
        "stakeholder": (
            "When the primary Redis server fails, how quickly does the system recover, and how many user requests fail during that window? "
            "This test deliberately kills the primary and measures the outage duration and error rate. "
            "The result directly informs the availability SLA: if failover takes 10 seconds, "
            "that is 10 seconds of errors for every user during an incident."
        ),
    },
    17: {
        "name": "Tail Latency Repeatability",
        "type": "Latency",
        "category": "Latency SLA Validation",
        "description": (
            "Runs the same baseline workload five times and measures the p99 coefficient of variation (CV). "
            "A predictable, production-ready Redis should show low variance across identical runs."
        ),
        "expected": "p99 CV < 15% per command = STABLE. CV >= 15% = UNSTABLE (noisy neighbour, GC, or scheduling jitter).",
        "command": "redis-benchmark -t set,get -n 100,000 -c 50 -P 1  (x 5 runs)",
        "params": "requests=100,000 | clients=50 | pipeline=1 | runs=5",
        "stakeholder": (
            "A system that is fast on average but wildly inconsistent is not production-ready — "
            "users will occasionally experience random slowness with no obvious cause. "
            "This test checks whether Redis delivers predictable response times or erratic ones. "
            "An UNSTABLE verdict means something in the environment (shared CPU, background processes, noisy neighbour) "
            "is interfering and needs to be resolved before go-live."
        ),
    },
    18: {
        "name": "Per Data-Structure Latency Profile",
        "type": "Latency",
        "category": "Latency SLA Validation",
        "description": (
            "Measures p95/p99 for STRING, HASH, LIST, SORTED SET, and INCR under identical 50-client load. "
            "Identifies which data structure produces the worst tail latency."
        ),
        "expected": "All p99 < 2 ms on localhost. Ranked table shows relative per-structure latency cost.",
        "command": "redis-benchmark -t {set,get | hset | lpush,lrange_100 | zadd,zpopmin | incr} -n 100,000 -c 50",
        "params": "requests=100,000 per structure | clients=50 | structures: STRING / HASH / LIST / SORTED SET / INCR",
        "stakeholder": (
            "Not all Redis operations cost the same. Storing a simple string is faster than managing a sorted leaderboard. "
            "This test profiles every data type the application uses and ranks them by slowness. "
            "If a leaderboard operation dominates the p99 budget, the team knows which feature to optimise first "
            "— before it becomes a production incident."
        ),
    },
    19: {
        "name": "Maximum Sustainable Throughput",
        "type": "Throughput",
        "category": "Throughput Ceiling",
        "description": (
            "Incrementally increases concurrency until GET p99 exceeds the SLA threshold (default 5 ms). "
            "Reports the MST — the highest req/s at which the SLA is still met — and the concurrency knee point."
        ),
        "expected": "MST and knee-point concurrency clearly identified. Chart: p99 vs concurrency with SLA line annotated.",
        "command": "redis-benchmark -t set,get -n 200,000 -c {1,5,10,25,50,75,100,150}  [server: +200,300,500]",
        "params": "requests=200,000 | SLA threshold=5 ms p99 | clients: 1/5/10/25/50/75/100/150",
        "stakeholder": (
            "This is the single most important number for capacity planning: "
            "the maximum traffic Redis can handle while still meeting the agreed response-time SLA. "
            "Beyond this point, adding more load makes the system slower for everyone. "
            "The MST tells operations exactly when to scale out, and tells the business how much headroom exists "
            "before the next infrastructure investment is needed."
        ),
    },
    20: {
        "name": "Bandwidth Saturation",
        "type": "Throughput / Bottleneck",
        "category": "Throughput Ceiling",
        "description": (
            "Ramps payload from 1 KB to 100 KB and tracks effective throughput (req/s) and bandwidth (MB/s). "
            "Finds the size at which network or memory bandwidth — not CPU — becomes the bottleneck."
        ),
        "expected": "req/s drops with payload; effective MB/s plateaus at the bandwidth ceiling, identifying the bottleneck type.",
        "command": "redis-benchmark -t set,get -n 50,000 -c 50 -d {1024,4096,10240,51200,102400}",
        "params": "requests=50,000 | clients=50 | payloads: 1 KB / 4 KB / 10 KB / 50 KB / 100 KB",
        "stakeholder": (
            "If the application stores large objects — images, documents, serialised models — "
            "at some size the network pipe between client and Redis becomes the ceiling, not Redis itself. "
            "This test finds that ceiling and tells the infrastructure team whether the current network link "
            "is adequate or whether larger values require a different architecture (e.g. object storage instead of Redis)."
        ),
    },
    21: {
        "name": "CPU Overhead per Command Type",
        "type": "Bottleneck Analysis",
        "category": "Bottleneck Analysis",
        "description": (
            "Captures used_cpu_sys / used_cpu_user delta from INFO cpu before and after three workloads: "
            "light GET, light SET, and heavy SET with 10 KB payload. Computes CPU seconds per 1k operations."
        ),
        "expected": "Heavy payload shows higher cpu_sys per op than simple GET/SET. Ratio quantifies compute vs I/O bottleneck.",
        "command": "redis-benchmark per workload + redis-cli INFO cpu snapshots (before/after)",
        "params": "light GET/SET: 200,000 requests  [server: 500k] | heavy SET 10 KB: 100,000 requests | clients=50",
        "stakeholder": (
            "When Redis slows down under load, two very different problems can cause it: the CPU is overwhelmed (compute-bound), "
            "or the network is saturated (I/O-bound). The fix for each is completely different — "
            "a faster CPU versus a faster network. This test measures exactly how much CPU each operation consumes "
            "so the infrastructure team can diagnose the right bottleneck and invest in the right solution."
        ),
    },
    22: {
        "name": "Linear Scalability Efficiency",
        "type": "Scalability Validation",
        "category": "Scalability Validation",
        "description": (
            "Doubles concurrency at each step (1 to 128) and computes efficiency: "
            "actual_rps / (baseline_rps x clients) x 100%. "
            "Finds how well Redis scales and where the single-threaded ceiling appears."
        ),
        "expected": "Efficiency > 80% = good scalability. < 50% = contention or CPU ceiling. Bar chart: green/orange/red per level.",
        "command": "redis-benchmark -t get -n 300,000 -c {1,2,4,8,16,32,64,128} -r 100,000",
        "params": "requests=300,000 | keyspace=100,000 | clients: 1 / 2 / 4 / 8 / 16 / 32 / 64 / 128",
        "stakeholder": (
            "Doubling the number of app servers should roughly double the throughput. "
            "If efficiency is 50%, doubling the fleet only gives 50% more capacity — wasteful and expensive. "
            "This test shows exactly how efficiently Redis scales with load and identifies the concurrency level "
            "where adding more application instances stops delivering proportional gains. "
            "Green bars mean your infrastructure investment scales well; red bars mean you are hitting a ceiling."
        ),
    },
    23: {
        "name": "SLA Gate (Pass/Fail)",
        "type": "Production Readiness",
        "category": "Production Readiness",
        "description": (
            "Configurable pass/fail gate: runs a standard 50-client SET/GET workload and checks each result "
            "against SLA thresholds. Designed as the final CI check before a release. Exit code 1 on failure."
        ),
        "expected": "PASS: all thresholds met. FAIL: lists every breach with actual vs allowed value.",
        "command": "redis-benchmark -t set,get -n 200,000 -c 50 -r 100,000",
        "params": "requests=200,000 | clients=50 | SLA: p95 < 2 ms / p99 < 5 ms / rps > 50,000",
        "stakeholder": (
            "This is the release quality gate: a simple PASS or FAIL verdict against the agreed performance SLA. "
            "No technical knowledge is needed to interpret it. "
            "A FAIL means the system does not meet its contractual obligations and must not be deployed. "
            "A PASS confirms the performance contract is met and the release is cleared from a Redis perspective."
        ),
    },
    24: {
        "name": "Realistic Production Workload",
        "type": "Production Readiness / Scenario",
        "category": "Production Readiness",
        "description": (
            "Mixed data-structure load across 100 virtual users: "
            "70% GET (string cache), 15% SET (string cache), 8% HGET (session), "
            "5% ZADD (leaderboard), 2% INCR (rate-limit counter). Measures p95/p99 per operation type."
        ),
        "expected": "Holistic p95/p99 across all operation types. Identifies the slowest path in a realistic app profile.",
        "command": "locust -f load_tests/locustfile.py ProductionWorkloadUser --headless -u 100 -r 20 --run-time 120s",
        "params": "users=100 | spawn-rate=20/s | duration=120 s",
        "stakeholder": (
            "100 virtual users simultaneously reading cache, managing sessions, updating leaderboards, and counting rate limits "
            "— exactly as your real users will. "
            "The result shows which feature is slowest under combined load and gives the closest approximation "
            "to the actual user experience in production. "
            "This is the test to present to stakeholders as the definitive 'is the system ready?' answer."
        ),
    },
    25: {
        "name": "Connection Exhaustion",
        "type": "Scalability / Bottleneck",
        "category": "Scalability Validation",
        "description": (
            "Ramps active connections from 10 to 500 (server: up to 2,000) and tracks p99 growth factor "
            "vs the 10-connection baseline. Finds where OS scheduler overhead and Redis client-tracking cost "
            "become visible in latency."
        ),
        "expected": (
            "p99 < 5 ms at all tested connection counts (absolute SLA). "
            "Growth factor > 2x is a diagnostic indicator of where connection overhead becomes visible — "
            "it is recorded informionally, not used as a pass/fail gate, because a very low baseline "
            "makes even normal variation look like a large multiplier."
        ),
        "command": "redis-benchmark -t get -n {c x 1000} -c {10,50,100,250,500}  [server: +1000,2000]",
        "params": "clients: 10 / 50 / 100 / 250 / 500 | keyspace=100,000 | requests=max(c*1000, 100,000)",
        "stakeholder": (
            "Each application server holds a pool of open connections to Redis. "
            "As the number of app servers grows (deployments, auto-scaling), so does the total connection count. "
            "This test checks whether Redis slows down under hundreds or thousands of simultaneous connections "
            "— even when each connection is not busy. A growth factor above 2x means the infrastructure team "
            "needs to introduce connection pooling or a proxy layer before the next scaling event."
        ),
    },
    26: {
        "name": "TTL / Key Expiry Overhead",
        "type": "Bottleneck Analysis",
        "category": "Key Expiry & Safe Iteration",
        "description": (
            "Seeds 200k keys with a 3-second TTL then runs concurrent GET traffic while Redis's "
            "active expiry cycle is deleting those keys. Captures expired_keys delta and traffic p99 "
            "to quantify the CPU and latency cost of high-churn TTL workloads."
        ),
        "expected": "expired_keys_delta approaches 200,000; GET p99 < 2 ms during expiry cycle.",
        "command": "redis-py SETEX x 200,000 keys (TTL=3s) + redis-benchmark -t get -n 500,000 -c 50",
        "params": "keys=200,000 | TTL=3 s | traffic: 500,000 GETs at 50 clients | keyspace=200,000",
        "stakeholder": (
            "Session caches, rate limiters, and OTP tokens all rely on automatic key expiration. "
            "When thousands of keys expire at once, Redis runs a background scan to clean them up — "
            "and that scan competes with live requests. "
            "This test shows how much latency and CPU that expiry work costs, "
            "so the team can decide whether to spread expiry times (add jitter to TTLs) "
            "or provision more CPU headroom."
        ),
    },
    27: {
        "name": "SCAN vs KEYS * Safety",
        "type": "Stress / Calibration",
        "category": "Key Expiry & Safe Iteration",
        "description": (
            "Iterates 100k keys using SCAN (cursor-based, incremental) during live GET traffic "
            "and records the impact on concurrent request p99. "
            "Directly contrasts with TC-07 (KEYS *) to demonstrate that SCAN is the "
            "production-safe alternative — it yields control between cursor steps "
            "so other clients are never blocked."
        ),
        "expected": "Traffic p99 during SCAN < 2x TC-01 baseline; no slowlog entries; all keys found.",
        "command": "redis-py r.scan() cursor loop (count=200) + redis-benchmark -t get background",
        "params": "keys=100,000 | SCAN count=200 per step | traffic: 2,000,000 GETs at 100 clients",
        "stakeholder": (
            "TC-07 showed the danger: KEYS * freezes every user request until the scan completes. "
            "SCAN solves this by doing the same work in small, interruptible steps. "
            "This test proves that scanning the full keyspace with SCAN causes no visible latency spike — "
            "the p99 stays near baseline throughout. "
            "The lesson: any code that used to call KEYS * can be safely replaced with SCAN."
        ),
    },
    28: {
        "name": "Pub/Sub Throughput",
        "type": "Throughput",
        "category": "Pub/Sub & Streams",
        "description": (
            "Runs a publisher and subscriber on the same Redis instance for 10 seconds. "
            "Measures how many messages per second Redis can publish and deliver, "
            "and whether any messages are lost in transit."
        ),
        "expected": (
            "loss_pct ~0%; delivery_pct ~100%. "
            "Publish rate from a single Python thread is ~1,000-2,000 msg/s (client-side bottleneck, not Redis). "
            "True Redis pub/sub capacity is orders of magnitude higher with pipelined or multi-threaded publishers."
        ),
        "command": "redis-py r.publish() + r.pubsub().get_message() (1 publisher, 1 subscriber, 10 s)",
        "params": "duration=10 s | message_size=64 B | channel=tc28:events",
        "stakeholder": (
            "Pub/Sub is how Redis delivers real-time notifications — "
            "a price change, a cache invalidation signal, a chat message. "
            "Unlike queues, messages are not stored: if a subscriber is slow or offline, "
            "it misses them. This test measures how fast Redis can relay messages "
            "and whether any are dropped, giving the team a ceiling for real-time event throughput."
        ),
    },
    29: {
        "name": "Redis Streams Throughput",
        "type": "Throughput",
        "category": "Pub/Sub & Streams",
        "description": (
            "Appends 100k messages to a Redis Stream with XADD using a pipeline, "
            "then reads them back sequentially with XREAD. "
            "Measures producer throughput (XADD rate) and consumer throughput (XREAD rate) separately."
        ),
        "expected": "XADD > 50,000 msg/s; XREAD > 100,000 msg/s; stream_length = 100,000.",
        "command": "redis-py r.xadd() pipeline (100,000 messages) + r.xread() cursor loop",
        "params": "messages=100,000 | message_size=64 B | pipeline_batch=5,000 | XREAD count=1,000",
        "stakeholder": (
            "Redis Streams are a persistent, replayable event log — a lightweight alternative to Kafka. "
            "Unlike Pub/Sub, messages are stored and can be re-read by multiple consumer groups. "
            "This test answers: how fast can we append events, and how fast can a consumer catch up? "
            "The gap between XADD and XREAD rates shows whether the bottleneck is "
            "writing or reading — which determines whether to scale producers, consumers, or both."
        ),
    },
}
