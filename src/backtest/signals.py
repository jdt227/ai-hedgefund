"""Signal values on each weekly signal date, using only data up to that date.

Every value is raw (not z-scored). Direction lives in each variant's weights, so
volatility and beta get negative weights there.

Signals:
- mom_6_1    P[t-21] / P[t-126] - 1 (the live weekly model's long momentum)
- ret_1m     P[t] / P[t-21] - 1 (the live model's short momentum)
- vol_63     std of daily returns over 63 sessions x sqrt(252)
- mom_12_1   P[t-21] / P[t-252] - 1
- resmom     residual momentum (Blitz, Huij & Martens 2011), daily version: FF3
             betas from 756 sessions of excess returns; sum of residuals from t-251
             to t-21 divided by their standard deviation
- resmom_jg  resmom with each stock's largest absolute residual day in that span
             neutralized before the regression and left out of the sum
- beta       FF3 market beta from the same 756-session regression
- gpa        gross profit / total assets (Novy-Marx 2013), point in time
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass

import numpy as np
import pandas as pd

from src.backtest.data import point_in_time

FACTOR_COLUMNS = ["Mkt-RF", "SMB", "HML"]


@dataclass(frozen=True)
class SignalRules:
    beta_window: int = 756        # sessions in the FF3 regression (about 3 years)
    momentum_skip: int = 21       # latest month left out of momentum
    momentum_long: int = 252
    momentum_mid: int = 126
    vol_window: int = 63
    # Off by default: Yahoo's past closes are split-adjusted, so a $5 test would drop
    # stocks that later split (NVDA read under $5 until 2017). In members mode every
    # eligible stock is an S&P 500 member anyway.
    min_price: float = 0.0
    min_dollar_volume: float = 50_000_000
    liquidity_window: int = 63


def weekly_signal_dates(index: pd.DatetimeIndex, start: pd.Timestamp, end: pd.Timestamp) -> list[pd.Timestamp]:
    """Last trading day of each calendar week between start and end."""
    days = index[(index >= start) & (index <= end)]
    if len(days) == 0:
        return []
    weeks = pd.Series(days, index=days).groupby(days.to_period("W-FRI")).max()
    return [pd.Timestamp(d) for d in weeks.to_numpy()]


def _jump_guarded_residuals(X: np.ndarray, Y: np.ndarray, resid: np.ndarray, coef: np.ndarray, sub_start: int,
                            sub_end: int) -> tuple[np.ndarray, np.ndarray]:
    """Residuals with each stock's largest absolute residual day in the momentum span neutralized.

    A huge day also distorts the regression (the intercept absorbs part of it), so
    dropping it afterwards is not enough. That day's return is replaced with its
    fitted value and the regression is run again; the day is then left out of the
    momentum sum and standard deviation. Returns (residuals in the span, keep mask).
    """
    k = Y.shape[1]
    jump = sub_start + np.abs(resid[sub_start:sub_end]).argmax(axis=0)
    cleaned = Y.copy()
    cleaned[jump, np.arange(k)] = (X @ coef)[jump, np.arange(k)]
    coef2, *_ = np.linalg.lstsq(X, cleaned, rcond=None)
    sub = (cleaned - X @ coef2)[sub_start:sub_end]
    keep = np.ones_like(sub, dtype=bool)
    keep[jump - sub_start, np.arange(k)] = False
    return sub, keep


def _momentum(sub: np.ndarray, keep: np.ndarray | None = None) -> np.ndarray:
    """Sum of residuals over their sample standard deviation, using only kept days."""
    keep = np.ones_like(sub, dtype=bool) if keep is None else keep
    n = keep.sum(axis=0)
    total = np.where(keep, sub, 0.0).sum(axis=0)
    mean = total / n
    std = np.sqrt((np.where(keep, sub - mean, 0.0) ** 2).sum(axis=0) / (n - 1))
    return total / std


def membership_matrix(members: dict[str, list[tuple[pd.Timestamp, pd.Timestamp]]], tickers: list[str],
                      dates: list[pd.Timestamp]) -> dict[pd.Timestamp, np.ndarray]:
    """Date -> boolean array over ``tickers``: inside a membership span on that date."""
    when = np.array([pd.Timestamp(d) for d in dates], dtype="datetime64[ns]")
    grid = np.zeros((len(when), len(tickers)), dtype=bool)
    for j, ticker in enumerate(tickers):
        for start, end in members.get(ticker, []):
            grid[:, j] |= (when >= np.datetime64(start)) & (when < np.datetime64(min(end, pd.Timestamp.max)))
    return {pd.Timestamp(d): grid[i] for i, d in enumerate(dates)}


def compute_signals(adj_close: pd.DataFrame, close: pd.DataFrame, volume: pd.DataFrame, factors: pd.DataFrame,
                    signal_dates: list[pd.Timestamp], gpa: pd.DataFrame | None = None,
                    rules: SignalRules = SignalRules(),
                    members: dict[str, list[tuple[pd.Timestamp, pd.Timestamp]]] | None = None) -> pd.DataFrame:
    """Rows: (date, ticker) for stocks eligible on that date. Columns: signal values.

    Eligible means: close of at least min_price, median dollar volume over the
    liquidity window of at least min_dollar_volume, and a complete return history
    over the full beta window. With ``members`` (ticker -> list of (start, end)
    index membership spans, end being the first day out), a stock is also
    eligible only inside one of its spans; a stock with no spans is never
    eligible. The same rule applies to every variant, so differences between
    variants come from the score, not the universe.
    """
    index = adj_close.index.intersection(factors.index)
    adj = adj_close.reindex(index)
    rets = adj.pct_change(fill_method=None)
    excess = rets.sub(factors.loc[index, "RF"], axis=0)
    dollar_volume = (close.reindex(index) * volume.reindex(index))
    fac = factors.loc[index, FACTOR_COLUMNS].to_numpy()
    tickers = np.array(adj.columns)
    P = adj.to_numpy()
    E_all = excess.to_numpy()
    R_all = rets.to_numpy()
    C = close.reindex(index).to_numpy()
    DV = dollar_volume.to_numpy()
    position = {d: i for i, d in enumerate(index)}
    member_on = None if members is None else membership_matrix(members, list(tickers), signal_dates)
    w, skip = rules.beta_window, rules.momentum_skip
    sub_start, sub_end = w - rules.momentum_long, w - skip   # rows t-251 .. t-21 inside the window

    frames = []
    for when in signal_dates:
        p = position.get(pd.Timestamp(when))
        if p is None or p < w:
            continue
        window = E_all[p - w + 1:p + 1]
        complete = ~np.isnan(window).any(axis=0)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)   # all-NaN columns: never listed stocks
            median_dv = np.nanmedian(DV[p - rules.liquidity_window + 1:p + 1], axis=0)
        # Comparisons with NaN are False, so missing prices or volumes are ineligible.
        ok = complete & (median_dv >= rules.min_dollar_volume) & (C[p] >= rules.min_price)
        if member_on is not None:
            ok &= member_on[pd.Timestamp(when)]
        if not ok.any():
            continue
        Y = window[:, ok]
        X = np.column_stack([np.ones(w), fac[p - w + 1:p + 1]])
        coef, *_ = np.linalg.lstsq(X, Y, rcond=None)
        resid = Y - X @ coef
        guarded, keep = _jump_guarded_residuals(X, Y, resid, coef, sub_start, sub_end)
        cols = np.flatnonzero(ok)
        frame = pd.DataFrame({
            "mom_6_1": P[p - skip, cols] / P[p - rules.momentum_mid, cols] - 1,
            "ret_1m": P[p, cols] / P[p - skip, cols] - 1,
            "vol_63": np.std(R_all[p - rules.vol_window + 1:p + 1][:, cols], axis=0, ddof=1) * np.sqrt(252),
            "mom_12_1": P[p - skip, cols] / P[p - rules.momentum_long, cols] - 1,
            "resmom": _momentum(resid[sub_start:sub_end]),
            "resmom_jg": _momentum(guarded, keep),
            "beta": coef[1],
        }, index=pd.Index(tickers[cols], name="ticker"))
        frame["gpa"] = point_in_time(gpa, pd.Timestamp(when)).reindex(frame.index).to_numpy() if gpa is not None \
            else np.nan
        frame["date"] = pd.Timestamp(when)
        frames.append(frame.reset_index())
    if not frames:
        return pd.DataFrame(columns=["date", "ticker"]).set_index(["date", "ticker"])
    out = pd.concat(frames, ignore_index=True).set_index(["date", "ticker"]).sort_index()
    return out.replace([np.inf, -np.inf], np.nan)
