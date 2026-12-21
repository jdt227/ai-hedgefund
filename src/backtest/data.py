"""Free inputs for the backtest, cached under data/cache/backtest/.

- Prices: Yahoo daily adjusted close, close, and volume since ``start``.
- Factors: Ken French daily FF3 file (via src.evaluation.fama_french).
- Sub-industries and dates added: from the same free constituents CSV the
  universe snapshot comes from (the snapshot keeps only the sector).
- Gross profitability: SEC EDGAR XBRL "frames" (one call per tag and year, all
  filers at once). Needs SEC_USER_AGENT, like the catalyst module.

    python -m src.backtest.data        # download and cache everything
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
import pickle
import sys
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.append(str(Path(__file__).resolve().parents[2]))

from config import settings  # noqa: E402
from src.http_utils import fetch  # noqa: E402

logger = logging.getLogger(__name__)

CACHE_DIR = Path("data/cache/backtest")
PRICE_START = "2006-01-01"
CONSTITUENTS_URL = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"
SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_FRAME_URL = "https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/{period}.json"
UNIVERSE_HEADERS = {"User-Agent": "ai-hedgefund research"}
# Point-in-time S&P 500 membership since 1996 (MIT license), built from S&P announcements,
# SEC filings, and Wikipedia's change log. Tickers are the ones that traded on each date.
MEMBERSHIP_BASE = "https://raw.githubusercontent.com/fja05680/sp500/master/"
MEMBERSHIP_INTERVALS_URL = MEMBERSHIP_BASE + "S%26P%20500%20Ticker%20Intervals.csv"
MEMBERSHIP_CHANGES_URL = MEMBERSHIP_BASE + "inputs/sp500_changes.csv"
# A removal for this reason is the same company under a new ticker. ("domicile"
# removals are real exits: the company moved abroad and another stock replaced it.)
SAME_COMPANY_REASONS = {"rename"}

GROSS_PROFIT_TAG = "GrossProfit"
REVENUE_TAGS = [
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "SalesRevenueNet",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
    "SalesRevenueGoodsNet",
]
COST_TAGS = [
    "CostOfRevenue",
    "CostOfGoodsAndServicesSold",
    "CostOfGoodsSold",
    "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization",
]
ASSETS_TAG = "Assets"
FIRST_FUNDAMENTAL_YEAR = 2008
# Calendar-year Y values are used only from October 1 of Y+1. Frames align each
# fiscal year to the closest calendar year, so a June fiscal year end can land in
# CY Y and be filed as late as the end of August Y+1. Nine months covers that.
FUNDAMENTAL_AVAILABLE_MONTH = 10
# Gross profit / assets outside this range is treated as a tagging error and left
# missing. In the 2008-2025 pull, 13 of about 5,000 values fell outside it, such
# as one company-year at 303,304 from a units mismatch.
GPA_PLAUSIBLE = (-1.0, 2.0)


@dataclass
class PriceData:
    adj_close: pd.DataFrame
    close: pd.DataFrame
    volume: pd.DataFrame
    fetched_at_utc: str
    missing: list[str]


def _yahoo(ticker: str) -> str:
    return ticker.replace(".", "-")


def _game(symbol: str) -> str:
    return symbol.replace("-", ".")


def load_prices(tickers: list[str], start: str = PRICE_START, refresh: bool = False,
                cache_dir: Path = CACHE_DIR, chunk: int = 100) -> PriceData:
    """Daily prices for ``tickers`` (game format). Cached by ticker list and start date."""
    import yfinance as yf

    key = hashlib.sha256(json_key(sorted(tickers), start).encode()).hexdigest()[:12]
    path = cache_dir / f"prices_{start}_{key}.pkl"
    if path.exists() and not refresh:
        with path.open("rb") as handle:
            return PriceData(**pickle.load(handle))
    frames: dict[str, list[pd.DataFrame]] = {"Adj Close": [], "Close": [], "Volume": []}
    symbols = [_yahoo(t) for t in sorted(tickers)]
    for i in range(0, len(symbols), chunk):
        part = symbols[i:i + chunk]
        raw = yf.download(tickers=part, start=start, interval="1d", auto_adjust=False, actions=False,
                          progress=False, group_by="column", threads=True)
        for field in frames:
            block = raw[field]
            if isinstance(block, pd.Series):
                block = block.to_frame(part[0])
            frames[field].append(block)
    out = {field: pd.concat(parts, axis=1).rename(columns=_game).sort_index() for field, parts in frames.items()}
    for field in out:
        out[field].index = pd.DatetimeIndex(out[field].index).tz_localize(None).normalize()
        out[field] = out[field].loc[:, ~out[field].columns.duplicated()]
    adj = out["Adj Close"].dropna(how="all")
    missing = sorted(set(tickers) - set(adj.columns[adj.notna().any()]))
    data = PriceData(adj, out["Close"].reindex(adj.index), out["Volume"].reindex(adj.index),
                     datetime.now(timezone.utc).isoformat(timespec="seconds"), missing)
    cache_dir.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as handle:
        pickle.dump(vars(data), handle)   # plain dict, so the cache loads from any entry point
    return data


def json_key(*parts) -> str:
    import json

    return json.dumps(parts, default=str)


def load_factors() -> pd.DataFrame:
    """Ken French daily Mkt-RF, SMB, HML, RF in decimals."""
    from src.evaluation.fama_french import load_french

    frame, _meta = load_french("daily")
    return frame


def load_constituents(today: date | None = None) -> pd.DataFrame:
    """The current constituents CSV, with sub-industry and the date each stock joined."""
    result = fetch("universe", CONSTITUENTS_URL, headers=UNIVERSE_HEADERS, as_text=True,
                   run_date=today or date.today())
    if not result.ok:
        raise RuntimeError(f"constituents CSV unavailable: {result.message or result.status}")
    raw = pd.read_csv(io.StringIO(result.data), dtype=str)
    raw["Symbol"] = raw["Symbol"].str.strip().str.upper()
    return raw


def load_sub_industries(today: date | None = None) -> dict[str, str]:
    """Ticker (game format) to GICS sub-industry."""
    raw = load_constituents(today)
    return dict(zip(raw["Symbol"], raw["GICS Sub-Industry"].str.strip()))


def load_index_entry_dates(today: date | None = None) -> dict[str, pd.Timestamp]:
    """Ticker to the date it was added to the S&P 500 (its latest addition, per the source)."""
    raw = load_constituents(today)
    added = pd.to_datetime(raw["Date added"], errors="coerce")
    return {t: d for t, d in zip(raw["Symbol"], added) if pd.notna(d)}


def load_membership(today: date | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(intervals, changes) from the point-in-time membership source.

    intervals: ticker, company, start_date, end_date (end is the first day out; empty = still in).
    changes: date, action, ticker, company, reason, related, note, source.
    """
    frames = []
    for url in (MEMBERSHIP_INTERVALS_URL, MEMBERSHIP_CHANGES_URL):
        result = fetch("membership", url, headers=UNIVERSE_HEADERS, as_text=True, run_date=today or date.today())
        if not result.ok:
            raise RuntimeError(f"membership source unavailable: {result.message or result.status}")
        frames.append(pd.read_csv(io.StringIO(result.data), dtype=str, keep_default_na=False))
    intervals, changes = frames
    intervals["start_date"] = pd.to_datetime(intervals["start_date"])
    intervals["end_date"] = pd.to_datetime(intervals["end_date"].replace("", None))
    changes["date"] = pd.to_datetime(changes["date"])
    return intervals, changes


def resolve_price_symbols(intervals: pd.DataFrame, changes: pd.DataFrame) -> pd.DataFrame:
    """Add ``price_symbol``: the last ticker a company traded under, where Yahoo files its history.

    A ticker change appears in the source as a removal plus an addition on the same
    day, paired in ``related``. Following those pairs forward links FB to META and
    ANTM to ELV. Removals for other reasons (acquired, market cap, bankruptcy) end
    the chain.
    """
    renames = changes[(changes["action"] == "remove") & changes["reason"].isin(SAME_COMPANY_REASONS)
                      & (changes["related"].str.strip() != "")]
    successor = {(row.ticker, row.date): row.related.strip() for row in renames.itertuples()}
    starts = {(row.ticker, row.start_date) for row in intervals.itertuples()}
    out = intervals.copy()
    symbols = []
    for row in intervals.itertuples():
        ticker, end, seen = row.ticker, row.end_date, set()
        while pd.notna(end) and (ticker, end) in successor and (ticker, end) not in seen:
            seen.add((ticker, end))
            nxt = successor[(ticker, end)]
            follow = intervals[(intervals["ticker"] == nxt) & (intervals["start_date"] == end)]
            if (nxt, end) not in starts or follow.empty:
                break
            ticker, end = nxt, follow.iloc[0]["end_date"]
        symbols.append(ticker)
    out["price_symbol"] = symbols
    return out


def member_intervals(intervals: pd.DataFrame) -> dict[str, list[tuple[pd.Timestamp, pd.Timestamp]]]:
    """Price symbol -> list of (start, end) membership spans; end is the first day out."""
    spans: dict[str, list[tuple[pd.Timestamp, pd.Timestamp]]] = {}
    for row in intervals.itertuples():
        end = row.end_date if pd.notna(row.end_date) else pd.Timestamp.max
        spans.setdefault(row.price_symbol, []).append((row.start_date, end))
    return spans


# Yahoo's sector names (Morningstar-style) mapped to the universe's GICS-style names.
YAHOO_SECTORS = {
    "Technology": "Technology", "Financial Services": "Financials", "Healthcare": "Health Care",
    "Consumer Cyclical": "Consumer Discretionary", "Consumer Defensive": "Consumer Staples",
    "Basic Materials": "Materials", "Communication Services": "Communication Services",
    "Industrials": "Industrials", "Energy": "Energy", "Utilities": "Utilities", "Real Estate": "Real Estate",
}


def load_yahoo_sectors(symbols: list[str], cache_dir: Path = CACHE_DIR) -> dict[str, dict[str, str]]:
    """Symbol -> {"sector", "industry"} from Yahoo company info, for former members.

    Former members have no GICS data in the free sources. Yahoo's taxonomy is close
    but not identical. Symbols Yahoo has no info for are left out. Cached.
    """
    import json

    import yfinance as yf

    path = cache_dir / "yahoo_sectors.json"
    cached: dict[str, dict[str, str]] = json.loads(path.read_text()) if path.exists() else {}
    for symbol in symbols:
        if symbol in cached:
            continue
        try:
            info = yf.Ticker(_yahoo(symbol)).get_info() or {}
        except Exception as exc:  # delisted symbols often fail; record and move on
            logger.info("no Yahoo info for %s: %s", symbol, type(exc).__name__)
            info = {}
        cached[symbol] = {"sector": YAHOO_SECTORS.get(info.get("sector", ""), ""),
                          "industry": info.get("industry", "") or ""}
    cache_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cached, indent=1, sort_keys=True))
    return {s: cached[s] for s in symbols if cached.get(s, {}).get("sector")}


def _sec_headers() -> dict[str, str] | None:
    agent = os.getenv("SEC_USER_AGENT")
    return {"User-Agent": agent, "Accept-Encoding": "gzip, deflate"} if agent else None


def _frame(tag: str, period: str, headers: dict, today: date) -> pd.Series:
    """One XBRL frame: CIK -> value. Missing frames return an empty series."""
    result = fetch("sec_frames", SEC_FRAME_URL.format(tag=tag, period=period), headers=headers,
                   run_date=today, min_interval=settings.MIN_INTERVAL_SECONDS["sec"], timeout=60)
    if not result.ok:
        return pd.Series(dtype=float)
    rows = result.data.get("data", [])
    series = pd.Series({int(r["cik"]): float(r["val"]) for r in rows if r.get("val") is not None}, dtype=float)
    return series[~series.index.duplicated()]


def gross_profitability_by_year(years: list[int], headers: dict, today: date) -> pd.DataFrame:
    """Rows: calendar year. Columns: CIK. Value: gross profit / total assets.

    Gross profit is the GrossProfit tag when filed, else the first revenue tag minus
    the first cost tag that the company filed. Firms without either (most banks and
    insurers) stay missing.
    """
    out = {}
    for year in years:
        gp = _frame(GROSS_PROFIT_TAG, f"CY{year}", headers, today)
        revenue = pd.Series(dtype=float)
        for tag in REVENUE_TAGS:
            revenue = revenue.combine_first(_frame(tag, f"CY{year}", headers, today))
        cost = pd.Series(dtype=float)
        for tag in COST_TAGS:
            cost = cost.combine_first(_frame(tag, f"CY{year}", headers, today))
        gp = gp.combine_first((revenue - cost).dropna())
        assets = _frame(ASSETS_TAG, f"CY{year}Q4I", headers, today)
        assets = assets[assets > 0]
        out[year] = (gp / assets).dropna()
        logger.info("CY%s: %d firms with gross profitability", year, len(out[year]))
    return pd.DataFrame(out).T.sort_index()


def ticker_to_cik(headers: dict, today: date) -> dict[str, int]:
    result = fetch("sec", SEC_TICKERS_URL, headers=headers, run_date=today,
                   min_interval=settings.MIN_INTERVAL_SECONDS["sec"])
    if not result.ok:
        raise RuntimeError(f"SEC ticker list unavailable: {result.message or result.status}")
    return {_game(row["ticker"].upper()): int(row["cik_str"]) for row in result.data.values()}


def load_gross_profitability(tickers: list[str], last_year: int, refresh: bool = False,
                             cache_dir: Path = CACHE_DIR) -> tuple[pd.DataFrame | None, str]:
    """Rows: calendar year. Columns: ticker. Returns (table or None, status message)."""
    path = cache_dir / f"gross_profitability_{FIRST_FUNDAMENTAL_YEAR}_{last_year}.pkl"
    if path.exists() and not refresh:
        with path.open("rb") as handle:
            table = pickle.load(handle)
        return clean_gpa(table.reindex(columns=tickers)), "cached"
    headers = _sec_headers()
    if headers is None:
        return None, "unavailable: SEC_USER_AGENT not set"
    today = date.today()
    ciks = ticker_to_cik(headers, today)
    by_cik = gross_profitability_by_year(list(range(FIRST_FUNDAMENTAL_YEAR, last_year + 1)), headers, today)
    table = pd.DataFrame({t: by_cik[ciks[t]] if ciks.get(t) in by_cik.columns else np.nan for t in tickers},
                         index=by_cik.index)
    cache_dir.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as handle:
        pickle.dump(table, handle)
    return clean_gpa(table), "ok"


def clean_gpa(table: pd.DataFrame) -> pd.DataFrame:
    """Drop implausible gross profitability values (tagging or units errors)."""
    low, high = GPA_PLAUSIBLE
    return table.where((table >= low) & (table <= high))


def point_in_time(table: pd.DataFrame, when: pd.Timestamp) -> pd.Series:
    """Latest calendar-year values that were public on ``when``."""
    usable = [y for y in table.index if pd.Timestamp(int(y) + 1, FUNDAMENTAL_AVAILABLE_MONTH, 1) <= when]
    if not usable:
        return pd.Series(np.nan, index=table.columns)
    return table.loc[max(usable)]


def main() -> None:
    from dotenv import load_dotenv

    from src.universe import load_sp500

    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    tickers = sorted(load_sp500()["ticker"])
    prices = load_prices(tickers + ["SPY"])
    print(f"prices: {prices.adj_close.shape[1]} tickers, {prices.adj_close.index.min().date()} to "
          f"{prices.adj_close.index.max().date()}; missing {prices.missing}")
    factors = load_factors()
    print(f"factors through {factors.index.max().date()}")
    subs = load_sub_industries()
    print(f"sub-industries: {sum(t in subs for t in tickers)} of {len(tickers)}")
    table, status = load_gross_profitability(tickers, date.today().year - 1)
    covered = int(table.notna().any().sum()) if table is not None else 0
    print(f"gross profitability: {status}; {covered} tickers with at least one year")


if __name__ == "__main__":
    main()
