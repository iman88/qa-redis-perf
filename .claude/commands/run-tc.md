Run one or more Redis performance test cases, check assertions, and show results.

**Usage:** `/run-tc [TC numbers | "all" | "list" | "report" | "add"]`

**Examples:**

| Command | What it does |
|---------|-------------|
| `/run-tc list` | Show all TCs with category and default status |
| `/run-tc 1` | Run TC-01 (baseline) |
| `/run-tc 1 2 5` | Run TC-01, TC-02, TC-05 |
| `/run-tc all` | Run the default set (use `list` to see which TCs) |
| `/run-tc 11` | Print the Locust command for TC-11 |
| `/run-tc report` | Rebuild the HTML report of the latest run |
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

- "report" -> run `python run_all.py --report --no-plot`, then open `results/<latest run>/report.html`

- "all" -> run `python run_all.py` (the TCs with `DEFAULT = True` in their file)

  > Each run writes into its own folder `results/<timestamp>/`; earlier runs are kept.

- "11" or "24" -> these run Locust headless through `python run_all.py --tc <n>`; mention that the card links to
  Locust's own HTML report and that a failed "Load generator not saturated" check means the client, not Redis,
  was the limit (lower the users in PARAMS)

- "15" -> warn this is a 1-hour soak test and confirm before running

- "16" -> explain this TC requires Redis Sentinel or Cluster and cannot run in the local single-container setup

- one or more numbers -> run `python run_all.py --tc <numbers>`

- "add" -> explain how to add a new TC (CLAUDE.md "Adding a test case" is the reference):

  1. Copy the closest `benchmark/cases/tcNN_<name>.py` to the next free number. The file name and `ID` must match.
  2. Fill in, each fact once:
     - `NAME`, `TYPE`, `CATEGORY` (one of `CATEGORIES` in `benchmark/case.py`), `DEFAULT` (True only if it
       needs no special config and runs in under ~5 min)
     - `PARAMS` (workload) and `THRESHOLDS` (pass/fail limits): the only place numbers live
     - `COMMAND` built from PARAMS with `benchmark_command()` or `memtier_command()`
     - `DESCRIPTION`, `EXPECTED`, `STAKEHOLDER`: prose without threshold numbers; STAKEHOLDER uses analogies and
       business impact, not Redis internals
     - `run()`: use `bench()`, `BackgroundBench`, `seed_strings()` from `benchmark/steps.py`; return the data
     - `check(data)`: pure assertions with `Checks.add(label, passed, actual, threshold)`, reading THRESHOLDS.
       Hard gate = real condition; informational = `passed=True`, threshold `"informational"`
     - optional `results_table`, `key_metric`, `chart` for the report
     - add `# server: <higher value>` next to any PARAMS value reduced for laptop safety
  3. Run `python -m analysis.catalogue`, add a breakage per hard gate to `BREAKAGES` in `tests/test_cases.py`
     (proves the gate can fail), and run `pytest`. Nothing else needs registering.

After the run, parse the console output and summarise:
- Which TCs passed / failed / were skipped, with pass/fail counts
- For each FAIL: list the assertion violations with actual vs threshold
- For each PASS: highlight the key metric (req/s, p99, verdict)
- Flag any assertion failures that look environment-specific vs genuine regressions
  (only TC-17 is known to be flaky on a laptop; see "Known flaky checks" in the README)
- Tell the user where the HTML report is: `results/<run>/report.html`
