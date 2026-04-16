"""BatchRunner: run the multi-agent hedge fund pipeline across N tickers.

Each ticker gets an independent ``run_hedge_fund`` call with an empty portfolio,
so the output reflects a fresh "if I were buying this today" view. Per-ticker
failures are isolated (wrapped in try/except), written to ``failed.json``.
"""
from __future__ import annotations

import argparse
import json
import logging
import time
import traceback
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from src.main import run_hedge_fund
from src.tools.ticker_cn import normalize_ticker

logger = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
# Data classes                                                                #
# --------------------------------------------------------------------------- #


@dataclass
class TickerReport:
    """One ticker's full hedge-fund output."""

    ticker: str
    as_of_date: str
    status: str  # "ok" | "failed"
    decisions: dict | None = None
    analyst_signals: dict | None = None
    error: str | None = None
    duration_sec: float = 0.0


@dataclass
class BatchReport:
    """Aggregate summary of a batch run."""

    as_of_date: str
    model_name: str
    model_provider: str
    analysts: list[str]
    total_tickers: int
    succeeded: int
    failed: int
    reports: list[TickerReport] = field(default_factory=list)
    output_dir: str = ""
    duration_sec: float = 0.0


# --------------------------------------------------------------------------- #
# BatchRunner                                                                 #
# --------------------------------------------------------------------------- #


def _empty_portfolio(tickers: list[str], initial_cash: float) -> dict:
    """Construct a blank portfolio dict compatible with run_hedge_fund."""
    return {
        "cash": float(initial_cash),
        "margin_requirement": 0.0,
        "margin_used": 0.0,
        "positions": {
            t: {
                "long": 0, "long_available": 0, "short": 0,
                "long_cost_basis": 0.0, "short_cost_basis": 0.0,
                "short_margin_used": 0.0,
            }
            for t in tickers
        },
        "realized_gains": {t: {"long": 0.0, "short": 0.0} for t in tickers},
    }


class BatchRunner:
    """Run the full hedge-fund agent graph for each ticker in a list."""

    def __init__(
        self,
        candidates: list[str],
        *,
        model_name: str,
        model_provider: str,
        analysts: list[str] | None = None,
        initial_cash: float = 1_000_000.0,
        lookback_days: int = 180,
        output_dir: Path = Path("output"),
    ) -> None:
        self.candidates = [normalize_ticker(c) for c in candidates]
        self.model_name = model_name
        self.model_provider = model_provider
        self.analysts = analysts
        self.initial_cash = float(initial_cash)
        self.lookback_days = int(lookback_days)
        self.output_dir = Path(output_dir)

    # ------------------------------------------------------------------ #

    def run(self, as_of_date: str | None = None) -> BatchReport:
        """Iterate candidates, call run_hedge_fund per ticker, write JSON reports.

        Args:
            as_of_date: YYYY-MM-DD. Defaults to today.

        Returns:
            Aggregate BatchReport (also written to ``batch_summary.json``).
        """
        as_of = as_of_date or datetime.now().strftime("%Y-%m-%d")
        start_date = _days_back(as_of, self.lookback_days)

        day_dir = self.output_dir / "daily" / as_of
        raw_dir = day_dir / "raw"
        raw_dir.mkdir(parents=True, exist_ok=True)

        t0 = time.time()
        reports: list[TickerReport] = []

        for i, ticker in enumerate(self.candidates, 1):
            logger.info("[%d/%d] analyzing %s", i, len(self.candidates), ticker)
            tr = self._run_one(ticker, start_date=start_date, as_of_date=as_of)
            reports.append(tr)

            # Write per-ticker JSON right away (crash safety)
            out_path = raw_dir / f"{ticker}.json"
            out_path.write_text(
                json.dumps(asdict(tr), ensure_ascii=False, indent=2, default=str),
                encoding="utf-8",
            )

        total_time = time.time() - t0
        batch = BatchReport(
            as_of_date=as_of,
            model_name=self.model_name,
            model_provider=self.model_provider,
            analysts=list(self.analysts) if self.analysts else [],
            total_tickers=len(self.candidates),
            succeeded=sum(1 for r in reports if r.status == "ok"),
            failed=sum(1 for r in reports if r.status == "failed"),
            reports=reports,
            output_dir=str(day_dir.resolve()),
            duration_sec=round(total_time, 1),
        )

        # Write aggregate summary
        (day_dir / "batch_summary.json").write_text(
            json.dumps(asdict(batch), ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )

        # Write failures (if any) to a friendly log
        failed = [r for r in reports if r.status == "failed"]
        if failed:
            (day_dir / "failed.json").write_text(
                json.dumps(
                    [{"ticker": r.ticker, "error": r.error} for r in failed],
                    ensure_ascii=False, indent=2,
                ),
                encoding="utf-8",
            )

        logger.info(
            "BatchRunner done: %d ok, %d failed, %.1fs. Output: %s",
            batch.succeeded, batch.failed, batch.duration_sec, day_dir,
        )
        return batch

    # ------------------------------------------------------------------ #

    def _run_one(self, ticker: str, *, start_date: str, as_of_date: str) -> TickerReport:
        t0 = time.time()
        try:
            portfolio = _empty_portfolio([ticker], self.initial_cash)
            result = run_hedge_fund(
                tickers=[ticker],
                start_date=start_date,
                end_date=as_of_date,
                portfolio=portfolio,
                show_reasoning=False,
                selected_analysts=list(self.analysts) if self.analysts else [],
                model_name=self.model_name,
                model_provider=self.model_provider,
            )
            return TickerReport(
                ticker=ticker,
                as_of_date=as_of_date,
                status="ok",
                decisions=result.get("decisions"),
                analyst_signals=result.get("analyst_signals"),
                duration_sec=round(time.time() - t0, 1),
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("[%s] run_hedge_fund failed", ticker)
            return TickerReport(
                ticker=ticker,
                as_of_date=as_of_date,
                status="failed",
                error=f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=3)}",
                duration_sec=round(time.time() - t0, 1),
            )


def _days_back(end_date: str, days: int) -> str:
    from datetime import timedelta
    return (datetime.strptime(end_date, "%Y-%m-%d") - timedelta(days=days)).strftime("%Y-%m-%d")


# --------------------------------------------------------------------------- #
# CLI entry                                                                   #
# --------------------------------------------------------------------------- #


def _load_candidates_json(path: Path) -> list[str]:
    """Load tickers from a Screener-produced candidates.json."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"{path}: expected a JSON array of candidates")
    return [c["ticker"] for c in data if "ticker" in c]


def main() -> None:
    parser = argparse.ArgumentParser(
        description="BatchRunner: run the hedge fund agent graph across N tickers.",
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--candidates", type=Path,
        help="Path to a Screener-produced candidates.json (list of {ticker,...} objects)",
    )
    group.add_argument(
        "--tickers", type=str,
        help="Comma-separated list of A-share tickers (overrides --candidates)",
    )
    parser.add_argument("--model", type=str, default="deepseek-v3.1",
                        help="LLM model (default: deepseek-v3.1)")
    parser.add_argument("--provider", type=str, default="Alibaba",
                        help="LLM provider: Alibaba / Anthropic / OpenAI / ... (default: Alibaba)")
    parser.add_argument("--analysts", type=str, default=None,
                        help="Comma-separated analyst keys, e.g. "
                             "warren_buffett,fundamentals_analyst,valuation_analyst")
    parser.add_argument("--as-of-date", type=str, default=None,
                        help="YYYY-MM-DD / today / -Nd (default: today)")
    parser.add_argument("--lookback-days", type=int, default=180,
                        help="Historical window for price data, default 180 days")
    parser.add_argument("--initial-cash", type=float, default=1_000_000.0)
    parser.add_argument("--output-dir", type=Path, default=Path("output"))

    args = parser.parse_args()

    # Input tickers
    if args.tickers:
        tickers = [t.strip() for t in args.tickers.split(",") if t.strip()]
    else:
        tickers = _load_candidates_json(args.candidates)

    analysts = (
        [a.strip() for a in args.analysts.split(",") if a.strip()]
        if args.analysts else None
    )

    # Resolve as-of-date via the shared date parser
    if args.as_of_date:
        from src.cli.input import _parse_flexible_date
        as_of = _parse_flexible_date(args.as_of_date)
    else:
        as_of = datetime.now().strftime("%Y-%m-%d")

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    runner = BatchRunner(
        candidates=tickers,
        model_name=args.model,
        model_provider=args.provider,
        analysts=analysts,
        initial_cash=args.initial_cash,
        lookback_days=args.lookback_days,
        output_dir=args.output_dir,
    )
    batch = runner.run(as_of_date=as_of)

    print(f"\n=== Batch complete: {batch.succeeded}/{batch.total_tickers} ok "
          f"in {batch.duration_sec:.1f}s ===")
    print(f"Output dir: {batch.output_dir}")
    for r in batch.reports:
        decision = (r.decisions or {}).get(r.ticker, {}) if r.decisions else {}
        action = decision.get("action", "?")
        conf = decision.get("confidence", "?")
        if r.status == "ok":
            print(f"  {r.ticker:<12} {action:<6} conf={conf!s:<5} ({r.duration_sec:.1f}s)")
        else:
            print(f"  {r.ticker:<12} FAILED: {(r.error or '').splitlines()[0][:80]}")


if __name__ == "__main__":
    main()
