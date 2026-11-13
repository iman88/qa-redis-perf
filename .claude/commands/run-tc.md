Run one or more Redis performance test cases, check assertions, and show results.

**Usage:** `/run-tc [TC numbers | "all" | "list" | "report" | "add"]`

**Examples:**

| Command | What it does |
|---------|-------------|
| `/run-tc list` | Show all TCs with descriptions and default status |
| `/run-tc 1` | Run TC-01 (baseline) |
| `/run-tc 1 2 5` | Run TC-01, TC-02, TC-05 |
| `/run-tc all` | Run the default set (use `list` to see which TCs) |
| `/run-tc 11` | Print Locust command for TC-11 |
| `/run-tc report` | Generate HTML report from saved results |
| `/run-tc add` | Step-by-step guide for adding a new test case |

---

$ARGUMENTS

Before running any TC:
1. Verify Docker is running and the redis-perf container is healthy:
   `docker exec redis-perf redis-cli ping`
   If it fails, start it: `docker compose -f docker/docker-compose.yml up -d`
2. Verify requirements are installed: check if `locust` is importable, otherwise run `pip install -r requirements.txt`.

Interpret $ARGUMENTS as follows:

- "list" -> run `python run_all.py --list` and display the table

- "report" -> run `python run_all.py --report --no-plot` then open the HTML report

- "all" -> run `python run_all.py` (runs the DEFAULT_TCS set defined in run_all.py)

  > **Note:** `results/` is cleared automatically before each run.
  > To see which TCs are in the default set, run `python run_all.py --list`.

- "11" -> remind the user to run Locust directly:
  `locust -f load_tests/locustfile.py WorkflowUser --headless -u 50 -r 10 --run-time 60s`

- "24" -> remind the user to run Locust directly:
  `locust -f load_tests/locustfile.py ProductionWorkloadUser --headless -u 100 -r 20 --run-time 120s`

- "15" -> warn this is a 1-hour soak test and confirm before running

- "16" -> explain this TC requires Redis Sentinel or Cluster and cannot run in the local single-container setup

- one or more numbers -> run `python run_all.py --tc <numbers>`

- "add" -> explain the full process for adding a new TC:

  **Adding a new test case — 4 steps:**

  **1. Implement** in `benchmark/test_cases.py`:
  ```python
  def tcNN_name() -> dict:
      """
      TC-NN | Type: <type>
      <What it measures and why>
      Expected: <concrete outcomes>
      Command: <tool command>
      """
      # ... run benchmark(s) ...
      return _save("TC-NN_<name>", result_dict)
      # _save() automatically logs the executed command + raw output to _exec.json
  ```
  - Use `run_in_container(cfg)`, `run_memtier(test_id, args)`, or `redis_cli(*args)` from runner.py
  - Add `# server: <higher_value>` comments next to any parameters reduced for laptop safety

  **2. Register** in `run_all.py`:
  - Import: `from benchmark.test_cases import tcNN_name`
  - Add to TC_MAP: `NN: (tcNN_name, "Short description")`
  - Add to DEFAULT_TCS if it needs no special config and runs under ~5 min

  **3. Add metadata** in `analysis/tc_metadata.py`:
  ```python
  NN: {
      "name": "...",
      "type": "...",           # Baseline / Scalability / Stress / Load / Latency / etc.
      "category": "...",       # Match a category name from README table, e.g.:
                               # "Baseline & Throughput", "Calibration", "Blocking Commands",
                               # "Realistic Scenarios", "Memory & Persistence", "Stability",
                               # "Latency SLA Validation", "Throughput Ceiling",
                               # "Bottleneck Analysis", "Scalability Validation",
                               # "Production Readiness", "Key Expiry & Safe Iteration",
                               # "Pub/Sub & Streams"
      "description": "...",   # What the test measures and how it works
      "expected": "...",      # Concrete expected outcomes and thresholds
      "command": "...",       # The tool command (redis-benchmark / memtier / locust)
      "params": "...",        # Key parameters as a readable pipe-separated string
      "stakeholder": "...",   # Plain-English explanation for non-technical readers
                               # Use analogies. Explain business impact, not Redis internals.
  }
  ```

  **4. Add assertions** in `analysis/report.py` inside `check_tc_results()`:
  ```python
  elif tc_num == NN and isinstance(data, dict):
      # Hard gates — things that MUST be true (fail the TC if violated)
      rps = data.get("rps", 0)
      _c("rps recorded", rps > 0, f"{rps:,.0f} req/s", "> 0")
      _c("p99 < 5 ms", data.get("p99_ms", 99) < 5.0, f"{data.get('p99_ms')} ms", "< 5.0 ms")

      # Informational — diagnostic indicators (always passed=True, just record the value)
      growth = data.get("growth_factor")
      _c("growth factor (> 2x signals overhead)", True, f"{growth}x", "informational")
  ```
  Rule of thumb:
  - Hard gate: absolute thresholds, data-present checks, monotonic relationships
  - Informational: comparisons that depend on environment (Docker vs bare-metal),
    growth factors, ratios where direction matters but magnitude is environment-specific

After the run, parse the console output and summarise:
- Which TCs passed / failed / were skipped, with pass/fail counts
- For each FAIL: list the assertion violations with actual vs threshold
- For each PASS: highlight the key metric (req/s, p99, verdict)
- Flag any assertion failures that look environment-specific vs genuine regressions
- Remind the user that the HTML report is at results/report_*.html