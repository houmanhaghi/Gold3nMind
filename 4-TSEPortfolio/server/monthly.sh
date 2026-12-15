#!/bin/bash
# Monthly (first Thursday): refresh the list of all symbols and re-run the two research notebooks,
# so the tested verdicts (moving average, extra conditions, rules) are re-checked on new data.
set -u
cd "$(dirname "$0")/.." || exit 1
exec 9>/tmp/tse-portfolio.lock
flock -n 9 || { echo "another run is in progress"; exit 0; }
source .venv/bin/activate
mkdir -p server/logs reports
LOG="server/logs/$(date +%F)-monthly.log"
{
  echo "=== $(date) monthly"
  git pull --rebase --autostash -q || echo "git pull failed: continuing with the local copy"
  python3 downloaders/build_universe.py
  python3 downloaders/fetch_data.py --list universe.csv
  for nb in parliament analysis; do
    jupyter nbconvert --to html --execute "notebooks/$nb.ipynb" --output-dir reports \
        --output "research_$nb" --ExecutePreprocessor.timeout=7200
  done
  bash server/push.sh "server: monthly research $(date +%F)"
} >> "$LOG" 2>&1
