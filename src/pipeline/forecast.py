"""Forecast: semantic mapping of today's decision to multi-horizon direction probabilities.

⚠️ IMPORTANT: This is **not** a real market forecast. LLM agents cannot predict
future prices. The numbers below are a heuristic map from:

    (today's decision action, today's confidence)
        →  direction hint + subjective probability

intended to give users a single-glance sense of the signal strength over
different horizons. Every forecast output carries a disclaimer.
"""
from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path


# --------------------------------------------------------------------------- #
# Semantic probability tables                                                 #
# --------------------------------------------------------------------------- #

# Each entry is (prob_1d, prob_5d, prob_20d). Values are "probability of the
# decision's implied direction being correct" — ~50% means a coin flip.
_PROB_TABLE = {
    ("buy", "high"):      (0.55, 0.60, 0.65),   # confidence ≥ 80
    ("buy", "medium"):    (0.52, 0.55, 0.58),   # 60 ≤ conf < 80
    ("buy", "low"):       (0.50, 0.52, 0.54),   # conf < 60
    ("sell", "high"):     (0.55, 0.58, 0.60),
    ("sell", "medium"):   (0.52, 0.55, 0.57),
    ("sell", "low"):      (0.50, 0.52, 0.53),
    ("hold", "any"):      (0.50, 0.50, 0.52),
}

DISCLAIMER = (
    "本预测仅为 AI agent 信号的语义化映射，不是真实市场预测，"
    "不构成投资建议。仅供学习研究参考。"
)


def _confidence_bucket(confidence: float) -> str:
    if confidence >= 80:
        return "high"
    if confidence >= 60:
        return "medium"
    return "low"


# --------------------------------------------------------------------------- #
# Data classes                                                                #
# --------------------------------------------------------------------------- #


@dataclass
class HorizonForecast:
    direction: str           # "bullish" | "bearish" | "sideways"
    probability: float       # 0..1, probability of the implied direction
    confidence_tier: str     # "high" | "medium" | "low"
    note: str = ""


@dataclass
class TickerForecast:
    ticker: str
    as_of_date: str
    today_decision: str             # "buy" | "sell" | "hold"
    today_confidence: float
    forecast: dict[str, HorizonForecast] = field(default_factory=dict)
    disclaimer: str = DISCLAIMER


# --------------------------------------------------------------------------- #
# API                                                                         #
# --------------------------------------------------------------------------- #


def forecast_for(
    ticker: str,
    *,
    decision_action: str,
    decision_confidence: float,
    as_of_date: str,
) -> TickerForecast:
    """Build a TickerForecast from today's decision + confidence."""
    action = (decision_action or "hold").lower()
    tier = _confidence_bucket(decision_confidence)
    key = (action, tier) if action != "hold" else ("hold", "any")
    p1, p5, p20 = _PROB_TABLE.get(key, (0.50, 0.50, 0.50))

    direction = (
        "bullish" if action == "buy"
        else "bearish" if action == "sell"
        else "sideways"
    )

    forecast = {
        "1d":  HorizonForecast(direction, p1,  tier, "短期受消息面影响大，参考价值最低"),
        "5d":  HorizonForecast(direction, p5,  tier, "基于当前 agent 共识的中短期展望"),
        "20d": HorizonForecast(direction, p20, tier, "中期展望更受基本面驱动"),
    }
    return TickerForecast(
        ticker=ticker,
        as_of_date=as_of_date,
        today_decision=action,
        today_confidence=round(float(decision_confidence), 2),
        forecast=forecast,
    )


def forecast_from_report(report: dict) -> TickerForecast | None:
    """Convenience: derive TickerForecast from a BatchRunner TickerReport dict."""
    if report.get("status") != "ok":
        return None
    ticker = report["ticker"]
    decisions = report.get("decisions") or {}
    decision = decisions.get(ticker, {}) if isinstance(decisions, dict) else {}
    return forecast_for(
        ticker=ticker,
        decision_action=decision.get("action", "hold"),
        decision_confidence=float(decision.get("confidence") or 0),
        as_of_date=report.get("as_of_date", ""),
    )


# --------------------------------------------------------------------------- #
# CLI                                                                          #
# --------------------------------------------------------------------------- #


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate semantic multi-horizon forecasts from BatchRunner reports.",
    )
    parser.add_argument("--batch-summary", type=Path, required=True,
                        help="BatchRunner batch_summary.json")
    parser.add_argument("--output", type=Path, default=None,
                        help="JSON output path (default: sibling forecasts.json)")
    args = parser.parse_args()

    data = json.loads(args.batch_summary.read_text(encoding="utf-8"))
    reports = data["reports"] if isinstance(data, dict) else data

    forecasts: list[TickerForecast] = []
    for r in reports:
        f = forecast_from_report(r)
        if f is not None:
            forecasts.append(f)

    if not forecasts:
        print("No OK reports to forecast on.")
        return

    print(f"\n=== Forecasts ({len(forecasts)}) ===\n")
    print(f"{'Ticker':<12}{'Decision':<8}{'Conf':<6}{'Dir':<10}{'1d':>7}{'5d':>7}{'20d':>7}")
    for f in forecasts:
        d = f.forecast
        print(f"{f.ticker:<12}{f.today_decision.upper():<8}"
              f"{f.today_confidence:<6.0f}{d['1d'].direction:<10}"
              f"{d['1d'].probability:>7.0%}{d['5d'].probability:>7.0%}"
              f"{d['20d'].probability:>7.0%}")
    print(f"\n⚠️  {DISCLAIMER}")

    out_path = args.output or args.batch_summary.parent / "forecasts.json"
    out_path.write_text(
        json.dumps([asdict(f) for f in forecasts], ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    print(f"\n✓ Wrote → {out_path}")


if __name__ == "__main__":
    main()
