#!/bin/bash
# Weekly (Wednesday evening, after the last trading day of the Iranian week): fresh data,
# fundamentals, the live parliament (weekly check or monthly review), a summary to Bale, push.
set -u
cd "$(dirname "$0")/.." || exit 1
exec 9>/tmp/tse-portfolio.lock
flock -n 9 || { echo "another run is in progress"; exit 0; }
source .venv/bin/activate
mkdir -p server/logs reports
LOG="server/logs/$(date +%F)-weekly.log"
{
  echo "=== $(date) weekly"
  git pull --rebase --autostash -q || echo "git pull failed: continuing with the local copy"
  python3 downloaders/fetch_data.py --list universe.csv
  python3 downloaders/fetch_macro.py
  python3 downloaders/fetch_flows.py
  python3 downloaders/fetch_rates.py
  python3 downloaders/fetch_fundamentals.py
  python3 runners/risk_monitor.py --summary
  jupyter nbconvert --to html --execute server/parliament_live.ipynb --output-dir reports \
      --output parliament_live --ExecutePreprocessor.timeout=7200
  python3 server/notify.py
  python3 bot/alerts.py --file reports/parliament_live.html "Parliament report $(date +%F)"
  python3 bot/alerts.py --file reports/risk_report.html "Risk report $(date +%F)"
  bash server/push.sh "server: weekly parliament $(date +%F)"
} >> "$LOG" 2>&1
