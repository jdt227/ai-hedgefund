"""Personal rules (after the class): no position cap or count, ETFs scored, product rules kept.

All tickers and data here are fictitious or synthetic.
"""

import numpy as np
import pandas as pd
import pytest

from config import settings
from src.features import add_final_score
from src.holdings_review import HoldingsInputs, review_holdings
from src.portfolio import build_competition_portfolio
from src.trade_list import TradeInputs, build_trade_list, render_summary
from src.validate_allocation import CLASS_RULES, PRODUCT_RULES, STRATEGY_LIMITS, validate, validate_committee
from test_competition_portfolio import scored_universe

ETFS = ["XLK", "XLF", "MTUM", "USMV", "SPY"]


@pytest.fixture(autouse=True)
def personal(monkeypatch):
    monkeypatch.setattr(settings, "PORTFOLIO_LIMITS", "personal_v1")
    monkeypatch.setattr(settings, "CLASS_RULES_ACTIVE", False)
    monkeypatch.setattr(settings, "ALLOW_ETF_HOLDINGS", True)
    monkeypatch.setattr(settings, "USE_ETF_CANDIDATES", True)
    monkeypatch.setattr(settings, "AGENT_MAX_SWAPS", None)


def rows(*pairs):
    return [(s, str(w)) for s, w in pairs]


def failed(checks, group=None):
    return {c.name for c in checks if not c.passed and (group is None or c.group == group)}


# --- validator ------------------------------------------------------------------
def test_concentrated_mix_of_stocks_and_etfs_passes():
    checks = validate(rows(("AAPL", 30), ("JPM", 30), ("MTUM", 35), ("CASH", 5)))
    assert not failed(checks)
    names = {c.name for c in checks}
    assert not any(n.endswith(" positions") or "Each stock at most" in n or "At least 5 stocks" in n for n in names)
    assert not any(c.group == CLASS_RULES for c in checks)


def test_single_position_is_allowed():
    assert not failed(validate(rows(("MTUM", 95), ("CASH", 5))))


def test_sector_etf_counts_toward_its_sector():
    checks = validate(rows(("AAPL", 30), ("XLK", 10), ("JPM", 55), ("CASH", 5)))
    assert any(n.startswith("Each sector") for n in failed(checks, STRATEGY_LIMITS))


def test_multi_sector_funds_are_exempt_from_the_sector_limit():
    assert not failed(validate(rows(("SPY", 50), ("QQQ", 45), ("CASH", 5))))


def test_cash_floor_and_banned_products_still_apply():
    checks = validate(rows(("AAPL", 30), ("TQQQ", 67), ("CASH", 3)))
    assert "Equities and ETFs only" in failed(checks, PRODUCT_RULES)
    assert any(n.startswith("CASH row present") for n in failed(checks, STRATEGY_LIMITS))
    assert "Tickers are in the universe" in failed(checks, STRATEGY_LIMITS)


def test_committee_has_no_swap_limit_but_keeps_cash_bounds():
    committee = {"quant_portfolio": {"AAPL": 95}, "eligible": ["AAPL", "JPM", "XOM", "MTUM", "XLK"],
                 "holdings": [], "regime_cash_target": 5, "max_extra_cash_pct": 10, "max_swaps": None,
                 "vetoes": {}, "haircuts": {}}
    text = "Committee response: ok"
    good = validate_committee(text, rows(("JPM", 30), ("XOM", 30), ("MTUM", 35), ("CASH", 5)), committee)
    assert all(c.passed for c in good) and not any("new names vs" in c.name for c in good)
    high_cash = validate_committee(text, rows(("JPM", 70), ("CASH", 30)), committee)
    assert any(not c.passed and c.name.startswith("Cash between") for c in high_cash)


# --- holdings review ---------------------------------------------------------------
def etf_scores(order=("MTUM", "XLK", "USMV", "XLF", "QUAL", "VLUE", "XLE", "XLV", "XLP", "XLU", "XLB", "IWM")):
    frame = pd.DataFrame({"final_score": np.linspace(1.0, -1.0, len(order))}, index=list(order))
    frame["etf_rank"] = range(1, len(order) + 1)
    frame.loc["VOO", ["final_score", "etf_rank"]] = [0.95, np.nan]  # held, not on the list
    return frame


def review(holdings, cash=100_000.0, scores=None):
    names = list(holdings)
    idx = pd.bdate_range(end="2030-01-15", periods=3)
    prices = pd.DataFrame({t: 100.0 for t in names}, index=idx)
    positions = pd.DataFrame({"ticker": names, "shares": [holdings[t] / 100 for t in names]})
    stocks = pd.DataFrame({"final_score": [2.0, 1.0]}, index=["AAPL", "JPM"])
    universe = {"AAPL": "Technology", "JPM": "Financials"}
    inputs = HoldingsInputs(positions=positions, final_scores=stocks, eligible=set(universe), universe=universe,
                            prices=prices, cash=cash, etf_scores=scores,
                            etf_sectors={"XLK": "Technology", "MTUM": "Multi-sector", "IWM": "Multi-sector"})
    frame, _ = review_holdings(inputs)
    return frame.set_index("ticker")


def test_etf_holdings_are_reviewed_on_etf_rank():
    frame = review({"MTUM": 5000, "XLK": 5000, "IWM": 5000, "VOO": 5000}, scores=etf_scores())
    assert frame.at["MTUM", "action"] == "HOLD" and "ETF rank 1 of 12" in frame.at["MTUM", "reasons"]
    assert frame.at["IWM", "action"] == "SELL" and "ETF sell line of 10" in frame.at["IWM", "reasons"]
    assert frame.at["VOO", "action"] == "HOLD" and frame.at["VOO", "rank"] == 2  # would sit second
    assert frame.at["XLK", "sector"] == "Technology" and frame.at["MTUM", "sector"] == "Multi-sector"


def test_etf_outside_buy_cutoff_is_watch():
    frame = review({"XLE": 5000}, scores=etf_scores())
    assert frame.at["XLE", "action_label"] == "HOLD (watch)" and "ETF buy cutoff of 5" in frame.at["XLE", "reasons"]


def test_unscored_etf_is_left_to_the_pm():
    frame = review({"SPY": 5000}, scores=None)
    assert frame.at["SPY", "action"] == "HOLD" and "ETF not scored" in frame.at["SPY", "reasons"]


def test_no_position_trim_but_sector_limit_still_trims():
    frame = review({"AAPL": 60_000}, cash=40_000)
    assert frame.at["AAPL", "action"] == "TRIM" and "Technology is over its 35% limit" in frame.at["AAPL", "reasons"]
    frame = review({"MTUM": 60_000}, cash=40_000, scores=etf_scores())
    assert frame.at["MTUM", "action"] == "HOLD"  # 60% in one fund is allowed and Multi-sector is exempt


# --- reference portfolio and trade list ------------------------------------------
def test_reference_portfolio_equal_weights_baseline_count_without_failures():
    final = add_final_score(scored_universe(), settings.UNIVERSE)
    portfolio, _, failures = build_competition_portfolio(final, 5)
    assert not failures
    assert len(portfolio) == settings.limits()["baseline_holdings"]
    assert portfolio["weight_pct"].sum() == 95 and portfolio["weight_pct"].max() - portfolio["weight_pct"].min() <= 1


def test_held_etf_is_kept_with_its_sector():
    final = add_final_score(scored_universe(), settings.UNIVERSE)
    final.loc["MTUM"] = final.iloc[0]
    portfolio, _, failures = build_competition_portfolio(
        final, 5, sectors=dict(settings.UNIVERSE), incumbents=["MTUM"], holding_sectors={"MTUM": "Multi-sector"})
    assert not failures and "MTUM" in set(portfolio["ticker"])
    assert portfolio.set_index("ticker").at["MTUM", "sector"] == "Multi-sector"


def test_trade_list_has_no_floor_or_compliance_buys():
    shares = {"AAPL": 100, "JPM": 100}
    targets = {"MTUM": 90}
    inputs = TradeInputs(
        shares=shares, targets=targets, current_weights={"AAPL": 25.0, "JPM": 25.0}, ranks={"AAPL": 1, "JPM": 2},
        actions={"AAPL": "SELL", "JPM": "SELL"}, sectors={"AAPL": "Technology", "JPM": "Financials",
                                                          "MTUM": "Multi-sector"},
        prices={"AAPL": 100.0, "JPM": 100.0, "MTUM": 100.0}, price_dates={t: "2030-01-15" for t in ("AAPL", "JPM", "MTUM")},
        cash=20_000.0, executed_buys_lower_bound=0, executed_known=True)
    result = build_trade_list(inputs)
    assert [t["action"] for t in result.trades] == ["SELL", "SELL", "BUY"]
    assert not any("compliance" in t["note"] for t in result.trades)
    assert result.shortfall == 0 and not any("CLASS RULE" in n for n in result.notes)
    context = {"month": "2030-01", "monthly": None, "commission_known": True}
    summary = render_summary(result, inputs, [], context)
    assert "Class rule status" not in summary and "class game" not in summary


# --- ETF scoring and the prompt -----------------------------------------------------
def synthetic_prices(columns, seed=3):
    idx = pd.bdate_range(end="2030-01-15", periods=300, name="date")
    rng = np.random.default_rng(seed)
    drift = np.linspace(-0.001, 0.002, len(columns))
    returns = rng.normal(0.0, 0.01, (len(idx), len(columns))) + drift
    return pd.DataFrame(100 * np.exp(np.cumsum(returns, axis=0)), index=idx, columns=columns)


def test_etfs_are_ranked_only_against_each_other():
    from src.run_pipeline import score_etfs

    prices = synthetic_prices(ETFS + ["VOO", "AAPL"])
    frame, table = score_etfs(prices, None, None, held=["VOO", "AAPL"], tilts={}, overlays={})
    ranked = frame[frame["etf_rank"].notna()].sort_values("etf_rank")
    assert list(ranked["etf_rank"]) == list(range(1, len(ranked) + 1))
    assert ranked["final_score"].is_monotonic_decreasing
    assert set(ranked.index) <= set(settings.ETF_CANDIDATES) and "AAPL" not in frame.index
    assert pd.isna(frame.at["VOO", "etf_rank"]) and frame.at["VOO", "sector"] == "Multi-sector"
    assert frame.at["XLK", "sector"] == "Technology"
    assert table.loc[[t for t in ETFS], "eligible"].all()


def test_pipeline_offers_etfs_and_prompt_states_personal_rules(monkeypatch, make_account, tmp_path):
    from datetime import date, datetime, timezone

    from src import run_pipeline
    from src.build_weight_prompt import build_weight_prompt, candidates

    monkeypatch.setattr(run_pipeline, "etf_tickers", lambda: list(settings.ETF_CANDIDATES))
    for name in ("FRED_API_KEY", "FINNHUB_API_KEY", "ALPHAVANTAGE_API_KEY", "SEC_USER_AGENT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr("src.http_utils.CACHE_DIR", tmp_path / "cache", raising=False)
    prices = synthetic_prices(sorted(settings.UNIVERSE) + list(settings.ETF_CANDIDATES))
    account = make_account(holdings_rows=["AAPL,10,100,100,1000,0,STOCK", "MTUM,10,100,100,1000,0,ETF"])
    evidence = run_pipeline.build_run(prices, date(2030, 1, 15), datetime(2030, 1, 15, 21, tzinfo=timezone.utc),
                                      account_dir=account)
    assert len(evidence.etfs) and evidence.etfs["etf_rank"].notna().sum() == len(settings.ETF_CANDIDATES)
    chosen = candidates(evidence)
    etf_rows = chosen[chosen["asset"] == "ETF"]
    assert "MTUM" in etf_rows.index and len(etf_rows) >= settings.ETF_PROMPT_CANDIDATES
    mtum = evidence.review.set_index("ticker").loc["MTUM"]
    assert mtum["sector"] == "Multi-sector" and "ETF rank" in mtum["reasons"]

    run_dir = tmp_path / "run"
    run_dir.mkdir()
    text = build_weight_prompt(evidence, run_dir, account_dir=account).read_text()
    assert "Product rules (always apply)" in text and "Class rules (from the assignment" not in text
    assert "There is no limit on the weight of any one position." in text
    assert "ETF rank by final score" in text and "| ETF (Multi-sector)" in text
    assert "Executed BUY orders" not in text
