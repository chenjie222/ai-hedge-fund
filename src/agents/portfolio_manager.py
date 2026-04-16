import json
import time
from langchain_core.messages import HumanMessage
from langchain_core.prompts import ChatPromptTemplate

from src.graph.state import AgentState, show_agent_reasoning
from pydantic import BaseModel, Field
from typing_extensions import Literal
from src.utils.progress import progress
from src.utils.llm import call_llm


class PortfolioDecision(BaseModel):
    # A-share market: only buy / sell / hold. Short-selling is disallowed.
    action: Literal["buy", "sell", "hold"]
    quantity: int = Field(description="Number of shares to trade (must be >= 0)")
    confidence: int = Field(description="Confidence 0-100")
    reasoning: str = Field(description="Reasoning for the decision")


class PortfolioManagerOutput(BaseModel):
    decisions: dict[str, PortfolioDecision] = Field(description="Dictionary of ticker to trading decisions")


##### Portfolio Management Agent #####
def portfolio_management_agent(state: AgentState, agent_id: str = "portfolio_manager"):
    """Makes final trading decisions and generates orders for multiple tickers"""

    portfolio = state["data"]["portfolio"]
    analyst_signals = state["data"]["analyst_signals"]
    tickers = state["data"]["tickers"]

    position_limits = {}
    current_prices = {}
    max_shares = {}
    signals_by_ticker = {}
    for ticker in tickers:
        progress.update_status(agent_id, ticker, "Processing analyst signals")

        # Find the corresponding risk manager for this portfolio manager
        if agent_id.startswith("portfolio_manager_"):
            suffix = agent_id.split('_')[-1]
            risk_manager_id = f"risk_management_agent_{suffix}"
        else:
            risk_manager_id = "risk_management_agent"  # Fallback for CLI

        risk_data = analyst_signals.get(risk_manager_id, {}).get(ticker, {})
        position_limits[ticker] = risk_data.get("remaining_position_limit", 0.0)
        current_prices[ticker] = float(risk_data.get("current_price", 0.0))

        # Calculate maximum shares allowed based on position limit and price
        if current_prices[ticker] > 0:
            max_shares[ticker] = int(position_limits[ticker] // current_prices[ticker])
        else:
            max_shares[ticker] = 0

        # Compress analyst signals to {sig, conf}
        ticker_signals = {}
        for agent, signals in analyst_signals.items():
            if not agent.startswith("risk_management_agent") and ticker in signals:
                sig = signals[ticker].get("signal")
                conf = signals[ticker].get("confidence")
                if sig is not None and conf is not None:
                    ticker_signals[agent] = {"sig": sig, "conf": conf}
        signals_by_ticker[ticker] = ticker_signals

    state["data"]["current_prices"] = current_prices

    progress.update_status(agent_id, None, "Generating trading decisions")

    result = generate_trading_decision(
        tickers=tickers,
        signals_by_ticker=signals_by_ticker,
        current_prices=current_prices,
        max_shares=max_shares,
        portfolio=portfolio,
        agent_id=agent_id,
        state=state,
    )
    message = HumanMessage(
        content=json.dumps({ticker: decision.model_dump() for ticker, decision in result.decisions.items()}),
        name=agent_id,
    )

    if state["metadata"]["show_reasoning"]:
        show_agent_reasoning({ticker: decision.model_dump() for ticker, decision in result.decisions.items()},
                             "Portfolio Manager")

    progress.update_status(agent_id, None, "Done")

    return {
        "messages": state["messages"] + [message],
        "data": state["data"],
    }


def compute_allowed_actions(
        tickers: list[str],
        current_prices: dict[str, float],
        max_shares: dict[str, int],
        portfolio: dict[str, float],
) -> dict[str, dict[str, int]]:
    """Compute allowed actions and max quantities for each ticker deterministically."""
    allowed = {}
    cash = float(portfolio.get("cash", 0.0))
    positions = portfolio.get("positions", {}) or {}
    margin_requirement = float(portfolio.get("margin_requirement", 0.5))
    margin_used = float(portfolio.get("margin_used", 0.0))
    equity = float(portfolio.get("equity", cash))

    for ticker in tickers:
        price = float(current_prices.get(ticker, 0.0))
        pos = positions.get(
            ticker,
            {"long": 0, "long_cost_basis": 0.0, "short": 0, "short_cost_basis": 0.0},
        )
        long_shares = int(pos.get("long", 0) or 0)
        long_available = int(pos.get("long_available", long_shares) or 0)
        max_qty = int(max_shares.get(ticker, 0) or 0)

        # A-share market: only long-side operations are allowed.
        actions = {"buy": 0, "sell": 0, "hold": 0}

        # Sell: limited to T+1 available shares (shares purchased today are locked)
        if long_available > 0:
            actions["sell"] = long_available
        # Buy: limited by cash & volatility-based position limit
        if cash > 0 and price > 0:
            max_buy_cash = int(cash // price)
            max_buy = max(0, min(max_qty, max_buy_cash))
            if max_buy > 0:
                actions["buy"] = max_buy

        # Prune zero-capacity actions to reduce tokens, keep hold
        pruned = {"hold": 0}
        for k, v in actions.items():
            if k != "hold" and v > 0:
                pruned[k] = v

        allowed[ticker] = pruned

    return allowed


def _compact_signals(signals_by_ticker: dict[str, dict]) -> dict[str, dict]:
    """Keep only {agent: {sig, conf}} and drop empty agents."""
    out = {}
    for t, agents in signals_by_ticker.items():
        if not agents:
            out[t] = {}
            continue
        compact = {}
        for agent, payload in agents.items():
            sig = payload.get("sig") or payload.get("signal")
            conf = payload.get("conf") if "conf" in payload else payload.get("confidence")
            if sig is not None and conf is not None:
                compact[agent] = {"sig": sig, "conf": conf}
        out[t] = compact
    return out


def generate_trading_decision(
        tickers: list[str],
        signals_by_ticker: dict[str, dict],
        current_prices: dict[str, float],
        max_shares: dict[str, int],
        portfolio: dict[str, float],
        agent_id: str,
        state: AgentState,
) -> PortfolioManagerOutput:
    """Get decisions from the LLM with deterministic constraints and a minimal prompt."""

    # Deterministic constraints
    allowed_actions_full = compute_allowed_actions(tickers, current_prices, max_shares, portfolio)

    # Pre-fill pure holds to avoid sending them to the LLM at all
    prefilled_decisions: dict[str, PortfolioDecision] = {}
    tickers_for_llm: list[str] = []
    for t in tickers:
        aa = allowed_actions_full.get(t, {"hold": 0})
        # If only 'hold' key exists, there is no trade possible
        if set(aa.keys()) == {"hold"}:
            prefilled_decisions[t] = PortfolioDecision(
                action="hold", quantity=0, confidence=100.0, reasoning="No valid trade available"
            )
        else:
            tickers_for_llm.append(t)

    if not tickers_for_llm:
        return PortfolioManagerOutput(decisions=prefilled_decisions)

    # Build compact payloads only for tickers sent to LLM
    compact_signals = _compact_signals({t: signals_by_ticker.get(t, {}) for t in tickers_for_llm})
    compact_allowed = {t: allowed_actions_full[t] for t in tickers_for_llm}

    # Inject current per-ticker position snapshot so the LLM has continuity context.
    # Prevents the "flip-every-day" over-trading behavior observed in backtests.
    positions_dict = portfolio.get("positions", {}) or {}
    position_state: dict[str, dict] = {}
    for t in tickers_for_llm:
        pos = positions_dict.get(t, {})
        long_shares = int(pos.get("long", 0) or 0)
        cost_basis = float(pos.get("long_cost_basis", 0.0) or 0.0)
        cur_price = float(current_prices.get(t, 0.0) or 0.0)
        unrealized_pct = None
        if long_shares > 0 and cost_basis > 0 and cur_price > 0:
            unrealized_pct = round((cur_price / cost_basis - 1.0) * 100, 2)
        position_state[t] = {
            "long_shares": long_shares,
            "long_available": int(pos.get("long_available", long_shares) or 0),
            "cost_basis": round(cost_basis, 2) if cost_basis else 0.0,
            "unrealized_return_pct": unrealized_pct,
        }

    # Minimal prompt template with Hold-bias to reduce churn
    template = ChatPromptTemplate.from_messages(
        [
            (
                "system",
                "You are a portfolio manager for the A-share (Chinese) market.\n"
                "Inputs per ticker: analyst signals, allowed actions with max qty, and your current position state.\n"
                "\n"
                "Hard constraints:\n"
                "  - Only 'buy', 'sell', or 'hold' are allowed. Short-selling is not permitted.\n"
                "  - 'sell' quantity is bounded by T+1 available shares (today's purchases cannot be sold today).\n"
                "  - Orders touching the daily price limit (涨停/跌停) will be rejected downstream.\n"
                "\n"
                "Decision rules:\n"
                "  ANTI-CHURN (default to HOLD when already holding):\n"
                "  1. If long_shares > 0 AND no side leads by ≥10 confidence points, output HOLD.\n"
                "  2. Only SELL when bearish side has ≥55% avg confidence AND outweighs bullish by ≥10 points.\n"
                "  3. Only BUY (add to position or new entry) when bullish side has ≥55% avg confidence AND outweighs bearish by ≥10 points.\n"
                "  4. Ignore weak flips driven by a single analyst; multi-agent consensus matters more.\n"
                "\n"
                "  TAKE-PROFIT / STOP-LOSS (overrides anti-churn when triggered):\n"
                "  5. If unrealized_return_pct >= +8%: SELL up to 50% of long_available to lock in gains.\n"
                "  6. If unrealized_return_pct >= +15%: SELL up to 75% of long_available.\n"
                "  7. If unrealized_return_pct <= -8%: this is a stop-loss zone. SELL all long_available to cut losses, UNLESS bullish consensus ≥55% (in which case consider adding to position for dollar-cost averaging).\n"
                "  8. If unrealized_return_pct is between -5% and +8%: comfort zone, apply anti-churn rules above.\n"
                "\n"
                "Pick one allowed action per ticker with quantity ≤ max. Keep reasoning ≤ 100 chars. Return JSON only."
            ),
            (
                "human",
                "Signals:\n{signals}\n\n"
                "Allowed:\n{allowed}\n\n"
                "CurrentPositions:\n{positions}\n\n"
                "Format:\n"
                "{{\n"
                '  "decisions": {{\n'
                '    "TICKER": {{"action":"...","quantity":int,"confidence":int,"reasoning":"..."}}\n'
                "  }}\n"
                "}}"
            ),
        ]
    )

    prompt_data = {
        "signals": json.dumps(compact_signals, separators=(",", ":"), ensure_ascii=False),
        "allowed": json.dumps(compact_allowed, separators=(",", ":"), ensure_ascii=False),
        "positions": json.dumps(position_state, separators=(",", ":"), ensure_ascii=False),
    }
    prompt = template.invoke(prompt_data)

    # Default factory fills remaining tickers as hold if the LLM fails
    def create_default_portfolio_output():
        # start from prefilled
        decisions = dict(prefilled_decisions)
        for t in tickers_for_llm:
            decisions[t] = PortfolioDecision(
                action="hold", quantity=0, confidence=0.0, reasoning="Default decision: hold"
            )
        return PortfolioManagerOutput(decisions=decisions)

    llm_out = call_llm(
        prompt=prompt,
        pydantic_model=PortfolioManagerOutput,
        agent_name=agent_id,
        state=state,
        default_factory=create_default_portfolio_output,
    )

    # Merge prefilled holds with LLM results
    merged = dict(prefilled_decisions)
    merged.update(llm_out.decisions)
    return PortfolioManagerOutput(decisions=merged)
