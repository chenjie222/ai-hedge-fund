@echo off
REM Windows Task Scheduler entry — auto-logged to logs/pipeline-YYYYMMDD.log.
REM Configure scheduler:
REM   Trigger:  Daily at 08:45
REM   Action:   D:\work\code\ai-hedge-fund\scheduled-pipeline.bat

cd /d %~dp0
set PYTHONIOENCODING=utf-8
set PYTHONPATH=.

if not exist logs mkdir logs

REM Skip weekends / holidays automatically via --skip-non-trading-day
python src\auto_pipeline.py ^
  --config configs\screen\balanced.yaml ^
  --top 10 --screen-top 20 ^
  --total-cash 1000000 ^
  --model deepseek-v3.1 --provider Alibaba ^
  --skip-non-trading-day ^
  > logs\pipeline-%date:~0,4%%date:~5,2%%date:~8,2%.log 2>&1
