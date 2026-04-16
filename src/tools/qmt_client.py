"""QMT / xtquant accelerator for A-share data.

Use when you have the **迅投极速策略交易系统 mini** client installed locally and
want lower-latency, higher-quality market / financial data than akshare's
public endpoints.

Activation (all three required):

    1. Install the xtquant wheel shipped with your QMT client, e.g.::

           pip install "D:\\\\迅投极速策略交易系统\\\\bin.x64\\\\Lib\\\\site-packages\\\\xtquant-*.whl"

    2. Keep the QMT desktop client running and logged in.
    3. In ``.env`` set::

           QMT_ENABLED=true
           QMT_PATH=C:\\迅投极速策略交易系统\\userdata_mini
           QMT_ACCOUNT=12345678

When ``QMT_ENABLED=true`` but any of these preconditions fails, ``api.py``
logs a warning and transparently falls back to akshare. Insider trades and
company news are always served by akshare — QMT does not expose them.
"""
from __future__ import annotations

import logging
import os
from typing import Any

import pandas as pd

from src.data.models import FinancialMetrics, Price
from src.tools.ticker_cn import get_code, get_exchange, normalize_ticker, to_qmt_symbol

logger = logging.getLogger(__name__)


class QMTClient:
    """Thin wrapper around :mod:`xtquant.xtdata`.

    Only the three most performance-sensitive calls are routed through QMT:
    daily prices, financial sheets, and market cap. Everything else falls back
    to akshare (see ``api.py``).
    """

    def __init__(self) -> None:
        try:
            from xtquant import xtdata  # type: ignore
        except Exception as exc:  # noqa: BLE001
            raise ImportError(
                "xtquant not installed. Install the wheel shipped with your QMT client "
                "and keep the desktop app running. Then re-run with QMT_ENABLED=true."
            ) from exc

        self._xtdata = xtdata
        self._qmt_path = os.environ.get("QMT_PATH")
        self._account = os.environ.get("QMT_ACCOUNT")

        # xtdata.connect() is a no-op on recent builds; call if available.
        connect = getattr(xtdata, "connect", None)
        if callable(connect):
            try:
                connect()
            except Exception as exc:  # noqa: BLE001
                raise RuntimeError(f"xtdata.connect failed: {exc}") from exc

    # ------------------------------------------------------------------ #
    # Prices                                                             #
    # ------------------------------------------------------------------ #

    def get_prices(self, ticker: str, start_date: str, end_date: str) -> list[Price]:
        ticker = normalize_ticker(ticker)
        symbol = to_qmt_symbol(ticker)  # "600519.SH"

        start_compact = start_date.replace("-", "")
        end_compact = end_date.replace("-", "")

        get_ex = getattr(self._xtdata, "get_market_data_ex", None)
        if get_ex is None:
            raise RuntimeError("xtdata.get_market_data_ex not available")

        data = get_ex(
            ["open", "high", "low", "close", "volume"],
            [symbol],
            period="1d",
            start_time=start_compact,
            end_time=end_compact,
            dividend_type="front",  # 前复权
        )
        # xtdata returns {symbol: DataFrame indexed by date-string 'YYYYMMDD'}
        df = data.get(symbol)
        if df is None or df.empty:
            return []

        prices: list[Price] = []
        for idx, row in df.iterrows():
            date_str = str(idx)
            # Normalize YYYYMMDD → YYYY-MM-DD
            if len(date_str) == 8 and date_str.isdigit():
                date_str = f"{date_str[:4]}-{date_str[4:6]}-{date_str[6:]}"
            try:
                prices.append(
                    Price(
                        open=float(row["open"]),
                        close=float(row["close"]),
                        high=float(row["high"]),
                        low=float(row["low"]),
                        volume=int(row["volume"]) if pd.notna(row["volume"]) else 0,
                        time=date_str,
                    )
                )
            except (KeyError, ValueError, TypeError) as exc:
                logger.debug("QMT skip malformed row for %s: %s", ticker, exc)
        return prices

    # ------------------------------------------------------------------ #
    # Market cap                                                         #
    # ------------------------------------------------------------------ #

    def get_market_cap(self, ticker: str, end_date: str) -> float | None:
        ticker = normalize_ticker(ticker)
        symbol = to_qmt_symbol(ticker)

        detail = self._xtdata.get_instrument_detail(symbol)
        if not detail:
            return None

        # xtquant exposes 'TotalVolumn' (typo in the SDK) or 'TotalVolume' depending on build
        total_shares = detail.get("TotalVolumn") or detail.get("TotalVolume")
        if not total_shares:
            return None

        # Latest close on or before end_date
        prices = self.get_prices(ticker, end_date, end_date)
        if not prices:
            # Walk back up to 30 days looking for a trading day
            start_ts = (pd.Timestamp(end_date) - pd.Timedelta(days=30)).strftime("%Y-%m-%d")
            prices = self.get_prices(ticker, start_ts, end_date)
        if not prices:
            return None

        return prices[-1].close * float(total_shares)

    # ------------------------------------------------------------------ #
    # Financial metrics (light-weight; falls through to akshare otherwise) #
    # ------------------------------------------------------------------ #

    def get_financial_data_raw(self, ticker: str) -> dict[str, Any] | None:
        """Return the raw QMT financial-data dict keyed by report date (YYYYMMDD)."""
        ticker = normalize_ticker(ticker)
        symbol = to_qmt_symbol(ticker)
        get_fin = getattr(self._xtdata, "get_financial_data", None)
        if get_fin is None:
            return None
        try:
            data = get_fin([symbol], table_list=["Balance", "Income", "CashFlow"])
        except Exception as exc:  # noqa: BLE001
            logger.warning("QMT get_financial_data failed: %s", exc)
            return None
        return data.get(symbol)
