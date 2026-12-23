---
name: maintain
description: Run the periodic maintenance of this repo - check every row of the README "Maintenance & planned updates" table against current releases, apply the updates that are due one at a time with a clean run, and refresh the table. Use when asked for maintenance, upgrades, or "is anything outdated".
---

# Maintain the repo

The README section "🔄 Maintenance & planned updates" is the checklist. Work through it row by row.

1. **Check what is current** (do not rely on memory):
   - Python packages: `pip index versions <package>` for each line of `requirements.txt` (pins stay exact `==`).
   - Docker images: the Docker Hub tags of redis, redis_exporter, prometheus, grafana and memtier_benchmark;
     after `docker pull`, take the digest from `docker image inspect`.
   - Python and Redis support dates: https://endoflife.date/api/python.json and .../redis.json.
   - Known vulnerabilities: `uvx pip-audit -r requirements.txt -r requirements-dev.txt` (no install needed).
     A finding is its own ⚠️ row.
2. **Apply one update at a time**, each as its own change:
   - change the pin, `pip install -r requirements.txt`, then `docker compose -f docker/docker-compose.yml up -d`
     and `python run_all.py`. TC-17 fails most runs on a laptop (README, "Known
     flaky checks"); any other failure is real until explained.
3. **Benchmarks must stay comparable.** Before changing anything that affects the numbers (Redis version,
   memtier, client library), run `python run_all.py --save-as before-<change>`, apply the change, run
   `--save-as after-<change>`, and read the two reports side by side (`results/<label>/report.html`). Each run has
   its own folder, so one report never holds results from two versions.
4. **Update the table**: new current versions, end-of-life dates, urgency (✅ when nothing is due) and the
   "Checked on" date. Tell the user what changed and what is still due.

Never upgrade as a side effect of other work, and never commit or push without the user's approval.
