@echo off
REM Run the AI Hedge Fund CLI with A-share + Alibaba DashScope defaults.
REM Usage:
REM   run-cli.bat --tickers 600519 --model deepseek-v3.1 --analysts-all
REM   run-cli.bat --tickers 600519,000858 --start-date 2024-06-01 --end-date 2024-12-31 --model deepseek-v3.1

cd /d %~dp0
set PYTHONIOENCODING=utf-8
set PYTHONPATH=.
python src\main.py %*
