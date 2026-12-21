"""HOLD / TRIM / SELL suggestions for every current holding.

Rules, in order:
  SELL: banned product; ETF while ALLOW_ETF_HOLDINGS is False; hard-veto flag;
        Risk Manager veto; failed eligibility; rank worse than SELL_RANK_THRESHOLD
        (ETFs: ETF rank worse than ETF_SELL_RANK_THRESHOLD).
  TRIM: over the position limit, when the profile has one; sector over its limit
        (lowest-ranked holdings in that sector first); Risk Manager haircut.

ETFs are ranked only against the ETF candidates, never against stocks.
  HOLD: everything else. "HOLD (watch)" when rank is between the buy cutoff and the
        sell line, or earnings fall inside the window.

New buys need rank within BUY_RANK_CUTOFF, while incumbents stay until they pass
SELL_RANK_THRESHOLD. That gap (hysteresis) limits churn on a noisy signal. Changes
smaller than MIN_TRADE_PCT points are ignored.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import pandas as pd

from config import settings
from src.banned_products import banned_reason, is_etf

COLUMNS = ["ticker", "sector", "rank", "final_score", "flags", "current_weight_pct", "action", "action_label",
           "target_weight_pct", "reasons"]


@dataclass
class HoldingsInputs:
    positions: pd.DataFrame                  # ticker, shares
    final_scores: pd.DataFrame               # index ticker, final_score
    eligible: set[str]                       # universe stocks that passed eligibility
    universe: dict[str, str]
    prices: pd.DataFrame                     # traded closes where available, else adjusted
    cash: float | None = None                # official cash when known; never guessed
    flags: dict[str, list[dict]] = field(default_factory=dict)
    vetoed: dict[str, str] = field(default_factory=dict)
    ineligible_reasons: dict[str, str] = field(default_factory=dict)
    risk_vetoes: dict[str, str] = field(default_factory=dict)
    risk_haircuts: dict[str, str] = field(default_factory=dict)
    quote_types: dict[str, str] = field(default_factory=dict)
    names: dict[str, str] = field(default_factory=dict)
    etf_scores: pd.DataFrame | None = None   # index ticker: final_score, etf_rank (NaN when not ranked)
    etf_sectors: dict[str, str] = field(default_factory=dict)


def rank_stocks(final_scores: pd.DataFrame, eligible: set[str]) -> dict[str, int]:
    """Rank eligible stocks by final score, best first. Ties break alphabetically."""
    rows = final_scores[final_scores.index.isin(eligible)]
    ordered = sorted(rows.index, key=lambda t: (-rows.at[t, "final_score"], t))
    return {ticker: i for i, ticker in enumerate(ordered, start=1)}


def would_be_rank(ticker: str, final_scores: pd.DataFrame, ranks: dict[str, int]) -> int | None:
    """Where a stock outside the eligible set would sit if it were ranked."""
    if ticker not in final_scores.index:
        return None
    score = final_scores.at[ticker, "final_score"]
    return 1 + sum(1 for t in ranks if final_scores.at[t, "final_score"] > score)


def current_weights(inputs: HoldingsInputs) -> tuple[dict[str, float], str]:
    """Weight of each holding, and the basis it is measured on."""
    values = {}
    for row in inputs.positions.itertuples():
        if row.ticker in inputs.prices and inputs.prices[row.ticker].notna().any():
            values[row.ticker] = row.shares * float(inputs.prices[row.ticker].dropna().iloc[-1])
    invested = sum(values.values())
    if inputs.cash is not None:
        total = invested + max(inputs.cash, 0.0)
        basis = "% of account"
    else:
        total = invested
        basis = "% of invested holdings (cash unknown, so position and sector limits are not applied)"
    weights = {t: 100 * v / total for t, v in values.items()} if total else {}
    return weights, basis


def _etf_rank(ticker: str, inputs: HoldingsInputs) -> tuple[int | None, int]:
    """ETF rank (or where an unlisted held ETF would sit) and the number of ranked ETFs."""
    scores = inputs.etf_scores
    if scores is None or not len(scores):
        return None, 0
    ranked = scores[scores["etf_rank"].notna()]
    if ticker not in scores.index:
        return None, len(ranked)
    if pd.notna(scores.at[ticker, "etf_rank"]):
        return int(scores.at[ticker, "etf_rank"]), len(ranked)
    better = int((ranked["final_score"] > scores.at[ticker, "final_score"]).sum())
    return better + 1, len(ranked)


def _uses_etf_rules(ticker: str, inputs: HoldingsInputs) -> bool:
    return settings.ALLOW_ETF_HOLDINGS and is_etf(ticker, inputs.quote_types.get(ticker))


def _sell_reason(ticker: str, rank: int | None, inputs: HoldingsInputs) -> str | None:
    if ticker.upper() == settings.ALLOCATION_CASH_SYMBOL:
        return (f"ticker {ticker} is the same as the allocation's {settings.ALLOCATION_CASH_SYMBOL} "
                "(cash balance) row, so it cannot be kept in a Symbol,Weight block")
    banned = banned_reason(ticker, inputs.names.get(ticker), inputs.quote_types.get(ticker))
    if banned:
        return f"banned by class rules: {banned}"
    if is_etf(ticker, inputs.quote_types.get(ticker)) and not settings.ALLOW_ETF_HOLDINGS:
        return "near-zero FF3 alpha by construction; frees capital for picks"
    if ticker in inputs.vetoed:
        return f"hard veto: {inputs.vetoed[ticker]}"
    if ticker in inputs.risk_vetoes:
        return f"Risk Manager veto: {inputs.risk_vetoes[ticker]}"
    if ticker in inputs.ineligible_reasons:
        return f"failed eligibility: {inputs.ineligible_reasons[ticker]}"
    if _uses_etf_rules(ticker, inputs):
        # An unscored ETF (ETF scoring off, or no price history) is left for the PM to judge.
        if rank is not None and rank > settings.ETF_SELL_RANK_THRESHOLD:
            return f"ETF rank {rank} is worse than the ETF sell line of {settings.ETF_SELL_RANK_THRESHOLD}"
        return None
    if rank is None:
        return "no usable score"
    if rank > settings.SELL_RANK_THRESHOLD:
        return f"rank {rank} is worse than the sell line of {settings.SELL_RANK_THRESHOLD}"
    return None


def _apply_position_limit(rows: dict[str, dict], limit: int) -> None:
    for ticker, row in rows.items():
        if row["action"] != "SELL" and row["current_weight_pct"] > limit + settings.MIN_TRADE_PCT - 1e-9:
            row.update(action="TRIM", target_weight_pct=limit)
            row["reasons"].append(f"over the {limit}% position limit")


def _apply_sector_limit(rows: dict[str, dict], limit: int) -> None:
    """Trim the lowest-ranked holdings first until each sector is back within its limit."""
    def effective(row: dict) -> float:
        if row["action"] == "SELL":
            return 0.0
        target = row["target_weight_pct"]
        return row["current_weight_pct"] if target is None else target

    for sector in {row["sector"] for row in rows.values()}:
        if sector in settings.SECTOR_CAP_EXEMPT:
            continue
        members = [t for t, row in rows.items() if row["sector"] == sector and row["action"] != "SELL"]
        excess = sum(effective(rows[t]) for t in members) - limit
        worst_first = sorted(members, key=lambda t: rows[t]["rank"] or 10**9, reverse=True)
        for ticker in worst_first:
            if excess < settings.MIN_TRADE_PCT:
                break
            row = rows[ticker]
            current = effective(row)
            cut = min(math.ceil(excess), math.floor(current))
            if cut < settings.MIN_TRADE_PCT:
                continue
            row.update(action="TRIM", target_weight_pct=math.floor(current) - cut)
            row["reasons"].append(f"{sector} is over its {limit}% limit; lowest-ranked trimmed first")
            excess -= current - row["target_weight_pct"]


def review_holdings(inputs: HoldingsInputs) -> tuple[pd.DataFrame, str]:
    """One row per holding with a suggested action and its reasons."""
    limits = settings.limits()
    ranks = rank_stocks(inputs.final_scores, inputs.eligible)
    weights, basis = current_weights(inputs)
    rows: dict[str, dict] = {}
    for position in inputs.positions.itertuples():
        ticker = position.ticker
        etf = _uses_etf_rules(ticker, inputs)
        sector = inputs.universe.get(ticker, "Other")
        score = inputs.final_scores.at[ticker, "final_score"] if ticker in inputs.final_scores.index else float("nan")
        if etf:
            rank, ranked = _etf_rank(ticker, inputs)
            sector = inputs.etf_sectors.get(ticker, "Multi-sector")
            if rank is not None:
                score = inputs.etf_scores.at[ticker, "final_score"]
        else:
            rank = ranks.get(ticker)
            if rank is None and ticker not in inputs.ineligible_reasons:
                rank = would_be_rank(ticker, inputs.final_scores, ranks)
        flags = inputs.flags.get(ticker, [])
        sell = _sell_reason(ticker, rank, inputs)
        reasons = [sell] if sell else []
        if etf and not sell:
            reasons.append(f"ETF rank {rank} of {ranked} ETFs" if rank is not None else "ETF not scored this run")
        rows[ticker] = {
            "ticker": ticker, "sector": sector, "rank": rank, "final_score": score,
            "flags": "; ".join(f["flag"] for f in flags), "current_weight_pct": weights.get(ticker, 0.0),
            "action": "SELL" if sell else "HOLD", "target_weight_pct": 0 if sell else None,
            "reasons": reasons, "_etf": etf,
        }

    # Without cash, invested-only weights overstate concentration, so limits are not applied.
    if inputs.cash is not None and limits["max_position_pct"] is not None:
        _apply_position_limit(rows, limits["max_position_pct"])
    for ticker, reason in inputs.risk_haircuts.items():
        if ticker in rows and rows[ticker]["action"] != "SELL":
            target = max(0, math.floor(rows[ticker]["current_weight_pct"]) - settings.MIN_TRADE_PCT)
            if rows[ticker]["target_weight_pct"] is not None:
                target = min(target, rows[ticker]["target_weight_pct"])
            rows[ticker].update(action="TRIM", target_weight_pct=target)
            rows[ticker]["reasons"].append(f"Risk Manager haircut: {reason}")
    if inputs.cash is not None:
        _apply_sector_limit(rows, limits["max_sector_pct"])

    for row in rows.values():
        _label(row, inputs.flags.get(row["ticker"], []))
        row["reasons"] = "; ".join(row["reasons"]) or "within limits and above the sell line"
        if row["reasons"].startswith("ETF rank") and row["action_label"] == "HOLD":
            row["reasons"] += "; within limits and above the ETF sell line"
    frame = pd.DataFrame(rows.values(), columns=COLUMNS)
    return frame, basis


def _label(row: dict, flags: list[dict]) -> None:
    row["action_label"] = row["action"]
    if row["action"] != "HOLD":
        return
    watch = []
    rank = row["rank"]
    if row.get("_etf"):
        if rank is not None and rank > settings.ETF_BUY_RANK_CUTOFF:
            watch.append(f"ETF rank {rank} is outside the ETF buy cutoff of {settings.ETF_BUY_RANK_CUTOFF}")
    elif rank is not None and rank > settings.BUY_RANK_CUTOFF:
        watch.append(f"rank {rank} is outside the buy cutoff of {settings.BUY_RANK_CUTOFF}")
    if any(flag["flag"] == "earnings_imminent" for flag in flags):
        watch.append("earnings inside the window")
    if watch:
        row["action_label"] = "HOLD (watch)"
        row["reasons"].extend(watch)


def incumbents_from_review(review: pd.DataFrame) -> tuple[list[str], dict[str, int]]:
    """Holdings the portfolio keeps, best rank first, and caps for those being trimmed."""
    kept = review[review["action"] != "SELL"].copy()
    kept["_rank"] = kept["rank"].fillna(10**9)
    kept = kept.sort_values(["_rank", "ticker"])
    trims = kept[kept["action"] == "TRIM"]
    caps = {row.ticker: int(row.target_weight_pct) for row in trims.itertuples()}
    return kept["ticker"].tolist(), caps
