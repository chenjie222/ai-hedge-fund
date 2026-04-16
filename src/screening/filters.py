"""Pure-function filters used by the Screener.

Each filter takes a row (pandas Series with snapshot columns) and config, returns
True to keep / False to drop. Designed for unit testing without network calls.
"""
from __future__ import annotations

from typing import Any

import pandas as pd


def _safe_float(value: Any) -> float | None:
    """Coerce akshare cell values to float; return None for NaN / non-numeric."""
    if value is None:
        return None
    try:
        import math

        f = float(value)
        if math.isnan(f) or math.isinf(f):
            return None
        return f
    except (TypeError, ValueError):
        return None


def is_st(row: pd.Series) -> bool:
    """True if the stock is ST / *ST / 退 (delisting risk)."""
    name = str(row.get("名称", "") or "")
    return name.startswith("ST") or name.startswith("*ST") or "退" in name


def passes_market_cap(row: pd.Series, *, min_market_cap: float | None) -> bool:
    """Total market cap (元) ≥ ``min_market_cap``. Skip filter if min is None."""
    if min_market_cap is None:
        return True
    mc = _safe_float(row.get("总市值"))
    if mc is None:
        return False
    return mc >= min_market_cap


def passes_pe(row: pd.Series, *, min_pe: float | None, max_pe: float | None) -> bool:
    """``min_pe ≤ PE ≤ max_pe``; if either bound is None, that side is skipped.

    PE field used: ``市盈率-动态`` (dynamic PE). When PE is N/A or negative it is
    treated as failing both bounds (loss-making companies).
    """
    pe = _safe_float(row.get("市盈率-动态"))
    if pe is None:
        # Loss-making or missing → fails both bounds
        return False
    if min_pe is not None and pe < min_pe:
        return False
    if max_pe is not None and pe > max_pe:
        return False
    return True


def passes_pb(row: pd.Series, *, max_pb: float | None) -> bool:
    """PB ≤ ``max_pb``. Skip if None."""
    if max_pb is None:
        return True
    pb = _safe_float(row.get("市净率"))
    if pb is None:
        return False
    return pb <= max_pb


def passes_turnover(row: pd.Series, *, min_turnover_rate: float | None) -> bool:
    """换手率 (%) ≥ ``min_turnover_rate``. Skip if None."""
    if min_turnover_rate is None:
        return True
    tr = _safe_float(row.get("换手率"))
    if tr is None:
        return False
    return tr >= min_turnover_rate


def passes_industry(
    row: pd.Series,
    *,
    whitelist: list[str] | None,
    blacklist: list[str] | None,
) -> bool:
    """Apply industry whitelist / blacklist. Whitelist takes precedence.

    Industry field is sourced upstream (set on the row before filtering).
    """
    industry = str(row.get("industry", "") or "").strip()
    if whitelist:
        return industry in set(whitelist)
    if blacklist:
        return industry not in set(blacklist)
    return True


def passes_listing_age(row: pd.Series, *, min_listing_days: int | None) -> bool:
    """Filter by days since IPO; the listing date column is set upstream."""
    if min_listing_days is None or min_listing_days <= 0:
        return True
    listed = row.get("listing_date")
    if listed is None or (isinstance(listed, float) and pd.isna(listed)):
        # No listing-date info → conservative: keep (caller may add separate filter)
        return True
    try:
        listed_ts = pd.Timestamp(listed)
    except Exception:  # noqa: BLE001
        return True
    age_days = (pd.Timestamp.now() - listed_ts).days
    return age_days >= min_listing_days
