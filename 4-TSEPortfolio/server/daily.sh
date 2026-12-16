#!/bin/bash
# Daily, on the Linux server, after the market closes: update all data, run the risk monitor
# (it sends an alert to Bale if the House of Lords decision or a warning changed), push to GitHub.
set -u
cd "$(dirname "$0")/.." || exit 1                  # the project folder (4-TSEPortfolio)
exec 9>/tmp/tse-portfolio.lock
flock -n 9 || { echo "another run is in progress"; exit 0; }
source .venv/bin/activate
source server/common.sh
mkdir -p server/logs
LOG="server/logs/$(date +%F)-daily.log"
{
  echo "=== $(date) daily"
  git_pull
  python3 downloaders/fetch_data.py --list universe.csv
  python3 downloaders/fetch_macro.py
  python3 downloaders/fetch_flows.py
  python3 downloaders/fetch_rates.py
  python3 downloaders/fetch_fundamentals.py --funds-only
  python3 runners/risk_monitor.py --summary
  send_report reports/risk_report.html "Daily risk report $(date +%F)"
  bash server/push.sh "server: daily data $(date +%F)"
} >> "$LOG" 2>&1
report_problems "$LOG" daily
