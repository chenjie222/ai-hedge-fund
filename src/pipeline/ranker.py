"""Ranker: aggregate BatchRunner reports into a Top-N portfolio allocation.

Scoring formula (per ticker):
    score = 0.6 * consensus_ratio_100 + 0.4 * avg_weighted_confidence

Where:
    - consensus_ratio_100 = bullish_count / (bullish + bearish + 1) * 100
    - avg_weighted_confidence = mean confidence across all analyst signals
      for this ticker.

Only tickers whose Portfolio Manager recommended BUY are considered (action
= "sell" / "hold" get score 0 and are excluded from picks).

Industry diversification: after ranking, skip candidates whose sector already
has the configured cap (default 3).

Position sizing: equal weight by default; each ticker's target cash = total_cash
* target_weight, target_shares = floor(target_cash / last_close).
"""
from __future__ import annotations

import argparse
import json
import logging
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
# Data classes                                                                #
# --------------------------------------------------------------------------- #


@dataclass
class RankedPick:
    rank: int
    ticker: str
    name: str = ""
    industry: str | None = None
    score: float = 0.0
    decision: str = "hold"           # from Portfolio Manager
    decision_confidence: float = 0.0
    consensus_ratio: float = 0.0     # 0..1
    avg_confidence: float = 0.0      # 0..100
    bullish_count: int = 0
    bearish_count: int = 0
    neutral_count: int = 0
    target_weight: float = 0.0       # 0..1 of total_cash
    target_value: float = 0.0        # yuan
    target_shares: int = 0           # whole shares
    last_close: float | None = None


@dataclass
class RankRejection:
    ticker: str
    score: float
    reason: str
    industry: str | None = None


@dataclass
class RankResult:
    as_of_date: str
    total_cash: float
    top_n: int
    sector_cap: int
    picks: list[RankedPick] = field(default_factory=list)
    rejected: list[RankRejection] = field(default_factory=list)


# --------------------------------------------------------------------------- #
# Scoring                                                                     #
# --------------------------------------------------------------------------- #


def _per_ticker_signal_stats(
    analyst_signals: dict,
    ticker: str,
) -> tuple[int, int, int, float]:
    """Return (bullish_count, bearish_count, neutral_count, avg_confidence)."""
    bullish = bearish = neutral = 0
    confs: list[float] = []
    for agent, signals in (analyst_signals or {}).items():
        if agent.startswith("risk_management_agent"):
            continue
        if not isinstance(signals, dict):
            continue
        sig_for_ticker = signals.get(ticker)
        if not isinstance(sig_for_ticker, dict):
            continue
        signal = (sig_for_ticker.get("signal") or "").lower()
        conf = sig_for_ticker.get("confidence")
        if signal == "bullish":
            bullish += 1
        elif signal == "bearish":
            bearish += 1
        elif signal == "neutral":
            neutral += 1
        if isinstance(conf, (int, float)):
            confs.append(float(conf))
    avg_conf = sum(confs) / len(confs) if confs else 0.0
    return bullish, bearish, neutral, avg_conf


def _compute_score(
    bullish: int, bearish: int, avg_confidence: float,
    decision_action: str, decision_confidence: float,
) -> float:
    """Combine agent consensus + decision confidence into 0-100 score.

    Tickers with non-buy decisions get 0 so they drop out of the top-N.
    """
    if decision_action != "buy":
        return 0.0
    total = bullish + bearish
    consensus = (bullish / (total + 1)) * 100.0  # +1 to avoid div-by-zero
    return 0.6 * consensus + 0.4 * avg_confidence


# --------------------------------------------------------------------------- #
# Ranker                                                                      #
# --------------------------------------------------------------------------- #


class Ranker:
    """Convert BatchRunner per-ticker reports into a Top-N allocated portfolio."""

    def __init__(
        self,
        reports: list[dict[str, Any]],
        *,
        total_cash: float = 1_000_000.0,
        top_n: int = 10,
        sector_cap: int = 3,
        industry_lookup: dict[str, str] | None = None,
        name_lookup: dict[str, str] | None = None,
        last_close_lookup: dict[str, float] | None = None,
    ) -> None:
        """
        Args:
            reports: list of TickerReport dicts (as written by BatchRunner).
            total_cash: total portfolio capital for sizing.
            top_n: cap on number of picks.
            sector_cap: max picks per industry (None → no cap).
            industry_lookup: ticker → industry string (optional, for diversification).
            name_lookup: ticker → Chinese name (for display).
            last_close_lookup: ticker → last close price (for share sizing).
        """
        self.reports = reports
        self.total_cash = float(total_cash)
        self.top_n = int(top_n)
        self.sector_cap = sector_cap
        self.industry_lookup = industry_lookup or {}
        self.name_lookup = name_lookup or {}
        self.last_close_lookup = last_close_lookup or {}

    # ------------------------------------------------------------------ #

    def run(self, as_of_date: str = "") -> RankResult:
        """Compute scores, apply diversification, size positions, return RankResult."""
        scored: list[tuple[float, dict]] = []  # (score, decorated_report)

        for r in self.reports:
            if r.get("status") != "ok":
                continue
            ticker = r["ticker"]
            decisions = (r.get("decisions") or {})
            decision = decisions.get(ticker, {}) if isinstance(decisions, dict) else {}
            action = (decision.get("action") or "hold").lower()
            dec_conf = float(decision.get("confidence") or 0)

            b, s, n, avg_conf = _per_ticker_signal_stats(r.get("analyst_signals") or {}, ticker)
            score = _compute_score(b, s, avg_conf, action, dec_conf)

            scored.append((score, {
                "ticker": ticker,
                "score": score,
                "action": action,
                "dec_conf": dec_conf,
                "bullish": b, "bearish": s, "neutral": n,
                "avg_conf": avg_conf,
                "industry": self.industry_lookup.get(ticker),
                "name": self.name_lookup.get(ticker, ""),
                "last_close": self.last_close_lookup.get(ticker),
            }))

        # Sort by score desc, then decision confidence
        scored.sort(key=lambda x: (-x[0], -x[1]["dec_conf"]))

        picks: list[RankedPick] = []
        rejected: list[RankRejection] = []
        sector_counts: dict[str, int] = {}

        for score, d in scored:
            if score <= 0:
                rejected.append(RankRejection(
                    ticker=d["ticker"], score=score,
                    reason=f"action={d['action']} (only 'buy' is considered)",
                    industry=d["industry"],
                ))
                continue
            if len(picks) >= self.top_n:
                rejected.append(RankRejection(
                    ticker=d["ticker"], score=score,
                    reason=f"beyond top-{self.top_n}",
                    industry=d["industry"],
                ))
                continue
            industry = d["industry"]
            if self.sector_cap and industry:
                if sector_counts.get(industry, 0) >= self.sector_cap:
                    rejected.append(RankRejection(
                        ticker=d["ticker"], score=score,
                        reason=f"sector cap reached ({industry}: {self.sector_cap})",
                        industry=industry,
                    ))
                    continue
                sector_counts[industry] = sector_counts.get(industry, 0) + 1

            picks.append(RankedPick(
                rank=len(picks) + 1,
                ticker=d["ticker"],
                name=d["name"],
                industry=industry,
                score=round(score, 2),
                decision=d["action"],
                decision_confidence=round(d["dec_conf"], 2),
                consensus_ratio=round(d["bullish"] / (d["bullish"] + d["bearish"] + 1), 3),
                avg_confidence=round(d["avg_conf"], 2),
                bullish_count=d["bullish"],
                bearish_count=d["bearish"],
                neutral_count=d["neutral"],
                last_close=d["last_close"],
            ))

        # Position sizing — equal weight among picks
        if picks:
            weight = 1.0 / len(picks)
            for p in picks:
                p.target_weight = round(weight, 4)
                p.target_value = round(self.total_cash * weight, 2)
                if p.last_close and p.last_close > 0:
                    # Round down to whole-lot (100 shares) for A-shares
                    raw_shares = int(p.target_value // p.last_close)
                    p.target_shares = max(0, (raw_shares // 100) * 100)
                else:
                    p.target_shares = 0

        return RankResult(
            as_of_date=as_of_date,
            total_cash=self.total_cash,
            top_n=self.top_n,
            sector_cap=self.sector_cap or 0,
            picks=picks,
            rejected=rejected,
        )


# --------------------------------------------------------------------------- #
# CLI                                                                          #
# --------------------------------------------------------------------------- #


def _load_batch_summary(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    # Accept either a raw list or a BatchReport dict with 'reports' key
    if isinstance(data, dict) and "reports" in data:
        return data["reports"]
    if isinstance(data, list):
        return data
    raise ValueError(f"{path}: expected BatchReport JSON or list of reports")


def main() -> None:
    parser = argparse.ArgumentParser(description="Rank BatchRunner reports into Top-N picks.")
    parser.add_argument("--batch-summary", type=Path, required=True,
                        help="Path to BatchRunner-produced batch_summary.json")
    parser.add_argument("--candidates", type=Path, default=None,
                        help="Optional Screener candidates.json for name/industry/close lookup")
    parser.add_argument("--total-cash", type=float, default=1_000_000.0)
    parser.add_argument("--top-n", type=int, default=10)
    parser.add_argument("--sector-cap", type=int, default=3,
                        help="Max picks per industry; 0 to disable")
    parser.add_argument("--output", type=Path, default=None, help="JSON output path")

    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    reports = _load_batch_summary(args.batch_summary)

    industry_lookup: dict[str, str] = {}
    name_lookup: dict[str, str] = {}
    last_close_lookup: dict[str, float] = {}
    if args.candidates and args.candidates.exists():
        for c in json.loads(args.candidates.read_text(encoding="utf-8")):
            t = c.get("ticker")
            if not t:
                continue
            if c.get("industry"):
                industry_lookup[t] = c["industry"]
            if c.get("name"):
                name_lookup[t] = c["name"]
            if c.get("last_close") is not None:
                last_close_lookup[t] = float(c["last_close"])

    ranker = Ranker(
        reports=reports,
        total_cash=args.total_cash,
        top_n=args.top_n,
        sector_cap=args.sector_cap if args.sector_cap > 0 else None,
        industry_lookup=industry_lookup,
        name_lookup=name_lookup,
        last_close_lookup=last_close_lookup,
    )
    as_of = reports[0].get("as_of_date", "") if reports else ""
    result = ranker.run(as_of_date=as_of)

    # Pretty table
    print(f"\n=== Top {len(result.picks)} Picks (total ¥{result.total_cash:,.0f}) ===\n")
    print(f"{'Rank':<5}{'Ticker':<12}{'Name':<10}{'Industry':<12}"
          f"{'Score':>7}{'Decision':>10}{'Conf':>6}{'Target ¥':>14}{'Shares':>9}")
    for p in result.picks:
        val = f"{p.target_value:,.0f}"
        print(f"{p.rank:<5}{p.ticker:<12}{p.name[:8]:<10}{(p.industry or '-')[:10]:<12}"
              f"{p.score:>7.1f}{p.decision.upper():>10}{p.decision_confidence:>6.0f}"
              f"{val:>14}{p.target_shares:>9}")

    if result.rejected:
        print(f"\n--- Rejected ({len(result.rejected)}) ---")
        for r in result.rejected[:10]:
            print(f"  {r.ticker:<12} score={r.score:>5.1f}  {r.reason}")

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(asdict(result), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"\n✓ Wrote RankResult → {args.output}")


if __name__ == "__main__":
    main()
