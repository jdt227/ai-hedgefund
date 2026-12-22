/* Small SVG chart helpers for the showcase page. No dependencies.
   Marks follow the dataviz spec: 2px lines, bars at most 24px with a 4px rounded
   data end, 2px surface gaps, hairline grids, dashed reference lines, a hover
   tooltip on every chart, and a data table under each one. Data strings are
   always set as text, never as HTML. */
(function () {
  "use strict";
  const NS = "http://www.w3.org/2000/svg";
  const MINUS = "\u2212";

  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const reduceMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function svg(tag, attrs, parent) {
    const el = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v);
    if (parent) parent.appendChild(el);
    return el;
  }

  function h(tag, attrs, ...children) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "style") el.style.cssText = v;
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? "" : v);
    }
    for (const child of children.flat()) {
      if (child === undefined || child === null || child === false) continue;
      el.appendChild(typeof child === "string" || typeof child === "number" ? document.createTextNode(String(child)) : child);
    }
    return el;
  }

  function text(parent, x, y, content, attrs) {
    const el = svg("text", Object.assign({ x, y, fill: css("--ink-2"), "font-size": 12 }, attrs || {}), parent);
    el.textContent = content;
    return el;
  }

  // ------------------------------------------------------------ formats

  const signed = (x, digits, suffix) => {
    if (x === null || x === undefined || Number.isNaN(x)) return "n/a";
    const s = Math.abs(x).toFixed(digits) + (suffix || "");
    if (Number(Math.abs(x).toFixed(digits)) === 0) return s;
    return (x > 0 ? "+" : MINUS) + s;
  };
  const fmt = {
    pct: (x, d = 1) => (x === null || x === undefined ? "n/a" : (x < 0 ? MINUS : "") + Math.abs(x * 100).toFixed(d) + "%"),
    spct: (x, d = 1) => (x === null || x === undefined ? "n/a" : signed(x * 100, d, "%")),
    num: (x, d = 2) => (x === null || x === undefined ? "n/a" : (x < 0 ? MINUS : "") + Math.abs(x).toFixed(d)),
    snum: (x, d = 2) => signed(x, d, ""),
    dollars: (x) => "$" + (x >= 100 ? x.toFixed(0) : x.toFixed(2)),
    date: (iso) => new Date(iso + "T12:00:00Z").toLocaleDateString("en-US", { year: "numeric", month: "short", day: "numeric", timeZone: "UTC" }),
    month: (iso) => new Date(iso + "T12:00:00Z").toLocaleDateString("en-US", { year: "numeric", month: "short", timeZone: "UTC" }),
  };

  // ------------------------------------------------------------ scales and ticks

  function linear(d0, d1, r0, r1) {
    const k = (r1 - r0) / (d1 - d0 || 1);
    const f = (v) => r0 + (v - d0) * k;
    f.invert = (p) => d0 + (p - r0) / k;
    return f;
  }

  function niceStep(span, count) {
    const raw = span / Math.max(count, 1);
    const mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const norm = raw / mag;
    return (norm >= 5 ? 10 : norm >= 2 ? 5 : norm >= 1 ? 2 : 1) * mag;
  }

  function niceTicks(min, max, count, tight) {
    // Snapped: the domain runs from tick to tick. Tight: the domain hugs the data (3% pad).
    const step = niceStep(max - min, count);
    if (!tight) {
      const lo = Math.floor(min / step + 1e-9) * step, hi = Math.ceil(max / step - 1e-9) * step;
      const ticks = [];
      for (let v = lo; v <= hi + step * 1e-9; v += step) ticks.push(Math.round(v / step) * step);
      return { ticks, lo, hi };
    }
    const pad = (max - min) * 0.03;
    const ticks = [];
    for (let v = Math.ceil(min / step - 1e-9) * step; v <= max + step * 1e-9; v += step) ticks.push(Math.round(v / step) * step);
    return { ticks, lo: min - pad, hi: max + pad };
  }

  function roundedBar(x0, x1, y, hgt, end) {
    // Horizontal bar from x0 to x1; `end` is "right", "left" or "none" (the rounded data end).
    const left = Math.min(x0, x1), right = Math.max(x0, x1), w = right - left;
    const r = Math.min(4, w / 2, hgt / 2);
    if (end === "right") return `M${left},${y}H${right - r}Q${right},${y} ${right},${y + r}V${y + hgt - r}Q${right},${y + hgt} ${right - r},${y + hgt}H${left}Z`;
    if (end === "left") return `M${right},${y}H${left + r}Q${left},${y} ${left},${y + r}V${y + hgt - r}Q${left},${y + hgt} ${left + r},${y + hgt}H${right}Z`;
    return `M${left},${y}H${right}V${y + hgt}H${left}Z`;
  }

  function roundedColumn(x, w, y0, y1) {
    // Vertical bar from baseline y0 to value y1, rounded at the value end.
    const top = Math.min(y0, y1), bottom = Math.max(y0, y1), hgt = bottom - top;
    const r = Math.min(4, w / 2, hgt / 2);
    if (y1 <= y0) return `M${x},${bottom}V${top + r}Q${x},${top} ${x + r},${top}H${x + w - r}Q${x + w},${top} ${x + w},${top + r}V${bottom}Z`;
    return `M${x},${top}V${bottom - r}Q${x},${bottom} ${x + r},${bottom}H${x + w - r}Q${x + w},${bottom} ${x + w},${bottom - r}V${top}Z`;
  }

  // ------------------------------------------------------------ tooltip

  const tip = () => document.getElementById("tooltip");

  function tipContent({ title, rows, note, extra }) {
    const box = h("div", null);
    if (title) box.appendChild(h("div", { class: "tt-title" }, title));
    for (const row of rows || []) {
      if (row.rule) { box.appendChild(h("div", { class: "tt-rule" })); continue; }
      box.appendChild(h("div", { class: "tt-row" },
        h("i", { style: row.color ? `--key:${row.color}` : "visibility:hidden" }),
        h("span", null, row.label), h("b", null, row.value)));
    }
    for (const line of [].concat(note || [])) box.appendChild(h("div", { class: "tt-note" }, line));
    if (extra) box.appendChild(extra);
    return box;
  }

  function showTip(event, content) {
    const el = tip();
    el.replaceChildren(content);
    el.hidden = false;
    const pad = 14, w = el.offsetWidth, hgt = el.offsetHeight;
    let x = event.clientX + pad, y = event.clientY + pad;
    if (x + w > window.innerWidth - 8) x = event.clientX - w - pad;
    if (y + hgt > window.innerHeight - 8) y = event.clientY - hgt - pad;
    el.style.left = Math.max(8, x) + "px";
    el.style.top = Math.max(8, y) + "px";
  }

  function hideTip() { tip().hidden = true; }

  // ------------------------------------------------------------ table view

  function tableView(container, columns, rows, summary) {
    const wasOpen = container.dataset.tableOpen === "1";
    const details = h("details", { class: "table-view", open: wasOpen || undefined },
      h("summary", null, summary || "Show data table"));
    details.addEventListener("toggle", () => { container.dataset.tableOpen = details.open ? "1" : "0"; });
    const table = h("table", null,
      h("thead", null, h("tr", null, columns.map((c) => h("th", { scope: "col" }, c.label)))),
      h("tbody", null, rows.map((r) => h("tr", null, columns.map((c) => h("td", null, c.get(r)))))));
    details.appendChild(h("div", { class: "table-wrap" }, table));
    container.appendChild(details);
  }

  function setup(container, height, label) {
    container.replaceChildren();
    const width = Math.max(280, container.clientWidth);
    const root = svg("svg", { width, height, viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": label || "" }, container);
    return { root, width };
  }

  // ------------------------------------------------------------ line chart

  function lineChart(container, o) {
    const height = o.height || 360;
    const { root, width } = setup(container, height, o.label);
    const narrow = width < 560;
    const m = { t: 14, r: o.endLabels === false ? 16 : (narrow ? 104 : 180), b: 28, l: 52 };
    const times = o.dates.map((d) => Date.parse(d + "T00:00:00Z"));
    const x = linear(times[0], times[times.length - 1], m.l, width - m.r);
    const values = o.series.flatMap((s) => s.values.filter((v) => v !== null && v !== undefined));
    if (!values.length) { container.appendChild(h("p", { class: "empty" }, "No data to plot.")); return; }
    let lo = Math.min(...values, ...(o.refLines || []).map((r) => r.value));
    let hi = Math.max(...values, ...(o.refLines || []).map((r) => r.value));
    const tf = o.log ? Math.log10 : (v) => v;
    let ticks;
    if (o.log) {
      const cands = [0.25, 0.5, 1, 2, 3, 5, 10, 20, 30, 50, 100, 200];
      lo = Math.min(lo, 1) * 0.92; hi *= 1.08;
      ticks = cands.filter((v) => v >= lo && v <= hi);
    } else {
      const n = niceTicks(lo, hi, Math.max(3, Math.round((height - m.t - m.b) / 60)));
      lo = n.lo; hi = n.hi; ticks = n.ticks;
    }
    const y = linear(tf(lo), tf(hi), height - m.b, m.t);
    const Y = (v) => y(tf(v));

    // grid and axes
    const grid = svg("g", null, root);
    for (const t of ticks) {
      svg("line", { x1: m.l, x2: width - m.r, y1: Y(t), y2: Y(t), stroke: Math.abs(t) < 1e-12 && !o.log ? css("--axis") : css("--grid"), "stroke-width": 1, "shape-rendering": "crispEdges" }, grid);
      text(grid, m.l - 8, Y(t) + 4, o.yTick ? o.yTick(t) : String(t), { "text-anchor": "end", "font-variant-numeric": "tabular-nums" });
    }
    const y0 = new Date(times[0]).getUTCFullYear(), y1 = new Date(times[times.length - 1]).getUTCFullYear();
    const pxPerYear = (width - m.l - m.r) / Math.max(1, (times[times.length - 1] - times[0]) / 3.156e10);
    const stepYears = Math.max(1, Math.ceil(46 / pxPerYear));
    for (let yr = y0 + 1; yr <= y1; yr++) {
      if ((yr - y0 - 1) % stepYears) continue;
      const tx = x(Date.UTC(yr, 0, 1));
      if (tx < m.l || tx > width - m.r) continue;
      text(grid, tx, height - 8, stepYears > 1 || narrow ? "’" + String(yr).slice(2) : String(yr), { "text-anchor": "middle" });
    }

    // reference lines: dashed, secondary ink, name and number at the end
    for (const ref of o.refLines || []) {
      svg("line", { x1: m.l, x2: width - m.r, y1: Y(ref.value), y2: Y(ref.value), stroke: css("--ink-2"), "stroke-width": 1.5, "stroke-dasharray": "6 4" }, root);
      if (o.endLabels === false) text(root, width - m.r + 8, Y(ref.value) + 4, ref.label, { "font-size": 12 });
    }

    // series
    const pathFor = (vals) => {
      let d = "", pen = false;
      vals.forEach((v, i) => {
        if (v === null || v === undefined) { pen = false; return; }
        d += (pen ? "L" : "M") + x(times[i]).toFixed(1) + "," + Y(v).toFixed(1);
        pen = true;
      });
      return d;
    };
    const lines = svg("g", { fill: "none", "stroke-linejoin": "round", "stroke-linecap": "round" }, root);
    const drawOrder = [...o.series].sort((a, b) => (a.emphasis ? 1 : 0) - (b.emphasis ? 1 : 0));
    for (const s of drawOrder) {
      if (o.area && s.area) {
        const base = Y(o.areaBase ?? 0);
        const pts = s.values.map((v, i) => (v === null ? null : [x(times[i]), Y(v)])).filter(Boolean);
        if (pts.length) {
          const d = `M${pts[0][0]},${base}` + pts.map((p) => `L${p[0].toFixed(1)},${p[1].toFixed(1)}`).join("") + `L${pts[pts.length - 1][0]},${base}Z`;
          svg("path", { d, fill: s.color, "fill-opacity": 0.1, stroke: "none" }, lines);
        }
      }
      const path = svg("path", { d: pathFor(s.values), stroke: s.color, "stroke-width": 2 }, lines);
      if (o.animate && s.emphasis && !reduceMotion() && !container.dataset.drawn) {
        const len = Math.ceil(path.getTotalLength());
        path.style.setProperty("--len", len);
        path.classList.add("draw-in");
      }
    }
    if (o.animate) container.dataset.drawn = "1";

    // annotate an extreme
    for (const a of o.annotateMin || []) {
      const s = o.series.find((ss) => ss.key === a);
      if (!s) continue;
      let idx = -1;
      s.values.forEach((v, i) => { if (v !== null && (idx < 0 || v < s.values[idx])) idx = i; });
      if (idx < 0) continue;
      const px = x(times[idx]), py = Y(s.values[idx]);
      svg("circle", { cx: px, cy: py, r: 4, fill: s.color, stroke: css("--page"), "stroke-width": 2 }, root);
      const anchor = px > (m.l + width - m.r) / 2 ? "end" : "start";
      text(root, px + (anchor === "end" ? -8 : 8), py + 4, `${s.label}: ${o.tipFormat(s.values[idx])}, ${fmt.month(o.dates[idx])}`, { fill: css("--ink"), "text-anchor": anchor });
    }

    // end labels with leader lines when nudged
    if (o.endLabels !== false) {
      const labels = o.series.map((s) => {
        let i = s.values.length - 1;
        while (i >= 0 && (s.values[i] === null || s.values[i] === undefined)) i--;
        return i < 0 ? null : { s, i, yLine: Y(s.values[i]), y: Y(s.values[i]) };
      }).filter(Boolean).concat((o.refLines || []).map((r) => ({ ref: r, yLine: Y(r.value), y: Y(r.value) })))
        .sort((a, b) => a.y - b.y);
      const gap = 16;
      for (let k = 1; k < labels.length; k++) labels[k].y = Math.max(labels[k].y, labels[k - 1].y + gap);
      const over = labels.length ? labels[labels.length - 1].y - (height - m.b) : 0;
      if (over > 0) labels.forEach((l) => { l.y -= over; });
      for (let k = labels.length - 2; k >= 0; k--) labels[k].y = Math.min(labels[k].y, labels[k + 1].y - gap);
      for (const l of labels) {
        if (l.ref) {
          if (Math.abs(l.y - l.yLine) > 2) svg("path", { d: `M${width - m.r},${l.yLine}L${width - m.r + 4},${l.y}`, stroke: css("--axis"), fill: "none" }, root);
          text(root, width - m.r + 8, l.y + 4, l.ref.label, { "font-size": 12 });
          continue;
        }
        const ex = x(times[l.i]);
        if (Math.abs(l.y - l.yLine) > 2) svg("path", { d: `M${ex + 5},${l.yLine}L${width - m.r + 4},${l.y}`, stroke: css("--axis"), fill: "none" }, root);
        svg("circle", { cx: ex, cy: l.yLine, r: 4, fill: l.s.color, stroke: css("--page"), "stroke-width": 2 }, root);
        const t = text(root, width - m.r + 8, l.y + 4, "", { fill: css("--ink"), "font-size": 12 });
        const name = svg("tspan", { "font-weight": l.s.emphasis ? 600 : 400 }, t);
        name.textContent = narrow ? (l.s.short || l.s.label) : l.s.label;
        if (!narrow) {
          const val = svg("tspan", { fill: css("--ink-2"), dx: 5 }, t);
          val.textContent = o.tipFormat(l.s.values[l.i]);
        }
      }
    }

    // hover: crosshair and tooltip
    const hover = svg("g", { "pointer-events": "none", visibility: "hidden" }, root);
    const cross = svg("line", { y1: m.t, y2: height - m.b, stroke: css("--axis"), "stroke-width": 1 }, hover);
    const dots = o.series.map((s) => svg("circle", { r: 4, fill: s.color, stroke: css("--page"), "stroke-width": 2 }, hover));
    const hit = svg("rect", { x: m.l, y: m.t, width: Math.max(0, width - m.l - m.r), height: height - m.t - m.b, fill: "transparent" }, root);
    const nearest = (px) => {
      const t = x.invert(px);
      let a = 0, b = times.length - 1;
      while (b - a > 1) { const mid = (a + b) >> 1; if (times[mid] < t) a = mid; else b = mid; }
      return t - times[a] < times[b] - t ? a : b;
    };
    hit.addEventListener("pointermove", (ev) => {
      const box = root.getBoundingClientRect();
      const i = nearest(ev.clientX - box.left);
      const cx = x(times[i]);
      cross.setAttribute("x1", cx); cross.setAttribute("x2", cx);
      o.series.forEach((s, k) => {
        const v = s.values[i];
        dots[k].setAttribute("visibility", v === null || v === undefined ? "hidden" : "visible");
        if (v !== null && v !== undefined) { dots[k].setAttribute("cx", cx); dots[k].setAttribute("cy", Y(v)); }
      });
      hover.setAttribute("visibility", "visible");
      const rows = o.series.filter((s) => s.values[i] !== null && s.values[i] !== undefined)
        .sort((a, b) => b.values[i] - a.values[i])
        .map((s) => ({ color: s.color, label: s.label, value: o.tipFormat(s.values[i]) }));
      showTip(ev, tipContent({ title: (o.tipDate || fmt.date)(o.dates[i]), rows }));
    });
    hit.addEventListener("pointerleave", () => { hover.setAttribute("visibility", "hidden"); hideTip(); });
  }

  // ------------------------------------------------------------ dot and whisker

  function dotWhisker(container, o) {
    const rowH = o.rowHeight || 36;
    const narrow = container.clientWidth < 600;
    const m = { t: 26, r: narrow ? 58 : 124, b: 28, l: narrow ? 120 : (o.labelWidth || 250) };
    const height = m.t + m.b + rowH * o.rows.length;
    const { root, width } = setup(container, height, o.label);
    const all = o.rows.flatMap((r) => r.points.flatMap((p) => [p.lo ?? p.value, p.hi ?? p.value]));
    const n = niceTicks(Math.min(0, ...all), Math.max(0, ...all), narrow ? 4 : 7, true);
    const x = linear(n.lo, n.hi, m.l, width - m.r);
    for (const t of n.ticks) {
      svg("line", { x1: x(t), x2: x(t), y1: m.t, y2: height - m.b, stroke: css("--grid"), "shape-rendering": "crispEdges" }, root);
      text(root, x(t), height - 8, o.xTick(t), { "text-anchor": "middle", "font-variant-numeric": "tabular-nums" });
    }
    svg("line", { x1: x(0), x2: x(0), y1: m.t - 8, y2: height - m.b, stroke: css("--ink-2"), "stroke-width": 1.5, "stroke-dasharray": "6 4" }, root);
    text(root, x(0), m.t - 12, o.zeroLabel || "Zero", { "text-anchor": "middle" });

    o.rows.forEach((row, k) => {
      const top = m.t + k * rowH, cy = top + rowH / 2;
      const g = svg("g", null, root);
      const band = svg("rect", { x: 0, y: top, width, height: rowH, fill: "transparent" }, g);
      const label = text(g, m.l - 14, cy + 4, narrow ? (row.short || row.label) : row.label, { fill: css("--ink"), "text-anchor": "end", "font-size": 13, "font-weight": row.emphasis ? 600 : 400 });
      label.setAttribute("aria-hidden", "true");
      const spread = row.points.length > 1 ? 7 : 0;
      row.points.forEach((p, j) => {
        const py = cy + (j - (row.points.length - 1) / 2) * spread * 2;
        if (p.lo !== null && p.lo !== undefined) {
          svg("line", { x1: x(p.lo), x2: x(p.hi), y1: py, y2: py, stroke: p.color, "stroke-width": 2, "stroke-linecap": "round" }, g);
        }
        svg("circle", { cx: x(p.value), cy: py, r: 5, fill: p.color, stroke: css("--page"), "stroke-width": 2 }, g);
      });
      const valueText = narrow && row.shortValue ? row.shortValue : row.valueText;
      if (valueText) text(g, width - m.r + 12, cy + 4, valueText, { fill: css("--ink"), "font-size": 13, "font-variant-numeric": "tabular-nums", "font-weight": row.emphasis ? 600 : 400 });
      g.addEventListener("pointermove", (ev) => { band.setAttribute("fill", css("--wash")); showTip(ev, tipContent(row.tip)); });
      g.addEventListener("pointerleave", () => { band.setAttribute("fill", "transparent"); hideTip(); });
    });
  }

  // ------------------------------------------------------------ diverging stacked bars

  function divergingBars(container, o) {
    const rowH = 30, barH = 16, gap = 2;
    const narrow = container.clientWidth < 560;
    const m = { t: 8, r: 52, b: 28, l: narrow ? 60 : 158 };
    const height = m.t + m.b + rowH * o.rows.length;
    const { root, width } = setup(container, height, o.label);
    let lo = 0, hi = 0;
    for (const r of o.rows) {
      let pos = 0, neg = 0;
      for (const p of r.parts) { if (p.value > 0) pos += p.value; else neg += p.value; }
      lo = Math.min(lo, neg); hi = Math.max(hi, pos, r.total ?? 0);
    }
    const n = niceTicks(lo, hi, narrow ? 4 : 6, true);
    const x = linear(n.lo, n.hi, m.l, width - m.r);
    for (const t of n.ticks) {
      svg("line", { x1: x(t), x2: x(t), y1: m.t, y2: height - m.b, stroke: Math.abs(t) < 1e-12 ? css("--axis") : css("--grid"), "shape-rendering": "crispEdges" }, root);
      text(root, x(t), height - 8, o.xTick(t), { "text-anchor": "middle", "font-variant-numeric": "tabular-nums" });
    }
    const colors = Object.fromEntries(o.segments.map((s) => [s.key, s.color]));
    o.rows.forEach((row, k) => {
      const top = m.t + k * rowH, by = top + (rowH - barH) / 2;
      const g = svg("g", null, root);
      const band = svg("rect", { x: 0, y: top, width, height: rowH, fill: "transparent" }, g);
      const label = text(g, m.l - 12, top + rowH / 2 + 4, "", { "text-anchor": "end", "font-size": 13 });
      const tk = svg("tspan", { fill: css("--ink"), "font-weight": 600 }, label);
      tk.textContent = row.label;
      if (!narrow && row.sub) { const sub = svg("tspan", { fill: css("--ink-2"), dx: 6 }, label); sub.textContent = row.sub; }
      for (const side of [1, -1]) {
        const parts = o.segments.map((s) => row.parts.find((p) => p.key === s.key)).filter((p) => p && p.value * side > 0);
        let cum = 0;
        parts.forEach((p, j) => {
          const a = x(cum), b = x(cum + p.value);
          cum += p.value;
          const start = j === 0 ? a : a + gap * side;
          if ((b - start) * side <= 0.5) return;
          const outer = j === parts.length - 1;
          svg("path", { d: roundedBar(start, b, by, barH, outer ? (side > 0 ? "right" : "left") : "none"), fill: colors[p.key] }, g);
        });
      }
      if (row.total !== undefined) {
        svg("line", { x1: x(row.total), x2: x(row.total), y1: by - 4, y2: by + barH + 4, stroke: css("--ink"), "stroke-width": 2 }, g);
        const end = Math.max(x(row.total), x(row.parts.reduce((s, p) => s + Math.max(0, p.value), 0)));
        text(g, end + 8, top + rowH / 2 + 4, o.totalFormat(row.total), { fill: css("--ink"), "font-size": 12, "font-variant-numeric": "tabular-nums" });
      }
      g.addEventListener("pointermove", (ev) => { band.setAttribute("fill", css("--wash")); showTip(ev, tipContent(row.tip)); });
      g.addEventListener("pointerleave", () => { band.setAttribute("fill", "transparent"); hideTip(); });
    });
  }

  // ------------------------------------------------------------ grouped columns

  function columnChart(container, o) {
    const height = o.height || 300;
    const { root, width } = setup(container, height, o.label);
    const m = { t: 12, r: 8, b: 28, l: 48 };
    const vals = o.series.flatMap((s) => s.values.filter((v) => v !== null));
    const n = niceTicks(Math.min(0, ...vals), Math.max(0, ...vals), 5);
    const y = linear(n.lo, n.hi, height - m.b, m.t);
    for (const t of n.ticks) {
      svg("line", { x1: m.l, x2: width - m.r, y1: y(t), y2: y(t), stroke: Math.abs(t) < 1e-12 ? css("--axis") : css("--grid"), "shape-rendering": "crispEdges" }, root);
      text(root, m.l - 8, y(t) + 4, o.yTick(t), { "text-anchor": "end", "font-variant-numeric": "tabular-nums" });
    }
    const band = (width - m.l - m.r) / o.categories.length;
    const gap = 2, bw = Math.min(12, (band * 0.72 - gap * (o.series.length - 1)) / o.series.length);
    const groupW = bw * o.series.length + gap * (o.series.length - 1);
    const every = Math.ceil(34 / band);
    o.categories.forEach((cat, i) => {
      const gx = m.l + i * band + (band - groupW) / 2;
      const g = svg("g", null, root);
      const hit = svg("rect", { x: m.l + i * band, y: m.t, width: band, height: height - m.t - m.b, fill: "transparent" }, g);
      o.series.forEach((s, k) => {
        const v = s.values[i];
        if (v === null || v === undefined) return;
        svg("path", { d: roundedColumn(gx + k * (bw + gap), bw, y(0), y(v)), fill: s.color }, g);
      });
      if (i % every === 0) text(root, m.l + i * band + band / 2, height - 8, every > 1 ? "’" + String(cat).slice(2) : String(cat), { "text-anchor": "middle" });
      g.addEventListener("pointermove", (ev) => {
        hit.setAttribute("fill", css("--wash"));
        showTip(ev, tipContent({ title: o.catLabel ? o.catLabel(cat, i) : String(cat), rows: o.series.map((s) => ({ color: s.color, label: s.label, value: o.tipFormat(s.values[i]) })) }));
      });
      g.addEventListener("pointerleave", () => { hit.setAttribute("fill", "transparent"); hideTip(); });
    });
  }

  // ------------------------------------------------------------ horizontal bar list

  function barList(container, o) {
    const rowH = 28, barH = 14;
    const narrow = container.clientWidth < 520;
    const m = { t: o.refLine ? 22 : 6, r: 56, b: 6, l: narrow ? 104 : (o.labelWidth || 170) };
    const height = m.t + m.b + rowH * o.rows.length;
    const { root, width } = setup(container, height, o.label);
    const max = Math.max(o.max || 0, ...o.rows.map((r) => r.value), o.refLine ? o.refLine.value : 0);
    const x = linear(0, max, m.l, width - m.r);
    svg("line", { x1: m.l, x2: m.l, y1: m.t, y2: height - m.b, stroke: css("--axis"), "shape-rendering": "crispEdges" }, root);
    o.rows.forEach((row, k) => {
      const top = m.t + k * rowH, by = top + (rowH - barH) / 2;
      const g = svg("g", null, root);
      const band = svg("rect", { x: 0, y: top, width, height: rowH, fill: "transparent" }, g);
      const label = text(g, m.l - 10, top + rowH / 2 + 4, "", { "text-anchor": "end", "font-size": 13 });
      const a = svg("tspan", { fill: css("--ink"), "font-weight": 600 }, label);
      a.textContent = row.label;
      if (row.sub && !narrow) { const b = svg("tspan", { fill: css("--ink-2"), dx: 6 }, label); b.textContent = row.sub; }
      if (row.value > 0) svg("path", { d: roundedBar(m.l, x(row.value), by, barH, "right"), fill: row.color || o.color }, g);
      text(g, x(row.value) + 6, top + rowH / 2 + 4, o.format(row.value), { fill: css("--ink"), "font-size": 12, "font-variant-numeric": "tabular-nums" });
      g.addEventListener("pointermove", (ev) => { band.setAttribute("fill", css("--wash")); showTip(ev, tipContent(row.tip)); });
      g.addEventListener("pointerleave", () => { band.setAttribute("fill", "transparent"); hideTip(); });
    });
    if (o.refLine) {
      const rx = x(o.refLine.value);
      svg("line", { x1: rx, x2: rx, y1: m.t - 6, y2: height - m.b, stroke: css("--ink-2"), "stroke-width": 1.5, "stroke-dasharray": "6 4" }, root);
      text(root, rx, m.t - 10, o.refLine.label, { "text-anchor": "middle" });
    }
  }

  window.Charts = { svg, h, css, fmt, lineChart, dotWhisker, divergingBars, columnChart, barList, tableView, tipContent, showTip, hideTip };
})();
