"""Offline tests for src/backtest. All prices, factors, and tickers are synthetic."""

import numpy as np
import pandas as pd
import pytest

from src.backtest.data import clean_gpa, member_intervals, point_in_time, resolve_price_symbols
from src.backtest.engine import (PortfolioRules, Variant, composite_scores, rank_order, select, simulate)
from src.backtest.signals import SignalRules, compute_signals, weekly_signal_dates

RULES = SignalRules(beta_window=300, momentum_long=120, momentum_mid=60, momentum_skip=10, vol_window=20,
                    liquidity_window=20, min_price=5.0, min_dollar_volume=1_000_000)


def make_market(days: int = 400, seed: int = 0):
    """Factors plus prices for XMP tickers built from known betas and idiosyncratic paths."""
    rng = np.random.default_rng(seed)
    index = pd.bdate_range("2030-01-01", periods=days)
    factors = pd.DataFrame({"Mkt-RF": rng.normal(0.0005, 0.01, days), "SMB": rng.normal(0, 0.005, days),
                            "HML": rng.normal(0, 0.005, days), "RF": 0.0001}, index=index)
    noise = rng.normal(0, 0.01, (days, 4))
    returns = pd.DataFrame(index=index)
    returns["XMPA"] = factors["Mkt-RF"] + factors["RF"] + noise[:, 0]
    returns["XMPB"] = factors["Mkt-RF"] + factors["RF"] + noise[:, 1]
    returns["XMPC"] = 2.0 * factors["Mkt-RF"] + factors["RF"] + noise[:, 2]
    returns["XMPD"] = factors["Mkt-RF"] + factors["RF"] + noise[:, 3]
    return factors, returns


def to_prices(returns: pd.DataFrame, start: float = 50.0) -> pd.DataFrame:
    prices = start * (1 + returns).cumprod()
    prices.iloc[0] = start
    return prices


def signals_for(returns, factors, when=None, close=None, volume=None):
    adj = to_prices(returns)
    close = adj if close is None else close
    volume = pd.DataFrame(1_000_000, index=adj.index, columns=adj.columns) if volume is None else volume
    when = adj.index[-1] if when is None else when
    return compute_signals(adj, close, volume, factors, [when], rules=RULES).loc[when]


def test_residual_momentum_rewards_idiosyncratic_drift_not_beta():
    factors, returns = make_market()
    span = returns.index[-RULES.momentum_long:-RULES.momentum_skip]
    returns.loc[span, "XMPA"] += 0.004            # stock-specific gains inside the momentum window
    factors.loc[span, "Mkt-RF"] += 0.002          # strong market inside the window
    for t in ("XMPA", "XMPB", "XMPD"):
        returns.loc[span, t] += 0.002
    returns.loc[span, "XMPC"] += 0.004            # beta 2 stock earns twice the market move
    sig = signals_for(returns, factors)
    assert sig.loc["XMPA", "resmom"] > 15         # noise alone is about +/-10 over this span
    assert abs(sig.loc["XMPC", "resmom"]) < sig.loc["XMPA", "resmom"] / 2
    assert sig.loc["XMPC", "mom_12_1"] > sig.loc["XMPB", "mom_12_1"]   # raw momentum rewards the beta
    assert sig.loc["XMPC", "beta"] == pytest.approx(2.0, abs=0.2)


def test_jump_guard_ignores_a_single_huge_day():
    # With about 110 days in the span, pure noise gives residual momentum of roughly +/-10,
    # so compare the jump stock with itself without the jump.
    factors, returns = make_market()
    clean = signals_for(returns, factors).loc["XMPD"]
    returns.loc[returns.index[-40], "XMPD"] += 1.5   # one +150% day, like a buyout rumor
    jumped = signals_for(returns, factors).loc["XMPD"]
    assert jumped["resmom"] - clean["resmom"] > 10            # unguarded score is dominated by one day
    assert abs(jumped["resmom_jg"] - clean["resmom"]) < 3     # guarded score stays near the clean one
    assert jumped["mom_6_1"] - clean["mom_6_1"] > 1.0         # the live model's momentum keeps the jump


def test_signals_use_no_data_after_the_signal_date():
    factors, returns = make_market()
    when = returns.index[-30]
    before = signals_for(returns, factors, when=when)
    later = returns.copy()
    later.loc[later.index > when] += 0.05
    after = signals_for(later, factors, when=when)
    pd.testing.assert_frame_equal(before, after)


def test_eligibility_drops_cheap_illiquid_and_short_history():
    factors, returns = make_market()
    adj = to_prices(returns)
    close = adj.copy()
    close["XMPA"] = 3.0                            # below $5
    volume = pd.DataFrame(1_000_000, index=adj.index, columns=adj.columns)
    volume["XMPB"] = 10                           # tiny dollar volume
    adj.iloc[: len(adj) - RULES.beta_window + 5, adj.columns.get_loc("XMPC")] = np.nan   # short history
    when = adj.index[-1]
    sig = compute_signals(adj, close, volume, factors, [when], rules=RULES).loc[when]
    assert list(sig.index) == ["XMPD"]


def test_eligibility_follows_index_membership_spans():
    factors, returns = make_market()
    adj = to_prices(returns)
    volume = pd.DataFrame(1_000_000, index=adj.index, columns=adj.columns)
    when = adj.index[-1]
    day = pd.Timedelta(days=1)
    members = {"XMPA": [(when - 9 * day, pd.Timestamp.max)],
               "XMPB": [(when - 9 * day, when)],                          # left the index that day
               "XMPC": [(when - 9 * day, when - 5 * day), (when, when + day)]}   # left, then came back
    sig = compute_signals(adj, adj, volume, factors, [when], rules=RULES, members=members).loc[when]
    assert list(sig.index) == ["XMPA", "XMPC"]     # XMPB is out on its end date; XMPD was never in


def test_weekly_signal_dates_are_last_session_of_each_week():
    index = pd.bdate_range("2030-01-07", "2030-01-25").drop(pd.Timestamp("2030-01-18"))   # a Friday holiday
    dates = weekly_signal_dates(index, index[0], index[-1])
    assert dates == [pd.Timestamp("2030-01-11"), pd.Timestamp("2030-01-17"), pd.Timestamp("2030-01-25")]


def test_fundamentals_wait_until_october_of_the_next_year():
    table = pd.DataFrame({"XMPA": [0.2, 0.3]}, index=[2030, 2031])
    assert np.isnan(point_in_time(table, pd.Timestamp("2031-09-30"))["XMPA"])
    assert point_in_time(table, pd.Timestamp("2031-10-01"))["XMPA"] == 0.2
    assert point_in_time(table, pd.Timestamp("2032-10-01"))["XMPA"] == 0.3


def test_implausible_gross_profitability_is_dropped():
    table = pd.DataFrame({"XMPA": [0.3, 303304.0, -4.1]}, index=[2030, 2031, 2032])
    assert clean_gpa(table)["XMPA"].notna().tolist() == [True, False, False]


def test_missing_signal_is_rescaled_not_penalized():
    frame = pd.DataFrame({"m": [1.0, 0.0, -1.0, 0.0], "g": [np.nan, 1.0, -1.0, 0.0]},
                         index=["XMPA", "XMPB", "XMPC", "XMPD"])
    scores = composite_scores(frame, {"m": 0.5, "g": 0.5}, z_cap=3.0)
    z_m = (1.0 - 0.0) / frame["m"].std(ddof=0)
    assert scores["XMPA"] == pytest.approx(z_m)    # momentum alone, scaled up to full weight


def test_selection_keeps_incumbents_and_respects_limits():
    order = [f"XMP{i:02d}" for i in range(1, 101)]
    sectors = {t: ("Energy" if t in order[:5] else f"S{i % 9}") for i, t in enumerate(order)}
    industries = {t: ("Refining" if t in order[:5] else t) for t in order}
    rules = PortfolioRules(slots=10, buy_rank=15, sell_rank=75, max_per_sector=3)
    chosen = select(order, held=["XMP70", "XMP80"], sectors=sectors, industries=industries, rules=rules,
                    industry_cap=None)
    assert "XMP70" in chosen and "XMP80" not in chosen          # rank 70 stays, rank 80 is sold
    assert sum(sectors[t] == "Energy" for t in chosen) == 3     # sector limit
    assert all(order.index(t) < 15 for t in chosen if t != "XMP70")   # new names only within the buy line
    capped = select(order, held=[], sectors=sectors, industries=industries, rules=rules, industry_cap=2)
    assert sum(industries[t] == "Refining" for t in capped) == 2


def test_simulation_trades_next_day_and_charges_costs():
    index = pd.bdate_range("2030-01-07", periods=8)
    returns = pd.DataFrame({"XMPA": 0.01, "XMPB": -0.01}, index=index)
    signal_day = index[2]
    signals = pd.DataFrame({"date": [signal_day, signal_day], "ticker": ["XMPA", "XMPB"], "m": [1.0, -1.0]}
                           ).set_index(["date", "ticker"])
    rules = PortfolioRules(slots=1, buy_rank=1, sell_rank=1, max_per_sector=1, cost_bps=10)
    result = simulate(returns, pd.Series(0.0, index=index), signals, Variant("x", "x", {"m": 1.0}),
                      {}, {}, index[0], index[-1], rules)
    r = result.returns
    assert (r.loc[: index[2]] == 0).all()                       # all cash through the signal day
    assert r.loc[index[3]] == pytest.approx(-0.001)              # buys at the next close, pays 10 bps
    assert r.loc[index[4]] == pytest.approx(0.01)                # then earns XMPA's return
    assert result.holdings[index[3]] == ["XMPA"]
    assert rank_order(pd.Series({"XMPB": 1.0, "XMPA": 1.0})) == ["XMPA", "XMPB"]   # ties go alphabetical


def test_renames_link_old_tickers_to_the_current_one_but_domicile_exits_do_not():
    d = pd.Timestamp
    intervals = pd.DataFrame({
        "ticker": ["XMPO", "XMPN", "XMPZ", "XMPR", "XMPA"],
        "company": ["Old Co", "New Co", "Newest Co", "Moved Abroad", "Replacement"],
        "start_date": [d("2010-01-04"), d("2015-06-01"), d("2020-03-02"), d("2010-01-04"), d("2018-01-02")],
        "end_date": [d("2015-06-01"), d("2020-03-02"), pd.NaT, d("2018-01-02"), pd.NaT],
    })
    changes = pd.DataFrame({
        "date": [d("2015-06-01"), d("2020-03-02"), d("2018-01-02")],
        "action": ["remove", "remove", "remove"],
        "ticker": ["XMPO", "XMPN", "XMPR"],
        "reason": ["rename", "rename", "domicile"],
        "related": ["XMPN", "XMPZ", "XMPA"],
    })
    resolved = resolve_price_symbols(intervals, changes)
    assert dict(zip(resolved["ticker"], resolved["price_symbol"])) == {
        "XMPO": "XMPZ", "XMPN": "XMPZ", "XMPZ": "XMPZ", "XMPR": "XMPR", "XMPA": "XMPA"}
    spans = member_intervals(resolved)
    assert spans["XMPZ"] == [(d("2010-01-04"), d("2015-06-01")), (d("2015-06-01"), d("2020-03-02")),
                             (d("2020-03-02"), pd.Timestamp.max)]
    assert spans["XMPR"] == [(d("2010-01-04"), d("2018-01-02"))]
