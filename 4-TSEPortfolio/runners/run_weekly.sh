#!/bin/bash
# Weekly (VPN off): everything in run_daily.sh, plus fundamentals (industries, P/E, NAV),
# a summary alert, and a full run of the parliament notebook (reports/parliament.html).
cd "$(dirname "$0")/.." || exit 1          # the project folder
source .venv/bin/activate
python3 downloaders/fetch_data.py --list universe.csv
python3 downloaders/fetch_macro.py
python3 downloaders/fetch_flows.py
python3 downloaders/fetch_rates.py
python3 downloaders/fetch_fundamentals.py
python3 runners/risk_monitor.py --summary
jupyter nbconvert --to html --execute notebooks/parliament.ipynb --output-dir reports --ExecutePreprocessor.timeout=3600
