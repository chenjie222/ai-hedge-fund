"""Wrapper around src.tools.api.get_universe with usage docs."""
from __future__ import annotations

from src.tools.api import get_universe

SUPPORTED_UNIVERSES = ("hs300", "zz500", "zz1000", "sse50", "gem", "star50", "all")


def load_universe(name: str) -> list[str]:
    """Return canonical tickers for the named A-share universe.

    See :func:`src.tools.api.get_universe` for the underlying implementation.
    """
    return get_universe(name)
