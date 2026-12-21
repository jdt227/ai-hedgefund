"""Backtest the live weekly score against proposed changes, one change at a time.

    .venv/bin/python -m src.backtest.run                       # point-in-time universe (default)
    .venv/bin/python -m src.backtest.run --universe members    # today's members, after they joined
    .venv/bin/python -m src.backtest.run --universe survivors  # today's members at every date

Writes reports/backtest_<date>_<universe>.md and a matching _returns.csv.
Research output only, not investment advice. Universe modes, least biased first:
- pit: S&P 500 membership on each date, including companies that later left
  (fja05680/sp500). Former members Yahoo no longer has (mostly acquired or
  bankrupt) are still missing; the report shows how many.
- members: today's members, eligible only after the date each joined. Every
  company that left the index is missing.
- survivors: today's members at every date. Lets the model buy future index
  joiners during the run-up that got them added; kept to show that bias.
Compare variants with each other and with the equal-weight universe control.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
import time
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.append(str(Path(__file__).resolve().parents[2]))

from src.backtest.data import (PriceData, load_factors, load_gross_profitability,  # noqa: E402
                               load_index_entry_dates, load_membership, load_prices, load_sub_industries,
                               load_yahoo_sectors, member_intervals, resolve_price_symbols)
from src.backtest.engine import (PortfolioRules, Variant, equal_weight_universe, simulate)  # noqa: E402
from src.backtest.signals import compute_signals, membership_matrix, weekly_signal_dates  # noqa: E402
from src.evaluation.fama_french import ff3_regression  # noqa: E402

REPORTS_DIR = Path("reports")

# Weights carry direction: volatility and beta are "lower is better".
_M, _V = 0.70 / 0.85, -0.15 / 0.85
VARIANTS = [
    Variant("v0_current", "Current score: 0.70 mom 6-1, +0.15 last month, -0.15 vol",
            {"mom_6_1": 0.70, "ret_1m": 0.15, "vol_63": -0.15}),
    Variant("v1_no_1m", "Drop last month's return", {"mom_6_1": _M, "vol_63": _V}),
    Variant("v2_mom_12_1", "12-1 momentum instead of 6-1", {"mom_12_1": _M, "vol_63": _V}),
    Variant("v3_resmom", "Residual momentum instead of raw", {"resmom": _M, "vol_63": _V}),
    Variant("v4_jump_guard", "Leave out the biggest residual day", {"resmom_jg": _M, "vol_63": _V}),
    Variant("v5_low_beta", "Low beta instead of low volatility", {"resmom_jg": _M, "beta": _V}),
    Variant("v6_gross_profit", "Add gross profitability: 0.50 / 0.25 / -0.25",
            {"resmom_jg": 0.50, "gpa": 0.25, "beta": -0.25}),
    Variant("v7_industry_cap", "At most 2 names per sub-industry (full proposal)",
            {"resmom_jg": 0.50, "gpa": 0.25, "beta": -0.25}, industry_cap=2),
]


def drawdown(returns: pd.Series) -> float:
    wealth = (1 + returns).cumprod()
    return float((wealth / wealth.cummax() - 1).min())


def summary(returns: pd.Series, factors: pd.DataFrame) -> dict:
    years = len(returns) / 252
    rf = factors["RF"].reindex(returns.index).fillna(0.0)
    excess = returns - rf
    reg = ff3_regression(returns, factors, min_obs=60, periods_per_year=252)
    c, t = reg["coefficients"], reg["t_newey_west"]
    return {
        "cagr": float((1 + returns).prod() ** (1 / years) - 1),
        "vol": float(returns.std() * np.sqrt(252)),
        "sharpe": float(excess.mean() / excess.std() * np.sqrt(252)),
        "max_dd": drawdown(returns),
        "alpha": reg["alpha_annual_arithmetic"], "alpha_t": t["alpha"],
        "mkt": c["beta_mkt"], "smb": c["beta_smb"], "hml": c["beta_hml"], "r2": reg["r_squared"],
    }


def alpha_of_difference(a: pd.Series, b: pd.Series, factors: pd.DataFrame) -> tuple[float, float]:
    """FF3 alpha of (a - b): a long-short return, so no risk-free rate is subtracted."""
    diff = (a - b).dropna()
    reg = ff3_regression(diff, factors.assign(RF=0.0), min_obs=60, periods_per_year=252)
    return reg["alpha_annual_arithmetic"], reg["t_newey_west"]["alpha"]


def pct(x: float, digits: int = 1) -> str:
    return f"{x * 100:+.{digits}f}%"


def build_report(results: dict, ew: pd.Series, spy: pd.Series, factors: pd.DataFrame, meta: dict) -> str:
    keys = [v.key for v in VARIANTS if v.key in results]
    labels = {v.key: v.label for v in VARIANTS}
    stats = {k: summary(results[k].returns, factors) for k in keys}
    ew_stats, spy_stats = summary(ew, factors), summary(spy, factors)
    mid = pd.Timestamp(meta["split"])
    lines = [f"# Backtest of the weekly score, {meta['start']} to {meta['end']} ({meta['universe']} universe)", "",
             "Model output for research, not investment advice.", ""]
    lines += ["## Read this first", "",
              "- **Survivorship bias.** The universe is today's S&P 500. Companies that shrank, failed, or were "
              "bought before today are missing, so every absolute return and alpha here is too high. The "
              "equal-weight universe row shows the size of that bias. Judge a variant by its alpha over that "
              "row and over the current score, not over zero.",
              f"- **Universe mode: {meta['universe']}.** {meta['universe_note']}",
              f"- **Many comparisons.** {len(keys) - 1} changes were tested. With that many, one can clear t = 2 by "
              "luck. The signal definitions and weights were fixed before the first run and were not tuned.",
              "- **Not tested:** news, macro tilts, scout, House disclosures, catalysts, the agent committee, ETFs, "
              "and cash timing. There is no history for them.",
              "- **Rules copied from the live model:** weekly signals on the last session of the week, traded at "
              "the next close; 10 names at 10% each; buy at rank 15 or better, sell when worse than 75; at most 3 "
              f"names per sector (35% limit); {meta['cost_bps']:.0f} bps cost per unit of weight traded.",
              "- **Eligibility, same for every variant:** median 63-day dollar volume of at least $50M and 756 "
              "sessions of history (the residual-momentum regression needs 3 years; the live model needs 252). "
              "The live model's $5 price test is skipped: Yahoo's past closes are split-adjusted, so it would "
              "drop stocks that later split, such as NVDA before 2017.",
              f"- **Gross profitability** comes from SEC XBRL frames, used from October 1 of the following year. "
              f"Frames hold the latest filed value, so restatements leak slightly. Coverage: {meta['gpa_coverage']}. "
              "Stocks without it (most banks, insurers, utilities, and energy firms) are scored on the other "
              "signals, rescaled to full weight.", ""]

    lines += ["## Results (daily returns after costs)", "",
              "| Variant | CAGR | Vol | Sharpe | Max DD | FF3 alpha/yr | t | Mkt | SMB | HML | Turnover/yr |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for k in keys:
        s, years = stats[k], len(results[k].returns) / 252
        turnover = results[k].turnover.sum() / 2 / years
        lines.append(f"| {k}: {labels[k]} | {pct(s['cagr'])} | {s['vol'] * 100:.1f}% | {s['sharpe']:.2f} | "
                     f"{s['max_dd'] * 100:.1f}% | {pct(s['alpha'])} | {s['alpha_t']:.2f} | {s['mkt']:.2f} | "
                     f"{s['smb']:.2f} | {s['hml']:.2f} | {turnover * 100:.0f}% |")
    for name, s in (("Equal-weight universe (control, no costs)", ew_stats), ("SPY", spy_stats)):
        lines.append(f"| {name} | {pct(s['cagr'])} | {s['vol'] * 100:.1f}% | {s['sharpe']:.2f} | "
                     f"{s['max_dd'] * 100:.1f}% | {pct(s['alpha'])} | {s['alpha_t']:.2f} | {s['mkt']:.2f} | "
                     f"{s['smb']:.2f} | {s['hml']:.2f} | |")
    lines += ["", "Turnover is one-way: half the summed weight changes, per year.", ""]

    lines += ["## Did each change help?", "",
              "FF3 alpha of the return difference, with Newey-West t-statistics. \"vs previous\" is the step "
              "before it in the table; \"vs current\" is v0; \"vs universe\" is the equal-weight control.", "",
              "| Variant | vs previous | t | vs current | t | vs universe | t | "
              f"vs current to {meta['split_label_a']} | t | vs current from {meta['split_label_b']} | t |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    base = results[keys[0]].returns
    for i, k in enumerate(keys):
        r = results[k].returns
        prev = results[keys[i - 1]].returns if i else None
        cells = []
        if prev is None:
            cells += ["", ""]
        else:
            a, t = alpha_of_difference(r, prev, factors)
            cells += [pct(a), f"{t:.2f}"]
        if i == 0:
            cells += ["", ""]
        else:
            a, t = alpha_of_difference(r, base, factors)
            cells += [pct(a), f"{t:.2f}"]
        a, t = alpha_of_difference(r, ew.reindex(r.index), factors)
        cells += [pct(a), f"{t:.2f}"]
        for part in ((r.index < mid), (r.index >= mid)):
            if i == 0:
                cells += ["", ""]
            else:
                a, t = alpha_of_difference(r[part], base[part], factors)
                cells += [pct(a), f"{t:.2f}"]
        lines.append(f"| {k} | " + " | ".join(cells) + " |")

    lines += ["", "## Calendar-year returns", "",
              "| Year | " + " | ".join(keys[0:1] + keys[-1:]) + " | Equal-weight universe | SPY |",
              "|---|---:|---:|---:|---:|"]
    yearly = pd.DataFrame({k: results[k].returns for k in (keys[0], keys[-1])})
    yearly["ew"], yearly["spy"] = ew, spy
    for year, block in yearly.groupby(yearly.index.year):
        row = [(1 + block[c].dropna()).prod() - 1 for c in yearly.columns]
        lines.append(f"| {year} | " + " | ".join(pct(x) for x in row) + " |")

    last = results[keys[-1]]
    final_names = last.holdings[max(last.holdings)] if last.holdings else []
    lines += ["", "## Run details", "",
              f"- Prices: Yahoo, {meta['tickers']} tickers, fetched {meta['fetched']}. Factors: Ken French daily "
              f"through {meta['factor_end']}.",
              f"- Signal dates: {meta['signal_dates']}; average eligible stocks per date: {meta['avg_eligible']:.0f}.",
              f"- Average stock weight after trades: " + ", ".join(
                  f"{k} {results[k].invested.mean() * 100:.0f}%" for k in keys) + ".",
              f"- Last {keys[-1]} holdings in the test: {', '.join(sorted(final_names))}.",
              f"- Runtime {meta['runtime']:.0f} s.", ""]
    cover = meta.get("coverage") or {}
    if cover:
        lines += ["## Universe coverage", "",
                  f"- On an average signal date the index had {cover['members']:.0f} members by price symbol, "
                  f"{cover['former_members']:.0f} of them companies no longer in it today.",
                  f"- {cover['eligible']:.0f} were eligible (full price history and liquidity), "
                  f"{cover['eligible_former']:.0f} of them former members. The rest had no Yahoo prices, too "
                  "little history, or too little trading.", ""]
        if meta.get("held_former"):
            lines.append("- Share of holdings that were former members: " + ", ".join(
                f"{k} {v * 100:.0f}%" for k, v in meta["held_former"].items()) + ".")
        lines += [f"- Stocks with no sector (no limit applied to them): {meta['no_sector']}.", ""]
    return "\n".join(lines)


@dataclass
class Universe:
    symbols: list[str]                      # price columns that can ever be eligible
    sectors: dict[str, str]
    industries: dict[str, str]
    members: dict[str, list[tuple[pd.Timestamp, pd.Timestamp]]] | None
    prices: PriceData
    former: list[str]                       # point-in-time mode: symbols no longer in the index
    note: str


def build_universe(mode: str) -> Universe:
    """Stocks, sectors, membership spans, and prices for one universe mode."""
    from src.universe import load_sp500

    current = load_sp500()
    tickers = sorted(current["ticker"])
    sectors = dict(zip(current["ticker"], current["sector"]))
    industries = load_sub_industries()
    prices = load_prices(tickers + ["SPY"])
    if mode == "survivors":
        return Universe(tickers, sectors, industries, None, prices, [],
                        "Every current member is eligible at every date, including years before it joined the "
                        "index. This lets the model buy future joiners during the run-up that got them added, so "
                        "it overstates momentum strategies most.")
    if mode == "members":
        added = load_index_entry_dates()
        members = {t: [(added[t], pd.Timestamp.max)] for t in tickers if t in added}
        return Universe(tickers, sectors, industries, members, prices, [],
                        "A stock is eligible only on or after the date it joined the S&P 500, per the constituents "
                        "CSV. Companies that later left the index are missing.")
    intervals, changes = load_membership()
    intervals = resolve_price_symbols(intervals, changes)
    members = member_intervals(intervals)
    former = sorted(set(members) - set(tickers) - {"SPY"})
    old = load_prices(former)
    priced = [t for t in former if t in old.adj_close.columns and old.adj_close[t].notna().any()]
    merged = PriceData(*(pd.concat([getattr(prices, f), getattr(old, f)[priced]], axis=1)
                         for f in ("adj_close", "close", "volume")), prices.fetched_at_utc, old.missing)
    for symbol, info in load_yahoo_sectors(priced).items():
        sectors[symbol] = info["sector"]
        industries[symbol] = info["industry"] or symbol
    return Universe(tickers + priced, sectors, industries, members, merged, former,
                    "Point-in-time membership (fja05680/sp500, MIT license): a stock is eligible only while it was "
                    "in the S&P 500, including companies that later left. Renamed companies are followed to the "
                    "ticker Yahoo files them under. Former members that Yahoo no longer has (mostly acquired or "
                    "bankrupt companies) are still missing; see coverage below.")


def coverage(universe: Universe, signals: pd.DataFrame, dates: list[pd.Timestamp]) -> dict:
    """How many point-in-time members were usable on an average signal date."""
    if universe.members is None:
        return {}
    every = sorted(universe.members)
    grid = membership_matrix(universe.members, every, dates)
    counts = np.array([grid[pd.Timestamp(d)].sum() for d in dates])
    former_set = set(universe.former)
    former_mask = np.array([t in former_set for t in every])
    former_counts = np.array([(grid[pd.Timestamp(d)] & former_mask).sum() for d in dates])
    eligible = signals.groupby(level="date").size().reindex(dates).fillna(0).to_numpy()
    tickers = signals.index.get_level_values("ticker")
    eligible_former = pd.Series(tickers.isin(universe.former), index=signals.index).groupby(level="date").sum() \
        .reindex(dates).fillna(0).to_numpy()
    return {"members": counts.mean(), "former_members": former_counts.mean(), "eligible": eligible.mean(),
            "eligible_former": eligible_former.mean()}


def main(argv: list[str] | None = None) -> None:
    from dotenv import load_dotenv

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", default="2011-01-01")
    parser.add_argument("--split", default="2019-01-01", help="Start of the second half for the stability check.")
    parser.add_argument("--cost-bps", type=float, default=10.0)
    parser.add_argument("--universe", choices=["pit", "members", "survivors"], default="pit",
                        help="pit: point-in-time S&P 500 membership; members: today's members after joining; "
                             "survivors: today's members at every date")
    args = parser.parse_args(argv)
    load_dotenv()
    began = time.monotonic()

    universe = build_universe(args.universe)
    prices = universe.prices
    factors = load_factors()
    current = [t for t in universe.symbols if t not in set(universe.former)]
    gpa, gpa_status = load_gross_profitability(current, date.today().year - 1)
    if gpa is not None:
        # Former members get no gross profitability: their old tickers may map to other companies at the SEC.
        gpa = gpa.reindex(columns=universe.symbols)

    stocks = [t for t in universe.symbols if t in prices.adj_close.columns]
    adj = prices.adj_close[stocks]
    start = pd.Timestamp(args.start)
    end = min(factors.index.max(), adj.index.max())
    dates = weekly_signal_dates(adj.index.intersection(factors.index), start, end)
    signals = compute_signals(adj, prices.close[stocks], prices.volume[stocks], factors, dates, gpa,
                              members=universe.members)
    print(f"signals: {len(dates)} dates, {len(signals)} rows ({time.monotonic() - began:.0f} s)")

    index = adj.index.intersection(factors.index)
    returns = adj.reindex(index).pct_change(fill_method=None)
    rules = PortfolioRules(cost_bps=args.cost_bps)
    results = {}
    for variant in VARIANTS:
        if "gpa" in variant.weights and gpa is None:
            print(f"skipping {variant.key}: gross profitability {gpa_status}")
            continue
        results[variant.key] = simulate(returns, factors["RF"], signals, variant, universe.sectors,
                                        universe.industries, start, end, rules)
        print(f"{variant.key}: done ({time.monotonic() - began:.0f} s)")
    ew = equal_weight_universe(returns, signals, start, end)
    spy = prices.adj_close["SPY"].reindex(index).pct_change(fill_method=None)
    spy = spy[(spy.index >= start) & (spy.index <= end)]

    eligible_per_date = signals.groupby(level="date").size()
    gpa_share = signals["gpa"].notna().groupby(level="date").mean().mean()
    split = pd.Timestamp(args.split)
    cover = coverage(universe, signals, dates)
    former_set = set(universe.former)
    held_former = {k: float(np.mean([np.mean([t in former_set for t in names]) for names in r.holdings.values()]))
                   for k, r in results.items()} if former_set else {}
    no_sector = {t for t in stocks if t not in universe.sectors}
    meta = {
        "start": str(results[VARIANTS[0].key].returns.index.min().date()), "end": str(end.date()),
        "split": str(split.date()), "split_label_a": str((split - pd.Timedelta(days=1)).year),
        "split_label_b": str(split.year), "cost_bps": args.cost_bps,
        "gpa_coverage": f"on average {gpa_share:.0%} of eligible stocks per date",
        "tickers": len(stocks), "fetched": prices.fetched_at_utc, "factor_end": str(factors.index.max().date()),
        "signal_dates": len(eligible_per_date), "avg_eligible": float(eligible_per_date.mean()),
        "runtime": time.monotonic() - began, "universe": args.universe, "universe_note": universe.note,
        "coverage": cover, "held_former": held_former, "no_sector": len(no_sector),
    }
    report = build_report(results, ew, spy, factors, meta)
    REPORTS_DIR.mkdir(exist_ok=True)
    stamp = date.today().isoformat()
    path = REPORTS_DIR / f"backtest_{stamp}_{args.universe}.md"
    path.write_text(report)
    daily = pd.DataFrame({k: r.returns for k, r in results.items()} | {"ew_universe": ew, "spy": spy})
    daily.to_csv(REPORTS_DIR / f"backtest_{stamp}_{args.universe}_returns.csv", index_label="date")
    print(report)
    print(f"\nWrote {path}")


if __name__ == "__main__":
    main()
