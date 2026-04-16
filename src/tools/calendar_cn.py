"""A-share trading calendar utilities backed by akshare."""
from __future__ import annotations

from functools import lru_cache
from datetime import datetime, timedelta

import pandas as pd


@lru_cache(maxsize=1)
def _all_trading_days() -> pd.DatetimeIndex:
    """Load the full historical A-share trading calendar from akshare (cached)."""
    import akshare as ak
    df = ak.tool_trade_date_hist_sina()
    return pd.DatetimeIndex(pd.to_datetime(df["trade_date"])).sort_values()


def get_trading_days(start: str, end: str) -> pd.DatetimeIndex:
    """Return all A-share trading days between ``start`` and ``end`` inclusive (YYYY-MM-DD)."""
    days = _all_trading_days()
    start_ts = pd.Timestamp(start)
    end_ts = pd.Timestamp(end)
    mask = (days >= start_ts) & (days <= end_ts)
    return days[mask]


def previous_trading_day(date_str: str) -> str:
    """Return the nearest A-share trading day strictly before ``date_str`` (YYYY-MM-DD)."""
    days = _all_trading_days()
    target = pd.Timestamp(date_str)
    prior = days[days < target]
    if len(prior) == 0:
        raise ValueError(f"No trading day found before {date_str}")
    return prior[-1].strftime("%Y-%m-%d")


def next_trading_day(date_str: str) -> str:
    """Return the nearest A-share trading day strictly after ``date_str`` (YYYY-MM-DD)."""
    days = _all_trading_days()
    target = pd.Timestamp(date_str)
    later = days[days > target]
    if len(later) == 0:
        raise ValueError(f"No trading day found after {date_str}")
    return later[0].strftime("%Y-%m-%d")


def is_trading_day(date_str: str) -> bool:
    """Whether ``date_str`` is an A-share trading day."""
    days = _all_trading_days()
    return pd.Timestamp(date_str) in days


def nearest_trading_day_on_or_before(date_str: str) -> str:
    """Return the latest trading day that is on or before ``date_str``."""
    days = _all_trading_days()
    target = pd.Timestamp(date_str)
    on_or_before = days[days <= target]
    if len(on_or_before) == 0:
        raise ValueError(f"No trading day found on or before {date_str}")
    return on_or_before[-1].strftime("%Y-%m-%d")
