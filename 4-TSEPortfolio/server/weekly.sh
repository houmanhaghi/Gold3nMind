#!/bin/bash
# Weekly (Wednesday evening, after the last trading day of the Iranian week): fresh data,
# fundamentals, the live parliament (weekly check or monthly review), a summary to Bale, push.
set -u
cd "$(dirname "$0")/.." || exit 1
exec 9>/tmp/tse-portfolio.lock
flock -n 9 || { echo "another run is in progress"; exit 0; }
source .venv/bin/activate
source server/common.sh
mkdir -p server/logs reports
LOG="server/logs/$(date +%F)-weekly.log"
{
  echo "=== $(date) weekly"
  git_pull
  python3 downloaders/fetch_data.py --list universe.csv
  python3 downloaders/fetch_macro.py
  python3 downloaders/fetch_flows.py
  python3 downloaders/fetch_rates.py
  python3 downloaders/fetch_fundamentals.py
  python3 runners/risk_monitor.py
  jupyter nbconvert --to html --execute server/parliament_live.ipynb --output-dir reports \
      --output parliament_live --ExecutePreprocessor.timeout=7200
  python3 server/notify.py
  send_report reports/parliament_live.html "Weekly parliament report $(date +%F)"
  bash server/push.sh "server: weekly parliament $(date +%F)"
} >> "$LOG" 2>&1
report_problems "$LOG" weekly
