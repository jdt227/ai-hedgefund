"""Shared fixtures. All data here is fictitious (tickers XMP*, invented game)."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

GAME = "Example Class Game (FICTITIOUS)"
TRADE_HEADER = "trade_id,order_id,executed_at,ticker,side,shares,fill_price,fees,game_name,recommendation_run_id,notes\n"
HOLD_HEADER = "ticker,shares,displayed_purchase_price,displayed_current_price,market_value,reported_unrealized_pnl,asset_type\n"


def base_metadata(**overrides) -> dict:
    meta = {
        "game_name": GAME,
        "snapshot_captured_at": "2030-01-15T16:30:00",
        "snapshot_timezone": "America/New_York",
        "holdings_complete": True,
        "cash": 50000.0,
        "reported_account_value": 60000.0,
        "reported_holdings_value": 10000.0,
        "ledger_complete_after_snapshot": True,
        "buy_history_complete_from": "2030-01-01T00:00:00",
    }
    meta.update(overrides)
    return meta


@pytest.fixture(autouse=True)
def legacy_configuration(monkeypatch, tmp_path):
    """Existing regression tests pin the legacy profile. New tests switch explicitly."""
    from config import settings

    monkeypatch.setattr(settings, "PORTFOLIO_LIMITS", "legacy")
    monkeypatch.setattr(settings, "UNIVERSE_MODE", "legacy33")
    # Class-era rules, which these tests were written for. tests/test_personal_rules.py switches.
    monkeypatch.setattr(settings, "CLASS_RULES_ACTIVE", True)
    monkeypatch.setattr(settings, "ALLOW_ETF_HOLDINGS", False)
    monkeypatch.setattr(settings, "USE_ETF_CANDIDATES", False)
    monkeypatch.setattr(settings, "AGENT_MAX_SWAPS", 3)
    # No test may read the real private account.
    monkeypatch.setattr("src.run_pipeline.ACCOUNT_DIR", tmp_path / "no_account")


@pytest.fixture(autouse=True)
def no_network(request, monkeypatch):
    """Offline tests must never reach the network. Live tests opt out with the marker."""
    if request.node.get_closest_marker("live"):
        return
    import urllib.request

    import requests
    import yfinance

    def blocked(*args, **kwargs):
        raise ConnectionError("network disabled in offline tests")

    monkeypatch.setattr(urllib.request, "urlopen", blocked)
    monkeypatch.setattr(requests, "get", blocked)
    monkeypatch.setattr(yfinance, "download", blocked)
    monkeypatch.setattr(yfinance, "Ticker", blocked)


@pytest.fixture
def make_account(tmp_path):
    """Write an account directory and return its path."""

    def _make(metadata: dict | None = None, holdings: str | None = None, trades: str = "",
              holdings_rows: list[str] | None = None) -> Path:
        d = tmp_path / "account"
        d.mkdir(exist_ok=True)
        (d / "account_metadata.json").write_text(json.dumps(metadata if metadata is not None else base_metadata()))
        if holdings is None:
            rows = holdings_rows if holdings_rows is not None else [
                "XMPA,50,95.00,100.00,5000.00,250.00,STOCK",
                "XMPB,25,190.00,200.00,5000.00,250.00,STOCK",
            ]
            holdings = HOLD_HEADER + "".join(r + "\n" for r in rows)
        (d / "holdings.csv").write_text(holdings)
        (d / "trades.csv").write_text(TRADE_HEADER + trades)
        return d

    return _make
