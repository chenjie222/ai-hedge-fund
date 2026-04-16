@echo off
REM One-click: Screen -> Batch -> Rank -> Forecast -> PaperBroker -> Report.
REM Defaults to --simulate (paper trading). Pass --dry-run for report-only.
REM
REM Examples:
REM   run-pipeline.bat
REM   run-pipeline.bat --top 5 --total-cash 500000
REM   run-pipeline.bat --config configs/screen/value.yaml
REM   run-pipeline.bat --dry-run
REM   run-pipeline.bat --as-of-date 2024-12-31

cd /d %~dp0
set PYTHONIOENCODING=utf-8
set PYTHONPATH=.
python src\auto_pipeline.py %*
