"""Weekly portfolio simulation that copies the live reference portfolio's rules.

Each signal date (last session of the week):
1. z-score each signal across eligible stocks (population std, capped at +/-3),
   then combine with the variant's weights. A stock missing a signal (gross
   profitability for most banks) is scored on the rest, rescaled to full weight.
2. Rank, highest first; ties go to the alphabetically first ticker.
3. Keep holdings ranked at or better than the sell line; fill open slots with
   names at or better than the buy line, skipping any that would break the
   sector limit (or the industry limit, when the variant has one).
4. Trade at the next session's close: each name gets 1/slots of the portfolio;
   unfilled slots sit in cash earning the risk-free rate. Costs are charged on
   the traded weight.
Between trades, weights drift with prices.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class Variant:
    key: str
    label: str
    weights: dict[str, float]
    industry_cap: int | None = None


@dataclass(frozen=True)
class PortfolioRules:
    slots: int = 10               # personal_v1 baseline_holdings
    buy_rank: int = 15            # BUY_RANK_CUTOFF
    sell_rank: int = 75           # SELL_RANK_THRESHOLD
    max_per_sector: int = 3       # 35% sector limit with 10% slots
    cost_bps: float = 10.0        # per unit of weight traded, each side
    z_cap: float = 3.0            # Z_SCORE_CAP


@dataclass
class BacktestResult:
    returns: pd.Series                    # daily net returns
    turnover: pd.Series                   # sum |weight change| on trade days
    holdings: dict[pd.Timestamp, list[str]] = field(default_factory=dict)
    invested: pd.Series | None = None     # stock weight right after each trade


def composite_scores(frame: pd.DataFrame, weights: dict[str, float], z_cap: float) -> pd.Series:
    """Weighted z-score sum. Missing signals drop out and the rest are rescaled."""
    total = pd.Series(0.0, index=frame.index)
    used = pd.Series(0.0, index=frame.index)
    for signal, weight in weights.items():
        values = frame[signal]
        base = values.dropna()
        std = base.std(ddof=0)
        if len(base) == 0 or not std or np.isnan(std):
            continue
        z = ((values - base.mean()) / std).clip(-z_cap, z_cap)
        present = z.notna()
        total[present] += weight * z[present]
        used[present] += abs(weight)
    full = sum(abs(w) for w in weights.values())
    scores = total * full / used.where(used > 0)
    return scores.dropna()


def rank_order(scores: pd.Series) -> list[str]:
    frame = pd.DataFrame({"score": scores.to_numpy(), "ticker": scores.index.to_numpy()})
    return list(frame.sort_values(["score", "ticker"], ascending=[False, True])["ticker"])


def select(order: list[str], held: list[str], sectors: dict[str, str], industries: dict[str, str],
           rules: PortfolioRules, industry_cap: int | None) -> list[str]:
    """Holdings-aware selection: incumbents above the sell line, then new names above the buy line."""
    rank = {t: i + 1 for i, t in enumerate(order)}
    chosen = [t for t in sorted(held, key=lambda t: rank.get(t, 10**9)) if rank.get(t, 10**9) <= rules.sell_rank]
    chosen = chosen[: rules.slots]
    sector_count: dict[str, int] = {}
    industry_count: dict[str, int] = {}
    for t in chosen:
        sector_count[sectors.get(t, t)] = sector_count.get(sectors.get(t, t), 0) + 1
        industry_count[industries.get(t, t)] = industry_count.get(industries.get(t, t), 0) + 1
    for t in order[: rules.buy_rank]:
        if len(chosen) >= rules.slots:
            break
        if t in chosen:
            continue
        sector, industry = sectors.get(t, t), industries.get(t, t)
        if sector_count.get(sector, 0) >= rules.max_per_sector:
            continue
        if industry_cap is not None and industry_count.get(industry, 0) >= industry_cap:
            continue
        chosen.append(t)
        sector_count[sector] = sector_count.get(sector, 0) + 1
        industry_count[industry] = industry_count.get(industry, 0) + 1
    return chosen


def simulate(returns: pd.DataFrame, rf: pd.Series, signals: pd.DataFrame, variant: Variant,
             sectors: dict[str, str], industries: dict[str, str], start: pd.Timestamp, end: pd.Timestamp,
             rules: PortfolioRules = PortfolioRules()) -> BacktestResult:
    """Daily net returns of one variant. ``returns`` are daily simple total returns."""
    days = returns.index[(returns.index >= start) & (returns.index <= end)]
    column = {t: i for i, t in enumerate(returns.columns)}
    R = returns.reindex(days).to_numpy()
    rf_days = rf.reindex(days).fillna(0.0).to_numpy()
    signal_dates = set(signals.index.get_level_values("date").unique())
    weights: dict[str, float] = {}
    cash = 1.0
    pending: list[str] | None = None
    out, turnover_out, invested_out, holdings = [], {}, {}, {}
    for i, day in enumerate(days):
        r = {t: R[i, column[t]] for t in weights}
        r = {t: (0.0 if np.isnan(v) else v) for t, v in r.items()}
        gross = sum(w * r[t] for t, w in weights.items()) + cash * rf_days[i]
        growth = 1.0 + gross
        weights = {t: w * (1.0 + r[t]) / growth for t, w in weights.items()}
        cash = cash * (1.0 + rf_days[i]) / growth
        cost = 0.0
        if pending is not None:
            target = {t: 1.0 / rules.slots for t in pending}
            traded = sum(abs(target.get(t, 0.0) - weights.get(t, 0.0)) for t in set(target) | set(weights))
            cost = traded * rules.cost_bps / 10_000
            turnover_out[day] = traded
            weights = target
            cash = 1.0 - sum(target.values())
            invested_out[day] = sum(target.values())
            holdings[day] = list(pending)
            pending = None
        out.append(gross - cost)
        if day in signal_dates and i + 1 < len(days):
            frame = signals.loc[day]
            scores = composite_scores(frame, variant.weights, rules.z_cap)
            pending = select(rank_order(scores), [t for t, w in weights.items() if w > 0], sectors, industries,
                             rules, variant.industry_cap)
    return BacktestResult(pd.Series(out, index=days, name=variant.key), pd.Series(turnover_out, dtype=float),
                          holdings, pd.Series(invested_out, dtype=float))


def equal_weight_universe(returns: pd.DataFrame, signals: pd.DataFrame, start: pd.Timestamp,
                          end: pd.Timestamp) -> pd.Series:
    """Daily mean return of the stocks eligible on the latest signal date before each day.

    A control, not a strategy: it shows how much "alpha" comes from the universe
    itself (today's S&P 500 survivors), with no costs.
    """
    days = returns.index[(returns.index >= start) & (returns.index <= end)]
    dates = sorted(signals.index.get_level_values("date").unique())
    members = {d: list(signals.loc[d].index) for d in dates}
    out = {}
    current: list[str] | None = None
    pointer = 0
    for i, day in enumerate(days):
        if current is not None:
            out[day] = returns.loc[day, current].fillna(0.0).mean()
        while pointer < len(dates) and dates[pointer] <= day:
            current = members[dates[pointer]]
            pointer += 1
    return pd.Series(out, name="ew_universe").reindex(days).dropna()
