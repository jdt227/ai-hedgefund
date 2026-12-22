"""Numbers for the local showcase page (`src.showcase.server`).

Everything comes from local files: the newest backtest returns in reports/, the
cached Ken French factors, the newest run folder in runs/, the strategy changelog,
and the repository itself. Nothing is downloaded. Dollar amounts and account values
are left out, so the page shows percentages and counts only. A missing source is
reported as unavailable, never filled in.
"""

from __future__ import annotations

import json
import math
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from config import settings
from src.backtest.run import VARIANTS, alpha_of_difference, summary
from src.evaluation.fama_french import ff3_regression

ROOT = Path(__file__).resolve().parents[2]

# The live composite in src/features.py (add_standardized_scores). A test keeps these in step.
BASE_WEIGHTS = {"long_momentum": 0.70, "short_momentum": 0.15, "annualized_volatility": -0.15}
UNIVERSE_MODES = ["survivors", "members", "pit"]  # most biased first
UNIVERSE_LABELS = {
    "survivors": "Today's members at every date",
    "members": "Today's members, after they joined",
    "pit": "Point-in-time membership",
}
EXTRA_SERIES = {"ew_universe": "Equal-weight universe", "spy": "SPY"}
RETURNS_FILE = re.compile(r"backtest_(\d{4}-\d{2}-\d{2})_(survivors|members|pit)_returns\.csv$")
CHANGELOG_HEADING = re.compile(r"^## (.+?) — (\d{4}-\d{2}-\d{2})\s*$")
ROLLING_WINDOW = 756  # three years of sessions
ROLLING_STEP = 21
TOP_CANDIDATES = 15
PERIODS = 252


# ---------------------------------------------------------------- helpers

def clean(value):
    """JSON-safe copy: NaN and infinity become None, numpy scalars become Python."""
    if isinstance(value, dict):
        return {str(k): clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    if isinstance(value, (np.floating, float)):
        number = float(value)
        return None if math.isnan(number) or math.isinf(number) else number
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.bool_):
        return bool(value)
    return value


def rounded(values, digits: int = 5) -> list:
    return [None if v is None or pd.isna(v) else round(float(v), digits) for v in values]


def read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def unavailable(message: str) -> dict:
    return {"status": "unavailable", "message": message}


# ---------------------------------------------------------------- factors and backtest

def load_cached_factors(root: Path = ROOT) -> pd.DataFrame | None:
    """Ken French daily factors from the local cache, in decimals. None if not cached."""
    path = root / "data" / "cache" / "ff3_daily.csv"
    if not path.exists():
        return None
    frame = pd.read_csv(path, index_col=0, parse_dates=True)
    return frame[["Mkt-RF", "SMB", "HML", "RF"]].astype(float)


def find_backtests(reports_dir: Path) -> dict[str, tuple[str, Path]]:
    """Newest returns file per universe mode: {mode: (run date, path)}."""
    found: dict[str, tuple[str, Path]] = {}
    if not reports_dir.exists():
        return found
    for path in sorted(reports_dir.glob("backtest_*_returns.csv")):
        match = RETURNS_FILE.search(path.name)
        if match:
            stamp, mode = match.groups()
            if mode not in found or stamp >= found[mode][0]:
                found[mode] = (stamp, path)
    return found


def load_returns(path: Path) -> pd.DataFrame:
    frame = pd.read_csv(path, index_col=0, parse_dates=True)
    return frame.astype(float)


def series_stats(returns: pd.Series, factors: pd.DataFrame | None) -> dict:
    r = returns.dropna()
    years = len(r) / PERIODS
    wealth = (1 + r).cumprod()
    stats = {
        "cagr": float(wealth.iloc[-1] ** (1 / years) - 1) if years > 0 else None,
        "vol": float(r.std() * np.sqrt(PERIODS)),
        "max_dd": float((wealth / wealth.cummax() - 1).min()),
        "total_growth": float(wealth.iloc[-1]),
    }
    if factors is None:
        return stats
    full = summary(r, factors)
    reg = ff3_regression(r, factors, min_obs=60, periods_per_year=PERIODS)
    se = reg.get("se_newey_west", {}).get("alpha")
    stats.update({
        "sharpe": full["sharpe"], "alpha": full["alpha"], "alpha_t": full["alpha_t"],
        "alpha_se": se * PERIODS if se is not None else None,
        "mkt": full["mkt"], "smb": full["smb"], "hml": full["hml"], "r2": full["r2"],
    })
    return stats


def rolling_alpha(returns: pd.Series, factors: pd.DataFrame, window: int = ROLLING_WINDOW,
                  step: int = ROLLING_STEP) -> tuple[list[str], list[float]]:
    """Annualized FF3 alpha over trailing windows, sampled every `step` sessions."""
    joined = pd.concat([returns.rename("rp"), factors], axis=1, join="inner").dropna()
    if len(joined) < window:
        return [], []
    y = (joined["rp"] - joined["RF"]).to_numpy()
    X = np.column_stack([np.ones(len(joined)), joined[["Mkt-RF", "SMB", "HML"]].to_numpy()])
    dates, values = [], []
    for end in range(window, len(joined) + 1, step):
        coef, *_ = np.linalg.lstsq(X[end - window:end], y[end - window:end], rcond=None)
        dates.append(joined.index[end - 1].strftime("%Y-%m-%d"))
        values.append(float(coef[0] * PERIODS))
    return dates, values


def calendar_years(frame: pd.DataFrame) -> dict:
    years = sorted(set(frame.index.year))
    out = {"years": years, "series": {}}
    for column in frame.columns:
        r = frame[column].dropna()
        by_year = (1 + r).groupby(r.index.year).prod() - 1
        out["series"][column] = rounded([by_year.get(y) for y in years])
    last = frame.index.max()
    out["partial_last_year"] = bool(last.month < 12 or last.day < 28)
    out["last_date"] = last.strftime("%Y-%m-%d")
    return out


def variant_labels() -> dict[str, str]:
    return {v.key: v.label for v in VARIANTS} | EXTRA_SERIES


def backtest_section(root: Path = ROOT, factors: pd.DataFrame | None = None) -> dict:
    files = find_backtests(root / "reports")
    mode = next((m for m in ("pit", "members", "survivors") if m in files), None)
    if mode is None:
        return unavailable("No backtest returns in reports/. Run .venv/bin/python -m src.backtest.run.")
    stamp, path = files[mode]
    frame = load_returns(path)
    labels = variant_labels()
    columns = [c for c in frame.columns if c in labels]
    frame = frame[columns]

    variants = []
    current = frame["v0_current"] if "v0_current" in frame else None
    ew = frame["ew_universe"] if "ew_universe" in frame else None
    for column in columns:
        spec = next((v for v in VARIANTS if v.key == column), None)
        row = {"key": column, "label": labels[column], **series_stats(frame[column], factors),
               "weights": dict(spec.weights) if spec else None,
               "industry_cap": spec.industry_cap if spec else None}
        if factors is not None and column.startswith("v"):
            if current is not None and column != "v0_current":
                row["vs_current"], row["vs_current_t"] = alpha_of_difference(frame[column], current, factors)
            if ew is not None:
                row["vs_universe"], row["vs_universe_t"] = alpha_of_difference(frame[column], ew, factors)
        variants.append(row)

    wealth = (1 + frame.fillna(0.0)).cumprod().resample("W-FRI").last()
    drawdown = ((1 + frame.fillna(0.0)).cumprod().pipe(lambda w: w / w.cummax() - 1)
                .resample("W-FRI").min())
    curves = {
        "dates": [d.strftime("%Y-%m-%d") for d in wealth.index],
        "wealth": {c: rounded(wealth[c], 4) for c in columns},
        "drawdown": {c: rounded(drawdown[c], 4) for c in columns},
    }

    rolling = {}
    if factors is not None:
        for column in ("v0_current", "ew_universe", "spy"):
            if column in frame:
                dates, values = rolling_alpha(frame[column].dropna(), factors)
                rolling[column] = {"dates": dates, "values": rounded(values, 4)}

    return {
        "status": "ok",
        "universe": mode,
        "universe_label": UNIVERSE_LABELS[mode],
        "run_date": stamp,
        "start": frame.index.min().strftime("%Y-%m-%d"),
        "end": frame.index.max().strftime("%Y-%m-%d"),
        "years": round(len(frame) / PERIODS, 1),
        "factors_available": factors is not None,
        "factors_through": factors.index.max().strftime("%Y-%m-%d") if factors is not None else None,
        "variants": variants,
        "curves": curves,
        "calendar": calendar_years(frame),
        "rolling_alpha": rolling,
        "rolling_window_years": ROLLING_WINDOW / PERIODS,
        "bias": bias_section(files, factors),
    }


def bias_section(files: dict[str, tuple[str, Path]], factors: pd.DataFrame | None) -> list[dict]:
    """Current score and equal-weight alpha in each universe mode, most biased first."""
    if factors is None:
        return []
    rows = []
    for mode in UNIVERSE_MODES:
        if mode not in files:
            continue
        stamp, path = files[mode]
        frame = load_returns(path)
        if "v0_current" not in frame or "ew_universe" not in frame:
            continue
        current = series_stats(frame["v0_current"], factors)
        ew = series_stats(frame["ew_universe"], factors)
        spread, spread_t = alpha_of_difference(frame["v0_current"], frame["ew_universe"], factors)
        rows.append({
            "universe": mode, "label": UNIVERSE_LABELS[mode], "run_date": stamp,
            "current_alpha": current["alpha"], "current_t": current["alpha_t"], "current_se": current["alpha_se"],
            "ew_alpha": ew["alpha"], "ew_t": ew["alpha_t"], "ew_se": ew["alpha_se"],
            "spread": spread, "spread_t": spread_t,
        })
    return rows


# ---------------------------------------------------------------- latest weekly run

def latest_run(runs_dir: Path) -> Path | None:
    if not runs_dir.exists():
        return None
    runs = sorted(d for d in runs_dir.iterdir() if (d / "evidence" / "final_scores.csv").exists())
    return runs[-1] if runs else None


def universe_sectors(root: Path) -> dict[str, str]:
    path = root / "config" / "universe_sp500.csv"
    if not path.exists():
        return {}
    frame = pd.read_csv(path)
    return dict(zip(frame["ticker"], frame["sector"]))


def first_int(text: str | None, pattern: str) -> list[int] | None:
    match = re.search(pattern, text or "")
    return [int(g) for g in match.groups()] if match else None


def score_breakdown(scores: pd.DataFrame, sectors: dict[str, str]) -> list[dict]:
    """Top stocks by final score, split into the terms of the score."""
    stocks = scores[scores["ticker"].isin(sectors)] if sectors else scores
    top = stocks.sort_values(["final_score", "ticker"], ascending=[False, True]).head(TOP_CANDIDATES)
    overlay_columns = [c for c in ("sector_contribution", "sentiment_contribution", "scout_contribution",
                                   "politician_contribution") if c in top]
    rows = []
    for rank, (_, row) in enumerate(top.iterrows(), start=1):
        overlays = {c.replace("_contribution", ""): float(row[c]) for c in overlay_columns if pd.notna(row[c])}
        rows.append({
            "rank": rank,
            "ticker": row["ticker"],
            "sector": sectors.get(row["ticker"], "Unknown"),
            "final_score": float(row["final_score"]),
            "momentum": BASE_WEIGHTS["long_momentum"] * float(row["long_momentum_z"]),
            "last_month": BASE_WEIGHTS["short_momentum"] * float(row["short_momentum_z"]),
            "volatility": BASE_WEIGHTS["annualized_volatility"] * float(row["annualized_volatility_z"]),
            "overlays": sum(overlays.values()),
            "overlay_parts": overlays,
            "raw": {
                "momentum_6_1": float(row["long_momentum"]),
                "return_1m": float(row["short_momentum"]),
                "volatility": float(row["annualized_volatility"]),
            },
        })
    return rows


def run_section(root: Path = ROOT) -> dict:
    run = latest_run(root / "runs")
    if run is None:
        return unavailable("No run folders with evidence yet. Run .venv/bin/python -m src.run_pipeline.")
    evidence = run / "evidence"
    sectors = universe_sectors(root)
    etf_sectors = dict(settings.ETF_CANDIDATES)
    status = (read_json(evidence / "source_status.json") or {}).get("sources", {})
    scores = pd.read_csv(evidence / "final_scores.csv")

    allocation_path = run / "final_allocation.csv"
    allocation: list[dict] = []
    if allocation_path.exists():
        table = pd.read_csv(allocation_path)
        for _, row in table.iterrows():
            symbol = str(row["Symbol"])
            kind = "cash" if symbol == settings.ALLOCATION_CASH_SYMBOL else ("etf" if symbol in etf_sectors else "stock")
            sector = {"cash": "Cash", "etf": etf_sectors.get(symbol, "Multi-sector")}.get(kind, sectors.get(symbol, "Unknown"))
            allocation.append({"symbol": symbol, "weight": int(row["Weight"]), "kind": kind, "sector": sector})

    rejected_path = run / "rejected_candidates.csv"
    rejected = (pd.read_csv(rejected_path)[["ticker", "sector", "rank", "reason"]].to_dict("records")
                if rejected_path.exists() else [])

    committee = read_json(run / "agents" / "committee.json")
    memos = sorted(p.stem.removeprefix("equity_") for p in (run / "agents").glob("equity_*.json"))
    committee_out = None
    if committee:
        memo_status = committee.get("memos", {})
        committee_out = {
            "regime_cash_target": committee.get("regime_cash_target"),
            "vetoes": [{"ticker": t, "reason": r} for t, r in (committee.get("vetoes") or {}).items()],
            "haircuts": committee.get("haircuts") or {},
            "captains_call": committee.get("captains_call"),
            "memos_ok": sum(1 for m in memo_status.values() if m.get("status") == "ok"),
            "memos_total": len(memo_status),
            "researched": memos,
        }

    macro = read_json(evidence / "macro.json")
    macro_out = None
    if macro and macro.get("regime"):
        macro_out = {
            "regime": macro["regime"],
            "score": macro.get("regime_score"),
            "cash_target_pct": macro.get("cash_target_pct"),
            "dimensions": macro.get("dimensions", {}),
            "sector_tilts": macro.get("sector_tilts", {}),
            "spy_vs_200dma": macro.get("spy_vs_200dma"),
            "indicators": {k: {f: v.get(f) for f in ("name", "value", "units", "observation_date")}
                           for k, v in (macro.get("indicators") or {}).items()},
        }
    elif macro:
        macro_out = unavailable(macro.get("message") or "Macro data unavailable for this run.")

    contest = read_json(evidence / "contest_metric.json")
    track_record = None
    if contest:
        official = contest.get("realized", {}).get("official", {})
        # Status and observation counts only: no account values leave this function.
        track_record = {"status": official.get("status"), "message": official.get("message"),
                        "observations": official.get("observations"), "confidence": official.get("confidence")}

    eligible = first_int(status.get("eligibility"), r"(\d+)\s*/\s*(\d+)")
    deep = first_int(status.get("funnel"), r"(\d+)\s+stocks")
    etfs = first_int(status.get("etf_candidates"), r"(\d+)\s*/\s*(\d+)")
    positions = [a for a in allocation if a["kind"] != "cash"]
    funnel = [
        {"step": "universe", "count": eligible[1] if eligible else len(sectors)},
        {"step": "eligible", "count": eligible[0] if eligible else None},
        {"step": "researched", "count": deep[0] if deep else None},
        {"step": "committee", "count": len(memos) or None},
        {"step": "allocated", "count": len(positions) or None},
    ]
    return {
        "status": "ok",
        "run_id": run.name,
        "run_date": run.name[:10],
        "validated": allocation_path.exists(),
        "funnel": funnel,
        "etfs_ranked": etfs[0] if etfs else None,
        "candidates": score_breakdown(scores, sectors),
        "allocation": allocation,
        "cash_pct": next((a["weight"] for a in allocation if a["kind"] == "cash"), None),
        "rejected": rejected,
        "committee": committee_out,
        "macro": macro_out,
        "sources": status,
        "track_record": track_record,
    }


# ---------------------------------------------------------------- project

def changelog(root: Path = ROOT) -> list[dict]:
    """Dated strategy changes, each with the first sentence of its "Why"."""
    path = root / "docs" / "strategy_changelog.md"
    if not path.exists():
        return []
    entries: list[dict] = []
    why: list[str] | None = None
    for line in path.read_text(encoding="utf-8").splitlines() + ["## end"]:
        if why is not None and (line.startswith(("- ", "## ")) or not line.strip()):
            text = " ".join(why)
            entries[-1]["why"] = re.split(r"(?<=\.)\s", text, maxsplit=1)[0]
            why = None
        heading = CHANGELOG_HEADING.match(line)
        if heading:
            title = heading.group(1).strip()
            if title.startswith("Weekly model: "):
                title = title.removeprefix("Weekly model: ")
                if title.split()[0].isalpha():  # leave names like alpha_v1 as written
                    title = title[:1].upper() + title[1:]
            entries.append({"title": title, "date": heading.group(2), "why": None})
        elif entries and entries[-1]["why"] is None and line.startswith("- **Why:**"):
            why = [line.removeprefix("- **Why:**").strip()]
        elif why is not None:
            why.append(line.strip())
    return entries


def git_commits(root: Path) -> int | None:
    try:
        out = subprocess.run(["git", "rev-list", "--count", "HEAD"], cwd=root, capture_output=True,
                             text=True, timeout=5, check=True)
        return int(out.stdout.strip())
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def project_section(root: Path = ROOT, entries: list[dict] | None = None) -> dict:
    runs_dir = root / "runs"
    run_dirs = [d for d in runs_dir.iterdir() if (d / "evidence").is_dir()] if runs_dir.exists() else []
    tests = [p for p in (root / "tests").rglob("test_*.py") if "live" not in p.parts]
    test_count = sum(len(re.findall(r"^\s*def test_", p.read_text(encoding="utf-8"), re.M)) for p in tests)
    source_lines = sum(len(p.read_text(encoding="utf-8").splitlines()) for p in (root / "src").rglob("*.py"))
    agents = sorted(p.stem for p in (root / ".claude" / "agents").glob("*.md"))
    return {
        "universe_size": len(universe_sectors(root)),
        "etf_candidates": len(settings.ETF_CANDIDATES),
        "pipeline_runs": len(run_dirs),
        "run_days": len({d.name[:10] for d in run_dirs}),
        "validated_runs": sum(1 for d in run_dirs if (d / "final_allocation.csv").exists()),
        "first_run": min((d.name[:10] for d in run_dirs), default=None),
        "tests": test_count,
        "source_lines": source_lines,
        "commits": git_commits(root),
        "agents": agents,
        "strategy_changes": len(entries if entries is not None else changelog(root)),
        "class_rules_active": settings.CLASS_RULES_ACTIVE,
        "limit_profile": settings.PORTFOLIO_LIMITS,
        "limits": settings.limits(),
        "weights": {
            "base": BASE_WEIGHTS,
            "sector_tilt": settings.W_SECTOR_TILT, "sentiment": settings.W_SENTIMENT,
            "scout": settings.W_SCOUT, "politician": settings.W_POLITICIAN,
            "z_cap": settings.Z_SCORE_CAP,
        },
        "rules": {
            "buy_rank_cutoff": settings.BUY_RANK_CUTOFF, "sell_rank_threshold": settings.SELL_RANK_THRESHOLD,
            "min_price": settings.ELIGIBILITY_MIN_PRICE, "min_dollar_volume": settings.ELIGIBILITY_MIN_DOLLAR_VOLUME,
            "min_sessions": settings.ELIGIBILITY_MIN_SESSIONS, "funnel_deep_n": settings.FUNNEL_DEEP_N,
            "prompt_top_candidates": settings.PROMPT_TOP_CANDIDATES,
        },
    }


def build_stats(root: Path = ROOT) -> dict:
    """Every number the showcase page draws, as a JSON-safe dict."""
    factors = load_cached_factors(root)
    entries = changelog(root)
    return clean({
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "disclaimer": "Model output for research, not investment advice.",
        "project": project_section(root, entries),
        "backtest": backtest_section(root, factors),
        "run": run_section(root),
        "changelog": entries,
    })


if __name__ == "__main__":
    print(json.dumps(build_stats(), indent=1, allow_nan=False)[:4000])
