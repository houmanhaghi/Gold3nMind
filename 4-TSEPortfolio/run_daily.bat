@echo off
REM Daily check: new prices and money flow, then the risk thermometer.
REM Alerts are sent only when the risk level or a holding warning changes.
REM Needs an Iranian IP (VPN off, or a VPN that bypasses Iranian sites).
cd /d %~dp0
call .venv\Scripts\activate.bat
python fetch_data.py --list universe.csv
python fetch_macro.py
python fetch_flows.py
python risk_monitor.py
