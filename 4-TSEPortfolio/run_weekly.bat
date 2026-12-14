@echo off
REM Weekly: everything in run_daily plus fundamentals (P/E, fund NAV) and an alert with a full summary.
cd /d %~dp0
call .venv\Scripts\activate.bat
python fetch_data.py --list universe.csv
python fetch_macro.py
python fetch_flows.py
python fetch_fundamentals.py
python risk_monitor.py --summary
REM The parliament notebook: runs it unattended and writes reports\parliament.html
jupyter nbconvert --to html --execute parliament.ipynb --output-dir reports --ExecutePreprocessor.timeout=1800
