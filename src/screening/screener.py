"""A-share Screener: starting universe → hard filters → Top-N candidates."""
from __future__ import annotations

import argparse
import json
import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path

import pandas as pd

from src.screening import filters as F
from src.screening.universes import SUPPORTED_UNIVERSES, load_universe
from src.tools.api import get_market_snapshot
from src.tools.ticker_cn import normalize_ticker

logger = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
# Config / Result dataclasses                                                 #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class ScreenConfig:
    """Configuration for one screening run."""

    universe: str = "hs300"

    # Hard filters
    min_market_cap: float | None = 50_000_000_000  # 500 亿元 default for hs300
    max_pe: float | None = 50.0
    min_pe: float | None = 0.0  # exclude loss-making
    max_pb: float | None = None
    min_turnover_rate: float | None = 0.5  # %
    exclude_st: bool = True
    exclude_new_listing_days: int = 180
    industry_whitelist: list[str] | None = None
    industry_blacklist: list[str] | None = None

    # Output
    top_n: int = 20
    sort_by: str = "market_cap_desc"  # see _SORT_KEYS

    @classmethod
    def from_dict(cls, data: dict) -> "ScreenConfig":
        """Build from a YAML/JSON dict; ignores unknown keys to stay forgiving."""
        valid = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in valid})


@dataclass(frozen=True)
class ScreenCandidate:
    """One stock that survived all filters, ready for downstream analysis."""

    ticker: str          # canonical, e.g. 600519.SH
    name: str            # 茅台
    industry: str | None  # 白酒
    market_cap: float | None  # 元
    pe: float | None
    pb: float | None
    turnover_rate: float | None
    last_close: float | None
    pct_change: float | None  # 当日涨跌幅 %


# --------------------------------------------------------------------------- #
# Sort keys                                                                   #
# --------------------------------------------------------------------------- #

_SORT_KEYS: dict[str, tuple[str, bool]] = {
    # name → (snapshot column, ascending?)
    "market_cap_desc": ("总市值", False),
    "market_cap_asc":  ("总市值", True),
    "pe_asc":          ("市盈率-动态", True),
    "pe_desc":         ("市盈率-动态", False),
    "pb_asc":          ("市净率", True),
    "turnover_desc":   ("换手率", False),
    "pct_change_desc": ("涨跌幅", False),
}


# --------------------------------------------------------------------------- #
# Screener                                                                    #
# --------------------------------------------------------------------------- #


class Screener:
    """Orchestrate a full screening pass: universe → filter → sort → Top-N."""

    def __init__(self, config: ScreenConfig | None = None):
        self.config = config or ScreenConfig()

    def run(self) -> list[ScreenCandidate]:
        """Run the full screen. Returns Top-N candidates ordered by ``sort_by``."""
        cfg = self.config
        logger.info("Loading universe %r", cfg.universe)

        if cfg.universe not in SUPPORTED_UNIVERSES:
            raise ValueError(
                f"Unknown universe {cfg.universe!r}. Choose from: {SUPPORTED_UNIVERSES}"
            )
        universe_tickers = set(load_universe(cfg.universe))
        if not universe_tickers:
            logger.warning("Universe %r returned 0 tickers", cfg.universe)
            return []

        snapshot = get_market_snapshot()
        if snapshot is None or snapshot.empty:
            logger.warning(
                "Market snapshot unavailable. Falling back to universe-only "
                "candidate list with no quantitative filters applied."
            )
            return self._fallback_no_snapshot(universe_tickers)

        # 1. Filter snapshot to universe
        snapshot = snapshot.copy()
        code_col = "代码" if "代码" in snapshot.columns else snapshot.columns[1]

        # Map plain code → canonical ticker (single allocation)
        snapshot["__canonical__"] = snapshot[code_col].astype(str).map(
            lambda c: _safe_normalize(c)
        )
        snapshot = snapshot[snapshot["__canonical__"].isin(universe_tickers)]

        if snapshot.empty:
            logger.warning("No tickers from universe %r matched the snapshot.", cfg.universe)
            return []

        snapshot = snapshot.dropna(subset=["__canonical__"])
        before = len(snapshot)

        # 2. Apply each filter, log eliminations
        snapshot = self._apply_filters(snapshot, cfg)
        after = len(snapshot)
        logger.info("Filters: %d → %d (dropped %d)", before, after, before - after)

        if snapshot.empty:
            return []

        # 3. Sort — fall back to price-based ordering if requested column is absent (Sina schema)
        sort_col, ascending = _SORT_KEYS.get(cfg.sort_by, _SORT_KEYS["market_cap_desc"])
        if sort_col not in snapshot.columns:
            logger.info("Sort column %r unavailable; falling back to '最新价' desc.", sort_col)
            sort_col = "最新价" if "最新价" in snapshot.columns else snapshot.columns[0]
            ascending = False
        snapshot = snapshot.sort_values(sort_col, ascending=ascending, na_position="last")

        # 4. Take Top-N → ScreenCandidate
        top = snapshot.head(cfg.top_n)
        return [self._row_to_candidate(row) for _, row in top.iterrows()]

    # ------------------------------------------------------------------ #
    # Helpers                                                            #
    # ------------------------------------------------------------------ #

    def _apply_filters(self, df: pd.DataFrame, cfg: ScreenConfig) -> pd.DataFrame:
        """Apply quantitative filters. Skip any filter whose required column is
        missing from the snapshot (e.g. reduced Sina schema without PE/市值)."""
        cols = set(df.columns)

        if cfg.exclude_st and "名称" in cols:
            before = len(df)
            df = df[~df.apply(F.is_st, axis=1)]
            logger.info("  exclude_st:       %d → %d", before, len(df))

        if "总市值" in cols and cfg.min_market_cap is not None:
            before = len(df)
            df = df[df.apply(lambda r: F.passes_market_cap(r, min_market_cap=cfg.min_market_cap), axis=1)]
            logger.info("  min_market_cap:   %d → %d", before, len(df))
        elif cfg.min_market_cap is not None:
            logger.info("  min_market_cap:   skipped (column '总市值' missing from snapshot)")

        if "市盈率-动态" in cols and (cfg.min_pe is not None or cfg.max_pe is not None):
            before = len(df)
            df = df[df.apply(lambda r: F.passes_pe(r, min_pe=cfg.min_pe, max_pe=cfg.max_pe), axis=1)]
            logger.info("  PE bounds:        %d → %d", before, len(df))
        elif cfg.min_pe is not None or cfg.max_pe is not None:
            logger.info("  PE bounds:        skipped (column '市盈率-动态' missing from snapshot)")

        if "市净率" in cols and cfg.max_pb is not None:
            before = len(df)
            df = df[df.apply(lambda r: F.passes_pb(r, max_pb=cfg.max_pb), axis=1)]
            logger.info("  max_pb:           %d → %d", before, len(df))
        elif cfg.max_pb is not None:
            logger.info("  max_pb:           skipped (column '市净率' missing from snapshot)")

        if "换手率" in cols and cfg.min_turnover_rate is not None:
            before = len(df)
            df = df[df.apply(lambda r: F.passes_turnover(r, min_turnover_rate=cfg.min_turnover_rate), axis=1)]
            logger.info("  min_turnover:     %d → %d", before, len(df))
        elif cfg.min_turnover_rate is not None:
            logger.info("  min_turnover:     skipped (column '换手率' missing from snapshot)")

        if (cfg.industry_whitelist or cfg.industry_blacklist) and "industry" in cols:
            before = len(df)
            df = df[df.apply(
                lambda r: F.passes_industry(
                    r, whitelist=cfg.industry_whitelist, blacklist=cfg.industry_blacklist
                ),
                axis=1,
            )]
            logger.info("  industry filter:  %d → %d", before, len(df))

        return df

    def _row_to_candidate(self, row: pd.Series) -> ScreenCandidate:
        return ScreenCandidate(
            ticker=row["__canonical__"],
            name=str(row.get("名称") or "").strip(),
            industry=str(row.get("industry") or "").strip() or None,
            market_cap=F._safe_float(row.get("总市值")),
            pe=F._safe_float(row.get("市盈率-动态")),
            pb=F._safe_float(row.get("市净率")),
            turnover_rate=F._safe_float(row.get("换手率")),
            last_close=F._safe_float(row.get("最新价")),
            pct_change=F._safe_float(row.get("涨跌幅")),
        )

    def _fallback_no_snapshot(self, tickers: set[str]) -> list[ScreenCandidate]:
        """When the snapshot is unreachable, return universe tickers (capped) with
        empty quantitative fields so the downstream pipeline can still run."""
        sorted_t = sorted(tickers)[: self.config.top_n]
        return [
            ScreenCandidate(
                ticker=t, name="", industry=None, market_cap=None, pe=None,
                pb=None, turnover_rate=None, last_close=None, pct_change=None,
            )
            for t in sorted_t
        ]


def _safe_normalize(code: str) -> str | None:
    try:
        return normalize_ticker(code)
    except ValueError:
        return None


# --------------------------------------------------------------------------- #
# CLI entry                                                                   #
# --------------------------------------------------------------------------- #


def _load_yaml_config(path: Path) -> dict:
    import yaml  # local import to keep core deps light

    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def main() -> None:
    parser = argparse.ArgumentParser(
        description="A-share Screener: filter a universe down to Top-N candidates."
    )
    parser.add_argument(
        "--config",
        type=Path,
        help="YAML config path (e.g. configs/screen/balanced.yaml). "
             "CLI flags override values from the config.",
    )
    parser.add_argument("--universe", type=str, help="hs300 / zz500 / zz1000 / sse50 / gem / star50 / all")
    parser.add_argument("--top", dest="top_n", type=int, help="Take Top-N after sorting")
    parser.add_argument("--min-market-cap", type=float, help="Minimum total market cap (元)")
    parser.add_argument("--max-pe", type=float, help="Maximum dynamic PE")
    parser.add_argument("--min-pe", type=float, help="Minimum dynamic PE")
    parser.add_argument("--max-pb", type=float, help="Maximum PB")
    parser.add_argument("--min-turnover", dest="min_turnover_rate", type=float, help="Min turnover %%")
    parser.add_argument("--no-st", dest="exclude_st", action="store_true", default=None)
    parser.add_argument("--sort-by", type=str, help=f"One of: {list(_SORT_KEYS)}")
    parser.add_argument("--output", type=Path, help="Optional JSON output path")

    args = parser.parse_args()

    raw: dict = {}
    if args.config:
        raw.update(_load_yaml_config(args.config))
    # CLI overrides
    for k in (
        "universe", "top_n", "min_market_cap", "max_pe", "min_pe", "max_pb",
        "min_turnover_rate", "exclude_st", "sort_by",
    ):
        v = getattr(args, k, None)
        if v is not None:
            raw[k] = v

    cfg = ScreenConfig.from_dict(raw)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    candidates = Screener(cfg).run()

    # Pretty stdout table
    if candidates:
        print(f"\n=== Screener: {cfg.universe} → Top {len(candidates)} ===\n")
        print(f"{'Rank':<5}{'Ticker':<12}{'Name':<10}{'Industry':<14}"
              f"{'MarketCap(亿)':>16}{'PE':>8}{'PB':>7}{'换手%':>7}{'Close':>10}")
        for i, c in enumerate(candidates, 1):
            mc_yi = f"{c.market_cap/1e8:,.0f}" if c.market_cap else "-"
            pe = f"{c.pe:,.1f}" if c.pe else "-"
            pb = f"{c.pb:,.1f}" if c.pb else "-"
            tr = f"{c.turnover_rate:,.2f}" if c.turnover_rate else "-"
            close = f"{c.last_close:,.2f}" if c.last_close else "-"
            print(f"{i:<5}{c.ticker:<12}{c.name:<10}{(c.industry or '-'):<14}"
                  f"{mc_yi:>16}{pe:>8}{pb:>7}{tr:>7}{close:>10}")
    else:
        print("No candidates produced (universe empty or all filters dropped them).")

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("w", encoding="utf-8") as f:
            json.dump([asdict(c) for c in candidates], f, ensure_ascii=False, indent=2)
        print(f"\n✓ Wrote {len(candidates)} candidates → {args.output}")


if __name__ == "__main__":
    main()
