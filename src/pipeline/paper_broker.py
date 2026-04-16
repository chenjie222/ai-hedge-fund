"""PaperBroker: forward paper-trading bookkeeping.

Maintains a persistent virtual portfolio across days. Each day:
  1. Load ``state/simulated_portfolio.json`` (or initialize it)
  2. Reconcile today's Ranker picks against current holdings:
        - picks that aren't held  → BUY
        - held stocks not in picks → SELL (subject to T+1)
        - held stocks still in picks → HOLD (positions updated to latest price for valuation)
  3. Execute using today's reference price (defaults to each pick's last_close)
  4. Enforce A-share rules (T+1, no short, lot size 100)
  5. Append trade_log.csv and equity_curve.csv
  6. Rewrite simulated_portfolio.json

This is **forward paper trading** — different from the historical backtester
in that it steps forward one day at a time and persists state between runs.
"""
from __future__ import annotations

import csv
import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
# Persistent schema                                                           #
# --------------------------------------------------------------------------- #


@dataclass
class SimPosition:
    ticker: str
    long: int = 0
    long_available: int = 0        # T+1: shares purchased on prior sessions
    cost_basis: float = 0.0
    first_buy_date: str | None = None


@dataclass
class SimPortfolio:
    mode: str = "simulate"
    initial_cash: float = 1_000_000.0
    current_cash: float = 1_000_000.0
    positions: dict[str, dict] = field(default_factory=dict)  # ticker → SimPosition dict
    last_update_date: str | None = None
    trade_log: str = "state/trade_log.csv"
    equity_curve: str = "state/equity_curve.csv"

    @classmethod
    def initialize(cls, initial_cash: float) -> "SimPortfolio":
        return cls(
            mode="simulate",
            initial_cash=float(initial_cash),
            current_cash=float(initial_cash),
            positions={},
            last_update_date=None,
        )

    @classmethod
    def load(cls, path: Path) -> "SimPortfolio | None":
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(**data)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(asdict(self), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )


@dataclass
class TradeEvent:
    date: str
    ticker: str
    action: str       # "BUY" | "SELL"
    shares: int
    price: float
    value: float
    reason: str
    realized_pnl: float = 0.0


# --------------------------------------------------------------------------- #
# Broker                                                                      #
# --------------------------------------------------------------------------- #


class PaperBroker:
    """Forward paper trader. All state lives in a JSON file."""

    def __init__(
        self,
        state_dir: Path = Path("state"),
        *,
        initial_cash: float = 1_000_000.0,
        lot_size: int = 100,
    ) -> None:
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.portfolio_path = self.state_dir / "simulated_portfolio.json"
        self.trade_log_path = self.state_dir / "trade_log.csv"
        self.equity_curve_path = self.state_dir / "equity_curve.csv"
        self.initial_cash = float(initial_cash)
        self.lot_size = int(lot_size)

        self.portfolio = SimPortfolio.load(self.portfolio_path)
        if self.portfolio is None:
            logger.info("No existing simulated portfolio — initializing with ¥%s", f"{initial_cash:,.0f}")
            self.portfolio = SimPortfolio.initialize(initial_cash)
            self.portfolio.save(self.portfolio_path)

    # ------------------------------------------------------------------ #
    # Public API                                                         #
    # ------------------------------------------------------------------ #

    def apply_day(
        self,
        *,
        as_of_date: str,
        picks: list[dict],           # RankedPick dicts, each with ticker/target_shares/last_close
        benchmark_close: float | None = None,
        benchmark_base_close: float | None = None,
    ) -> dict[str, Any]:
        """Reconcile today's picks against current holdings and record the day.

        Returns a dict with today's trades + snapshot metrics.
        """
        # Already processed this date?
        if self.portfolio.last_update_date == as_of_date:
            logger.info("Already ran paper broker for %s — skipping", as_of_date)
            return self._build_snapshot(as_of_date, trades=[], picks=picks,
                                        benchmark_close=benchmark_close,
                                        benchmark_base_close=benchmark_base_close,
                                        skipped=True)

        # 1. End-of-day rollover FROM previous session: today's available = previous total
        for pos in self.portfolio.positions.values():
            pos["long_available"] = pos["long"]

        picks_by_ticker = {p["ticker"]: p for p in picks}
        held_tickers = set(self.portfolio.positions.keys())
        pick_tickers = set(picks_by_ticker.keys())

        trades: list[TradeEvent] = []

        # 2. SELL: held but not in today's picks (or held but decision changed to hold-only)
        for ticker in sorted(held_tickers - pick_tickers):
            pos = self.portfolio.positions[ticker]
            if pos["long_available"] <= 0:
                logger.info("[%s] cannot sell yet (T+1 locked)", ticker)
                continue
            # Reference price: use last known close (from equity curve or skip if unknown)
            price = self._latest_price_for_sell(ticker, picks)
            if price is None:
                logger.warning("[%s] skipping SELL — no reference price available", ticker)
                continue
            trades.append(self._sell(ticker, shares=pos["long_available"],
                                     price=price, date=as_of_date,
                                     reason="not in today's picks"))

        # 3. BUY new picks that we don't hold yet
        for ticker in sorted(pick_tickers - held_tickers):
            p = picks_by_ticker[ticker]
            target = int(p.get("target_shares", 0) or 0)
            price = p.get("last_close")
            if target <= 0 or not price:
                continue
            shares = self._round_down_to_lot(target)
            if shares <= 0:
                continue
            # Check cash availability
            cost = shares * price
            if cost > self.portfolio.current_cash:
                max_afford = self._round_down_to_lot(int(self.portfolio.current_cash // price))
                if max_afford <= 0:
                    logger.info("[%s] insufficient cash for any lot", ticker)
                    continue
                shares = max_afford
                cost = shares * price
            trades.append(self._buy(ticker, shares=shares, price=price,
                                    date=as_of_date, reason=f"new pick rank={p.get('rank', '?')}"))

        # 4. Held AND in picks → update cost_basis is unnecessary (cost stays),
        #    but we may want to adjust position size toward target.
        #    Keep it simple in v1: hold as-is unless picks mark an explicit rebalance.
        #    (Rebalancing logic could be added in a future iteration.)

        # 5. Advance date
        self.portfolio.last_update_date = as_of_date

        # 6. Persist everything
        self.portfolio.save(self.portfolio_path)
        self._append_trade_log(trades)

        snapshot = self._build_snapshot(
            as_of_date=as_of_date, trades=trades, picks=picks,
            benchmark_close=benchmark_close, benchmark_base_close=benchmark_base_close,
        )
        self._append_equity_curve(snapshot)
        return snapshot

    # ------------------------------------------------------------------ #
    # Helpers — orders                                                   #
    # ------------------------------------------------------------------ #

    def _round_down_to_lot(self, shares: int) -> int:
        return (int(shares) // self.lot_size) * self.lot_size

    def _buy(self, ticker: str, *, shares: int, price: float, date: str, reason: str) -> TradeEvent:
        cost = shares * price
        pos = self.portfolio.positions.get(ticker)
        if pos is None:
            pos = {
                "ticker": ticker, "long": 0, "long_available": 0,
                "cost_basis": 0.0, "first_buy_date": date,
            }
            self.portfolio.positions[ticker] = pos
        # Weighted-average cost basis
        old_shares = pos["long"]
        old_cost = pos["cost_basis"] * old_shares if old_shares else 0.0
        new_total = old_shares + shares
        pos["cost_basis"] = (old_cost + cost) / new_total if new_total else 0.0
        pos["long"] = new_total
        # T+1: long_available does NOT increase today
        self.portfolio.current_cash -= cost

        return TradeEvent(
            date=date, ticker=ticker, action="BUY",
            shares=shares, price=round(price, 2), value=round(cost, 2),
            reason=reason,
        )

    def _sell(self, ticker: str, *, shares: int, price: float, date: str, reason: str) -> TradeEvent:
        pos = self.portfolio.positions[ticker]
        sellable = min(shares, pos["long_available"])
        sellable = self._round_down_to_lot(sellable) or sellable
        sellable = min(sellable, pos["long_available"])
        if sellable <= 0:
            raise ValueError(f"{ticker}: nothing sellable")
        proceeds = sellable * price
        cost_basis = pos["cost_basis"]
        realized = (price - cost_basis) * sellable

        pos["long"] -= sellable
        pos["long_available"] -= sellable
        self.portfolio.current_cash += proceeds

        if pos["long"] <= 0:
            # Fully closed — keep an archived entry by removing from positions
            del self.portfolio.positions[ticker]

        return TradeEvent(
            date=date, ticker=ticker, action="SELL",
            shares=sellable, price=round(price, 2), value=round(proceeds, 2),
            reason=reason, realized_pnl=round(realized, 2),
        )

    def _latest_price_for_sell(self, ticker: str, picks: list[dict]) -> float | None:
        """Try to resolve today's reference price for a SELL on a ticker that's
        not in today's picks. Fall back to cost_basis if truly unknown."""
        # 1. Check if the ticker was in picks (but lower-ranked) — not the case here since
        #    we only call _sell on tickers in (held - picks), so skip.
        # 2. Use cost_basis as a last resort (zero realized pnl approximation).
        pos = self.portfolio.positions.get(ticker)
        if pos is None:
            return None
        return pos.get("cost_basis")

    # ------------------------------------------------------------------ #
    # Helpers — persistence                                              #
    # ------------------------------------------------------------------ #

    def _append_trade_log(self, trades: list[TradeEvent]) -> None:
        if not trades:
            return
        exists = self.trade_log_path.exists()
        with self.trade_log_path.open("a", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            if not exists:
                w.writerow(["date", "ticker", "action", "shares", "price", "value",
                            "realized_pnl", "reason"])
            for t in trades:
                w.writerow([t.date, t.ticker, t.action, t.shares, t.price,
                            t.value, t.realized_pnl, t.reason])

    def _build_snapshot(
        self, *,
        as_of_date: str, trades: list[TradeEvent], picks: list[dict],
        benchmark_close: float | None, benchmark_base_close: float | None,
        skipped: bool = False,
    ) -> dict[str, Any]:
        prices_by_ticker: dict[str, float] = {p["ticker"]: float(p.get("last_close") or 0) for p in picks}
        # For held positions not in picks, fall back to cost_basis (flat assumption)
        positions_value = 0.0
        for ticker, pos in self.portfolio.positions.items():
            price = prices_by_ticker.get(ticker) or pos.get("cost_basis") or 0
            positions_value += pos["long"] * price

        total_value = self.portfolio.current_cash + positions_value
        cum_return_pct = (total_value / self.portfolio.initial_cash - 1.0) * 100

        benchmark_cum_pct = None
        if benchmark_close and benchmark_base_close:
            benchmark_cum_pct = (benchmark_close / benchmark_base_close - 1.0) * 100

        return {
            "date": as_of_date,
            "total_value": round(total_value, 2),
            "cash": round(self.portfolio.current_cash, 2),
            "positions_value": round(positions_value, 2),
            "cum_return_pct": round(cum_return_pct, 2),
            "benchmark_cum_return_pct": round(benchmark_cum_pct, 2) if benchmark_cum_pct is not None else None,
            "trades": [asdict(t) for t in trades],
            "held_count": len(self.portfolio.positions),
            "skipped": skipped,
        }

    def _append_equity_curve(self, snapshot: dict) -> None:
        exists = self.equity_curve_path.exists()
        with self.equity_curve_path.open("a", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            if not exists:
                w.writerow([
                    "date", "total_value", "cash", "positions_value",
                    "cum_return_pct", "benchmark_cum_return_pct", "held_count",
                ])
            w.writerow([
                snapshot["date"], snapshot["total_value"], snapshot["cash"],
                snapshot["positions_value"], snapshot["cum_return_pct"],
                snapshot["benchmark_cum_return_pct"], snapshot["held_count"],
            ])
