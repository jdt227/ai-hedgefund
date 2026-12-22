"""Showcase page: stats built from local files, and the localhost server.

All data here is fictitious (XMP* tickers, invented dates in 2030).
"""

import http.client
import json
import threading
from http.server import ThreadingHTTPServer

import numpy as np
import pandas as pd
import pytest

from src.features import add_standardized_scores
from src.showcase import stats as showcase
from src.showcase.server import StatsCache, make_handler

DAYS = 900
FAKE_ACCOUNT_VALUE = 123456.78
FAKE_TRADE_DOLLARS = 98765.43


def write_factors(root, index, rng):
    factors = pd.DataFrame({
        "Mkt-RF": rng.normal(0.0004, 0.01, len(index)),
        "SMB": rng.normal(0, 0.004, len(index)),
        "HML": rng.normal(0, 0.004, len(index)),
        "RF": 0.0001,
    }, index=index)
    (root / "data" / "cache").mkdir(parents=True)
    factors.to_csv(root / "data" / "cache" / "ff3_daily.csv", index_label="date")
    return factors


def write_backtest(root, mode, index, factors, daily_alpha, rng):
    market = factors["Mkt-RF"] + factors["RF"]
    frame = pd.DataFrame({
        "v0_current": factors["RF"] + daily_alpha + 1.1 * factors["Mkt-RF"] + rng.normal(0, 0.002, len(index)),
        "v7_industry_cap": market + rng.normal(0, 0.003, len(index)),
        "ew_universe": market + rng.normal(0, 0.001, len(index)),
        "spy": market,
    }, index=index)
    frame.iloc[0, frame.columns.get_loc("ew_universe")] = np.nan  # as in the real file
    (root / "reports").mkdir(exist_ok=True)
    frame.to_csv(root / "reports" / f"backtest_2030-01-15_{mode}_returns.csv", index_label="date")


def write_run(root):
    run = root / "runs" / "2030-01-15_1200"
    (run / "evidence").mkdir(parents=True)
    (run / "agents").mkdir()
    pd.DataFrame({
        "ticker": ["XMPA", "XMPB", "XMPC", "XMPE"],
        "long_momentum": [0.40, 0.25, 0.10, 0.20],
        "short_momentum": [0.05, -0.02, 0.01, 0.02],
        "annualized_volatility": [0.30, 0.20, 0.25, 0.15],
        "long_momentum_z": [2.0, 1.0, -0.5, 0.8],
        "short_momentum_z": [1.0, -1.0, 0.2, 0.4],
        "annualized_volatility_z": [1.5, -0.5, 0.0, -1.0],
        "sector_contribution": [0.01, -0.01, 0.0, 0.0],
        "sentiment_contribution": [0.02, 0.0, -0.01, 0.0],
        "scout_contribution": [0.0, 0.01, 0.0, 0.0],
        "politician_contribution": [0.0, 0.0, 0.0, 0.0],
    }).assign(final_score=lambda f: 0.70 * f["long_momentum_z"] + 0.15 * f["short_momentum_z"]
              - 0.15 * f["annualized_volatility_z"] + f["sector_contribution"] + f["sentiment_contribution"]
              + f["scout_contribution"]).to_csv(run / "evidence" / "final_scores.csv", index=False)
    (run / "evidence" / "source_status.json").write_text(json.dumps({"sources": {
        "yfinance_prices": "ok through 2030-01-15",
        "eligibility": "2/3 universe stocks eligible",
        "funnel": "2 stocks get news and catalysts (top 50 plus holdings)",
        "etf_candidates": "1/1 ETF candidates ranked",
        "alpha_vantage": "unavailable: fictitious reason",
    }}))
    (run / "evidence" / "macro.json").write_text(json.dumps({
        "status": "ok", "regime": "risk_on", "regime_score": 2, "cash_target_pct": 5,
        "dimensions": {"growth": {"score": 1, "reason": "fictitious"}}, "sector_tilts": {}, "indicators": {},
        "spy_vs_200dma": 0.03,
    }))
    (run / "evidence" / "contest_metric.json").write_text(json.dumps({
        "values": [{"date": "2030-01-14", "account_value": FAKE_ACCOUNT_VALUE}],
        "realized": {"official": {"status": "insufficient_history", "observations": 1,
                                  "message": "Need at least 60 aligned daily observations; have 1.",
                                  "confidence": "insufficient history"}},
    }))
    (run / "final_allocation.csv").write_text("Symbol,Weight\nXMPA,50\nXMPB,30\nXMPE,15\nCASH,5\n")
    (run / "trade_list.csv").write_text(f"step,action,ticker,est_dollars\n1,BUY,XMPA,{FAKE_TRADE_DOLLARS}\n")
    (run / "agents" / "committee.json").write_text(json.dumps({
        "regime_cash_target": 5, "vetoes": {"XMPC": "Fictitious veto reason."}, "haircuts": {},
        "captains_call": {"type": "none", "out": None, "in": None, "ticker": None, "delta_pct": None, "reason": "No change."},
        "memos": {"risk_manager": {"status": "ok"}, "equity_XMPA": {"status": "ok"}, "lebron": {"status": "unavailable"}},
    }))
    (run / "agents" / "equity_XMPA.json").write_text("{}")
    (run / "agents" / "equity_XMPB.json").write_text("{}")


@pytest.fixture
def fake_repo(tmp_path, monkeypatch):
    from config import settings

    monkeypatch.setattr(settings, "ETF_CANDIDATES", {"XMPE": "Multi-sector"})
    rng = np.random.default_rng(7)
    index = pd.bdate_range("2026-01-01", periods=DAYS)
    factors = write_factors(tmp_path, index, rng)
    for mode in ("survivors", "pit"):
        write_backtest(tmp_path, mode, index, factors, 0.0004 if mode == "pit" else 0.0008, rng)
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "universe_sp500.csv").write_text(
        "ticker,sector\nXMPA,Technology\nXMPB,Health Care\nXMPC,Energy\n")
    write_run(tmp_path)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "strategy_changelog.md").write_text(
        "# Strategy changelog\n\n"
        "## first-version-1.0 — 2030-01-01\n\n- **What:** a start.\n- **Why:** it is a start that\n"
        "  wraps onto a second line. More text.\n\n"
        "## Weekly model: second change — 2030-01-08\n\n- **Why:** because.\n")
    return tmp_path


def test_base_weights_match_live_composite():
    features = pd.DataFrame({
        "long_momentum": [0.4, 0.1, -0.2, 0.3],
        "short_momentum": [0.05, -0.01, 0.02, 0.0],
        "annualized_volatility": [0.3, 0.2, 0.5, 0.25],
    }, index=["XMPA", "XMPB", "XMPC", "XMPD"])
    scored = add_standardized_scores(features)
    expected = sum(w * scored[f"{col}_z"] for col, w in showcase.BASE_WEIGHTS.items())
    pd.testing.assert_series_equal(scored["composite_score"], expected, check_names=False)


def test_build_stats_from_fake_repo(fake_repo):
    stats = showcase.build_stats(fake_repo)
    body = json.dumps(stats, allow_nan=False)  # strict JSON: no NaN or infinity

    bt = stats["backtest"]
    assert bt["status"] == "ok" and bt["universe"] == "pit" and bt["factors_available"]
    v0 = next(v for v in bt["variants"] if v["key"] == "v0_current")
    assert v0["alpha"] == pytest.approx(0.0004 * 252, abs=0.03)
    assert v0["mkt"] == pytest.approx(1.1, abs=0.05)
    assert v0["weights"] == {"mom_6_1": 0.70, "ret_1m": 0.15, "vol_63": -0.15}
    assert "vs_current" in next(v for v in bt["variants"] if v["key"] == "v7_industry_cap")
    assert [r["universe"] for r in bt["bias"]] == ["survivors", "pit"]  # most biased first
    assert bt["bias"][0]["current_alpha"] > bt["bias"][1]["current_alpha"]
    assert len(bt["curves"]["dates"]) == len(bt["curves"]["wealth"]["v0_current"])
    assert bt["rolling_alpha"]["v0_current"]["dates"]

    run = stats["run"]
    assert run["status"] == "ok" and run["validated"]
    assert {f["step"]: f["count"] for f in run["funnel"]} == {
        "universe": 3, "eligible": 2, "researched": 2, "committee": 2, "allocated": 3}
    assert [c["ticker"] for c in run["candidates"]] == ["XMPA", "XMPB", "XMPC"]  # ETFs are not stocks
    top = run["candidates"][0]
    assert top["momentum"] + top["last_month"] + top["volatility"] + top["overlays"] == pytest.approx(top["final_score"])
    kinds = {a["symbol"]: (a["kind"], a["sector"]) for a in run["allocation"]}
    assert kinds["XMPE"] == ("etf", "Multi-sector") and kinds["CASH"] == ("cash", "Cash")
    assert run["cash_pct"] == 5
    assert run["committee"]["vetoes"] == [{"ticker": "XMPC", "reason": "Fictitious veto reason."}]
    assert run["committee"]["memos_ok"] == 2 and run["committee"]["memos_total"] == 3
    assert run["track_record"]["status"] == "insufficient_history"

    # Percentages and counts only: no account values or trade dollars reach the page.
    assert str(FAKE_ACCOUNT_VALUE) not in body
    assert str(FAKE_TRADE_DOLLARS) not in body

    assert stats["changelog"] == [
        {"title": "first-version-1.0", "date": "2030-01-01", "why": "it is a start that wraps onto a second line."},
        {"title": "Second change", "date": "2030-01-08", "why": "because."},
    ]
    assert stats["project"]["pipeline_runs"] == 1


def test_missing_sources_are_reported_unavailable(tmp_path):
    stats = showcase.build_stats(tmp_path)
    json.dumps(stats, allow_nan=False)
    assert stats["backtest"]["status"] == "unavailable"
    assert stats["run"]["status"] == "unavailable"
    assert stats["changelog"] == []


def test_alpha_needs_cached_factors(fake_repo):
    (fake_repo / "data" / "cache" / "ff3_daily.csv").unlink()
    bt = showcase.build_stats(fake_repo)["backtest"]
    assert bt["status"] == "ok" and not bt["factors_available"]
    assert "alpha" not in bt["variants"][0] and bt["bias"] == [] and bt["rolling_alpha"] == {}


@pytest.fixture
def server():
    calls = []

    def builder(root):
        calls.append(root)
        return {"ok": True, "builds": len(calls)}

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(StatsCache(builder=builder)))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


def get(port, path):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request("GET", path)
    response = conn.getresponse()
    body = response.read()
    conn.close()
    return response.status, response.getheader("Content-Type"), body


def test_server_serves_page_stats_and_nothing_else(server):
    status, kind, body = get(server, "/")
    assert status == 200 and kind.startswith("text/html") and b"<title>" in body
    assert get(server, "/static/app.js")[0] == 200

    status, kind, body = get(server, "/api/stats")
    assert status == 200 and kind == "application/json" and json.loads(body) == {"ok": True, "builds": 1}
    assert json.loads(get(server, "/api/stats")[2])["builds"] == 1  # cached
    assert json.loads(get(server, "/api/stats?refresh=1")[2])["builds"] == 2

    for path in ("/static/../stats.py", "/static/%2e%2e/stats.py", "/server.py", "/.env", "/etc/passwd", "/static/"):
        assert get(server, path)[0] == 404, path
