// DAISY dashboard - one interactive line chart for the Lab: hover reads every shown line on that point, a click on a
// name hides or shows it, range buttons zoom to a stretch of the x axis, and shaded bands show a spread. Display only:
// every number comes from the API. Research, not advice.
import { esc } from "./ui.js";

const REG = new Map();                                   // chart id -> {series, opts, hidden: Set, range}
const fmt = (u, v) => (v == null ? "no value" : u === "%" ? `${v >= 0 ? "+" : "−"}${Math.abs(v).toFixed(2)}%`
  : u === "$" ? `${v < 0 ? "−" : ""}$${Math.abs(v).toLocaleString("en-US", { maximumFractionDigits: 0 })}` : u === "x" ? `${v.toFixed(3)}x` : v.toFixed(2));

// series: [{name, color, dash, pts: [[x, y]], band: [[x, lo, hi]] (optional, drawn shaded, no line)}]
// opts: {unit: "%"|"$"|"x", label, base: number (a reference line), ranges: [{label, from}] (x values sort as text)}
export function ichart(id, series, opts = {}) {
  const prev = REG.get(id);
  REG.set(id, { series, opts, hidden: prev ? prev.hidden : new Set(), range: prev ? prev.range : null });
  return `<figure class="ic" data-ic="${esc(id)}">${body(id)}</figure>`;
}

function body(id) {
  const { series, opts, hidden, range } = REG.get(id);
  const from = range && range !== "all" ? range : null;
  const cut = (pts) => (from ? pts.filter((p) => String(p[0]) >= from) : pts);
  const xs = [...new Set(series.flatMap((s) => cut(s.pts || s.band || []).map((p) => String(p[0]))))].sort();
  if (xs.length < 2) return `<p class="muted small">This chart needs at least two points: not in data.</p>`;
  const shown = series.filter((s) => !hidden.has(s.name));
  const rebase = from && opts.rebase;                    // zoomed growth lines restart at 1 so the stretch reads on its own
  const k0 = (s) => (rebase && !s.band ? (cut(s.pts)[0] || [0, 1])[1] : 1);
  const vals = shown.flatMap((s) => (s.band ? cut(s.band).flatMap((b) => [b[1], b[2]]) : cut(s.pts).map((p) => p[1] / k0(s)))).filter((v) => v != null);
  if (opts.base != null) vals.push(opts.base);
  const lo = Math.min(...vals), hi = Math.max(...vals), span = hi - lo || 1, W = 720, H = 240, P = 10;
  const xi = new Map(xs.map((x, i) => [x, i])), X = (x) => (xi.get(String(x)) / (xs.length - 1)) * W;
  const Y = (v) => H - P - ((v - lo) / span) * (H - 2 * P);
  const line = (s) => cut(s.pts).map((p, i) => `${i ? "L" : "M"}${X(p[0]).toFixed(1)},${Y(p[1] / k0(s)).toFixed(1)}`).join(" ");
  const area = (s) => { const b = cut(s.band); return b.map((p, i) => `${i ? "L" : "M"}${X(p[0]).toFixed(1)},${Y(p[2]).toFixed(1)}`).join(" ")
    + " " + [...b].reverse().map((p) => `L${X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`).join(" ") + " Z"; };
  const svg = shown.map((s) => (s.band ? `<path d="${area(s)}" fill="${s.color}" fill-opacity="${s.opacity || 0.14}" stroke="none"/>`
    : `<path d="${line(s)}" fill="none" stroke="${s.color}" stroke-width="${s.width || 2}" vector-effect="non-scaling-stroke"${s.dash ? ` stroke-dasharray="5 4"` : ""}/>`)).join("");
  const base = opts.base != null ? `<line x1="0" x2="${W}" y1="${Y(opts.base).toFixed(1)}" y2="${Y(opts.base).toFixed(1)}" stroke="var(--stroke-strong)"/>` : "";
  const keys = series.map((s) => `<button type="button" class="pt-key${hidden.has(s.name) ? " off" : ""}" data-ic-key="${esc(s.name)}" aria-pressed="${!hidden.has(s.name)}"><i style="background:${s.color};${s.band ? "height:8px;opacity:.5" : s.dash ? "opacity:.65" : ""}"></i>${esc(s.name)}</button>`).join("");
  const rng = (opts.ranges || []).length ? `<div class="ic-ranges">${[{ label: "All", from: "all" }, ...opts.ranges].map((r) => `<button type="button" class="ic-range${(range || "all") === r.from ? " on" : ""}" data-ic-range="${esc(r.from)}">${esc(r.label)}</button>`).join("")}</div>` : "";
  const read = { u: opts.unit || "", xs, s: shown.map((s) => ({ n: s.name, c: s.color, b: !!s.band, v: Object.fromEntries(s.band ? cut(s.band).map((p) => [String(p[0]), [p[1], p[2]]]) : cut(s.pts).map((p) => [String(p[0]), p[1] / k0(s)])) })) };
  return `${rng}<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="${esc(opts.label || "chart")}" data-read="${esc(JSON.stringify(read))}">${base}${svg}<line class="pt-guide" x1="-10" x2="-10" y1="0" y2="${H}"/></svg>
    <div class="pt-axis small muted"><span>${esc(xs[0])}</span>${rebase ? `<span>growth restarts at 1 for this stretch</span>` : ""}<span>${esc(xs[xs.length - 1])}</span></div>
    <div class="pt-read small">${esc(opts.hint || "Move over the chart to read each line at that point. Click a name to hide or show it.")}</div>
    <div class="pt-keys">${keys}</div>`;
}

function move(e) {
  const svg = e.target.closest ? e.target.closest("figure.ic svg") : null;
  if (!svg) return;
  const d = svg._r || (svg._r = JSON.parse(svg.dataset.read)), r = svg.getBoundingClientRect(), pt = e.touches ? e.touches[0] : e;
  const i = Math.round(Math.max(0, Math.min(1, (pt.clientX - r.left) / r.width)) * (d.xs.length - 1)), x = d.xs[i];
  const g = svg.querySelector(".pt-guide"), gx = (i / (d.xs.length - 1)) * svg.viewBox.baseVal.width;
  g.setAttribute("x1", gx); g.setAttribute("x2", gx);
  svg.closest("figure").querySelector(".pt-read").innerHTML = `<b>${esc(x)}</b> · ` + d.s.map((s) => { const v = s.v[x];
    return `<span style="color:${s.c}">■</span> ${esc(s.n)} ${v == null ? "no value" : s.b ? `${fmt(d.u, v[0])} to ${fmt(d.u, v[1])}` : fmt(d.u, v)}`; }).join(" · ");
}

// once per container: hover, name toggles and range buttons for every ichart inside it, however often it re-renders
export function wireIcharts(host) {
  if (!host || host._ic) return;
  host._ic = true;
  host.addEventListener("mousemove", move);
  host.addEventListener("touchmove", move, { passive: true });
  host.addEventListener("click", (e) => {
    const k = e.target.closest("[data-ic-key]"), rg = e.target.closest("[data-ic-range]");
    if (!k && !rg) return;
    const fig = e.target.closest("figure.ic"), c = fig && REG.get(fig.dataset.ic);
    if (!c) return;
    if (k) { c.hidden.has(k.dataset.icKey) ? c.hidden.delete(k.dataset.icKey) : c.hidden.add(k.dataset.icKey); }
    if (rg) c.range = rg.dataset.icRange;
    fig.innerHTML = body(fig.dataset.ic);
  });
}
