Compare two archived result sets and detect regressions.

Usage: /compare [label_a] [label_b] | "list"

Examples:
  /compare list                      — show all available archives
  /compare baseline after-aof        — compare two saved runs
  /compare run1 run2                 — any two archive labels

Archives are created by adding --save-as to a run:
  python run_all.py --save-as baseline
  python run_all.py --save-as after-aof

They live under results/<label>/ and are never auto-cleared between runs.

---

$ARGUMENTS

Interpret $ARGUMENTS as follows:

- "list" or no arguments -> run `python -m analysis.compare --list` and show the table of archives with TC counts.

- two labels (e.g. "baseline after-aof") -> run `python -m analysis.compare <label_a> <label_b>`

After the comparison, summarise:
- How many TCs were compared
- Any regressions flagged (p99 delta > 20% or rps delta < -10%) — explain what they mean in plain English
- The biggest improvements (largest positive rps delta or lowest p99 delta)
- Whether the overall picture is "safe to proceed" or "investigate before deploying"

If an archive doesn't exist, tell the user to run:
  python run_all.py --save-as <label>