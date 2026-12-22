/* Fills the showcase page from /api/stats. Every string from the data is set as
   text, never as HTML. */
(function () {
  "use strict";
  const C = window.Charts;
  const { h, fmt, css } = C;
  const $ = (id) => document.getElementById(id);

  // Color follows the entity: each version keeps its slot whatever is shown.
  const SERIES = {
    v0_current: { short: "Current score", color: "--s1" },
    v7_industry_cap: { short: "Full proposal", color: "--s2" },
    v1_no_1m: { short: "Without last month", color: "--s3" },
    v2_mom_12_1: { short: "12-1 momentum", color: "--s4" },
    v3_resmom: { short: "Residual momentum", color: "--s5" },
    v4_jump_guard: { short: "Jump guard", color: "--s6" },
    v5_low_beta: { short: "Low beta", color: "--s7" },
    v6_gross_profit: { short: "Gross profitability", color: "--s8" },
    spy: { short: "SPY", color: "--spy" },
    ew_universe: { short: "Equal-weight universe", tiny: "Universe", color: "--ew" },
  };
  const VERSION_NO = { v0_current: "0", v1_no_1m: "1", v2_mom_12_1: "2", v3_resmom: "3", v4_jump_guard: "4", v5_low_beta: "5", v6_gross_profit: "6", v7_industry_cap: "7" };
  const CHIP_ORDER = ["v0_current", "spy", "ew_universe", "v1_no_1m", "v2_mom_12_1", "v3_resmom", "v4_jump_guard", "v5_low_beta", "v6_gross_profit", "v7_industry_cap"];
  const shown = new Set(["v0_current", "spy", "ew_universe"]);
  const color = (key) => css(SERIES[key] ? SERIES[key].color : "--ew");
  const NUMBER_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"];

  const SOURCE_NAMES = {
    yfinance_prices: "Yahoo Finance prices",
    fred: "FRED economic data",
    fed_rss: "Federal Reserve press releases",
    finnhub_market_news: "Finnhub market news",
    finnhub_company_news: "Finnhub company news",
    finnhub_earnings: "Finnhub earnings calendar",
    finnhub_recommendations: "Finnhub analyst trends",
    yfinance_proxies: "Yahoo factor-proxy ETFs",
    yfinance_news_fallback: "Yahoo news fallback",
    alpha_vantage: "Alpha Vantage news sentiment",
    sec_edgar: "SEC EDGAR filings",
    house_ptr: "House trade disclosures",
  };
  const NOT_SOURCES = new Set(["eligibility", "funnel", "etf_candidates", "macro", "sentiment_scoring", "scout"]);

  let stats = null;

  function get(path) {
    return path.split(".").reduce((o, k) => (o === null || o === undefined ? undefined : o[k]), stats);
  }

  function longDate(iso) {
    return new Date(iso + "T12:00:00Z").toLocaleDateString("en-US", { year: "numeric", month: "long", day: "numeric", timeZone: "UTC" });
  }

  const sentence = (t) => t.charAt(0).toUpperCase() + t.slice(1);

  function variant(key) {
    return (stats.backtest.variants || []).find((v) => v.key === key);
  }

  function seriesLabel(key) {
    const s = SERIES[key];
    if (!s) return key;
    return VERSION_NO[key] && key !== "v0_current" ? `${VERSION_NO[key]}. ${s.short}` : s.short;
  }

  // ------------------------------------------------------------ text bindings

  function bindText() {
    const bt = stats.backtest;
    const values = {
      agents_count: NUMBER_WORDS[stats.project.agents.length] || String(stats.project.agents.length),
      bt_span: bt.status === "ok" ? `${bt.start.slice(0, 4)}–${bt.end.slice(0, 4)}` : "the test period",
      "run.run_date": stats.run.status === "ok" ? longDate(stats.run.run_date) : "unavailable",
      sector_cap: stats.project.limits.max_sector_pct ? `${stats.project.limits.max_sector_pct}%` : "no limit",
      best_t: bt.status === "ok" ? Math.max(...bt.variants.filter((v) => VERSION_NO[v.key]).map((v) => v.alpha_t)).toFixed(2) : "n/a",
    };
    document.querySelectorAll("[data-bind]").forEach((el) => {
      const key = el.dataset.bind;
      const v = key in values ? values[key] : get(key);
      if (v !== undefined && v !== null) el.textContent = String(v);
    });
    $("generated").textContent = `Stats built from local files on ${new Date(stats.generated_at).toLocaleString()}.`;
  }

  // ------------------------------------------------------------ hero

  function renderChips() {
    const box = $("variant-chips");
    box.replaceChildren();
    if (stats.backtest.status !== "ok") return;
    const available = new Set(stats.backtest.variants.map((v) => v.key));
    for (const key of CHIP_ORDER.filter((k) => available.has(k))) {
      const chip = h("button", { class: "chip", type: "button", "aria-pressed": String(shown.has(key)), style: `--key:${color(key)}`, title: variant(key).label },
        h("span", { class: "key", "aria-hidden": "true" }), seriesLabel(key));
      chip.addEventListener("click", () => {
        if (shown.has(key) && shown.size > 1) shown.delete(key); else shown.add(key);
        chip.setAttribute("aria-pressed", String(shown.has(key)));
        renderGrowth();
      });
      box.appendChild(chip);
    }
  }

  function renderGrowth() {
    const bt = stats.backtest, el = $("chart-growth");
    if (bt.status !== "ok") { el.replaceChildren(h("p", { class: "empty" }, bt.message)); return; }
    const keys = CHIP_ORDER.filter((k) => shown.has(k) && bt.curves.wealth[k]);
    const series = keys.map((k) => ({ key: k, label: seriesLabel(k), short: SERIES[k].tiny || SERIES[k].short, color: color(k), values: bt.curves.wealth[k], emphasis: k === "v0_current" }));
    C.lineChart(el, {
      dates: bt.curves.dates, series, log: true, height: window.innerWidth < 600 ? 300 : 400, animate: true,
      yTick: (t) => "$" + t, tipFormat: fmt.dollars, tipDate: (d) => "Week of " + fmt.date(d),
      label: "Growth of one dollar for each version of the score, SPY, and the equal-weight universe",
    });
    C.tableView(el, [
      { label: "Line", get: (k) => variant(k).label },
      { label: "Growth of $1", get: (k) => fmt.dollars(variant(k).total_growth) },
      { label: "Per year", get: (k) => fmt.spct(variant(k).cagr) },
      { label: "Worst drawdown", get: (k) => fmt.pct(variant(k).max_dd) },
    ], keys);
  }

  function renderVerdict() {
    const bt = stats.backtest, el = $("verdict");
    if (bt.status !== "ok") { el.textContent = bt.message; return; }
    const v0 = variant("v0_current"), spy = variant("spy");
    const parts = [
      `From ${fmt.month(bt.start)} through ${fmt.date(bt.end)}, the current score compounded at `,
      h("strong", null, `${fmt.pct(v0.cagr)} a year`), ` against ${fmt.pct(spy.cagr)} for SPY, with deeper drawdowns (${fmt.pct(v0.max_dd)} at worst). `,
    ];
    if (bt.factors_available) {
      parts.push("After adjusting for market, size, and value exposure, its alpha is ",
        h("strong", null, `${fmt.spct(v0.alpha)} a year with t = ${fmt.num(v0.alpha_t)}`),
        Math.abs(v0.alpha_t) < 2 ? ", which can’t be told apart from luck." : ".");
    } else {
      parts.push("Alpha is unavailable: Ken French factors are not cached.");
    }
    el.replaceChildren(...parts);
  }

  // ------------------------------------------------------------ ledger

  function renderLedger() {
    const p = stats.project, bt = stats.backtest;
    const items = [
      [p.universe_size, "S&P 500 stocks scored each week"],
      [p.etf_candidates, "ETFs ranked on their own list"],
      [p.pipeline_runs, p.first_run ? `pipeline runs since ${fmt.month(p.first_run)}` : "pipeline runs"],
      [p.agents.length, "Claude agents on the committee"],
      [bt.status === "ok" ? bt.years : "n/a", "years in the backtest"],
      [p.tests, "offline tests"],
      [p.source_lines >= 1000 ? (p.source_lines / 1000).toFixed(1) + "K" : p.source_lines, "lines of Python"],
    ];
    $("ledger").replaceChildren(...items.map(([v, label]) => h("div", null, h("dt", null, label), h("dd", null, String(v)))));
  }

  // ------------------------------------------------------------ pipeline funnel

  function renderFunnel() {
    const run = stats.run, el = $("funnel");
    if (run.status !== "ok") { el.replaceChildren(h("li", { class: "empty" }, run.message)); return; }
    const r = stats.project.rules, lim = stats.project.limits;
    const count = Object.fromEntries(run.funnel.map((f) => [f.step, f.count]));
    const total = count.universe || 1;
    const steps = [
      ["universe", "Start from the index", `${count.universe} stocks in the S&P 500 snapshot${run.etfs_ranked ? `, plus ${run.etfs_ranked} ETFs ranked on a separate list` : ""}.`],
      ["eligible", "Pass the filters", `Price of at least $${r.min_price}, median dollar volume of at least $${r.min_dollar_volume / 1e6}M over 63 sessions, and ${r.min_sessions} sessions of history.`],
      ["researched", "Get researched", `The top ${r.funnel_deep_n} by score, plus anything held, get news sentiment, earnings dates, analyst trends, SEC 8-K filings, and House trade disclosures.`],
      ["committee", "Reach the committee", `The top ${r.prompt_top_candidates} after vetoes, the best name from each missing sector, and the top ETFs get a firm report and an analyst memo.`],
      ["allocated", "Become the portfolio", `The portfolio manager’s weights: ${count.allocated} positions${run.cash_pct !== null ? ` and ${run.cash_pct}% cash` : ""}.`],
    ];
    const ramp = ["--ramp-1", "--ramp-2", "--ramp-3", "--ramp-4", "--ramp-5"];
    const items = steps.map(([key, title, desc], i) => {
      const n = count[key];
      return h("li", null,
        h("div", null, h("h3", null, title), h("p", null, desc)),
        h("div", { class: "count" }, n === null || n === undefined ? "n/a" : String(n)),
        h("div", { class: "bar", "aria-hidden": "true" }, n ? h("span", { style: `width:${(100 * n / total).toFixed(2)}%;--fill:${css(ramp[i])}` }) : null));
    });
    const ok = run.validated;
    items.push(h("li", null,
      h("div", null, h("h3", null, "Pass the validator"),
        h("p", null, `Python checks product rules, the ${lim.max_sector_pct}% sector limit, the ${lim.min_cash_pct}% cash floor, and the committee’s bounds, then writes a trade list to place by hand.`)),
      h("div", { class: "count" }),
      h("div", null, h("span", { class: `status ${ok ? "good" : "warn"}` }, h("span", { class: "icon", "aria-hidden": "true" }, ok ? "✓" : "!"), ok ? "Passed" : "Not validated yet"))));
    el.replaceChildren(...items);
  }

  // ------------------------------------------------------------ score breakdown

  const TERMS = [
    { key: "momentum", label: "Momentum", color: "--s1" },
    { key: "last_month", label: "Last month", color: "--s2" },
    { key: "volatility", label: "Volatility", color: "--s3" },
    { key: "overlays", label: "Overlays", color: "--s4" },
  ];
  const OVERLAY_NAMES = { sector: "Sector tilt", sentiment: "News sentiment", scout: "Scout", politician: "House trades" };

  function renderScore() {
    const run = stats.run, el = $("chart-score");
    $("score-legend").replaceChildren(...TERMS.map((t) => h("span", null, h("i", { style: `--key:${css(t.color)}` }), t.label)),
      h("span", null, h("i", { class: "line", style: `--key:${css("--ink")};width:3px;height:14px` }), "Total score"));
    if (run.status !== "ok" || !run.candidates.length) { el.replaceChildren(h("p", { class: "empty" }, run.message || "No scores in the latest run.")); return; }
    const segments = TERMS.map((t) => ({ key: t.key, label: t.label, color: css(t.color) }));
    const rows = run.candidates.map((c) => ({
      label: c.ticker, sub: c.sector, total: c.final_score,
      parts: TERMS.map((t) => ({ key: t.key, value: c[t.key] })),
      tip: {
        title: `${c.rank}. ${c.ticker}, ${c.sector}`,
        rows: [
          ...segments.map((s) => ({ color: s.color, label: s.label, value: fmt.snum(c[s.key]) })),
          { rule: true },
          { label: "Total score", value: fmt.num(c.final_score) },
        ],
        note: [
          `6-month momentum ${fmt.spct(c.raw.momentum_6_1)}, last month ${fmt.spct(c.raw.return_1m)}, volatility ${fmt.pct(c.raw.volatility)}`,
          "Overlays: " + Object.entries(c.overlay_parts).map(([k, v]) => `${OVERLAY_NAMES[k] || k} ${fmt.snum(v)}`).join(", "),
        ],
      },
    }));
    C.divergingBars(el, { rows, segments, xTick: (t) => fmt.num(t, 1), totalFormat: (v) => fmt.num(v), label: "Score breakdown for the top 15 stocks" });
    C.tableView(el, [
      { label: "Stock", get: (c) => `${c.rank}. ${c.ticker} (${c.sector})` },
      ...TERMS.map((t) => ({ label: t.label, get: (c) => fmt.snum(c[t.key]) })),
      { label: "Total", get: (c) => fmt.num(c.final_score) },
      { label: "6-1 momentum", get: (c) => fmt.spct(c.raw.momentum_6_1) },
      { label: "Volatility", get: (c) => fmt.pct(c.raw.volatility) },
    ], run.candidates);
  }

  // ------------------------------------------------------------ committee

  function reasonBlock(text) {
    const p = h("p", { class: "clamp" }, text);
    const toggle = h("button", { type: "button", class: "chip", style: "padding:2px 10px;font-size:13px;margin-top:4px" }, "Full reason");
    toggle.addEventListener("click", () => {
      const open = p.classList.toggle("open");
      toggle.textContent = open ? "Less" : "Full reason";
    });
    return [p, text.length > 180 ? toggle : null];
  }

  function renderCommittee() {
    const run = stats.run, el = $("committee-week");
    const c = run.status === "ok" ? run.committee : null;
    if (!c) { el.replaceChildren(h("p", { class: "muted" }, "No committee ran in the latest run. Type /weekly-picks in Claude Code to run it.")); return; }
    const parts = [];
    const call = c.captains_call;
    if (call && call.type && call.type !== "none") {
      const headline = call.type === "swap" ? `${call.out} out, ${call.in} in` : call.type === "reweight" ? `${call.ticker} ${fmt.snum(call.delta_pct, 0)} points` : `Keep ${call.ticker}`;
      parts.push(h("h4", null, "Captain’s call"), h("div", { class: "swap" }, headline), ...reasonBlock(call.reason || ""));
    }
    if (c.vetoes.length) {
      parts.push(h("h4", null, `Risk manager vetoes (${c.vetoes.length})`),
        h("ul", null, c.vetoes.map((v) => h("li", null, h("b", null, v.ticker), ...reasonBlock(v.reason)))));
    }
    const haircuts = Object.keys(c.haircuts || {});
    if (haircuts.length) parts.push(h("h4", null, "Weight cuts"), h("p", null, haircuts.join(", ")));
    parts.push(h("h4", null, "Memos"), h("p", { class: "muted" },
      `${c.memos_ok} of ${c.memos_total} memos passed their schema checks and were used. ${c.researched.length} names got an analyst memo.`));
    el.replaceChildren(...parts);
  }

  function renderAllocation() {
    const run = stats.run, el = $("chart-alloc"), sectorsEl = $("chart-sectors");
    if (run.status !== "ok" || !run.allocation.length) {
      const msg = run.status === "ok" ? "This run has no validated allocation yet." : run.message;
      el.replaceChildren(h("p", { class: "empty" }, msg)); sectorsEl.replaceChildren();
      return;
    }
    const alloc = [...run.allocation].sort((a, b) => (a.kind === "cash") - (b.kind === "cash") || b.weight - a.weight || a.symbol.localeCompare(b.symbol));
    $("alloc-sub").textContent = `Whole-percent weights that passed the validator: ${alloc.filter((a) => a.kind !== "cash").length} positions and ${run.cash_pct ?? 0}% cash.`;
    C.barList(el, {
      color: css("--s1"), format: (v) => v + "%", label: "Final allocation by symbol",
      rows: alloc.map((a) => ({
        label: a.symbol, sub: a.kind === "etf" ? "ETF" : a.kind === "cash" ? "" : a.sector, value: a.weight,
        color: a.kind === "cash" ? css("--ew") : undefined,
        tip: { title: a.symbol, rows: [{ label: a.kind === "cash" ? "Cash" : a.sector, value: a.weight + "%" }], note: a.kind === "etf" ? "ETF" : undefined },
      })),
    });
    C.tableView(el, [{ label: "Symbol", get: (a) => a.symbol }, { label: "Sector", get: (a) => a.sector }, { label: "Weight", get: (a) => a.weight + "%" }], alloc);

    const bySector = {};
    for (const a of run.allocation) if (a.kind !== "cash") bySector[a.sector] = (bySector[a.sector] || 0) + a.weight;
    const rows = Object.entries(bySector).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
    const cap = stats.project.limits.max_sector_pct;
    C.barList(sectorsEl, {
      color: css("--s1"), format: (v) => v + "%", labelWidth: 200, max: cap || 0, label: "Allocation by sector",
      refLine: cap ? { value: cap, label: `${cap}% limit` } : null,
      rows: rows.map(([s, w]) => ({
        label: s === "Multi-sector" ? "Multi-sector" : s, sub: s === "Multi-sector" ? "exempt" : "", value: w,
        tip: { title: s, rows: [{ label: "Weight", value: w + "%" }], note: run.allocation.filter((a) => a.sector === s).map((a) => a.symbol).join(", ") },
      })),
    });
    C.tableView(sectorsEl, [{ label: "Sector", get: (r) => r[0] }, { label: "Weight", get: (r) => r[1] + "%" }], rows);
  }

  function renderMacro() {
    const el = $("macro"), m = stats.run.status === "ok" ? stats.run.macro : null;
    if (!m || m.status === "unavailable") {
      el.replaceChildren(h("div", null, h("h3", null, "Macro regime"), h("p", { class: "muted" }, m ? m.message : "Macro data unavailable for this run.")));
      return;
    }
    const ind = m.indicators || {};
    const show = [["treasury_10y", "10-year Treasury", (v) => v.toFixed(2) + "%"], ["curve_10y_2y", "10-year minus 2-year", (v) => fmt.snum(v) + " pts"],
      ["cpi_yoy", "CPI inflation, year over year", (v) => v.toFixed(1) + "%"], ["unemployment", "Unemployment", (v) => v.toFixed(1) + "%"],
      ["high_yield_spread", "High-yield spread", (v) => v.toFixed(2) + " pts"], ["vix", "VIX", (v) => v.toFixed(1)]];
    const facts = [];
    for (const [k, name, f] of show) if (ind[k] && ind[k].value !== null) facts.push(h("dt", null, name), h("dd", null, f(ind[k].value)));
    if (m.spy_vs_200dma !== null && m.spy_vs_200dma !== undefined) facts.push(h("dt", null, "SPY vs its 200-day average"), h("dd", null, fmt.spct(m.spy_vs_200dma)));
    const left = h("div", null,
      h("h3", { class: "chart-title" }, "Macro regime this week"),
      h("div", { class: "regime" }, sentence(m.regime.replace(/_/g, " "))),
      h("p", { class: "chart-sub" }, `Regime score ${fmt.snum(m.score, 0)} (risk-on at +2 or more, risk-off at −2 or less). Target cash ${m.cash_target_pct}%.`),
      h("dl", null, facts));
    const dims = Object.entries(m.dimensions || {});
    const list = h("ul", { class: "dims" }, dims.map(([name, d]) => {
      const w = 100, mid = w / 2, s = Math.max(-2, Math.min(2, d.score));
      const box = C.svg("svg", { width: w, height: 16, viewBox: `0 0 ${w} 16`, "aria-hidden": "true" });
      C.svg("line", { x1: mid, x2: mid, y1: 0, y2: 16, stroke: css("--axis") }, box);
      if (s !== 0) {
        const len = (Math.abs(s) / 2) * (mid - 2), x0 = s > 0 ? mid + 1 : mid - 1 - len;
        C.svg("rect", { x: x0, y: 4, width: len, height: 8, rx: 2, fill: css(s > 0 ? "--s1" : "--s8") }, box);
      }
      return h("li", null, h("span", { class: "name" }, sentence(name.replace(/_/g, " "))),
        h("span", { style: "display:flex;align-items:center;gap:8px" }, box, h("b", null, fmt.snum(d.score, 0))),
        h("span", { class: "why" }, sentence(d.reason || "")));
    }));
    el.replaceChildren(left, h("div", null,
      h("h3", { class: "chart-title" }, "What set it"),
      h("p", { class: "chart-sub" }, "Four rules-based readings from FRED and market data, each scored −1, 0, or +1. Blue raises the score; red lowers it."),
      list));
  }

  // ------------------------------------------------------------ backtest

  function renderAlpha() {
    const bt = stats.backtest, el = $("chart-alpha");
    if (bt.status !== "ok" || !bt.factors_available) { el.replaceChildren(h("p", { class: "empty" }, bt.message || "Ken French factors are not cached, so alpha is unavailable.")); return; }
    const order = ["v0_current", "v1_no_1m", "v2_mom_12_1", "v3_resmom", "v4_jump_guard", "v5_low_beta", "v6_gross_profit", "v7_industry_cap", "ew_universe", "spy"];
    const rows = order.map(variant).filter(Boolean).map((v) => {
      const se = v.alpha_se, emph = v.key === "v0_current";
      const c = emph ? css("--s1") : VERSION_NO[v.key] ? css("--spy") : css("--ew");
      return {
        label: seriesLabel(v.key), short: SERIES[v.key].tiny || SERIES[v.key].short, emphasis: emph, shortValue: fmt.spct(v.alpha),
        points: [{ value: v.alpha, lo: se !== null ? v.alpha - 1.96 * se : null, hi: se !== null ? v.alpha + 1.96 * se : null, color: c }],
        valueText: `${fmt.spct(v.alpha)} (t ${fmt.num(v.alpha_t)})`,
        tip: {
          title: v.label,
          rows: [
            { color: c, label: "FF3 alpha per year", value: fmt.spct(v.alpha) },
            { label: "95% interval", value: se !== null ? `${fmt.spct(v.alpha - 1.96 * se)} to ${fmt.spct(v.alpha + 1.96 * se)}` : "n/a" },
            { label: "t-statistic", value: fmt.num(v.alpha_t) },
            ...(v.vs_current !== undefined && v.vs_current !== null ? [{ label: "vs current score", value: `${fmt.spct(v.vs_current)} (t ${fmt.num(v.vs_current_t)})` }] : []),
            { label: "Market beta", value: fmt.num(v.mkt) },
          ],
        },
      };
    });
    C.dotWhisker(el, { rows, xTick: (t) => fmt.spct(t, 0), zeroLabel: "No alpha", label: "FF3 alpha by version with 95% intervals" });
    C.tableView(el, [
      { label: "Version", get: (r) => r.tip.title },
      { label: "Alpha per year", get: (r) => r.tip.rows[0].value },
      { label: "95% interval", get: (r) => r.tip.rows[1].value },
      { label: "t", get: (r) => r.tip.rows[2].value },
    ], rows);
  }

  function renderBias() {
    const bt = stats.backtest, el = $("chart-bias");
    const rows = bt.status === "ok" ? bt.bias : [];
    $("bias-legend").replaceChildren(
      h("span", null, h("i", { class: "dot", style: `--key:${css("--s1")}` }), "Current score"),
      h("span", null, h("i", { class: "dot", style: `--key:${css("--spy")}` }), "Equal-weight universe"));
    if (!rows.length) { el.replaceChildren(h("p", { class: "empty" }, "Needs backtest returns for more than one universe and cached factors.")); return; }
    const ci = (a, se) => (se === null || se === undefined ? [null, null] : [a - 1.96 * se, a + 1.96 * se]);
    const data = rows.map((r) => {
      const [clo, chi] = ci(r.current_alpha, r.current_se), [elo, ehi] = ci(r.ew_alpha, r.ew_se);
      return {
        label: r.label, short: { survivors: "Survivors", members: "Members", pit: "Point in time" }[r.universe], emphasis: r.universe === "pit", shortValue: fmt.spct(r.current_alpha),
        points: [{ value: r.current_alpha, lo: clo, hi: chi, color: css("--s1") }, { value: r.ew_alpha, lo: elo, hi: ehi, color: css("--spy") }],
        valueText: `${fmt.spct(r.current_alpha)} (t ${fmt.num(r.current_t)})`,
        tip: {
          title: r.label,
          rows: [
            { color: css("--s1"), label: "Current score alpha", value: `${fmt.spct(r.current_alpha)} (t ${fmt.num(r.current_t)})` },
            { color: css("--spy"), label: "Equal-weight alpha", value: `${fmt.spct(r.ew_alpha)} (t ${fmt.num(r.ew_t)})` },
            { label: "Score minus universe", value: `${fmt.spct(r.spread)} (t ${fmt.num(r.spread_t)})` },
          ],
        },
      };
    });
    C.dotWhisker(el, { rows: data, rowHeight: 52, xTick: (t) => fmt.spct(t, 0), zeroLabel: "No alpha", label: "Alpha by universe for the current score and the equal-weight universe" });
    C.tableView(el, [
      { label: "Universe", get: (r) => r.label },
      { label: "Current score alpha", get: (r) => `${fmt.spct(r.current_alpha)} (t ${fmt.num(r.current_t)})` },
      { label: "Equal-weight alpha", get: (r) => `${fmt.spct(r.ew_alpha)} (t ${fmt.num(r.ew_t)})` },
      { label: "Score minus universe", get: (r) => `${fmt.spct(r.spread)} (t ${fmt.num(r.spread_t)})` },
    ], rows);
  }

  function renderDrawdown() {
    const bt = stats.backtest, el = $("chart-drawdown");
    if (bt.status !== "ok") { el.replaceChildren(h("p", { class: "empty" }, bt.message)); return; }
    const keys = ["spy", "v0_current"];
    C.lineChart(el, {
      dates: bt.curves.dates, height: 280, endLabels: false, area: true, annotateMin: ["v0_current"],
      series: keys.map((k) => ({ key: k, label: SERIES[k].short, color: color(k), values: bt.curves.drawdown[k], emphasis: k === "v0_current", area: k === "v0_current" })),
      yTick: (t) => fmt.pct(t, 0), tipFormat: (v) => fmt.pct(v), tipDate: (d) => "Week of " + fmt.date(d),
      label: "Drawdown of the current score and SPY",
    });
    el.prepend(h("div", { class: "legend" }, keys.map((k) => h("span", null, h("i", { class: "line", style: `--key:${color(k)}` }), SERIES[k].short))));
    C.tableView(el, [{ label: "Line", get: (k) => variant(k).label }, { label: "Worst drawdown", get: (k) => fmt.pct(variant(k).max_dd) }], keys);
  }

  function renderRolling() {
    const bt = stats.backtest, el = $("chart-rolling");
    const r = bt.status === "ok" ? bt.rolling_alpha : {};
    const keys = ["v0_current", "ew_universe"].filter((k) => r[k] && r[k].dates.length);
    if (!keys.length) { el.replaceChildren(h("p", { class: "empty" }, "Needs cached Ken French factors and at least three years of returns.")); return; }
    const dates = r[keys[0]].dates;
    C.lineChart(el, {
      dates, height: 280, refLines: [{ value: 0, label: "No alpha" }],
      series: keys.map((k) => ({ key: k, label: SERIES[k].short, short: k === "ew_universe" ? "Universe" : "Score", color: color(k), values: r[k].values, emphasis: k === "v0_current" })),
      yTick: (t) => fmt.spct(t, 0), tipFormat: (v) => fmt.spct(v), tipDate: (d) => "3 years to " + fmt.month(d),
      label: "Trailing three-year FF3 alpha",
    });
    C.tableView(el, [{ label: "Window ending", get: (i) => fmt.month(dates[i]) }, ...keys.map((k) => ({ label: SERIES[k].short, get: (i) => fmt.spct(r[k].values[i]) }))],
      dates.map((_, i) => i).filter((i) => i % 12 === 11 || i === dates.length - 1));
  }

  function renderCalendar() {
    const bt = stats.backtest, el = $("chart-calendar");
    if (bt.status !== "ok") { el.replaceChildren(h("p", { class: "empty" }, bt.message)); return; }
    const cal = bt.calendar, keys = ["v0_current", "spy"];
    $("calendar-legend").replaceChildren(...keys.map((k) => h("span", null, h("i", { style: `--key:${color(k)}` }), SERIES[k].short)));
    if (cal.partial_last_year) $("calendar-sub").textContent = `After costs. ${cal.years[cal.years.length - 1]} runs through ${fmt.date(cal.last_date)}.`;
    const series = keys.map((k) => ({ key: k, label: SERIES[k].short, color: color(k), values: cal.series[k] }));
    C.columnChart(el, {
      categories: cal.years, series, height: 300, yTick: (t) => fmt.pct(t, 0), tipFormat: (v) => fmt.spct(v),
      catLabel: (y, i) => (cal.partial_last_year && i === cal.years.length - 1 ? `${y}, through ${fmt.date(cal.last_date)}` : String(y)),
      label: "Calendar-year returns of the current score and SPY",
    });
    C.tableView(el, [{ label: "Year", get: (i) => String(cal.years[i]) }, ...series.map((s) => ({ label: s.label, get: (i) => fmt.spct(s.values[i]) }))], cal.years.map((_, i) => i));
  }

  function renderVariantTable() {
    const bt = stats.backtest, el = $("variant-table");
    if (bt.status !== "ok") { el.replaceChildren(h("p", { class: "empty" }, bt.message)); return; }
    const cols = [
      ["Version", (v) => h("span", null, h("span", { class: "v-name" }, seriesLabel(v.key)), h("span", { class: "v-desc" }, v.label))],
      ["Per year", (v) => fmt.spct(v.cagr)], ["Volatility", (v) => fmt.pct(v.vol)], ["Sharpe", (v) => fmt.num(v.sharpe)],
      ["Worst drawdown", (v) => fmt.pct(v.max_dd)], ["FF3 alpha", (v) => fmt.spct(v.alpha)], ["t", (v) => fmt.num(v.alpha_t)],
      ["vs current", (v) => (v.vs_current === undefined || v.vs_current === null ? "" : fmt.spct(v.vs_current))],
      ["t", (v) => (v.vs_current_t === undefined || v.vs_current_t === null ? "" : fmt.num(v.vs_current_t))],
      ["Market", (v) => fmt.num(v.mkt)], ["Size", (v) => fmt.snum(v.smb)], ["Value", (v) => fmt.snum(v.hml)],
    ];
    const table = h("table", null,
      h("thead", null, h("tr", null, cols.map(([l]) => h("th", { scope: "col" }, l)))),
      h("tbody", null, bt.variants.map((v) => h("tr", { class: v.key === "v0_current" ? "emph" : null }, cols.map(([, f]) => h("td", null, f(v)))))));
    el.replaceChildren(table, h("p", { class: "chart-sub", style: "margin-top:10px" },
      `Daily returns after 10 bps trading costs, ${fmt.date(bt.start)} to ${fmt.date(bt.end)}. Market, size, and value are the Fama–French factor loadings. The equal-weight universe holds every eligible stock and pays no costs. Backtest run on ${fmt.date(bt.run_date)}.`));
  }

  // ------------------------------------------------------------ limits, timeline, sources

  function renderLimits() {
    const tr = stats.run.status === "ok" ? stats.run.track_record : null, li = $("track-record");
    if (!tr) { li.replaceChildren(h("b", null, "The live track record is not available."), "Log account values with src.cli log-value to start one."); return; }
    if (tr.status === "ok") { li.replaceChildren(h("b", null, "The live track record is short."), `Confidence: ${tr.confidence}. ${tr.observations} observations so far.`); return; }
    li.replaceChildren(h("b", null, "The live track record is too short."), `Realized alpha needs at least 60 daily observations of the account value; there are ${tr.observations ?? 0} so far.`);
  }

  function renderTimeline() {
    const items = stats.changelog || [];
    $("timeline").replaceChildren(...items.map((e) => h("li", null,
      h("time", { datetime: e.date }, fmt.date(e.date)), h("h3", null, e.title),
      e.why ? h("p", null, sentence(e.why)) : null)));
  }

  function renderSources() {
    const src = stats.run.status === "ok" ? stats.run.sources : {};
    const rows = Object.entries(src).filter(([k]) => !NOT_SOURCES.has(k)).map(([k, v]) => {
      const s = String(v);
      const kind = /^unavailable|^failed|error/i.test(s) ? "crit" : /^ok|^cached|^used/i.test(s) ? "good" : "warn";
      return { name: SOURCE_NAMES[k] || k.replace(/_/g, " "), detail: s, kind };
    });
    const bt = stats.backtest;
    if (bt.status === "ok") rows.push({ name: "Ken French factors", detail: bt.factors_available ? `cached, through ${bt.factors_through}` : "unavailable: not cached", kind: bt.factors_available ? "good" : "crit" });
    const icon = { good: "✓", warn: "!", crit: "✕" };
    const label = { good: "Available", warn: "Check", crit: "Unavailable" };
    $("sources").replaceChildren(...rows.map((r) => h("li", { class: r.kind },
      h("span", { class: "icon", role: "img", "aria-label": label[r.kind] }, icon[r.kind]),
      h("span", null, h("span", { class: "name" }, r.name), h("span", { class: "detail" }, r.detail)))));
  }

  // ------------------------------------------------------------ boot

  function renderCharts() {
    C.hideTip();
    renderChips(); renderGrowth(); renderFunnel(); renderScore(); renderAllocation(); renderMacro();
    renderAlpha(); renderBias(); renderDrawdown(); renderRolling(); renderCalendar();
  }

  function debounce(fn, ms) {
    let t;
    return () => { clearTimeout(t); t = setTimeout(fn, ms); };
  }

  async function boot() {
    try {
      const res = await fetch("/api/stats");
      const body = await res.json();
      if (!res.ok) throw new Error(body.error || res.statusText);
      stats = body;
    } catch (err) {
      const box = $("load-error");
      box.replaceChildren(h("b", null, "Stats could not be loaded. "),
        `${err.message}. Start the server with .venv/bin/python -m src.showcase and reload this page.`);
      box.hidden = false;
      return;
    }
    bindText(); renderVerdict(); renderLedger(); renderCommittee(); renderVariantTable();
    renderLimits(); renderTimeline(); renderSources(); renderCharts();
    let lastWidth = window.innerWidth;
    window.addEventListener("resize", debounce(() => { if (window.innerWidth !== lastWidth) { lastWidth = window.innerWidth; renderCharts(); } }, 150));
    window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { renderLedger(); renderCharts(); });
  }

  boot();
})();
