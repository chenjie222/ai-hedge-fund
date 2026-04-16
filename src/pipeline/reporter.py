"""Reporter: assemble a human-readable Markdown daily report.

Input: RankResult, TickerForecast list, PaperBroker daily snapshot (optional).
Output: ``output/daily/YYYY-MM-DD/summary.md``.
"""
from __future__ import annotations

import json
import logging
from dataclasses import asdict
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

DISCLAIMER_MD = """## 🚨 免责声明

本日报由多 Agent AI 系统基于公开市场数据自动生成，**仅供学习与研究参考**，不构成任何投资建议。

- AI 信号不是市场预测，不能保证收益
- A 股市场存在涨跌停、流动性等风险
- 请咨询专业理财顾问后再做投资决策
- 过往业绩不代表未来表现
"""


class Reporter:
    """Produce Markdown + CSV daily report into ``output/daily/YYYY-MM-DD/``."""

    def __init__(self, output_root: Path = Path("output")) -> None:
        self.output_root = Path(output_root)

    # ------------------------------------------------------------------ #

    def write_daily_report(
        self,
        *,
        as_of_date: str,
        screen_meta: dict[str, Any],
        rank_result: dict[str, Any],
        forecasts: list[dict[str, Any]],
        broker_snapshot: dict[str, Any] | None = None,
        model_info: dict[str, Any] | None = None,
    ) -> Path:
        """Write summary.md + picks.csv. Returns summary.md path."""
        day_dir = self.output_root / "daily" / as_of_date
        day_dir.mkdir(parents=True, exist_ok=True)

        # 1. Markdown report
        md = self._build_markdown(
            as_of_date=as_of_date, screen_meta=screen_meta,
            rank_result=rank_result, forecasts=forecasts,
            broker_snapshot=broker_snapshot, model_info=model_info,
        )
        summary_path = day_dir / "summary.md"
        summary_path.write_text(md, encoding="utf-8")

        # 2. picks.csv (for future broker integration)
        picks_csv = day_dir / "picks.csv"
        picks = rank_result.get("picks") or []
        if picks:
            with picks_csv.open("w", encoding="utf-8", newline="") as f:
                import csv
                w = csv.writer(f)
                w.writerow(["rank", "ticker", "name", "industry", "score",
                            "decision", "confidence", "target_weight",
                            "target_shares", "target_value", "last_close"])
                for p in picks:
                    w.writerow([
                        p.get("rank"), p.get("ticker"), p.get("name"),
                        p.get("industry") or "", p.get("score"),
                        p.get("decision"), p.get("decision_confidence"),
                        p.get("target_weight"), p.get("target_shares"),
                        p.get("target_value"), p.get("last_close") or "",
                    ])

        logger.info("Wrote daily report → %s", summary_path)
        return summary_path

    # ------------------------------------------------------------------ #

    def _build_markdown(
        self, *,
        as_of_date: str, screen_meta: dict,
        rank_result: dict, forecasts: list[dict],
        broker_snapshot: dict | None, model_info: dict | None,
    ) -> str:
        lines: list[str] = []
        lines.append(f"# {as_of_date} AI 对冲基金 盘前日报")
        lines.append("")
        if model_info:
            lines.append(f"> 模型：**{model_info.get('model_name')}** "
                         f"({model_info.get('model_provider')}) · "
                         f"分析师：{', '.join(model_info.get('analysts') or [])}")
            lines.append("")

        # --- Picks table ---
        picks = rank_result.get("picks") or []
        lines.append(f"## 📊 今日推荐（Top {len(picks)}）")
        lines.append("")
        if picks:
            # Forecast lookup
            fcst_by_ticker = {f["ticker"]: f for f in forecasts}

            lines.append("| 排名 | 代码 | 名称 | 行业 | 评分 | 动作 | 置信 | 目标仓位 | 目标股数 | 最新价 | 1日 | 5日 | 20日 |")
            lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
            for p in picks:
                t = p.get("ticker", "")
                fcst = fcst_by_ticker.get(t, {}).get("forecast", {})
                def _pct(key):
                    prob = fcst.get(key, {}).get("probability")
                    return f"{prob*100:.0f}%" if prob is not None else "-"
                close = p.get("last_close")
                lines.append(
                    f"| {p.get('rank')} "
                    f"| `{t}` "
                    f"| {p.get('name', '') or '-'} "
                    f"| {p.get('industry') or '-'} "
                    f"| {p.get('score', 0):.1f} "
                    f"| {p.get('decision', '?').upper()} "
                    f"| {p.get('decision_confidence', 0):.0f}% "
                    f"| {p.get('target_weight', 0)*100:.1f}% "
                    f"| {p.get('target_shares', 0)} "
                    f"| ¥{close:,.2f} " if close else "| - "
                    + f"| {_pct('1d')} | {_pct('5d')} | {_pct('20d')} |"
                )
            # Fix: rebuild the last row construction safely
            lines = lines[: -len(picks)]
            for p in picks:
                t = p.get("ticker", "")
                fcst = fcst_by_ticker.get(t, {}).get("forecast", {})
                def _pct(key):
                    prob = fcst.get(key, {}).get("probability")
                    return f"{prob*100:.0f}%" if prob is not None else "-"
                close = p.get("last_close")
                close_str = f"¥{close:,.2f}" if close else "-"
                lines.append(
                    f"| {p.get('rank')} "
                    f"| `{t}` "
                    f"| {p.get('name', '') or '-'} "
                    f"| {p.get('industry') or '-'} "
                    f"| {p.get('score', 0):.1f} "
                    f"| **{p.get('decision', '?').upper()}** "
                    f"| {p.get('decision_confidence', 0):.0f}% "
                    f"| {p.get('target_weight', 0)*100:.1f}% "
                    f"| {p.get('target_shares', 0)} "
                    f"| {close_str} "
                    f"| {_pct('1d')} "
                    f"| {_pct('5d')} "
                    f"| {_pct('20d')} |"
                )
        else:
            lines.append("_今日无 BUY 推荐（全部分析结果为 hold 或 sell）_")

        lines.append("")

        # --- Screening trail ---
        lines.append("## 🔍 筛选过程")
        lines.append("")
        lines.append(f"- 起点池：**{screen_meta.get('universe', 'n/a')}**")
        lines.append(f"- 配置：`{screen_meta.get('config_path', '(inline)')}`")
        if screen_meta.get('candidate_count') is not None:
            lines.append(f"- 筛出候选：**{screen_meta['candidate_count']}** 只")
        lines.append(f"- 经 {len(forecasts)} 份 AI 分析后综合排名取 Top {len(picks)}")
        lines.append(f"- 行业分散：每行业 ≤ **{rank_result.get('sector_cap', 3)}** 只")
        lines.append(f"- 总资金：¥{rank_result.get('total_cash', 0):,.0f}")
        lines.append("")

        # --- Rejected (why some didn't make it) ---
        rejected = rank_result.get("rejected") or []
        if rejected:
            lines.append(f"### 被淘汰的候选（前 {min(5, len(rejected))}）")
            lines.append("")
            for r in rejected[:5]:
                lines.append(f"- `{r['ticker']}`（score={r.get('score', 0):.1f}） — {r.get('reason', '')}")
            lines.append("")

        # --- Paper broker section ---
        if broker_snapshot:
            lines.append("## 💼 模拟盘绩效")
            lines.append("")
            snap = broker_snapshot
            lines.append("| 指标 | 数值 |")
            lines.append("|---|---|")
            lines.append(f"| 当前总资产 | ¥{snap.get('total_value', 0):,.2f} |")
            lines.append(f"| 现金 | ¥{snap.get('cash', 0):,.2f} |")
            lines.append(f"| 持仓市值 | ¥{snap.get('positions_value', 0):,.2f} |")
            lines.append(f"| 累计收益 | **{snap.get('cum_return_pct', 0):+.2f}%** |")
            bench = snap.get("benchmark_cum_return_pct")
            if bench is not None:
                lines.append(f"| 沪深 300 同期 | {bench:+.2f}% |")
                excess = snap.get("cum_return_pct", 0) - bench
                lines.append(f"| **超额收益** | **{excess:+.2f}%** |")
            lines.append(f"| 当前持仓数 | {snap.get('held_count', 0)} |")
            lines.append("")

            trades = snap.get("trades") or []
            if trades:
                lines.append("### 今日交易")
                lines.append("")
                for t in trades:
                    emoji = "➕" if t["action"] == "BUY" else "➖"
                    extra = ""
                    if t["action"] == "SELL" and t.get("realized_pnl"):
                        extra = f"（实现盈亏 ¥{t['realized_pnl']:+,.2f}）"
                    lines.append(
                        f"- {emoji} **{t['action']}** `{t['ticker']}` "
                        f"{t['shares']} 股 @ ¥{t['price']:,.2f} = ¥{t['value']:,.2f}{extra}  "
                        f"— _{t['reason']}_"
                    )
            else:
                lines.append("_今日无交易调整_")
            lines.append("")

        # --- Disclaimer ---
        lines.append(DISCLAIMER_MD)
        return "\n".join(lines)


def _save_json(obj: Any, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
