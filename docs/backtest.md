# Backtest of the weekly score

`src/backtest/` replays the live weekly stock score on 2011–2026 data and tests
proposed changes one at a time. It uses free data only and changes no
recommendation. Model output for research, not investment advice.

```bash
.venv/bin/python -m src.backtest.data                        # download and cache current-member inputs
.venv/bin/python -m src.backtest.run                         # point-in-time universe (default), about 2 minutes
.venv/bin/python -m src.backtest.run --universe members      # today's members, after they joined
.venv/bin/python -m src.backtest.run --universe survivors    # today's members at every date (most biased)
```

Reports go to `reports/backtest_<date>_<universe>.md`, with daily returns in a
matching `_returns.csv`. Both are git-ignored.

## Method

- **Data:**
  - Yahoo daily prices since 2006.
  - Ken French daily FF3 factors.
  - GICS sub-industries and dates added, from the current constituents CSV.
  - Gross profit and total assets, from SEC XBRL frames. SEC calls need `SEC_USER_AGENT`.
- **Point-in-time membership:** [fja05680/sp500](https://github.com/fja05680/sp500)
  (MIT license), which lists the tickers that traded on each date since 1996.
  - **Renames:** ticker changes are followed to the symbol Yahoo files the
    company under, such as FB to META. Removals because a company moved abroad
    count as exits.
  - **Former members:** their sectors come from Yahoo company info, mapped to
    GICS-style names. They get no gross profitability, because their old
    tickers may belong to other companies at the SEC now.
- **Rules copied from the live model:**
  - Signals are computed on the last session of each week and traded at the next close.
  - 10 names at 10% each.
  - Buy at rank 15 or better; sell when worse than 75.
  - At most 3 names per sector (the 35% limit).
  - 10 bps cost per unit of weight traded.
- **Eligibility, the same for every variant:**
  - an S&P 500 member on that date
  - median 63-day dollar volume of at least $50M
  - 756 sessions of history
- **Signals:** see the docstring in `src/backtest/signals.py`.
- **Evaluation:** FF3 alpha with Newey-West t-statistics, for each variant and
  for the return difference between variants.

## Results, 2011-01-03 to 2026-10-30, point-in-time universe (run 2026-12-21)

| Variant | FF3 alpha/yr | t | vs current | t |
|---|---:|---:|---:|---:|
| v0 Current score (0.70 mom 6-1, +0.15 last month, -0.15 vol) | +2.8% | 0.81 | | |
| v1 Drop last month's return | +1.8% | 0.53 | -1.0% | -0.56 |
| v2 12-1 momentum instead of 6-1 | -3.0% | -0.84 | -5.7% | -1.74 |
| v3 Residual momentum instead of raw | -0.4% | -0.17 | -3.2% | -0.98 |
| v4 Jump guard on residual momentum | -2.7% | -1.08 | -5.4% | -1.51 |
| v5 Low beta instead of low volatility | -1.2% | -0.43 | -3.9% | -1.07 |
| v6 Add gross profitability (0.50 / 0.25 / -0.25) | -2.3% | -0.82 | -5.1% | -1.21 |
| v7 At most 2 names per sub-industry (full proposal) | -2.3% | -0.84 | -5.1% | -1.25 |
| Equal-weight universe (control, no costs) | +0.1% | 0.08 | | |

What this shows:

- **No score shows reliable FF3 alpha.** The current score earned +2.8% a
  year, with t = 0.81, and beat the equal-weight universe by +2.8% (t = 0.76).
- **No change beat the current score as a 10-name portfolio.** The proposed set
  trailed it by 5.1 points a year (t = -1.25), which is within noise.
- **Holding the top tenth of stocks gives a different picture,** though nothing
  is significant there either. Each score beat the universe by +0.8% to +1.9% a
  year; the largest t-statistic was 1.02. The proposed signals separated top from
  bottom better than the current score did: gross profitability's spread was
  +6.2% a year (t = 1.66), against +0.6% (t = 0.12).

### How much of the earlier result was bias

| Universe | Current score alpha | t | vs equal-weight | t | Equal-weight alpha | t |
|---|---:|---:|---:|---:|---:|---:|
| Survivors: today's members at every date | +14.0% | 3.30 | +11.4% | 2.58 | +2.7% | 2.90 |
| Members: today's members, after joining | +5.4% | 1.57 | +3.7% | 1.03 | +1.8% | 1.79 |
| Point in time | +2.8% | 0.81 | +2.8% | 0.76 | +0.1% | 0.08 |

The equal-weight control falls to about zero alpha with point-in-time
membership. That is what an unbiased universe should show, so most of the
survivorship bias is gone.

## Coverage and limits

- **Coverage:** on an average date the index had 502 members, 116 of which have
  since left. 402 were eligible, 39 of them former members.
  - About 77 former members per date have no Yahoo prices, mostly acquired
    companies. That is roughly 15% of the index.
  - Every former member that became eligible was checked against its removal
    record: 90 of the 94 left for market-cap reasons and still trade under the
    same company.
- **Tickers reused by other companies:** these drop out on their own, because
  their Yahoo history starts after the old company left or trades far under
  $50M a day.
- **Many comparisons:** eight variants were compared, so one can reach t = 2 by
  luck. The definitions and weights were fixed before the first run.
- **Not tested:** news, macro tilts, scout, House disclosures, catalysts, the
  agent committee, ETFs, and cash timing. None of them has history.
- **Fundamentals:** XBRL frames hold the latest filed value, so restated values
  leak slightly. Gross profitability covers about 55% of eligible stocks.
- **Sectors:** 42 former members have no Yahoo sector, so the sector limit
  doesn't apply to them. Former members were about 10% of holdings.
