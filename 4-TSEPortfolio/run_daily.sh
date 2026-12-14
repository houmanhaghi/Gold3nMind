#!/bin/bash
# Daily (after the market closes, VPN off): prices, dollar, money flow, then the risk monitor.
# The monitor sends an alert only if the House of Lords decision, the thermometer colour
# or a holding warning changed.
cd "$(dirname "$0")" || exit 1
source .venv/bin/activate
python3 fetch_data.py --list universe.csv
python3 fetch_macro.py
python3 fetch_flows.py
python3 fetch_rates.py
python3 fetch_fundamentals.py --funds-only
python3 risk_monitor.py
