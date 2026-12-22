# AI Hedge Fund

An educational, rules-based investment research system for a class
stock-market game. It **recommends only**. You place every trade manually
in the class's Investopedia game. Nothing here logs in, stores credentials,
or places orders.

There are two pipelines. `src.run_pipeline` is the weekly 33-stock model with news
and macro evidence. `src.cli recommend` is the 79-stock, account-aware baseline.
They are separate and do not share scores.

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

## Weekly pipeline

### Two ways to run it

- **Manual (no agents):** `python -m src.run_pipeline`, paste the prompt into Claude, validate, build the trade list. Described below.
- **Agent committee:** type `/weekly-picks` in Claude Code. It runs the pipeline with `--agents`, seven subagents, the assembler, the PM, the validator (with up to 2 retries), and the trade list. See [docs/AGENTS.md](docs/AGENTS.md) for each role's authority. Start a new Claude Code session after adding or editing agent files.

### Weekly workflow

```bash
python -m src.run_pipeline
```

Paste `runs/<run_id>/weight_prompt.txt` into Claude and save the response as `runs/<run_id>/recommendation_reason.txt`. There is no paid LLM API call. Then check the answer:

```bash
python -m src.validate_allocation runs/<run_id>/recommendation_reason.txt
```

The validator prints pass/fail tables and writes `final_allocation.csv` only if every check passes. Then build the trade list:

```bash
python -m src.trade_list runs/<run_id>
```

It writes `trade_list.csv` and `trade_list_summary.md`. This is a recommendation only: place trades manually, then record each fill in `private/account/trades.csv`.

`python -m src.run_pipeline --placeholder` writes the old labeled placeholder files. `streamlit run app/dashboard.py` shows the Portfolio, Macro, and News tabs.

### Showcase page

```bash
python -m src.showcase            # http://127.0.0.1:8050, add --open to launch a browser
```

A single page that explains the project and charts its evidence: the score formula, the weekly funnel with the latest run's counts, a breakdown of this week's top scores, the committee's vetoes and final allocation, and the 2011-2026 backtest (growth of $1, alpha by version with 95% intervals, survivorship bias, drawdowns, trailing alpha, calendar years). It reads only local files (`reports/`, `runs/`, the cached Ken French factors, the changelog), serves on localhost only, and shows percentages and counts, never dollar amounts or account values. Run the pipeline and `src.backtest.run` first; a missing source shows as unavailable. `/api/stats?refresh=1` rebuilds the numbers after a new run.

### Objective

> Objective: maximize expected FF3 alpha. Returns explained by market, size (SMB), or value (HML) exposure earn no credit. Momentum and low-volatility returns are not FF3 factors, so they can show up as alpha. Cash and SPY have roughly zero alpha and scale the portfolio's alpha down, so hold extra cash only with a stated, evidence-based reason.

### Rules now (personal project, from 2026-12-21)

The FIN 331 class has ended. `CLASS_RULES_ACTIVE = False` turns off the class-only rules (the 5-stock minimum, 5 buys a month, and strategy-change forms). What still applies:

1. **Product rules (always):** stocks and ETFs only. No crypto, options, or leveraged or inverse products (`BANNED_TICKERS` plus name and symbol checks).
2. **Strategy limits (`personal_v1`, the default):** at most 35% per sector and at least 5% cash. There is no limit on how many positions you hold or on the weight of any one position.
3. **Who decides:** Python ranks stocks and ETFs. The agents (or whoever answers the weight prompt) decide which candidates are worth buying and how much to put in each. The quant portfolio is an equal-weight reference of `baseline_holdings` (10) names, not a target.

| Profile | Positions | Per position | Per sector | Min cash | Max equity |
|---|---:|---:|---:|---:|---:|
| `personal_v1` (default) | any | no limit | 35% | 5% | 95% |
| `alpha_v1` (class, Nov 2026) | 5-10 | 12% | 35% | 5% | 95% |
| `legacy` | 8-10 | 8% | 25% | 20% | 80% |

Sector ETFs (XLK, XLF, ...) count toward their sector's limit. Broad and factor ETFs (SPY, QQQ, IWM, MTUM, USMV, SPLV, QUAL, VLUE) are "Multi-sector" and have no sector limit. Whole-percentage weights summing to 100 with CASH is a format rule for every profile. The validator reports Format, Product rules, and Strategy limits as separate groups.

**ETF candidates.** `ETF_CANDIDATES` lists 19 ETFs. They get the same momentum and volatility scores as stocks but are ranked only against each other, so stock ranks and the stock sell line do not move. The top `ETF_PROMPT_CANDIDATES` (5) and any held ETF go into the prompt. Held ETFs use the ETF lines: buy cutoff `ETF_BUY_RANK_CUTOFF` (5), sell line `ETF_SELL_RANK_THRESHOLD` (10). Set `USE_ETF_CANDIDATES = False` to stop scoring them.

To go back to the class setup, set `CLASS_RULES_ACTIVE = True`, `PORTFOLIO_LIMITS = "alpha_v1"`, `ALLOW_ETF_HOLDINGS = False`, `USE_ETF_CANDIDATES = False`, and `AGENT_MAX_SWAPS = 3`.

<details>
<summary>Class rules (FIN 331 assignment, through December 2026)</summary>

1. Hold at least 5 stocks at all times. ETFs did not count toward this minimum.
2. Make at least 5 buy trades per calendar month (America/New_York). Rebalancing buys count.
3. Equities and ETFs only. No crypto, options, or leveraged or inverse products.
4. Trades happen in the class game.
5. Trading must be guided by code, and every strategy change requires a submitted form.
6. The grade is Fama-French 3-factor alpha, ranked against the class.

</details>

### Contest metric and account values

The grade is Fama-French 3-factor alpha, so each run estimates it from your own account:

```bash
python -m src.cli log-value 2026-11-11 100000.00
```

Log the account value from the class game once a week, into `private/account/account_values.csv` (git-ignored; template in `templates/account/`). The command rejects duplicate dates, future dates, and non-positive values.

- **Daily series:** when `snapshot_captured_at`, cash, `holdings_complete`, and `ledger_complete_after_snapshot` are all set, daily account values are rebuilt from the snapshot, your fills, and daily closes. Logged values cross-check them, and gaps over 1% are reported (often dividends or missing fills).
- **Weekly fallback:** otherwise, returns between logged values are used. The Ken French weekly file is used when logs fall on its Friday weeks; otherwise daily factors are compounded over each interval.
- **Results:** official alpha (Ken French factors, which lag by weeks) and a clearly labeled ETF proxy estimate (SPY; IWM−IWB; IWD−IWF; RF from French, then FRED DTB3). The proxy is not the graded number. Fewer than 60 daily or 8 logged returns gives "insufficient history"; fewer than 126 daily or 26 logged returns is labeled "low confidence".
- **Ex-ante loadings** of the proposed portfolio appear in the report and prompt. Loadings earn no alpha, and no ex-ante alpha is shown, because the stocks were picked for their past returns.

The dashboard's Contest metric tab charts the account value series.

### Strategy-change forms

Every strategy change needs a class form. Each run stores a fingerprint of all settings, the universe snapshot, and every `.claude/agents/*.md` file, and prints "Strategy changed since last form: file one" when anything differs from the last form.

```bash
python -m src.strategy_form
```

This prints a draft and writes `docs/forms/<date>_<version>.md`: new changelog entries (what, why, evidence), the config and agent diff, and the effective date. Edit it, submit the class form, then commit the file. The first form covers every changelog entry, so trim entries you already filed by hand.

### Universe and funnel

The default universe is a dated S&P 500 snapshot in `config/universe_sp500.csv`. Rebuild it with `python -m src.universe.refresh`, which shows adds and removes and writes only with `--apply`. Share classes differ between sources: `BRK.B` in the game is `BRK-B` on Yahoo. Set `UNIVERSE_MODE = "legacy33"` to use the original 33 stocks.

To stay within free limits, the work narrows in steps:

1. **All 503 stocks:** one batched, cached price download, scores, and sector tilt. Eligibility requires a price of at least $5, median 63-day dollar volume of at least $50M, and 252 sessions of history.
2. **Top 50 plus every holding:** Finnhub news, sentiment, earnings, analyst trends, and SEC 8-Ks. Other stocks get sentiment 0 and are labeled "not fetched". They are not penalized.
3. **Top 15 after vetoes, the best-scoring name from each sector missing from that list (drawn from the top 50, `PROMPT_SECTOR_EXTRAS`), plus every holding:** firm reports in the prompt.

Measured on 2026-11-03: price download about 20 seconds; about 112 Finnhub and 56 SEC calls on a first run of the day, roughly 2-3 minutes in total. Same-day re-runs are cached and take seconds.

### Holdings review and trade list

Each run suggests an action for every holding, as a percent of the account when cash is known:

- **SELL:** banned product; ETF while `ALLOW_ETF_HOLDINGS` is False; a hard veto; failed eligibility; or rank worse than `SELL_RANK_THRESHOLD` (75). ETFs use their ETF rank and `ETF_SELL_RANK_THRESHOLD` (10).
- **TRIM:** over the position limit (only on profiles that have one), or its sector is over the limit (lowest-ranked first; Multi-sector funds are exempt). Without known cash these limits are not applied, because invested-only weights overstate concentration.
- **HOLD:** everything else. "HOLD (watch)" means the rank is outside the buy cutoff, or earnings are inside the window.

New buys need rank `BUY_RANK_CUTOFF` (15) or better, and changes under `MIN_TRADE_PCT` (1 point) are ignored. The model portfolio keeps holdings first, then fills open slots with equal whole-percent weights.

The trade list orders SELLs, TRIMs, then BUYs/ADDs. While `CLASS_RULES_ACTIVE` is True, it also moves buys ahead of sales if a sale would leave fewer than 5 stocks, and if the month would fall short of 5 buy orders, it proposes the smallest "compliance buys" in the highest-ranked HOLD positions with room under every limit. It never breaks a limit to reach the count. Share quantities need official cash, game name, and completeness; otherwise it shows weight changes only and names the missing fields.

### Overlays

Each overlay is bounded, shown in the score breakdown, and can be turned off in `config/settings.py`:

- **Scout** (`USE_SCOUT_OVERLAY`, at most ±0.05): A-F grades for clutch (downside capture vs SPY), durability, team fit, injury report, and scoring. Only clutch, durability, and team fit move the score, so momentum is not counted twice. Basketball scouting is a reasoning metaphor, not a proven source of returns.
- **Politician** (`USE_POLITICIAN_OVERLAY`, at most ±0.05): House periodic transaction reports from the free House Clerk files, by filing date over 90 days. Senate filings are not used. Electronic filings are read with `pypdf`, and scanned ones are skipped. A live check parsed 97.9% of stock lines. The first run downloads about 100 PDFs (under a minute); filings are cached for good.

### Free API keys

Put them in `.env`, which is git-ignored. Any missing key only skips that source.

| Variable | Where to get it | Free-tier limit we found |
|---|---|---|
| `FRED_API_KEY` | fred.stlouisfed.org/docs/api/api_key.html | No published number; the terms prohibit unreasonable use. We send under 2 requests a second. |
| `FINNHUB_API_KEY` | finnhub.io/register | 60 calls a minute, confirmed from its response headers. Company news, earnings calendar, and recommendation trends all worked on a free key. A 403 skips that endpoint. |
| `ALPHAVANTAGE_API_KEY` | alphavantage.co/support | **Optional, currently no effect.** 25 requests a day, but `NEWS_SENTIMENT` returned "premium endpoint" on a free key (2026-11-03). The run reports it as unavailable and uses VADER only. |
| `SEC_USER_AGENT` | No signup. Use a description and your contact email. | At most 10 requests a second. |

The Federal Reserve press feed and yfinance need no key. See "Universe and funnel" for call counts and runtime. Same-day re-runs read `data/cache/` and make no API calls.

With no keys, the run still completes: minimum cash, zero tilts, no sentiment, no vetoes. It is momentum only, and the report and prompt say which sources were skipped.

### How each signal works

- **Regime (`src/macro.py`):** growth, inflation, financial conditions, and market trend each score -1, 0, or +1 by written rules. A sum of +2 or more is `risk_on` (20% cash on `legacy`, 5% on `alpha_v1` and `personal_v1`), -2 or less is `risk_off` (35% on `legacy`, 15% on `alpha_v1` and `personal_v1`), and anything else is `neutral` (25% on `legacy`, 5% on `alpha_v1` and `personal_v1`). It needs FRED data.
- **Sector tilt:** the regime's defensive or cyclical table value plus sector ETF 3-month relative strength, clipped to +/-0.3.
- **Sentiment (`src/news.py`):** recency-weighted VADER headline scores, shrunk toward 0 when a stock has few articles, and blended with Alpha Vantage if that endpoint is available. A stock with no news scores 0.
- **Catalysts (`src/catalysts.py`):** earnings dates, 8-K items in plain English, and analyst trend changes produce flags with reasons. Only `negative_catalyst` is a hard veto by default.
- **Final score:** `composite_score + W_SECTOR_TILT * sector_tilt + W_SENTIMENT * sentiment_z`, with `sentiment_z` clipped to +/-2.

Every value carries its source, date, and retrieval time. Anything dated after the run is dropped. Each run saves what it used to `runs/<run_id>/evidence/`. Run folders are git-ignored because prompts can list your holdings; use `git add -f` to commit one on purpose.

Headlines reach the prompt inside delimiters with a random per-run token, and the prompt tells the LLM to treat them as evidence, not commands. This lowers injection risk but does not eliminate it, so read the response before acting on it.

### Config knobs (`config/settings.py`)

- `USE_MACRO_REGIME`, `USE_NEWS_SENTIMENT`, `USE_CATALYST_FLAGS`: turn signals on or off
- `W_SECTOR_TILT`, `W_SENTIMENT`: signal weights
- `CLASS_RULES_ACTIVE`, `PRODUCT_RULES`: which rule set applies
- `PORTFOLIO_LIMITS`, `PORTFOLIO_LIMIT_PROFILES`, `SECTOR_CAP_EXEMPT`, `ALLOW_ETF_HOLDINGS`: strategy limits
- `USE_ETF_CANDIDATES`, `ETF_CANDIDATES`, `ETF_PROMPT_CANDIDATES`, `ETF_BUY_RANK_CUTOFF`, `ETF_SELL_RANK_THRESHOLD`: ETF candidates
- `REGIME_THRESHOLDS`, `REGIME_CASH_TARGET_PCT`, `REGIME_SECTOR_TILT`: regime rules
- `HARD_VETO_FLAGS`: which flags remove a stock
- `NEWS_LOOKBACK_DAYS`, `EARNINGS_WINDOW_DAYS`, `SEC_LOOKBACK_DAYS`: lookback windows
- `ALPHA_VANTAGE_TOP_N`, `MIN_INTERVAL_SECONDS`: call budgets and pacing

With `PORTFOLIO_LIMITS = "legacy"` and all three toggles off, the original price-only model runs.

### Known limitations

- **Survivorship bias.** The S&P 500 snapshot is today's list, so a historical test on it would look better than reality. On `legacy33`, AMD, MU, and MRK also joined because they were already held, after strong runs.
- **Realized alpha from a few weeks of data is very noisy**, and Ken French factors lag by weeks.
- **LLM judgment is untested.** The agent committee adds perspective, not evidence; persona agents are reasoning metaphors.
- **Too little news history to backtest.** The archive starts with your first run, so none of these signals has evidence of adding return yet.
- **Sector tilt is very small by default.** At most +/-0.3 x 0.15 = +/-0.045 of score, which rarely changes a rank. The report shows each signal's contribution.
- **Noisy sentiment.** VADER scores headline wording, not relevance. Finnhub's news for a ticker includes stories that barely mention the company, and popular stocks hit its cap of about 250 articles. If Alpha Vantage ever works, only the top 15 stocks get its scores.
- **Unpublished macro months.** FRED has no October 2025 CPI, so CPI YoY has no value for October 2026 and the report will show the latest available month with its date.
- **Macro values are the latest vintage.** FRED data can be revised, so past evidence is what we saw then, not always what was first published.
- **Unfinished bars.** The original `legacy33` + `legacy` + toggles-off configuration still includes today's incomplete price bar mid-session. Every other configuration uses completed sessions only.
- **The benchmark can be picked with toggles off.** The original configuration ranks SPY alongside stocks and can select it, which the validator rejects. Every other configuration selects only universe stocks.
- **Trading costs are not modeled.** Commission defaults to $0 unless `commission_per_trade` is set, and equal target weights can create large trades in small positions.
- **Politician data lags.** Members may file up to 45 days after a trade, amounts are ranges, House only, and scanned filings are skipped.
- **The yfinance news fallback is unofficial** and can fail for long stretches. It stops after 3 straight failures.

## Account-aware quant baseline

```bash
python -m src.cli init-account          # create private/account/ from templates (no overwrite)
python -m src.cli validate              # validate + reconcile account inputs, monthly BUY status
python -m src.cli recommend             # live data -> private/runs/<run_id>/report.md
python -m src.cli recommend --refresh   # ignore the market-data cache
python -m src.cli recommend --fixture   # offline synthetic demo, labeled FIXTURE (not a recommendation)
```

| Topic | Where |
|---|---|
| Account inputs (game name, cash, holdings, trades) | `private/account/` (git-ignored). See [docs/ACCOUNT_WORKFLOW.md](docs/ACCOUNT_WORKFLOW.md). |
| Templates and fictitious examples | `templates/account/` |
| Strategy formulas, weights, filters, limitations | [docs/STRATEGY.md](docs/STRATEGY.md), `config/strategy.py` |
| Strategy change history (for class forms) | [docs/strategy_changelog.md](docs/strategy_changelog.md) |
| Run outputs | `private/runs/<run_id>/` (git-ignored) |

### What a run produces

All of these are written to `private/runs/<run_id>/`:

| File | Contents |
|---|---|
| `run_metadata.json` | Data cutoff, provider, fetch time, git commit and dirty state, strategy version, config hash |
| `strategy_config.json`, `strategy_change_summary.md` | The strategy settings used, and their diff from the previous run |
| `data_quality.json` | Per-ticker coverage, staleness, and errors, plus account validation issues |
| `features.csv`, `ranked_scores.csv` | Every signal, z-score, contribution, rank, and exclusion reason |
| `top5_candidates.csv` | The research candidates, with reasons and risks |
| `holdings_review.csv`, `reconciled_positions.csv` | Current positions, marked to the latest close |
| `monthly_buy_status.json` | Executed BUY orders this month: count or bounds, coverage, and status |
| `trade_blotter.csv` + `target_portfolio.csv`, or `orders_blocked.json` | Proposed orders when the account inputs allow them; otherwise the exact missing fields |
| `factor_exposure.json` | Ex-ante Fama–French 3-factor exposure of the current holdings |
| `report.md` | Everything above in readable form |

### Missing-input behavior

Rankings and the holdings review always run. Account-ready order quantities
are **blocked** until all of these are set in `account_metadata.json`:

- `game_name`
- `cash`
- `holdings_complete: true`
- `ledger_complete_after_snapshot: true`

No budget is ever assumed. Monthly buy counts stay **unknown** (not zero)
until `buy_history_complete_from` covers the month.

### Tests

```bash
pytest                      # offline unit tests (default; live tests excluded)
RUN_LIVE=1 pytest -m live   # network smoke tests (yfinance, Ken French)
```

### Limitations

- yfinance is an unofficial source. Exchange holidays are not modeled; a
  missing weekday is reported as possibly stale.
- The universe was chosen from today's large caps, so it carries
  survivorship bias. No historical backtest is claimed.
- Signals are price-only. Earnings dates, valuation, and news are not
  evaluated.
- Realized Fama–French alpha needs a time series of official account values.
  It is not computed yet, and it can't be computed from one screenshot.

### Extension points

`src/strategy/overlays.py` defines the interface for research overlays. The scout and House-disclosure overlays use it; an experiment planner is not built yet. Overlays:

- Timestamp evidence by when it became **public**.
- Add only a bounded weight to the composite score.
- Can never override eligibility, sizing limits, or the readiness gate.

## Other tools

`src/create_submission_placeholders.py` generates the placeholder submission files directly.

## Disclaimer

For educational purposes and paper-trading research only. This is not
financial advice. Rankings do not guarantee returns or positive alpha.
