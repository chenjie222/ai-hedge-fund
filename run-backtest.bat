@echo off
REM Run the AI Hedge Fund backtester.
REM Usage:
REM   run-backtest.bat --tickers 600519 --start-date 2023-01-01 --end-date 2025-01-01 --initial-cash 1000000 --model deepseek-v3.1

cd /d %~dp0
set PYTHONIOENCODING=utf-8
set PYTHONPATH=.
python src\backtester.py %*
