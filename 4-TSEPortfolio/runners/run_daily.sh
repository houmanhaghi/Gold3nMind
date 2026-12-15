#!/bin/bash
# Daily (after the market closes, VPN off): prices, dollar, money flow, bond yield, fund NAVs,
# then the risk monitor. It sends an alert only if the House of Lords decision, the thermometer
# colour or a holding warning changed.
cd "$(dirname "$0")/.." || exit 1          # the project folder
source .venv/bin/activate
python3 downloaders/fetch_data.py --list universe.csv
python3 downloaders/fetch_macro.py
python3 downloaders/fetch_flows.py
python3 downloaders/fetch_rates.py
python3 downloaders/fetch_fundamentals.py --funds-only
python3 runners/risk_monitor.py
