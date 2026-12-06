// DAISY dashboard - the paper trading tracker on the Lab: which books are on paper, which are mirrored to the Alpaca
// PAPER account, Alpaca's plan, sent orders and holdings, and every account against SPY on the same days.
// Every number comes from /api/research-bot/paper/desk (computed in Python from the nightly paper files). Display only:
// nothing here decides or sends anything. Research, not a signal. Research, not advice.
import { $, api, esc, num, table, empty } from "./ui.js";

const COLORS = ["#4e9af1", "#e8a33d", "#3fb68b", "#d0679d", "#8f7cf0", "#5cc4d8", "#c8b43a", "#e2725b", "#7fb24a", "#b07ad6", "#d98c5f", "#56a8a0", "#c46b6b", "#8a9bb0"];
const money = (x) => (x == null ? "not in data" : `${x < 0 ? "−" : ""}$${Math.abs(x).toLocaleString("en-US", { maximumFractionDigits: 0 })}`);
const pc = (x, d = 2) => (x == null ? `<span class="muted">not in data</span>` : `<span class="${x > 0 ? "up" : x < 0 ? "down" : ""}">${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x * 100).toFixed(d)}%</span>`);
const pcT = (x, d = 2) => (x == null ? "not in data" : `${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x * 100).toFixed(d)}%`);
let D = null, pick = null;
const hidden = new Set();

// one SVG line chart; series = [{name, color, dash, pts: [[day, value]]}]; hover shows every shown line on that day
function chart(id, series, unit, label) {
  const shown = series.filter((s) => s.pts.length && !hidden.has(`${id}:${s.name}`));
  const days = [...new Set(series.flatMap((s) => s.pts.map((p) => p[0])))].sort();
  if (days.length < 2) return `<p class="muted small">The chart needs at least two closes on paper: not in data yet.</p>`;
  const W = 720, H = 240, P = 8, vals = shown.flatMap((s) => s.pts.map((p) => p[1]));
  const lo = Math.min(...vals, unit === "%" ? 0 : Infinity), hi = Math.max(...vals, unit === "%" ? 0 : -Infinity), span = hi - lo || 1;
  const x = (d) => (days.indexOf(d) / (days.length - 1)) * W, y = (v) => H - P - ((v - lo) / span) * (H - 2 * P);
  const path = (s) => s.pts.map((p, i) => `${i ? "L" : "M"}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join(" ");
  const zero = unit === "%" ? `<line x1="0" x2="${W}" y1="${y(0).toFixed(1)}" y2="${y(0).toFixed(1)}" stroke="var(--stroke-strong)"/>` : "";
  const keys = series.map((s) => { const k = `${id}:${s.name}`, off = hidden.has(k);
    return `<button type="button" class="pt-key${off ? " off" : ""}" data-key="${esc(k)}" aria-pressed="${!off}"><i style="background:${s.color};${s.dash ? "opacity:.6" : ""}"></i>${esc(s.name)}</button>`; }).join("");
  const hov = { unit, days, s: shown.map((s) => ({ n: s.name, c: s.color, v: Object.fromEntries(s.pts) })) };
  return `<figure class="pt-chart" data-hov="${esc(JSON.stringify(hov))}"><svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="${esc(label)}">${zero}
    ${shown.map((s) => `<path d="${path(s)}" fill="none" stroke="${s.color}" stroke-width="2" vector-effect="non-scaling-stroke"${s.dash ? ` stroke-dasharray="5 4"` : ""}/>`).join("")}
    <line class="pt-guide" x1="-10" x2="-10" y1="0" y2="${H}"/></svg>
    <div class="pt-axis small muted"><span>${esc(days[0])}</span><span>${esc(days[days.length - 1])}</span></div>
    <div class="pt-read small">Move over the chart to read each line on that day. Click a name to hide or show it.</div>
    <div class="pt-keys">${keys}</div></figure>`;
}

function allChart(d) {
  const rel = (pts) => pts.map(([dd, v]) => [dd, (v / 100000 - 1) * 100]);
  const s = d.books.filter((b) => b.curve.length).map((b, i) => ({ name: b.name, color: COLORS[i % COLORS.length], pts: rel(b.curve) }));
  const spy = d.books.map((b) => b.spy_curve).filter((c) => c && c.length).sort((a, b) => b.length - a.length)[0];
  if (spy) s.push({ name: "SPY", color: "var(--muted)", dash: true, pts: rel(spy) });
  return chart("all", s, "%", "Every paper account's return since it started, with SPY");
}

function bookBox(d, b) {
  if (!b) return "";
  const s = [{ name: b.name, color: COLORS[d.books.indexOf(b) % COLORS.length], pts: b.curve }];
  if (b.spy_curve.length) s.push({ name: "SPY, same days", color: "var(--muted)", dash: true, pts: b.spy_curve });
  const pos = b.positions == null ? `<p class="muted small">This account follows the book's tracked daily return, so its holdings are not listed share by share.</p>`
    : b.positions.length ? table("Holding at the last close", ["Symbol", "Shares", "Price", "Value", "Share of account"], b.positions.map((p) => [esc(p.symbol), num(p.shares, 1), `$${num(p.price, 2)}`, money(p.value), `${(p.weight * 100).toFixed(0)}%`]), { numeric: [1, 2, 3, 4] })
    : `<p class="muted small">All cash at the last close.</p>`;
  const ords = b.orders.length ? table("Latest paper orders inside DAISY", ["Day", "Side", "Shares", "Price", "Value", "Status"], b.orders.map((o) => [esc(o.day), esc(o.side), `${num(o.shares, 1)} ${esc(o.symbol)}`, `$${num(o.price, 2)}`, money(o.notional), esc(o.status)]), { numeric: [2, 3, 4] })
    : `<p class="muted small">No single orders are listed for this account.</p>`;
  let alp = "";
  if (b.on_alpaca) {
    const sl = b.alpaca_slice ? Object.entries(b.alpaca_slice).map(([k, v]) => `${num(v, 0)} ${esc(k)}`).join(", ") || "none" : "none yet";
    const pl = b.alpaca_plan ? table("Its part of the plan for the next close", ["Symbol", "Target shares", "Held now", "Order"], b.alpaca_plan.rows.map((r) => [esc(r.symbol), num(r.target_shares, 0), num(r.slice_shares, 0), r.order_shares ? `${r.order_shares > 0 ? "buy" : "sell"} ${num(Math.abs(r.order_shares), 0)}` : r.left_as_drift ? "drift, left alone" : "none"]), { numeric: [1, 2] }) : "";
    alp = `<h4>On Alpaca paper</h4><p class="small">Shares this book holds in the Alpaca paper account (${esc(d.alpaca.slices_are || "none yet")}): <b>${sl}</b>.</p>${pl}`;
  }
  return `<div class="pt-book"><h3>${esc(b.name)} <span class="pill">${esc(b.where)}</span></h3>
    <p class="small muted">On paper since ${esc(b.track_from || "not in data")}, last close ${esc(b.as_of || "not in data")}, ${b.sessions} sessions. ${b.tier ? esc(b.tier) : ""}</p>
    ${chart(`book-${b.id}`, s, "$", `${b.name} paper account value against SPY`)}
    <div class="two">${`<div>${pos}</div><div>${ords}</div>`}</div>${alp}
    ${b.flags.length ? b.flags.map((f) => `<p class="warn small">${esc(f)}</p>`).join("") : ""}</div>`;
}

function alpacaBox(a, books) {
  const nm = (id) => (books.find((b) => b.id === id) || { name: id }).name;
  const p = a.plan;
  const plan = p && p.orders ? (p.orders.length ? table(`Net orders planned for the close of ${p.trade_close}`, ["Symbol", "Side", "Shares", "About", "Order type"], p.orders.map((o) => [esc(o.symbol), esc(o.side), num(o.qty, 0), money(o.est_notional), "at the close"]), { numeric: [2, 3] })
    : `<p class="small">No order is planned for the close of ${esc(p.trade_close)}: every book already holds what its rule wants.</p>`) : "";
  const sent = a.sent.length ? table("Orders sent to Alpaca paper (newest first)", ["When", "Symbol", "Side", "Shares", "Status"], a.sent.map((r) => [esc(String(r.at || r.submitted_at || r.trade_close || "").slice(0, 16)), esc(r.symbol || ""), esc(r.side || ""), num(r.qty || r.filled_qty || 0, 0), esc(r.status || r.result || "")]), { numeric: [3] })
    : `<p class="small muted">Nothing has been sent to Alpaca yet.</p>`;
  return `<div class="pt-alpaca pt-mode-${esc(a.mode.replace(" ", "-"))}"><h3>Alpaca paper account <span class="pill">${esc(a.mode)}</span></h3><p>${esc(a.words)}</p>
    <p class="small muted">Mirrored books: ${a.books.map((id) => esc(nm(id))).join(", ")}. One Alpaca paper account holds all three, each in its own slice, scaled to a quarter of the internal account. Paper money only; DAISY never sends to a live account.</p>
    ${(p && p.flags && p.flags.length) ? p.flags.map((f) => `<p class="warn small">${esc(f)}</p>`).join("") : ""}${plan}${sent}</div>`;
}

function render(d) {
  if (!d.available) return empty(d.why || "not in data yet");
  const b = d.books.find((x) => x.id === pick) || d.books[0];
  pick = b ? b.id : null;
  const nA = d.books.filter((x) => x.on_alpaca).length;
  const tiles = `<div class="pt-tiles"><div><span class="small muted">Alpaca paper</span><b>${esc(d.alpaca.mode)}</b></div>
    <div><span class="small muted">Books on paper</span><b>${d.books.length}</b><span class="small muted">${nA} also on Alpaca</span></div>
    <div><span class="small muted">Best since start</span><b>${esc(d.books[0] ? [...d.books].sort((x, y) => (y.total_return ?? -9) - (x.total_return ?? -9))[0].name : "none")}</b></div>
    <div><span class="small muted">Last paper close</span><b>${esc(d.books.map((x) => x.as_of).filter(Boolean).sort().pop() || "not in data")}</b></div></div>`;
  const rows = d.books.map((x) => [`<button type="button" class="lab-pick${x.id === pick ? " on" : ""}" data-pt="${esc(x.id)}">${esc(x.name)}</button>`,
    x.on_alpaca ? `<span class="pt-where pt-al">${esc(x.where)}</span>` : `<span class="pt-where">${esc(x.where)}</span>`,
    money(x.equity), pc(x.total_return), pc(x.spy_return), pc(x.vs_spy), String(x.sessions), String(x.n_orders)]);
  return `<p class="small">${esc(d.note)}</p>${tiles}
    <h3>Every paper account against SPY</h3>${allChart(d)}
    ${table("Paper accounts", ["Book", "Where it trades", "Value", "Since start", "SPY, same days", "Ahead of SPY", "Sessions", "Orders"], rows, { numeric: [2, 3, 4, 5, 6, 7] })}
    <p class="small muted">Click a book's name for its own chart, holdings and orders.</p>
    ${bookBox(d, b)}${alpacaBox(d.alpaca, d.books)}<p class="small muted">${esc(d.label)}</p>`;
}

function move(e) {
  const fig = e.target.closest ? e.target.closest("figure.pt-chart") : null;
  if (!fig || !e.target.closest("svg")) return;
  const svg = fig.querySelector("svg"), r = svg.getBoundingClientRect(), h = fig._h || (fig._h = JSON.parse(fig.dataset.hov));
  const pt = e.touches ? e.touches[0] : e, fr = Math.max(0, Math.min(1, (pt.clientX - r.left) / r.width)), i = Math.round(fr * (h.days.length - 1)), day = h.days[i];
  const g = svg.querySelector(".pt-guide"), X = (i / (h.days.length - 1)) * svg.viewBox.baseVal.width;
  g.setAttribute("x1", X); g.setAttribute("x2", X);
  fig.querySelector(".pt-read").innerHTML = `<b>${esc(day)}</b> · ` + h.s.map((s) => `<span style="color:${s.c}">■</span> ${esc(s.n)} ${s.v[day] == null ? "no close" : h.unit === "%" ? `${s.v[day] >= 0 ? "+" : "−"}${Math.abs(s.v[day]).toFixed(2)}%` : money(s.v[day])}`).join(" · ");
}

export function paperSection() { return `<div id="pt-box"><p class="muted small">Loading the paper accounts.</p></div>`; }
export async function loadPaper(box) {
  const host = $("#pt-box", box);
  if (!host) return;
  try { D = await api("/api/research-bot/paper/desk"); host.innerHTML = render(D); } catch (e) { host.innerHTML = empty(`not in data: ${e.message}`); return; }
  if (host._wired) return;
  host._wired = true;
  host.addEventListener("mousemove", move); host.addEventListener("touchmove", move, { passive: true });
  host.addEventListener("click", (e) => {
    const k = e.target.closest(".pt-key"), p = e.target.closest("[data-pt]");
    if (k) { hidden.has(k.dataset.key) ? hidden.delete(k.dataset.key) : hidden.add(k.dataset.key); host.innerHTML = render(D); }
    if (p) { pick = p.dataset.pt; host.innerHTML = render(D); }
  });
}
