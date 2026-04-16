"""Data access layer for the AI Hedge Fund — A-share edition.

All seven public functions keep their original signatures so that upstream
agents, backtester, and web routes remain unchanged. The ``api_key`` parameter
is accepted but ignored (kept for backwards compatibility).

Primary data source: **akshare** (Eastmoney / Sina).
Optional accelerator: **QMT / xtquant** — activated only when
``QMT_ENABLED=true`` and the ``xtquant`` module can be imported. If a QMT call
fails for any reason the function falls back to akshare silently.

Design:
    1. ``get_prices``              → akshare ``stock_zh_a_daily`` (primary) /
                                     ``stock_zh_a_hist`` (fallback) / QMT
    2. ``get_financial_metrics``   → derived from balance sheet, profit sheet,
                                     cash flow + spot quotes
    3. ``search_line_items``       → merged balance / profit / cash-flow rows
    4. ``get_insider_trades``      → ``stock_ggcg_em`` filtered by ticker
    5. ``get_company_news``        → ``stock_news_em``
    6. ``get_market_cap``          → spot quote (today) / derived (historical)
    7. ``prices_to_df``             → unchanged
"""
from __future__ import annotations

import datetime
import logging
import os
import time
from functools import lru_cache
from typing import Callable, TypeVar

import pandas as pd

from src.data.cache import get_cache
from src.data.models import (
    CompanyNews,
    FinancialMetrics,
    InsiderTrade,
    LineItem,
    Price,
)
from src.tools.ticker_cn import (
    get_code,
    get_exchange,
    is_index,
    normalize_ticker,
    to_akshare_prefixed,
    to_akshare_symbol,
)

logger = logging.getLogger(__name__)

_cache = get_cache()

T = TypeVar("T")

# --------------------------------------------------------------------------- #
# Utilities                                                                   #
# --------------------------------------------------------------------------- #


def _retry(fn: Callable[[], T], *, tries: int = 3, delay: float = 2.0, label: str = "") -> T | None:
    """Call ``fn`` with simple retry on exceptions (Eastmoney sometimes drops the connection)."""
    last_exc: Exception | None = None
    for attempt in range(1, tries + 1):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            logger.debug("%s attempt %d/%d failed: %s", label, attempt, tries, exc)
            if attempt < tries:
                time.sleep(delay * attempt)
    if last_exc is not None:
        logger.warning("%s gave up after %d tries: %s", label, tries, last_exc)
    return None


def _fmt_date_compact(date_str: str) -> str:
    """YYYY-MM-DD → YYYYMMDD."""
    return date_str.replace("-", "")


def _safe_float(value) -> float | None:
    """Convert various numeric types from akshare to float, handling NaN / empty."""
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


# --------------------------------------------------------------------------- #
# QMT optional accelerator                                                    #
# --------------------------------------------------------------------------- #


def _qmt_enabled() -> bool:
    return os.environ.get("QMT_ENABLED", "").lower() in ("1", "true", "yes", "on")


@lru_cache(maxsize=1)
def _get_qmt_client():
    """Lazy singleton for the QMT client. Returns ``None`` if unavailable."""
    if not _qmt_enabled():
        return None
    try:
        from src.tools.qmt_client import QMTClient
    except Exception as exc:  # noqa: BLE001
        logger.info("QMT_ENABLED set but xtquant unavailable (%s); falling back to akshare", exc)
        return None
    try:
        return QMTClient()
    except Exception as exc:  # noqa: BLE001
        logger.warning("QMT client init failed: %s; falling back to akshare", exc)
        return None


# --------------------------------------------------------------------------- #
# 1) get_prices                                                               #
# --------------------------------------------------------------------------- #


def _ak_prices_sina(ticker: str, start_date: str, end_date: str) -> list[Price]:
    import akshare as ak

    prefixed = to_akshare_prefixed(ticker)  # e.g. sh600519

    def call():
        return ak.stock_zh_a_daily(
            symbol=prefixed,
            start_date=_fmt_date_compact(start_date),
            end_date=_fmt_date_compact(end_date),
            adjust="qfq",
        )

    df = _retry(call, label=f"stock_zh_a_daily {prefixed}")
    if df is None or df.empty:
        return []

    prices: list[Price] = []
    for _, row in df.iterrows():
        date_val = row.get("date") if "date" in df.columns else row.get("日期")
        date_str = pd.Timestamp(date_val).strftime("%Y-%m-%d")
        try:
            prices.append(
                Price(
                    open=float(row["open"]),
                    close=float(row["close"]),
                    high=float(row["high"]),
                    low=float(row["low"]),
                    volume=int(row["volume"]),
                    time=date_str,
                )
            )
        except (KeyError, ValueError, TypeError) as exc:
            logger.debug("Skip malformed price row for %s: %s", ticker, exc)
    return prices


def _ak_prices_em(ticker: str, start_date: str, end_date: str) -> list[Price]:
    import akshare as ak

    code = to_akshare_symbol(ticker)  # 600519

    def call():
        return ak.stock_zh_a_hist(
            symbol=code,
            period="daily",
            start_date=_fmt_date_compact(start_date),
            end_date=_fmt_date_compact(end_date),
            adjust="qfq",
        )

    df = _retry(call, label=f"stock_zh_a_hist {code}")
    if df is None or df.empty:
        return []

    # Chinese column names from Eastmoney
    col_map = {
        "日期": "date",
        "开盘": "open",
        "收盘": "close",
        "最高": "high",
        "最低": "low",
        "成交量": "volume",
    }
    df = df.rename(columns=col_map)

    prices: list[Price] = []
    for _, row in df.iterrows():
        try:
            prices.append(
                Price(
                    open=float(row["open"]),
                    close=float(row["close"]),
                    high=float(row["high"]),
                    low=float(row["low"]),
                    volume=int(row["volume"]),
                    time=pd.Timestamp(row["date"]).strftime("%Y-%m-%d"),
                )
            )
        except (KeyError, ValueError, TypeError) as exc:
            logger.debug("Skip malformed price row for %s: %s", ticker, exc)
    return prices


def _ak_index_prices(ticker: str, start_date: str, end_date: str) -> list[Price]:
    """Fetch index daily prices (沪深300 / 上证综指 / etc.)."""
    import akshare as ak

    prefixed = to_akshare_prefixed(ticker)  # sh000300 / sz399006
    df = _retry(lambda: ak.stock_zh_index_daily(symbol=prefixed), label=f"index_daily {prefixed}")
    if df is None or df.empty:
        return []

    start_ts = pd.Timestamp(start_date)
    end_ts = pd.Timestamp(end_date)
    df["date"] = pd.to_datetime(df["date"])
    mask = (df["date"] >= start_ts) & (df["date"] <= end_ts)
    df = df[mask]

    prices: list[Price] = []
    for _, row in df.iterrows():
        try:
            prices.append(
                Price(
                    open=float(row["open"]),
                    close=float(row["close"]),
                    high=float(row["high"]),
                    low=float(row["low"]),
                    volume=int(row["volume"]) if pd.notna(row["volume"]) else 0,
                    time=row["date"].strftime("%Y-%m-%d"),
                )
            )
        except (KeyError, ValueError, TypeError) as exc:
            logger.debug("Skip malformed index row for %s: %s", ticker, exc)
    return prices


def get_prices(ticker: str, start_date: str, end_date: str, api_key: str | None = None) -> list[Price]:
    """Fetch daily OHLCV for an A-share ticker (qfq-adjusted). ``api_key`` is ignored.

    Accepts both individual stocks (600519, 000001.SZ) and market indices
    (000300 沪深300, 399006 创业板指, ...).
    """
    ticker = normalize_ticker(ticker)
    cache_key = f"{ticker}_{start_date}_{end_date}"

    if cached := _cache.get_prices(cache_key):
        return [Price(**p) for p in cached]

    # Index: only Sina index endpoint supports these codes
    if is_index(ticker):
        prices = _ak_index_prices(ticker, start_date, end_date)
        if prices:
            _cache.set_prices(cache_key, [p.model_dump() for p in prices])
        return prices

    # 1) QMT accelerator
    qmt = _get_qmt_client()
    if qmt is not None:
        try:
            prices = qmt.get_prices(ticker, start_date, end_date)
            if prices:
                _cache.set_prices(cache_key, [p.model_dump() for p in prices])
                return prices
        except Exception as exc:  # noqa: BLE001
            logger.warning("QMT get_prices(%s) failed, falling back: %s", ticker, exc)

    # 2) akshare Sina (usually more reliable)
    prices = _ak_prices_sina(ticker, start_date, end_date)

    # 3) akshare Eastmoney fallback
    if not prices:
        prices = _ak_prices_em(ticker, start_date, end_date)

    if prices:
        _cache.set_prices(cache_key, [p.model_dump() for p in prices])
    return prices


# --------------------------------------------------------------------------- #
# Financial statements helpers                                                #
# --------------------------------------------------------------------------- #


def _em_symbol(ticker: str) -> str:
    """Format for ``stock_*_sheet_by_report_em`` (e.g. ``SH600519``)."""
    return f"{get_exchange(ticker)}{get_code(ticker)}"


def _em_safe(num) -> float | None:
    v = _safe_float(num)
    if v is None:
        return None
    return v


@lru_cache(maxsize=128)
def _get_balance_sheet(ticker: str) -> pd.DataFrame | None:
    import akshare as ak

    sym = _em_symbol(ticker)
    df = _retry(lambda: ak.stock_balance_sheet_by_report_em(symbol=sym), label=f"balance_sheet {sym}")
    if df is None or df.empty:
        return None
    df = df.sort_values("REPORT_DATE", ascending=False).reset_index(drop=True)
    return df


@lru_cache(maxsize=128)
def _get_profit_sheet(ticker: str) -> pd.DataFrame | None:
    import akshare as ak

    sym = _em_symbol(ticker)
    df = _retry(lambda: ak.stock_profit_sheet_by_report_em(symbol=sym), label=f"profit_sheet {sym}")
    if df is None or df.empty:
        return None
    df = df.sort_values("REPORT_DATE", ascending=False).reset_index(drop=True)
    return df


@lru_cache(maxsize=128)
def _get_cash_flow_sheet(ticker: str) -> pd.DataFrame | None:
    import akshare as ak

    sym = _em_symbol(ticker)
    df = _retry(lambda: ak.stock_cash_flow_sheet_by_report_em(symbol=sym), label=f"cashflow {sym}")
    if df is None or df.empty:
        return None
    df = df.sort_values("REPORT_DATE", ascending=False).reset_index(drop=True)
    return df


def _normalize_report_date(raw) -> str:
    """Eastmoney REPORT_DATE looks like '2024-12-31 00:00:00'."""
    if raw is None:
        return ""
    return str(raw).split(" ")[0]


# --------------------------------------------------------------------------- #
# Spot quote / market cap helpers                                             #
# --------------------------------------------------------------------------- #


@lru_cache(maxsize=1)
def _get_spot_snapshot() -> pd.DataFrame | None:
    """One-shot A-share spot snapshot (cached for the session).

    Preference order:
        1. Eastmoney ``stock_zh_a_spot_em`` — full schema (PE/PB/市值/换手率)
        2. Sina ``stock_zh_a_spot`` — reduced schema (OHLCV only, no fundamentals)

    When only Sina is reachable the returned frame has the same ``代码`` /
    ``名称`` / ``最新价`` / ``涨跌幅`` columns as Eastmoney but lacks
    ``总市值`` / ``市盈率-动态`` / ``市净率`` / ``换手率``. Callers should treat
    missing columns gracefully (filters skip None values).

    Env ``SKIP_EASTMONEY_SPOT=1`` forces Sina directly (useful when Eastmoney is
    rate-limited or when the parent process must avoid loading py_mini_racer,
    which can conflict with subprocess-spawned children).
    """
    import akshare as ak

    skip_em = os.environ.get("SKIP_EASTMONEY_SPOT", "").lower() in ("1", "true", "yes", "on")

    if not skip_em:
        # Primary: Eastmoney (full)
        df = _retry(lambda: ak.stock_zh_a_spot_em(), label="stock_zh_a_spot_em")
        if df is not None and not df.empty:
            return df
        logger.info("Eastmoney snapshot unreachable; falling back to Sina snapshot (reduced schema).")
    else:
        logger.info("SKIP_EASTMONEY_SPOT set; using Sina snapshot directly.")

    # Fallback: Sina (reduced) — columns are ['代码','名称','最新价','涨跌额',
    # '涨跌幅','买入','卖出','昨收','今开','最高','最低','成交量','成交额','时间戳'].
    # Sina codes are prefixed (sh600519 / sz000001 / bj835174); strip prefix so
    # the ``代码`` column matches Eastmoney's plain 6-digit format.
    df_sina = _retry(lambda: ak.stock_zh_a_spot(), label="stock_zh_a_spot (sina)")
    if df_sina is None or df_sina.empty:
        return None

    df_sina = df_sina.copy()
    # Normalize 代码 column: sh600519 → 600519
    if "代码" in df_sina.columns:
        df_sina["代码"] = df_sina["代码"].astype(str).str.replace(
            r"^(sh|sz|bj)", "", regex=True
        )
    return df_sina


def _get_spot_row(ticker: str) -> pd.Series | None:
    df = _get_spot_snapshot()
    if df is None or df.empty:
        return None
    code = to_akshare_symbol(ticker)
    # Column '代码' holds the plain 6-digit code
    code_col = "代码" if "代码" in df.columns else df.columns[1]
    match = df[df[code_col] == code]
    if match.empty:
        return None
    return match.iloc[0]


# --------------------------------------------------------------------------- #
# 2) get_financial_metrics                                                    #
# --------------------------------------------------------------------------- #


def _derive_metrics_for_period(
    ticker: str,
    report_date: str,
    balance_row: pd.Series | None,
    profit_row: pd.Series | None,
    cashflow_row: pd.Series | None,
    prior_profit_row: pd.Series | None,
    prior_balance_row: pd.Series | None,
    price: float | None,
    shares_out: float | None,
) -> FinancialMetrics:
    """Compute ratios from raw EM statements. All fields are best-effort."""
    b = balance_row
    p = profit_row
    c = cashflow_row

    total_assets = _em_safe(b.get("TOTAL_ASSETS")) if b is not None else None
    total_liab = _em_safe(b.get("TOTAL_LIABILITIES")) if b is not None else None
    total_equity = _em_safe(b.get("TOTAL_EQUITY")) if b is not None else None
    parent_equity = _em_safe(b.get("TOTAL_PARENT_EQUITY")) if b is not None else None
    current_assets = _em_safe(b.get("TOTAL_CURRENT_ASSETS")) if b is not None else None
    current_liab = _em_safe(b.get("TOTAL_CURRENT_LIAB")) if b is not None else None
    inventory = _em_safe(b.get("INVENTORY")) if b is not None else None
    monetary = _em_safe(b.get("MONETARYFUNDS")) if b is not None else None
    short_loan = _em_safe(b.get("SHORT_LOAN")) if b is not None else 0.0
    long_loan = _em_safe(b.get("LONG_LOAN")) if b is not None else 0.0

    revenue = _em_safe(p.get("TOTAL_OPERATE_INCOME")) if p is not None else None
    operate_cost = _em_safe(p.get("OPERATE_COST")) if p is not None else None
    operate_profit = _em_safe(p.get("OPERATE_PROFIT")) if p is not None else None
    net_profit = _em_safe(p.get("NETPROFIT")) if p is not None else None
    parent_np = _em_safe(p.get("PARENT_NETPROFIT")) if p is not None else None
    eps_basic = _em_safe(p.get("BASIC_EPS")) if p is not None else None

    netcash_operate = _em_safe(c.get("NETCASH_OPERATE")) if c is not None else None
    capex = _em_safe(c.get("CONSTRUCT_LONG_ASSET")) if c is not None else None
    fcf: float | None = None
    if netcash_operate is not None and capex is not None:
        fcf = netcash_operate - capex

    prior_revenue = _em_safe(prior_profit_row.get("TOTAL_OPERATE_INCOME")) if prior_profit_row is not None else None
    prior_net = _em_safe(prior_profit_row.get("NETPROFIT")) if prior_profit_row is not None else None
    prior_eps = _em_safe(prior_profit_row.get("BASIC_EPS")) if prior_profit_row is not None else None
    prior_equity = _em_safe(prior_balance_row.get("TOTAL_EQUITY")) if prior_balance_row is not None else None

    def _growth(cur: float | None, prev: float | None) -> float | None:
        if cur is None or prev is None or prev == 0:
            return None
        return (cur - prev) / abs(prev)

    revenue_growth = _growth(revenue, prior_revenue)
    earnings_growth = _growth(net_profit, prior_net)
    eps_growth = _growth(eps_basic, prior_eps)
    equity_growth = _growth(total_equity, prior_equity)

    # Ratios
    def _ratio(num: float | None, den: float | None) -> float | None:
        if num is None or den is None or den == 0:
            return None
        return num / den

    market_cap: float | None = None
    shares: float | None = _safe_float(shares_out)
    if price is not None and shares is not None:
        market_cap = price * shares

    pe = _ratio(market_cap, parent_np) if parent_np else _ratio(market_cap, net_profit)
    pb = _ratio(market_cap, parent_equity) if parent_equity else _ratio(market_cap, total_equity)
    ps = _ratio(market_cap, revenue)
    gross_margin = _ratio(revenue - operate_cost if (revenue is not None and operate_cost is not None) else None, revenue)
    operating_margin = _ratio(operate_profit, revenue)
    net_margin = _ratio(net_profit, revenue)
    roe = _ratio(parent_np if parent_np else net_profit, parent_equity if parent_equity else total_equity)
    roa = _ratio(net_profit, total_assets)
    current_ratio = _ratio(current_assets, current_liab)
    quick_ratio = _ratio(
        (current_assets - inventory) if (current_assets is not None and inventory is not None) else None,
        current_liab,
    )
    cash_ratio = _ratio(monetary, current_liab)
    total_debt = (short_loan or 0.0) + (long_loan or 0.0)
    debt_to_equity = _ratio(total_debt, parent_equity if parent_equity else total_equity)
    debt_to_assets = _ratio(total_liab, total_assets)
    fcf_yield = _ratio(fcf, market_cap)
    peg = None
    if pe is not None and earnings_growth is not None and earnings_growth != 0:
        peg = pe / (earnings_growth * 100)

    ebitda_growth = None  # not derivable simply

    return FinancialMetrics(
        ticker=ticker,
        report_period=report_date,
        period="quarterly",
        currency="CNY",
        market_cap=market_cap,
        enterprise_value=None,
        price_to_earnings_ratio=pe,
        price_to_book_ratio=pb,
        price_to_sales_ratio=ps,
        enterprise_value_to_ebitda_ratio=None,
        enterprise_value_to_revenue_ratio=None,
        free_cash_flow_yield=fcf_yield,
        peg_ratio=peg,
        gross_margin=gross_margin,
        operating_margin=operating_margin,
        net_margin=net_margin,
        return_on_equity=roe,
        return_on_assets=roa,
        return_on_invested_capital=None,
        asset_turnover=_ratio(revenue, total_assets),
        inventory_turnover=_ratio(operate_cost, inventory),
        receivables_turnover=None,
        days_sales_outstanding=None,
        operating_cycle=None,
        working_capital_turnover=None,
        current_ratio=current_ratio,
        quick_ratio=quick_ratio,
        cash_ratio=cash_ratio,
        operating_cash_flow_ratio=_ratio(netcash_operate, current_liab),
        debt_to_equity=debt_to_equity,
        debt_to_assets=debt_to_assets,
        interest_coverage=None,
        revenue_growth=revenue_growth,
        earnings_growth=earnings_growth,
        book_value_growth=equity_growth,
        earnings_per_share_growth=eps_growth,
        free_cash_flow_growth=None,
        operating_income_growth=None,
        ebitda_growth=ebitda_growth,
        payout_ratio=None,
        earnings_per_share=eps_basic,
        book_value_per_share=_ratio(parent_equity if parent_equity else total_equity, shares),
        free_cash_flow_per_share=_ratio(fcf, shares),
    )


def get_financial_metrics(
    ticker: str,
    end_date: str,
    period: str = "ttm",
    limit: int = 10,
    api_key: str | None = None,
) -> list[FinancialMetrics]:
    """Return per-report-date financial metrics, newest first, up to ``limit`` entries."""
    ticker = normalize_ticker(ticker)
    cache_key = f"{ticker}_{period}_{end_date}_{limit}"
    if cached := _cache.get_financial_metrics(cache_key):
        return [FinancialMetrics(**m) for m in cached]

    balance = _get_balance_sheet(ticker)
    profit = _get_profit_sheet(ticker)
    cashflow = _get_cash_flow_sheet(ticker)

    if balance is None and profit is None:
        return []

    # Build per-period dictionaries keyed by normalized report_date
    def _index(df: pd.DataFrame | None) -> dict[str, pd.Series]:
        if df is None:
            return {}
        out: dict[str, pd.Series] = {}
        for _, row in df.iterrows():
            date = _normalize_report_date(row.get("REPORT_DATE"))
            if date and date not in out:
                out[date] = row
        return out

    b_idx = _index(balance)
    p_idx = _index(profit)
    c_idx = _index(cashflow)

    # Report dates available, filtered by end_date and sorted desc
    all_dates = sorted(set(b_idx) | set(p_idx), reverse=True)
    all_dates = [d for d in all_dates if d and d <= end_date]
    all_dates = all_dates[:limit]

    # Get a price / outstanding-shares pair for market-cap estimation.
    # Prefer Eastmoney spot (most accurate, but often unreachable), then Sina daily.
    price: float | None = None
    shares_out: float | None = None

    spot_row = _get_spot_row(ticker)
    if spot_row is not None:
        price = _safe_float(spot_row.get("最新价"))
        total_mcap = _safe_float(spot_row.get("总市值"))
        if price and total_mcap:
            shares_out = total_mcap / price

    if price is None or shares_out is None:
        # Sina fallback: load last quote on/before end_date with outstanding_share column
        try:
            import akshare as ak

            start_sina = (pd.Timestamp(end_date) - pd.Timedelta(days=60)).strftime("%Y%m%d")
            sina_df = _retry(
                lambda: ak.stock_zh_a_daily(
                    symbol=to_akshare_prefixed(ticker),
                    start_date=start_sina,
                    end_date=_fmt_date_compact(end_date),
                    adjust="",
                ),
                label=f"sina mcap probe {ticker}",
            )
            if sina_df is not None and not sina_df.empty:
                last = sina_df.iloc[-1]
                price = _safe_float(last.get("close"))
                shares_out = _safe_float(last.get("outstanding_share"))
        except Exception as exc:  # noqa: BLE001
            logger.debug("sina mcap probe failed for %s: %s", ticker, exc)

    results: list[FinancialMetrics] = []
    for i, date in enumerate(all_dates):
        prior_date = all_dates[i + 1] if i + 1 < len(all_dates) else None
        results.append(
            _derive_metrics_for_period(
                ticker=ticker,
                report_date=date,
                balance_row=b_idx.get(date),
                profit_row=p_idx.get(date),
                cashflow_row=c_idx.get(date),
                prior_profit_row=p_idx.get(prior_date) if prior_date else None,
                prior_balance_row=b_idx.get(prior_date) if prior_date else None,
                price=price,
                shares_out=shares_out,
            )
        )

    if results:
        _cache.set_financial_metrics(cache_key, [m.model_dump() for m in results])
    return results


# --------------------------------------------------------------------------- #
# 3) search_line_items                                                        #
# --------------------------------------------------------------------------- #

# Mapping: our logical line-item names  →  (statement, EM column name)
# Agents ask for items like "revenue", "net_income", "free_cash_flow". We serve
# these from the appropriate Eastmoney sheet column.
_LINE_ITEM_MAP: dict[str, tuple[str, str | None]] = {
    # income statement
    "revenue": ("profit", "TOTAL_OPERATE_INCOME"),
    "total_revenue": ("profit", "TOTAL_OPERATE_INCOME"),
    "operating_income": ("profit", "OPERATE_PROFIT"),
    "operating_profit": ("profit", "OPERATE_PROFIT"),
    "operating_expense": ("profit", "TOTAL_OPERATE_COST"),
    "operating_costs": ("profit", "OPERATE_COST"),
    "cost_of_revenue": ("profit", "OPERATE_COST"),
    "gross_profit": ("profit", None),  # derived
    "gross_margin": ("profit", None),  # derived ratio
    "research_and_development": ("profit", "RESEARCH_EXPENSE"),
    "net_income": ("profit", "PARENT_NETPROFIT"),
    "net_income_total": ("profit", "NETPROFIT"),
    "net_income_common_stockholders": ("profit", "PARENT_NETPROFIT"),
    "net_income_ex_nonrecurring": ("profit", "DEDUCT_PARENT_NETPROFIT"),
    "earnings_per_share": ("profit", "BASIC_EPS"),
    "diluted_earnings_per_share": ("profit", "DILUTED_EPS"),
    "income_tax_expense": ("profit", "INCOME_TAX"),
    "ebit": ("profit", "OPERATE_PROFIT"),
    "interest_expense": ("profit", "FE_INTEREST_EXPENSE"),
    # balance sheet
    "total_assets": ("balance", "TOTAL_ASSETS"),
    "total_liabilities": ("balance", "TOTAL_LIABILITIES"),
    "total_debt": ("balance", None),  # derived: SHORT_LOAN + LONG_LOAN
    "shareholders_equity": ("balance", "TOTAL_PARENT_EQUITY"),
    "total_equity": ("balance", "TOTAL_EQUITY"),
    "current_assets": ("balance", "TOTAL_CURRENT_ASSETS"),
    "total_current_assets": ("balance", "TOTAL_CURRENT_ASSETS"),
    "current_liabilities": ("balance", "TOTAL_CURRENT_LIAB"),
    "total_current_liabilities": ("balance", "TOTAL_CURRENT_LIAB"),
    "cash_and_equivalents": ("balance", "MONETARYFUNDS"),
    "inventory": ("balance", "INVENTORY"),
    "goodwill": ("balance", "GOODWILL"),
    "goodwill_and_intangible_assets": ("balance", None),  # derived
    "intangible_assets": ("balance", "INTANGIBLE_ASSET"),
    "fixed_assets": ("balance", "FIXED_ASSET"),
    "short_term_debt": ("balance", "SHORT_LOAN"),
    "long_term_debt": ("balance", "LONG_LOAN"),
    "outstanding_shares": ("balance", "SHARE_CAPITAL"),
    "treasury_shares": ("balance", "TREASURY_SHARES"),
    "working_capital": ("balance", None),  # derived
    "book_value_per_share": ("balance", None),  # derived
    # cash flow
    "operating_cash_flow": ("cashflow", "NETCASH_OPERATE"),
    "cash_flow_from_operations": ("cashflow", "NETCASH_OPERATE"),
    "capital_expenditure": ("cashflow", "CONSTRUCT_LONG_ASSET"),
    "free_cash_flow": ("cashflow", None),  # derived: operate - capex
    "dividends_and_other_cash_distributions": ("cashflow", "ASSIGN_DIVIDEND_PORFIT"),
    "depreciation_and_amortization": ("cashflow", "FA_IR_DEPR"),
    "issuance_or_purchase_of_equity_shares": ("cashflow", "ACCEPT_INVEST_CASH"),
}


def _derive_line_item_value(
    key: str,
    balance_row: pd.Series | None,
    profit_row: pd.Series | None,
    cashflow_row: pd.Series | None,
) -> float | None:
    """Handle derived items not in a single EM column."""
    if key in ("gross_profit",):
        if profit_row is None:
            return None
        rev = _em_safe(profit_row.get("TOTAL_OPERATE_INCOME"))
        cost = _em_safe(profit_row.get("OPERATE_COST"))
        if rev is None or cost is None:
            return None
        return rev - cost
    if key in ("gross_margin",):
        if profit_row is None:
            return None
        rev = _em_safe(profit_row.get("TOTAL_OPERATE_INCOME"))
        cost = _em_safe(profit_row.get("OPERATE_COST"))
        if not rev or cost is None:
            return None
        return (rev - cost) / rev
    if key == "total_debt":
        if balance_row is None:
            return None
        s = _em_safe(balance_row.get("SHORT_LOAN")) or 0.0
        l = _em_safe(balance_row.get("LONG_LOAN")) or 0.0
        return s + l
    if key == "working_capital":
        if balance_row is None:
            return None
        ca = _em_safe(balance_row.get("TOTAL_CURRENT_ASSETS"))
        cl = _em_safe(balance_row.get("TOTAL_CURRENT_LIAB"))
        if ca is None or cl is None:
            return None
        return ca - cl
    if key == "goodwill_and_intangible_assets":
        if balance_row is None:
            return None
        g = _em_safe(balance_row.get("GOODWILL")) or 0.0
        i = _em_safe(balance_row.get("INTANGIBLE_ASSET")) or 0.0
        return g + i
    if key == "book_value_per_share":
        if balance_row is None:
            return None
        eq = _em_safe(balance_row.get("TOTAL_PARENT_EQUITY")) or _em_safe(balance_row.get("TOTAL_EQUITY"))
        sh = _em_safe(balance_row.get("SHARE_CAPITAL"))
        if not eq or not sh:
            return None
        return eq / sh
    if key == "free_cash_flow":
        if cashflow_row is None:
            return None
        op = _em_safe(cashflow_row.get("NETCASH_OPERATE"))
        cx = _em_safe(cashflow_row.get("CONSTRUCT_LONG_ASSET"))
        if op is None or cx is None:
            return None
        return op - cx
    return None


def search_line_items(
    ticker: str,
    line_items: list[str],
    end_date: str,
    period: str = "ttm",
    limit: int = 10,
    api_key: str | None = None,
) -> list[LineItem]:
    """Return the requested line items across the most recent ``limit`` report periods."""
    ticker = normalize_ticker(ticker)

    balance = _get_balance_sheet(ticker)
    profit = _get_profit_sheet(ticker)
    cashflow = _get_cash_flow_sheet(ticker)

    if balance is None and profit is None and cashflow is None:
        return []

    def _index(df: pd.DataFrame | None) -> dict[str, pd.Series]:
        if df is None:
            return {}
        out: dict[str, pd.Series] = {}
        for _, row in df.iterrows():
            date = _normalize_report_date(row.get("REPORT_DATE"))
            if date and date not in out:
                out[date] = row
        return out

    b_idx = _index(balance)
    p_idx = _index(profit)
    c_idx = _index(cashflow)

    all_dates = sorted(set(b_idx) | set(p_idx) | set(c_idx), reverse=True)
    all_dates = [d for d in all_dates if d and d <= end_date][:limit]

    results: list[LineItem] = []
    for date in all_dates:
        b_row = b_idx.get(date)
        p_row = p_idx.get(date)
        c_row = c_idx.get(date)

        extra: dict[str, float | None] = {}
        for key in line_items:
            mapping = _LINE_ITEM_MAP.get(key)
            value: float | None = None
            if mapping:
                stmt, col = mapping
                row = {"profit": p_row, "balance": b_row, "cashflow": c_row}[stmt]
                if col is not None and row is not None:
                    value = _em_safe(row.get(col))
                else:
                    value = _derive_line_item_value(key, b_row, p_row, c_row)
            else:
                # Unknown item: try raw lookup across all three sheets
                for row in (p_row, b_row, c_row):
                    if row is not None and key in row.index:
                        value = _em_safe(row[key])
                        break
            extra[key] = value

        results.append(
            LineItem(
                ticker=ticker,
                report_period=date,
                period="quarterly",
                currency="CNY",
                **extra,
            )
        )
    return results


# --------------------------------------------------------------------------- #
# 4) get_insider_trades                                                       #
# --------------------------------------------------------------------------- #


@lru_cache(maxsize=1)
def _get_ggcg_all() -> pd.DataFrame | None:
    import akshare as ak

    return _retry(lambda: ak.stock_ggcg_em(symbol="全部"), label="stock_ggcg_em")


def get_insider_trades(
    ticker: str,
    end_date: str,
    start_date: str | None = None,
    limit: int = 1000,
    api_key: str | None = None,
) -> list[InsiderTrade]:
    """Map 董监高股份变动 (shareholding changes) to the InsiderTrade model."""
    ticker = normalize_ticker(ticker)
    cache_key = f"{ticker}_{start_date or 'none'}_{end_date}_{limit}"
    if cached := _cache.get_insider_trades(cache_key):
        return [InsiderTrade(**t) for t in cached]

    df = _get_ggcg_all()
    if df is None or df.empty:
        return []

    code = to_akshare_symbol(ticker)
    # Column mapping for stock_ggcg_em (Chinese column names):
    # 代码, 名称, 最新价, 涨跌幅, 股东名称, 股份变动信息-日期,
    # 股份变动信息-变动数量, 股份变动信息-占总股本比例,
    # 股份变动信息-占流通股比例,
    # 变动截止日期-持股数量, 变动截止日期-占总股本比例,
    # 变动截止日期-流通股数量, 变动截止日期-占流通股比例,
    # 变动起始日, 变动截止日, 公告日期
    cols = df.columns
    code_col = next((c for c in cols if c == "代码"), None)
    if code_col is None:
        return []

    sub = df[df[code_col] == code]
    if sub.empty:
        return []

    def _col(name_substrs: list[str]) -> str | None:
        for c in cols:
            if all(s in c for s in name_substrs):
                return c
        return None

    # stock_ggcg_em columns (Eastmoney 董监高 shareholding changes):
    #   代码, 名称, 最新价, 涨跌幅, 股东名称,
    #   股份变动信息-变动数量, 股份变动信息-占总股本比例, 股份变动信息-占流通股比例,
    #   变动截止日期-持股数量, 变动截止日期-占总股本比例,
    #   变动截止日期-流通股数量, 变动截止日期-占流通股比例,
    #   变动起始日, 变动截止日, 公告日期
    name_col = _col(["股东名称"]) or _col(["名称"])
    change_qty_col = _col(["变动信息", "变动数量"])
    shares_after_col = _col(["变动截止", "持股数量"])
    announce_col = _col(["公告日期"])
    start_col = _col(["变动起始日"])
    end_col = _col(["变动截止日"])
    # Use 变动截止日 as the effective transaction date
    change_date_col = end_col or start_col

    trades: list[InsiderTrade] = []
    for _, row in sub.iterrows():
        announce = row.get(announce_col) if announce_col else None
        change_date = row.get(change_date_col) if change_date_col else None

        filing_date = pd.Timestamp(announce).strftime("%Y-%m-%d") if announce is not None and pd.notna(announce) else (
            pd.Timestamp(change_date).strftime("%Y-%m-%d") if change_date is not None and pd.notna(change_date) else ""
        )
        if not filing_date:
            continue
        if filing_date > end_date:
            continue
        if start_date and filing_date < start_date:
            continue

        shares = _em_safe(row.get(change_qty_col)) if change_qty_col else None
        shares_after = _em_safe(row.get(shares_after_col)) if shares_after_col else None
        name = row.get(name_col) if name_col else None
        txn_date = pd.Timestamp(change_date).strftime("%Y-%m-%d") if change_date is not None and pd.notna(change_date) else None

        trades.append(
            InsiderTrade(
                ticker=ticker,
                issuer=None,
                name=str(name) if name is not None and pd.notna(name) else None,
                title=None,
                is_board_director=None,
                transaction_date=txn_date,
                transaction_shares=shares,
                transaction_price_per_share=None,
                transaction_value=None,
                shares_owned_before_transaction=None,
                shares_owned_after_transaction=shares_after,
                security_title=None,
                filing_date=filing_date,
            )
        )

    trades = sorted(trades, key=lambda t: t.filing_date, reverse=True)[:limit]
    if trades:
        _cache.set_insider_trades(cache_key, [t.model_dump() for t in trades])
    return trades


# --------------------------------------------------------------------------- #
# 5) get_company_news                                                         #
# --------------------------------------------------------------------------- #


def get_company_news(
    ticker: str,
    end_date: str,
    start_date: str | None = None,
    limit: int = 1000,
    api_key: str | None = None,
) -> list[CompanyNews]:
    """Fetch recent Eastmoney news for the ticker; sentiment is left unset."""
    import akshare as ak

    ticker = normalize_ticker(ticker)
    cache_key = f"{ticker}_{start_date or 'none'}_{end_date}_{limit}"
    if cached := _cache.get_company_news(cache_key):
        return [CompanyNews(**n) for n in cached]

    code = to_akshare_symbol(ticker)
    df = _retry(lambda: ak.stock_news_em(symbol=code), label=f"stock_news_em {code}")
    if df is None or df.empty:
        return []

    # Expected Chinese column names:
    # 关键词, 新闻标题, 新闻内容, 发布时间, 文章来源, 新闻链接
    cols = df.columns

    def _first(*candidates: str) -> str | None:
        for c in candidates:
            if c in cols:
                return c
        return None

    title_col = _first("新闻标题", "标题")
    content_col = _first("新闻内容", "摘要")
    time_col = _first("发布时间", "时间")
    source_col = _first("文章来源", "来源")
    url_col = _first("新闻链接", "链接")

    news: list[CompanyNews] = []
    for _, row in df.iterrows():
        title = row.get(title_col) if title_col else None
        if not title or (isinstance(title, float) and pd.isna(title)):
            continue
        t_raw = row.get(time_col) if time_col else None
        try:
            date_str = pd.Timestamp(t_raw).strftime("%Y-%m-%d") if t_raw is not None else end_date
        except Exception:  # noqa: BLE001
            date_str = end_date

        if date_str > end_date:
            continue
        if start_date and date_str < start_date:
            continue

        url = row.get(url_col) if url_col else None
        source = row.get(source_col) if source_col else None

        news.append(
            CompanyNews(
                ticker=ticker,
                title=str(title),
                author=None,
                source=str(source) if source is not None and pd.notna(source) else "eastmoney",
                date=date_str,
                url=str(url) if url is not None and pd.notna(url) else "",
                sentiment=None,
            )
        )

    news = news[:limit]
    if news:
        _cache.set_company_news(cache_key, [n.model_dump() for n in news])
    return news


# --------------------------------------------------------------------------- #
# 6) get_market_cap                                                           #
# --------------------------------------------------------------------------- #


def _market_cap_from_sina(ticker: str, end_date: str) -> float | None:
    """Derive market cap via Sina daily quote: close × outstanding_share on/before ``end_date``."""
    import akshare as ak

    prefixed = to_akshare_prefixed(ticker)
    # Use a 30-day window ending on end_date to find the last trading bar
    start = (pd.Timestamp(end_date) - pd.Timedelta(days=30)).strftime("%Y%m%d")

    def call():
        return ak.stock_zh_a_daily(
            symbol=prefixed,
            start_date=start,
            end_date=_fmt_date_compact(end_date),
            adjust="",
        )

    df = _retry(call, label=f"sina daily for mcap {prefixed}")
    if df is None or df.empty:
        return None

    if "outstanding_share" not in df.columns:
        return None
    last = df.iloc[-1]
    close = _safe_float(last.get("close"))
    shares = _safe_float(last.get("outstanding_share"))
    if close is None or shares is None or shares <= 0:
        return None
    return close * shares


def get_market_cap(ticker: str, end_date: str, api_key: str | None = None) -> float | None:
    """Return the market cap in CNY.

    Preference order:
        1. Spot snapshot (Eastmoney) — if end_date is today and it's reachable.
        2. Sina daily quote — ``close × outstanding_share`` on/before ``end_date``.
        3. Derived via get_financial_metrics() (slowest, requires EM financial sheets).
    """
    ticker = normalize_ticker(ticker)
    today = datetime.datetime.now().strftime("%Y-%m-%d")

    if end_date >= today:
        spot = _get_spot_row(ticker)
        if spot is not None:
            mcap = _safe_float(spot.get("总市值"))
            if mcap is not None:
                return mcap

    # Sina fallback — reliable and works for historical dates
    mcap = _market_cap_from_sina(ticker, end_date)
    if mcap is not None:
        return mcap

    metrics = get_financial_metrics(ticker, end_date, limit=1)
    if not metrics:
        return None
    return metrics[0].market_cap


# --------------------------------------------------------------------------- #
# 7) prices_to_df / get_price_data                                            #
# --------------------------------------------------------------------------- #


def prices_to_df(prices: list[Price]) -> pd.DataFrame:
    """Convert prices to a DataFrame keyed by date."""
    df = pd.DataFrame([p.model_dump() for p in prices])
    if df.empty:
        return df
    df["Date"] = pd.to_datetime(df["time"])
    df.set_index("Date", inplace=True)
    for col in ("open", "close", "high", "low", "volume"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df.sort_index(inplace=True)
    return df


def get_price_data(ticker: str, start_date: str, end_date: str, api_key: str | None = None) -> pd.DataFrame:
    prices = get_prices(ticker, start_date, end_date, api_key=api_key)
    return prices_to_df(prices)


# --------------------------------------------------------------------------- #
# 8) get_universe — index constituents / market universes                     #
# --------------------------------------------------------------------------- #

# Map universe name → CSI index code used by ak.index_stock_cons
_UNIVERSE_TO_INDEX = {
    "hs300": "000300",   # 沪深 300
    "zz500": "000905",   # 中证 500
    "zz1000": "000852",  # 中证 1000
    "sse50": "000016",   # 上证 50
    "gem": "399006",     # 创业板指
    "star50": "000688",  # 科创 50
}


@lru_cache(maxsize=8)
def get_universe(name: str) -> list[str]:
    """Return canonical tickers for a named A-share universe.

    Args:
        name: One of ``hs300`` / ``zz500`` / ``zz1000`` / ``sse50`` / ``gem`` /
              ``star50`` / ``all``.

    Returns:
        Sorted list of canonical tickers (``{code}.{SH|SZ|BJ}``).

    Notes:
        - Cached per Python session via ``lru_cache``.
        - For ``all``, uses the spot-snapshot endpoint (may be rate-limited).
    """
    import akshare as ak

    name = name.strip().lower()

    if name == "all":
        df = _get_spot_snapshot()
        if df is None or df.empty:
            return []
        col = "代码" if "代码" in df.columns else df.columns[1]
        codes = sorted(set(df[col].astype(str)))
    else:
        index_code = _UNIVERSE_TO_INDEX.get(name)
        if index_code is None:
            raise ValueError(
                f"Unknown universe {name!r}. Choose from: "
                f"{sorted(set(list(_UNIVERSE_TO_INDEX) + ['all']))}"
            )

        def _call():
            return ak.index_stock_cons(index_code)

        df = _retry(_call, label=f"index_stock_cons({index_code})")
        if df is None or df.empty:
            return []

        # Columns: 品种代码, 品种名称, 纳入日期
        code_col = next((c for c in df.columns if "代码" in c), df.columns[0])
        codes = sorted(set(df[code_col].astype(str)))

    # Normalize to canonical form (handles index-only inputs gracefully)
    out: list[str] = []
    for c in codes:
        try:
            out.append(normalize_ticker(c))
        except ValueError:
            logger.debug("Skipping unrecognised code in universe %s: %s", name, c)
    return sorted(out)


# --------------------------------------------------------------------------- #
# 9) get_market_snapshot — full A-share quote table                           #
# --------------------------------------------------------------------------- #


def get_market_snapshot() -> pd.DataFrame | None:
    """Return the full A-share market spot snapshot from Eastmoney.

    Columns include 代码 / 名称 / 最新价 / 涨跌幅 / 换手率 / 市盈率-动态 / 市净率 /
    总市值 / 流通市值 / 成交量 / 成交额 / etc.

    Returns ``None`` if the endpoint is unreachable (Eastmoney sometimes rate
    limits). Callers should treat ``None`` as "snapshot temporarily unavailable"
    and degrade gracefully.
    """
    return _get_spot_snapshot()
