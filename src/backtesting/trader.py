from __future__ import annotations

import logging

from src.tools.ticker_cn import price_limit_pct

from .portfolio import Portfolio
from .types import Action, ActionLiteral

logger = logging.getLogger(__name__)


def _limit_reject(ticker: str, price: float, prev_close: float, is_st: bool = False) -> bool:
    """Return True if the order price touches the daily price limit (A-share 涨跌停).

    A-share ticks are 0.01 yuan; the exchange rounds limit prices to 2 decimals.
    """
    if prev_close is None or prev_close <= 0 or price is None or price <= 0:
        return False
    limit = price_limit_pct(ticker, is_st_flag=is_st)
    high = round(prev_close * (1.0 + limit), 2)
    low = round(prev_close * (1.0 - limit), 2)
    # Use a tiny epsilon to tolerate float noise in ``price`` when equal
    eps = 1e-9
    return price >= high - eps or price <= low + eps


class TradeExecutor:
    """A-share trade executor.

    Enforcements:
        1. **No short-selling on A-shares.** ``short`` / ``cover`` orders are
           silently converted to ``hold`` with a warning.
        2. **Daily price-limit check (涨跌停).** If the requested price touches
           the limit (±10% main / ±20% GEM-STAR / ±5% ST / ±30% BSE), the order
           is rejected.
        3. **T+1 sell restriction** is enforced inside ``Portfolio.apply_long_sell``.
    """

    def execute_trade(
        self,
        ticker: str,
        action: ActionLiteral,
        quantity: float,
        current_price: float,
        portfolio: Portfolio,
        *,
        prev_close: float | None = None,
        is_st: bool = False,
    ) -> int:
        if quantity is None or quantity <= 0:
            return 0

        try:
            action_enum = Action(action) if not isinstance(action, Action) else action
        except Exception:  # noqa: BLE001
            action_enum = Action.HOLD

        # Rule 1: no short-selling on A-shares
        if action_enum in (Action.SHORT, Action.COVER):
            logger.warning(
                "Action %s on %s ignored: A-share market does not support short-selling.",
                action_enum.value,
                ticker,
            )
            return 0

        # Rule 2: daily price limit — only reject when caller supplied prev_close
        if prev_close is not None and _limit_reject(ticker, float(current_price), float(prev_close), is_st=is_st):
            logger.info(
                "Order %s %s @ %.4f rejected: price hit ±%.0f%% limit (prev_close=%.4f)",
                action_enum.value,
                ticker,
                float(current_price),
                price_limit_pct(ticker, is_st_flag=is_st) * 100,
                float(prev_close),
            )
            return 0

        if action_enum == Action.BUY:
            return portfolio.apply_long_buy(ticker, int(quantity), float(current_price))
        if action_enum == Action.SELL:
            return portfolio.apply_long_sell(ticker, int(quantity), float(current_price))

        # hold or unknown action
        return 0
