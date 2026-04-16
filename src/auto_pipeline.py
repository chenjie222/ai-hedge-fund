"""Top-level orchestrator: Screen → Batch → Rank → Forecast → PaperBroker → Report.

Modes:
    --simulate   (default) Update state/simulated_portfolio.json + equity_curve.
    --dry-run    Produce daily report only; do not touch state files.
    --live       (not implemented) placeholder for real-broker integration.

Usage:
    python src/auto_pipeline.py --config configs/screen/balanced.yaml ^
      --total-cash 1000000 --top 10 --model deepseek-v3.1 --provider Alibaba
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

# Project-relative imports
from src.cli.input import _parse_flexible_date
from src.pipeline.forecast import forecast_from_report
from src.pipeline.paper_broker import PaperBroker
from src.pipeline.ranker import Ranker
from src.pipeline.reporter import Reporter
from src.screening.screener import ScreenConfig, Screener, _load_yaml_config
from src.tools.api import get_prices
from src.tools.calendar_cn import is_trading_day

logger = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
# Entry                                                                       #
# --------------------------------------------------------------------------- #


def main() -> int:
    parser = argparse.ArgumentParser(
        description="AI Hedge Fund — daily end-to-end pipeline for A-shares.",
    )
    parser.add_argument("--config", type=Path,
                        default=Path("configs/screen/balanced.yaml"),
                        help="Screener YAML config (default: configs/screen/balanced.yaml)")
    parser.add_argument("--top", dest="top_n", type=int, default=10,
                        help="Number of final picks after Ranker (default: 10)")
    parser.add_argument("--screen-top", type=int, default=20,
                        help="Number of candidates produced by Screener (default: 20)")
    parser.add_argument("--total-cash", type=float, default=1_000_000.0,
                        help="Virtual portfolio total (default: 1,000,000)")
    parser.add_argument("--sector-cap", type=int, default=3,
                        help="Max picks per industry (default: 3)")
    parser.add_argument("--model", type=str, default="deepseek-v3.1")
    parser.add_argument("--provider", type=str, default="Alibaba")
    parser.add_argument("--analysts", type=str, default=None,
                        help="Comma-separated analyst keys")
    parser.add_argument("--as-of-date", type=str, default=None,
                        help="YYYY-MM-DD / today / -Nd (default: today)")
    parser.add_argument("--output-dir", type=Path, default=Path("output"))
    parser.add_argument("--state-dir", type=Path, default=Path("state"))
    mode_grp = parser.add_mutually_exclusive_group()
    mode_grp.add_argument("--simulate", dest="mode", action="store_const", const="simulate",
                          help="(default) paper-trade; update state files")
    mode_grp.add_argument("--dry-run", dest="mode", action="store_const", const="dry-run",
                          help="produce report only; don't touch state")
    mode_grp.add_argument("--live", dest="mode", action="store_const", const="live",
                          help="real order placement (NOT IMPLEMENTED — exits)")
    parser.set_defaults(mode="simulate")

    parser.add_argument("--skip-non-trading-day", action="store_true",
                        help="Abort early if --as-of-date is not an A-share trading day")

    args = parser.parse_args()

    load_dotenv(dotenv_path=Path(".env"))
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    # Parent process must avoid initializing py_mini_racer — if it loads V8
    # and then subprocesses Python children that also load V8, Windows spawn
    # races on the V8 configurable pool and crashes. Force Sina-only in this
    # process; the spawned BatchRunner child is free to use Eastmoney.
    os.environ.setdefault("SKIP_EASTMONEY_SPOT", "1")

    # Safety: refuse --live until implemented
    if args.mode == "live":
        print("❌ --live mode is not implemented yet. Aborting.")
        return 2

    as_of = (_parse_flexible_date(args.as_of_date) if args.as_of_date
             else datetime.now().strftime("%Y-%m-%d"))

    if args.skip_non_trading_day and not is_trading_day(as_of):
        logger.info("%s is not an A-share trading day — skipping.", as_of)
        return 0

    analysts = (
        [a.strip() for a in args.analysts.split(",") if a.strip()]
        if args.analysts else None
    )

    # ---------------------------------------------------------------- #
    # Phase 1: Screen                                                  #
    # ---------------------------------------------------------------- #
    print(f"\n=== Phase 1: Screener ({args.config}) ===")
    screen_cfg_dict = _load_yaml_config(args.config)
    # Override top_n if user gave --screen-top
    if args.screen_top:
        screen_cfg_dict["top_n"] = args.screen_top
    screen_cfg = ScreenConfig.from_dict(screen_cfg_dict)

    candidates = Screener(screen_cfg).run()
    if not candidates:
        print("❌ Screener produced zero candidates. Aborting.")
        return 1
    print(f"✓ Screener → {len(candidates)} candidates")
    for c in candidates[:5]:
        close = f"¥{c.last_close:,.2f}" if c.last_close else "-"
        print(f"  {c.ticker:<12} {c.name:<8} close={close}")
    if len(candidates) > 5:
        print(f"  ... and {len(candidates) - 5} more")

    candidate_tickers = [c.ticker for c in candidates]
    candidates_json = [asdict(c) for c in candidates]
    name_lookup = {c.ticker: c.name for c in candidates}
    close_lookup = {c.ticker: c.last_close for c in candidates if c.last_close}
    industry_lookup = {c.ticker: c.industry for c in candidates if c.industry}

    # ---------------------------------------------------------------- #
    # Phase 2: Batch analyze (subprocess to isolate akshare JS state)   #
    # ---------------------------------------------------------------- #
    print(f"\n=== Phase 2: BatchRunner ({len(candidate_tickers)} tickers) ===")
    # Persist candidates for subprocess input + isolation from main process
    # (akshare's py_mini_racer accumulates JS state across many calls and
    # segfaults in long-running pipelines; a fresh Python process avoids this).
    day_dir = args.output_dir / "daily" / as_of
    day_dir.mkdir(parents=True, exist_ok=True)
    candidates_tmp = day_dir / "candidates.json"
    candidates_tmp.write_text(
        json.dumps(candidates_json, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    cmd = [
        sys.executable, "-m", "src.pipeline.batch_runner",
        "--candidates", str(candidates_tmp),
        "--model", args.model,
        "--provider", args.provider,
        "--as-of-date", as_of,
        "--initial-cash", str(args.total_cash),
        "--output-dir", str(args.output_dir),
    ]
    if analysts:
        cmd.extend(["--analysts", ",".join(analysts)])

    logger.info("spawning: %s", " ".join(cmd))
    env = os.environ.copy()
    env["PYTHONPATH"] = str(Path(".").resolve())
    env["PYTHONIOENCODING"] = "utf-8"
    # Child also avoids Eastmoney spot — py_mini_racer has known instability on
    # Windows when akshare's V8 bridge gets re-initialized, even in fresh
    # processes. Sticking with Sina snapshot keeps everything stable.
    env["SKIP_EASTMONEY_SPOT"] = "1"
    rc = subprocess.call(cmd, env=env)
    if rc != 0:
        print(f"❌ BatchRunner subprocess exited with code {rc}")
        return rc

    # Read back the batch_summary.json written by the child
    batch_summary_path = day_dir / "batch_summary.json"
    if not batch_summary_path.exists():
        print(f"❌ Expected {batch_summary_path} but not found")
        return 1
    batch_data = json.loads(batch_summary_path.read_text(encoding="utf-8"))
    batch_reports = batch_data.get("reports", [])
    print(f"✓ BatchRunner → {batch_data.get('succeeded', 0)}/"
          f"{batch_data.get('total_tickers', len(batch_reports))} ok "
          f"in {batch_data.get('duration_sec', 0):.1f}s")

    # ---------------------------------------------------------------- #
    # Phase 3: Rank + size                                             #
    # ---------------------------------------------------------------- #
    print(f"\n=== Phase 3: Ranker (top_n={args.top_n}, sector_cap={args.sector_cap}) ===")
    ranker = Ranker(
        reports=batch_reports,
        total_cash=args.total_cash,
        top_n=args.top_n,
        sector_cap=args.sector_cap if args.sector_cap > 0 else None,
        industry_lookup=industry_lookup,
        name_lookup=name_lookup,
        last_close_lookup=close_lookup,
    )
    rank_result = ranker.run(as_of_date=as_of)
    print(f"✓ Ranker → {len(rank_result.picks)} picks, {len(rank_result.rejected)} rejected")
    for p in rank_result.picks:
        print(f"  Rank {p.rank}: {p.ticker:<12} score={p.score:.1f}  "
              f"{p.decision.upper()} conf={p.decision_confidence:.0f}  "
              f"→ {p.target_shares} shares (¥{p.target_value:,.0f})")

    # ---------------------------------------------------------------- #
    # Phase 4: Forecast                                                #
    # ---------------------------------------------------------------- #
    print(f"\n=== Phase 4: Forecast ===")
    forecasts = []
    for r in batch_reports:
        f = forecast_from_report(r)
        if f is not None:
            forecasts.append(asdict(f))
    print(f"✓ Forecasts → {len(forecasts)} tickers")

    # ---------------------------------------------------------------- #
    # Phase 5a: Paper broker (skipped in --dry-run)                    #
    # ---------------------------------------------------------------- #
    broker_snapshot = None
    if args.mode == "simulate":
        print(f"\n=== Phase 5a: PaperBroker (simulate mode) ===")
        broker = PaperBroker(state_dir=args.state_dir, initial_cash=args.total_cash)
        picks_dict = [asdict(p) for p in rank_result.picks]

        # Optional benchmark value (CSI 300 latest close in the lookback)
        benchmark_close = _safe_latest_close("000300", end_date=as_of)
        benchmark_base = None
        if broker.portfolio.last_update_date is None:
            # First run — use today as baseline so tomorrow we can compare
            benchmark_base = benchmark_close

        broker_snapshot = broker.apply_day(
            as_of_date=as_of,
            picks=picks_dict,
            benchmark_close=benchmark_close,
            benchmark_base_close=benchmark_base,
        )
        print(f"✓ PaperBroker snapshot: total_value=¥{broker_snapshot['total_value']:,.2f}, "
              f"cash=¥{broker_snapshot['cash']:,.2f}, held={broker_snapshot['held_count']}")
        if broker_snapshot["trades"]:
            print(f"  {len(broker_snapshot['trades'])} trade(s) recorded")

    # ---------------------------------------------------------------- #
    # Phase 5b: Daily report                                           #
    # ---------------------------------------------------------------- #
    print(f"\n=== Phase 5b: Reporter ===")
    reporter = Reporter(output_root=args.output_dir)
    screen_meta = {
        "universe": screen_cfg.universe,
        "config_path": str(args.config),
        "candidate_count": len(candidate_tickers),
    }
    model_info = {
        "model_name": args.model,
        "model_provider": args.provider,
        "analysts": analysts or [],
    }
    summary_path = reporter.write_daily_report(
        as_of_date=as_of,
        screen_meta=screen_meta,
        rank_result=asdict(rank_result),
        forecasts=forecasts,
        broker_snapshot=broker_snapshot,
        model_info=model_info,
    )
    print(f"✓ Daily report → {summary_path}")

    # Also persist rank + forecast JSON alongside the raw batch data
    (day_dir / "picks.json").write_text(
        json.dumps(asdict(rank_result), ensure_ascii=False, indent=2), encoding="utf-8")
    (day_dir / "forecasts.json").write_text(
        json.dumps(forecasts, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    (day_dir / "candidates.json").write_text(
        json.dumps(candidates_json, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n=== ✅ Pipeline complete ({args.mode} mode) ===")
    print(f"Summary: {summary_path}")
    return 0


def _safe_latest_close(ticker: str, *, end_date: str) -> float | None:
    """Try to fetch the latest close for a benchmark ticker in a short window.
    Swallow errors — benchmark is nice-to-have, not critical."""
    from datetime import timedelta

    try:
        start = (datetime.strptime(end_date, "%Y-%m-%d") - timedelta(days=14)).strftime("%Y-%m-%d")
        prices = get_prices(ticker, start, end_date)
        if prices:
            return float(prices[-1].close)
    except Exception as exc:  # noqa: BLE001
        logger.debug("benchmark fetch failed: %s", exc)
    return None


if __name__ == "__main__":
    sys.exit(main())
