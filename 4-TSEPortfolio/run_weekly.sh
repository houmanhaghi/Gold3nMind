#!/bin/bash
# Weekly (VPN off): everything in run_daily.sh, plus fundamentals (P/E, fund NAV),
# a summary alert, and a full run of the parliament notebook (reports/parliament.html).
cd "$(dirname "$0")" || exit 1
source .venv/bin/activate
python3 fetch_data.py --list universe.csv
python3 fetch_macro.py
python3 fetch_flows.py
python3 fetch_rates.py
python3 fetch_fundamentals.py
python3 risk_monitor.py --summary
jupyter nbconvert --to html --execute parliament.ipynb --output-dir reports --ExecutePreprocessor.timeout=3600
