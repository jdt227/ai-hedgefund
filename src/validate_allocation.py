"""Check an LLM's final Symbol,Weight allocation against the class rules and strategy limits.

    python -m src.validate_allocation runs/<run_id>/recommendation_reason.txt

Prints a pass/fail table and writes final_allocation.csv next to the input file
only if everything passes. Exit code 0 means pass, 1 means fail.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

sys.path.append(str(Path(__file__).resolve().parents[1]))

from config import settings  # noqa: E402
from src.banned_products import banned_reason, counts_as_stock, is_etf  # noqa: E402
from src.universe import get_universe  # noqa: E402

CASH = settings.ALLOCATION_CASH_SYMBOL
_ROW = re.compile(r"^\s*\|?\s*([A-Za-z][A-Za-z0-9.\-]*)\s*[,|]\s*([^,|]+?)\s*\|?\s*$")


FORMAT = "Format"
CLASS_RULES = "Class rules"
PRODUCT_RULES = "Product rules"
STRATEGY_LIMITS = "Strategy limits"
HOLDINGS_ACTIONS = "Holdings actions"
COMMITTEE_BOUNDS = "Committee bounds"
GROUP_NOTES = {
    FORMAT: "the response cannot be read as a valid allocation",
    CLASS_RULES: "a failure is a grade risk",
    PRODUCT_RULES: "banned products are never allowed",
    STRATEGY_LIMITS: "a failure breaks our own limits, not a class rule",
    HOLDINGS_ACTIONS: "the response must act on every current holding",
    COMMITTEE_BOUNDS: "limits on how far the PM may move from the quant portfolio",
}


@dataclass
class Check:
    name: str
    passed: bool
    detail: str
    group: str = FORMAT


def extract_block(text: str) -> tuple[list[tuple[str, str]], str | None]:
    """Parse the LAST Symbol,Weight block. Returns (rows, error)."""
    lines = text.splitlines()
    headers = [i for i, line in enumerate(lines) if re.fullmatch(r"\s*symbol\s*,\s*weight\s*", line, re.I)]
    if not headers:
        return [], "No 'Symbol,Weight' block found."
    rows = []
    for line in lines[headers[-1] + 1:]:
        stripped = line.strip()
        if not stripped or stripped.strip("`").upper() == "CSV" or stripped.startswith("```"):
            if rows:
                break
            continue
        match = _ROW.match(stripped)
        if not match:
            if rows:
                break
            return [], f"Could not read this line in the block: {stripped[:60]}"
        rows.append((match.group(1).upper(), match.group(2)))
    return (rows, None) if rows else ([], "The 'Symbol,Weight' block has no rows.")


def extract_holdings_actions(text: str) -> dict[str, tuple[str, float | None, str]]:
    """Parse the LAST Symbol,Action,TargetWeight,Reason block."""
    lines = text.splitlines()
    headers = [i for i, line in enumerate(lines)
               if re.fullmatch(r"\s*symbol\s*,\s*action\s*,\s*targetweight\s*,\s*reason\s*", line, re.I)]
    if not headers:
        return {}
    actions: dict[str, tuple[str, float | None, str]] = {}
    for line in lines[headers[-1] + 1:]:
        stripped = line.strip()
        if stripped.startswith("```") or stripped.upper() == "CSV":
            continue
        parts = stripped.split(",", 3)
        if len(parts) < 3 or parts[1].strip().upper() not in ("HOLD", "TRIM", "SELL"):
            break
        reason = parts[3].strip() if len(parts) > 3 else ""
        actions[parts[0].strip().upper()] = (parts[1].strip().upper(), _parse_weight(parts[2]), reason)
    return actions


def validate_holdings_actions(text: str, rows: list[tuple[str, str]], review: list[dict]) -> list[Check]:
    """Every holding is listed, and each action agrees with the allocation."""
    actions = extract_holdings_actions(text)
    weights = {symbol: _parse_weight(raw) for symbol, raw in rows}
    held = {row["ticker"]: row for row in review}
    # The cash row is the cash balance, never a held stock with the same ticker.
    weights = {s: w for s, w in weights.items() if s != CASH}
    missing = sorted(set(held) - set(actions))
    extra = sorted(set(actions) - set(held))
    sold_kept = [t for t, (a, _, _) in actions.items() if a == "SELL" and weights.get(t, 0) not in (0, None)]
    hold_gone = [t for t, (a, _, _) in actions.items() if a == "HOLD" and not weights.get(t)]
    not_lower = []
    for ticker, (action, _, _) in actions.items():
        if action == "TRIM" and ticker in held:
            weight = weights.get(ticker)
            if not weight or weight >= float(held[ticker]["current_weight_pct"]):
                not_lower.append(ticker)
    mismatch = [t for t, (a, target, _) in actions.items()
                if target is not None and a != "SELL" and weights.get(t) is not None and weights[t] != target]
    must_sell = [t for t, row in held.items() if str(row.get("reasons", "")).startswith("banned by class rules")
                 and actions.get(t, ("", None, ""))[0] != "SELL"]
    cash_collision = [t for t in held if t.upper() == CASH and actions.get(t, ("", None, ""))[0] != "SELL"]
    group = HOLDINGS_ACTIONS
    return [
        Check("Every holding listed", not missing, ", ".join(missing) or "ok", group),
        Check("No unknown holdings listed", not extra, ", ".join(extra) or "ok", group),
        Check("SELL is absent from the allocation", not sold_kept, ", ".join(sold_kept) or "ok", group),
        Check("HOLD is present in the allocation", not hold_gone, ", ".join(hold_gone) or "ok", group),
        Check("TRIM has a lower weight than today", not not_lower, ", ".join(not_lower) or "ok", group),
        Check("Target weights match the allocation", not mismatch, ", ".join(mismatch) or "ok", group),
        Check("Banned holdings are sold", not must_sell, ", ".join(must_sell) or "ok", _rules_group()),
        Check(f"A held stock with ticker {CASH} is sold", not cash_collision, ", ".join(cash_collision) or "ok", group),
    ]


def validate_committee(text: str, rows: list[tuple[str, str]], committee: dict) -> list[Check]:
    """Bounded adjustments versus the holdings-aware quant portfolio."""
    weights = {symbol: _parse_weight(raw) for symbol, raw in rows}
    stocks = {s: w for s, w in weights.items() if s != CASH and w}
    cash = weights.get(CASH) or 0
    quant = set(committee["quant_portfolio"])
    eligible = set(committee["eligible"])
    holdings = set(committee["holdings"])
    new_names = sorted(set(stocks) - quant)
    target = committee["regime_cash_target"]
    high = target + committee["max_extra_cash_pct"]
    vetoed = sorted(t for t in committee["vetoes"] if t in stocks)
    over_haircut = sorted(t for t, cap in committee["haircuts"].items() if stocks.get(t, 0) > cap)
    not_eligible = sorted(t for t in new_names if t not in eligible)
    bad_incumbents = sorted(t for t in stocks if t in holdings and t not in eligible)
    group = COMMITTEE_BOUNDS
    swaps = [] if committee.get("max_swaps") is None else [
        Check(f"At most {committee['max_swaps']} new names vs the quant portfolio",
              len(new_names) <= committee["max_swaps"], ", ".join(new_names) or "none", group)]
    return swaps + [
        Check(f"Cash between {target}% and {high}%", target <= cash <= high, f"{cash:g}%", group),
        Check("Vetoed names excluded", not vetoed, ", ".join(vetoed) or "ok", group),
        Check("Haircuts respected", not over_haircut, ", ".join(over_haircut) or "ok", group),
        Check("New names come from the eligible list", not not_eligible, ", ".join(not_eligible) or "ok", group),
        Check("Kept holdings are eligible", not bad_incumbents, ", ".join(bad_incumbents) or "ok", group),
        Check("Committee response section present", bool(re.search(r"committee response", text, re.I)),
              "ok" if re.search(r"committee response", text, re.I) else "missing", group),
    ]


def _parse_weight(raw: str) -> float | None:
    try:
        return float(raw.replace("%", "").strip())
    except ValueError:
        return None


def _rules_group() -> str:
    return CLASS_RULES if settings.CLASS_RULES_ACTIVE else PRODUCT_RULES


def etf_universe() -> dict[str, str]:
    """ETF candidates the PM may choose, ticker to sector, when ETF candidates are on."""
    if settings.USE_ETF_CANDIDATES and settings.ALLOW_ETF_HOLDINGS:
        return dict(settings.ETF_CANDIDATES)
    return {}


def validate(rows: list[tuple[str, str]], universe: dict[str, str] | None = None,
             kept_holdings: dict[str, str] | None = None) -> list[Check]:
    """Run every rule. All rules are reported even after one fails.

    ``kept_holdings`` (ticker to sector) are current holdings outside the universe
    that the review did not mark SELL, so keeping them is allowed.
    """
    universe = dict(universe if universe is not None else get_universe())
    universe.update(etf_universe())
    universe.update(kept_holdings or {})
    limits = settings.limits()
    rules = settings.CLASS_RULES
    weights = {symbol: _parse_weight(raw) for symbol, raw in rows}
    symbols = [symbol for symbol, _ in rows]
    stocks = {s: w for s, w in weights.items() if s != CASH}
    numeric = {s: w for s, w in stocks.items() if w is not None}
    cash = weights.get(CASH)

    dupes = sorted({s for s in symbols if symbols.count(s) > 1})
    bad = [s for s, w in weights.items() if w is None]
    negative = [s for s, w in weights.items() if w is not None and w < 0]
    fractional = [s for s, w in weights.items() if w is not None and w != int(w)]
    total = sum(w for w in weights.values() if w is not None)

    banned = {s: banned_reason(s) for s in stocks if banned_reason(s)}
    stock_count = sum(1 for s, w in numeric.items() if w > 0 and counts_as_stock(s))
    etfs = sorted(s for s in stocks if is_etf(s))
    unknown = sorted(set(stocks) - set(universe))
    cap = limits["max_position_pct"]
    over = [] if cap is None else [f"{s} {w:g}%" for s, w in numeric.items() if w > cap]
    equity = sum(numeric.values())
    sectors: dict[str, float] = {}
    for symbol, weight in numeric.items():
        sector = universe.get(symbol)
        if sector:
            sectors[sector] = sectors.get(sector, 0.0) + weight
    over_sector = [f"{s} {w:g}%" for s, w in sectors.items()
                   if w > limits["max_sector_pct"] and s not in settings.SECTOR_CAP_EXEMPT]
    abstain = " (all-cash abstention is not a valid final allocation)" if not stocks else ""
    group = _rules_group()

    checks = [
        Check("No duplicate symbols", not dupes, ", ".join(dupes) or "ok"),
        Check("Weights are valid and non-negative", not bad and not negative, ", ".join(bad + negative) or "ok"),
        Check("Whole-percentage weights", not fractional, ", ".join(fractional) or "ok"),
        Check("Weights sum to exactly 100", total == 100, f"{total:g}"),
    ]
    if settings.CLASS_RULES_ACTIVE:
        checks.append(Check(f"At least {rules['min_stocks']} stocks (ETFs do not count)",
                            stock_count >= rules["min_stocks"], f"{stock_count} stocks{abstain}", group))
    checks.append(Check("Equities and ETFs only", not banned, "; ".join(banned.values()) or "ok", group))
    low, high = limits["min_holdings"], limits["max_holdings"]
    if low is not None or high is not None:
        label = f"{low}-{high} positions" if low is not None and high is not None else (
            f"At least {low} positions" if low is not None else f"At most {high} positions")
        checks.append(Check(label, (low is None or len(stocks) >= low) and (high is None or len(stocks) <= high),
                            f"{len(stocks)} positions{abstain}", STRATEGY_LIMITS))
    checks += [
        Check("Tickers are in the universe", not unknown, ", ".join(unknown) or "ok", STRATEGY_LIMITS),
        Check("No ETF positions (ALLOW_ETF_HOLDINGS)", settings.ALLOW_ETF_HOLDINGS or not etfs,
              ", ".join(etfs) or "ok", STRATEGY_LIMITS),
    ]
    if cap is not None:
        checks.append(Check(f"Each stock at most {cap}%", not over, ", ".join(over) or "ok", STRATEGY_LIMITS))
    checks += [
        Check(f"Each sector at most {limits['max_sector_pct']}%", not over_sector and not unknown,
              ", ".join(over_sector) or ("cannot verify unknown tickers" if unknown else "ok"), STRATEGY_LIMITS),
        Check(f"Equity at most {limits['max_equity_pct']}%", equity <= limits["max_equity_pct"], f"{equity:g}%",
              STRATEGY_LIMITS),
        Check(f"CASH row present, at least {limits['min_cash_pct']}%",
              cash is not None and cash >= limits["min_cash_pct"], "missing" if cash is None else f"{cash:g}%",
              STRATEGY_LIMITS),
    ]
    return checks


def _load_review(run_dir: Path) -> list[dict]:
    """The holdings review written beside the response, when this run had holdings."""
    path = run_dir / "holdings_review.csv"
    return pd.read_csv(path).to_dict("records") if path.exists() else []


def run(path: Path, universe: dict[str, str] | None = None) -> tuple[bool, list[Check]]:
    """Validate a response file. Writes final_allocation.csv only on a full pass."""
    output = path.parent / "final_allocation.csv"
    # A stale passing file must not survive a failed re-validation.
    output.unlink(missing_ok=True)
    text = path.read_text(encoding="utf-8")
    rows, error = extract_block(text)
    review = _load_review(path.parent)
    checks = [Check("Allocation block found", error is None, error or "ok")]
    if error is None:
        kept = {r["ticker"]: r["sector"] for r in review if r["action"] != "SELL"}
        checks += validate(rows, universe, {t: s for t, s in kept.items() if t not in (universe or get_universe())})
        if review:
            checks += validate_holdings_actions(text, rows, review)
        committee_path = path.parent / "agents" / "committee.json"
        if committee_path.exists():
            checks += validate_committee(text, rows, json.loads(committee_path.read_text(encoding="utf-8")))
    passed = all(check.passed for check in checks)
    if passed:
        body = "".join(f"{symbol},{int(float(raw.replace('%', '')))}\n" for symbol, raw in rows)
        output.write_text("Symbol,Weight\n" + body, encoding="utf-8")
    return passed, checks


def print_checks(checks: list[Check]) -> None:
    """Print pass/fail tables, one per check group."""
    width = max(len(check.name) for check in checks)
    groups = list(dict.fromkeys(check.group for check in checks))
    for group in groups:
        print(f"\n{group} ({GROUP_NOTES.get(group, 'checks')}):")
        for check in (c for c in checks if c.group == group):
            print(f"  {'PASS' if check.passed else 'FAIL'}  {check.name:<{width}}  {check.detail}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("response", type=Path, help="Saved LLM response, e.g. recommendation_reason.txt")
    args = parser.parse_args(argv)
    if not args.response.exists():
        print(f"File not found: {args.response}")
        return 1
    passed, checks = run(args.response)
    print_checks(checks)
    if passed:
        print(f"\nAll checks pass. Wrote {args.response.parent / 'final_allocation.csv'}")
        return 0
    print("\nAllocation rejected. final_allocation.csv was not written.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
