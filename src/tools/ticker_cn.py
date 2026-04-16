"""A-share ticker normalization utilities.

Internal canonical format: ``{6-digit code}.{SH|SZ|BJ}`` (e.g. ``600519.SH``).

Rules:
    - Shanghai (SH): codes starting with 6 (主板), 68 (科创板), 9 (B 股)
    - Shenzhen (SZ): codes starting with 0 (主板/中小), 3 (创业板)
    - Beijing (BJ): codes starting with 4, 8
"""
from __future__ import annotations

import re

_CANONICAL_RE = re.compile(r"^(?P<code>\d{6})\.(?P<exchange>SH|SZ|BJ)$")
_PREFIX_RE = re.compile(r"^(?P<exchange>sh|sz|bj)(?P<code>\d{6})$", re.IGNORECASE)
_CODE_ONLY_RE = re.compile(r"^\d{6}$")

# Whitelist of SH indices that share the 000xxx prefix with SZ stocks.
# Without this whitelist, 000xxx codes disambiguate as SZ stocks (000xxx = 深圳主板).
_SH_INDEX_CODES: frozenset[str] = frozenset({
    "000001",  # 上证综指 (collides with 平安银行 — see caveat below)
    "000016",  # 上证 50
    "000300",  # 沪深 300
    "000688",  # 科创 50
    "000852",  # 中证 1000
    "000905",  # 中证 500
})

# Caveat: ``000001`` is ambiguous — it is both the 上证综指 code and 平安银行's
# code. In stock context (our default) we treat it as 平安银行.SZ; callers that
# need the index should pass ``000001.SH`` explicitly.


def _infer_exchange(code: str) -> str:
    """Infer exchange from the 6-digit code.

    Stock prefixes:
        6xxxxx → SH  (main), 68xxxx → SH (STAR / 科创板), 9xxxxx → SH (B 股)
        0xxxxx → SZ  (main / 中小), 3xxxxx → SZ (创业板)
        4xxxxx, 8xxxxx → BJ (北交所)

    Index disambiguation (uses a small whitelist to avoid misclassifying stocks):
        000300 / 000905 / 000852 / 000016 / 000688 → SH (index)
        399xxx → SZ (index)
        (000001 stays SZ as 平安银行; pass 000001.SH for the 上证综指)
    """
    first = code[0]
    two = code[:2]

    # Known SH indices take precedence over the 0→SZ rule
    if code in _SH_INDEX_CODES and code != "000001":
        return "SH"
    if code.startswith("399"):
        return "SZ"

    # Stocks
    if first == "6" or two == "68" or first == "9":
        return "SH"
    if first == "0" or first == "3":
        return "SZ"
    if first in ("4", "8"):
        return "BJ"
    raise ValueError(f"Cannot infer exchange for code: {code}")


def is_index(ticker: str) -> bool:
    """Return True if ticker is a stock index (沪深 300 / 上证综指 / 深证成指 / 创业板指 等)."""
    canonical = normalize_ticker(ticker)
    code, exchange = canonical.split(".")
    # 399xxx on SZ are all indices; SH-exchange 000xxx codes in whitelist are indices
    if exchange == "SZ" and code.startswith("399"):
        return True
    if exchange == "SH" and code in _SH_INDEX_CODES:
        return True
    return False


def normalize_ticker(ticker: str) -> str:
    """Normalize any accepted A-share ticker format to ``{code}.{SH|SZ|BJ}``.

    Accepted inputs:
        - ``600519.SH`` / ``000001.SZ`` (canonical, returned as-is)
        - ``sh600519`` / ``SH600519`` / ``sz000001``
        - ``600519`` / ``000001`` (infer by code prefix)
    """
    if not ticker:
        raise ValueError("Ticker is empty")

    t = ticker.strip().upper()

    m = _CANONICAL_RE.match(t)
    if m:
        return f"{m['code']}.{m['exchange']}"

    m = _PREFIX_RE.match(t)
    if m:
        return f"{m['code']}.{m['exchange'].upper()}"

    if _CODE_ONLY_RE.match(t):
        return f"{t}.{_infer_exchange(t)}"

    raise ValueError(f"Invalid A-share ticker format: {ticker!r}")


def to_akshare_symbol(ticker: str) -> str:
    """Convert canonical ticker to akshare's plain 6-digit symbol (e.g. ``600519``)."""
    return normalize_ticker(ticker).split(".")[0]


def to_akshare_prefixed(ticker: str) -> str:
    """Convert canonical ticker to akshare lowercase prefixed symbol (e.g. ``sh600519``)."""
    canonical = normalize_ticker(ticker)
    code, exchange = canonical.split(".")
    return f"{exchange.lower()}{code}"


def to_qmt_symbol(ticker: str) -> str:
    """Convert canonical ticker to QMT / xtquant format (same as canonical: ``600519.SH``)."""
    return normalize_ticker(ticker)


def get_exchange(ticker: str) -> str:
    """Return the exchange code: ``SH`` | ``SZ`` | ``BJ``."""
    return normalize_ticker(ticker).split(".")[1]


def get_code(ticker: str) -> str:
    """Return the 6-digit numeric code."""
    return normalize_ticker(ticker).split(".")[0]


def is_gem_or_star(ticker: str) -> bool:
    """True for 创业板 (300/301) or 科创板 (688). ±20% daily limit."""
    code = get_code(ticker)
    return code.startswith(("300", "301", "688"))


def is_bse(ticker: str) -> bool:
    """True for 北交所 stocks. ±30% daily limit."""
    return get_exchange(ticker) == "BJ"


def price_limit_pct(ticker: str, is_st_flag: bool = False) -> float:
    """Return daily price limit as a fraction (e.g. 0.10 for ±10%).

    - 北交所: ±30%
    - 创业板/科创板 (非 ST): ±20%
    - ST / *ST: ±5%
    - 其他主板: ±10%
    """
    if is_bse(ticker):
        return 0.30
    if is_st_flag:
        return 0.05
    if is_gem_or_star(ticker):
        return 0.20
    return 0.10
