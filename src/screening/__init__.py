"""A-share stock screening package.

Exposes the :class:`Screener` orchestrator and :class:`ScreenConfig` dataclass.
"""
from .screener import ScreenCandidate, ScreenConfig, Screener

__all__ = ["ScreenCandidate", "ScreenConfig", "Screener"]
