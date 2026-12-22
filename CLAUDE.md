# AI Hedgefund

Recommend-only research tool that maximizes Fama-French 3-factor (FF3) alpha. Python scores S&P 500 stocks and 19 ETFs on momentum and volatility, adds macro, news, catalysts, a scout overlay, and House trade disclosures, then builds a weight prompt. An optional Claude Code agent committee (`/weekly-picks`) reviews the picks. The user places every trade by hand.

Started as a FIN 331 class project; the class ended in December 2026. It now runs under personal rules (`CLASS_RULES_ACTIVE = False`, profile `personal_v1`).

## Hard rules

- Never log in to trading sites, store passwords or cookies, automate trades, or connect a brokerage. Output is a suggestion only.
- Never commit `.env`, `private/`, `runs/*/`, `reports/`, or `data/cache/`. The repo is public: use fictitious values (e.g. `100000.00`) in docs and tests, and check diffs for keys and real account figures before committing.
- Never print `.env` values.
- Do not push, merge, or deploy. Commit only when asked; the user runs `git push`.
- Free data only. Ask before adding a paid service, a paid LLM API call, or a heavy dependency.
- Agents get no web or network access; they reason only over packets Python writes.

## Commands

Always use the project venv (`.venv/bin/python`).

```bash
.venv/bin/python -m pytest -q                      # offline; network is blocked in tests
.venv/bin/python -m src.run_pipeline               # weekly run, ~3 min first run of the day
.venv/bin/python -m src.run_pipeline --agents      # writes agent packets (used by /weekly-picks)
.venv/bin/python -m src.validate_allocation runs/<run_id>/recommendation_reason.txt
.venv/bin/python -m src.trade_list runs/<run_id>
.venv/bin/python -m src.cli log-value <YYYY-MM-DD> <account value>
.venv/bin/python -m src.backtest.run               # 2011-2026 test of the score and variants, ~2 min
.venv/bin/python -m src.showcase                  # local showcase page, http://127.0.0.1:8050
```

`/weekly-picks` can only be started by the user typing it (it has `disable-model-invocation`). Agent files load at session start, so edits to `.claude/agents/*.md` need a new session.

## Where things live

- `config/settings.py`: every rule, limit, weight, and toggle. `limits()` reads the active profile; `None` means no limit.
- `src/run_pipeline.py`: scoring (`score_universe`, `score_etfs`), funnel, overlays, holdings review, reference portfolio.
- `src/build_weight_prompt.py`: `RunEvidence`, candidate list, prompt sections.
- `src/holdings_review.py`: HOLD/TRIM/SELL per holding (ETFs use ETF rank and ETF lines).
- `src/validate_allocation.py`: Format, Product/Class rules, Strategy limits, Holdings actions, Committee bounds.
- `src/trade_list.py`: ordered trades; class-only floor and compliance buys apply only when `CLASS_RULES_ACTIVE`.
- `src/agents/`: packets, memo schemas, assembler, PM retry. `.claude/agents/`, `.claude/hooks/agent_guard.py`, `.claude/skills/weekly-picks/`.
- `src/backtest/`: historical test of the weekly score (data, signals, engine, run). Method and latest results: `docs/backtest.md`. Test a scoring change here before adopting it.
- `src/showcase/`: local demo page (`stats.py` builds the JSON from local files, `server.py` serves it, `static/` holds the page). Percentages and counts only, no dollar amounts.
- `docs/strategy_changelog.md`: add an entry for every strategy change (what, why, evidence).

## Conventions

- Tests: `tests/conftest.py` pins the class-era setup (legacy profile, legacy33 universe, class rules on, ETFs off) so old regression tests stay valid. New-rule tests switch explicitly, as in `tests/test_personal_rules.py`.
- With `CLASS_RULES_ACTIVE = True`, the prompt's rule text must stay byte-identical to the class version.
- Tickers use game format internally (`BRK.B`) and Yahoo format (`BRK-B`) only at download time.
- Label every pick "model output for research, not investment advice". Never invent data; report unavailable sources as unavailable.
- Work happens on `feature/agents`; `main` has not been merged yet.
