// DAISY dashboard - the paper trading tracker on the Lab: which books are on paper, which are mirrored to the Alpaca
// PAPER account, Alpaca's plan, sent orders and holdings, and every account against SPY on the same days.
// Every number comes from /api/research-bot/paper/desk (computed in Python from the nightly paper files). Display only:
// nothing here decides or sends anything. Research, not a signal. Research, not advice.
import { $, api, post, esc, num, table, empty, state, toast } from "./ui.js";
import { ichart, wireIcharts } from "./ichart.js";

const COLORS = ["#4e9af1", "#e8a33d", "#3fb68b", "#d0679d", "#8f7cf0", "#5cc4d8", "#c8b43a", "#e2725b", "#7fb24a", "#b07ad6", "#d98c5f", "#56a8a0", "#c46b6b", "#8a9bb0"];
const money = (x) => (x == null ? "not in data" : `${x < 0 ? "−" : ""}$${Math.abs(x).toLocaleString("en-US", { maximumFractionDigits: 0 })}`);
const pc = (x, d = 2) => (x == null ? `<span class="muted">not in data</span>` : `<span class="${x > 0 ? "up" : x < 0 ? "down" : ""}">${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x * 100).toFixed(d)}%</span>`);
const pcT = (x, d = 2) => (x == null ? "not in data" : `${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x * 100).toFixed(d)}%`);
let D = null, pick = null, L = null, seen = "";
const isAdmin = () => state.role === "admin";

const chart = (id, series, unit, label) => ichart(id, series, { unit, label, base: unit === "%" ? 0 : null });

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
  const st = b.stopped ? `<p class="warn small">Paper trading stopped ${esc(String(b.stopped.at).slice(0, 16).replace("T", " "))} UTC by ${esc(b.stopped.by || "admin")}: its value is frozen after the ${esc(b.stopped.last_session_in)} close. The history is kept.</p>` : "";
  const btn = isAdmin() ? `<div class="lab-actions">${b.stopped ? `<button class="btn small" type="button" data-pt-resume="${esc(b.id)}">Resume paper trading</button>` : `<button class="btn small" type="button" data-pt-stop="${esc(b.id)}">Stop paper trading</button>`}</div>` : "";
  return `<div class="pt-book"><h3>${esc(b.name)} <span class="pill">${esc(b.stopped ? "stopped" : b.where)}</span></h3>
    <p class="small muted">On paper since ${esc(b.track_from || "not in data")}, last close ${esc(b.as_of || "not in data")}, ${b.sessions} sessions. ${b.tier ? esc(b.tier) : ""}</p>${st}${btn}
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
  const lv = (x) => { const m = L && L.available && (L.books || {})[x.id]; if (x.stopped) return `<span class="muted small">stopped</span>`;
    return m && m.available && m.today_pct != null && x.equity != null ? `${money(x.equity * (1 + m.today_pct))} <span class="small">${pc(m.today_pct)}</span>` : `<span class="muted small">${L && L.available ? "no live trade" : "not in data"}</span>`; };
  const rows = d.books.map((x) => [`<button type="button" class="lab-pick${x.id === pick ? " on" : ""}" data-pt="${esc(x.id)}">${esc(x.name)}</button>`,
    x.stopped ? `<span class="pt-where">Stopped</span>` : x.on_alpaca ? `<span class="pt-where pt-al">${esc(x.where)}</span>` : `<span class="pt-where">${esc(x.where)}</span>`,
    money(x.equity), lv(x), pc(x.total_return), pc(x.spy_return), pc(x.vs_spy), String(x.sessions), String(x.n_orders)]);
  return `<p class="small">${esc(d.note)}</p>${tiles}
    <h3>Every paper account against SPY</h3>${allChart(d)}
    ${table("Paper accounts", ["Book", "Where it trades", "Value at last close", "Value now (live)", "Since start", "SPY, same days", "Ahead of SPY", "Sessions", "Orders"], rows, { numeric: [2, 3, 4, 5, 6, 7, 8] })}
    <p class="small muted">Click a book's name for its own chart, holdings and orders. "Value now" marks each account's holdings to live prices (${esc(L && L.source ? L.source : "Alpaca IEX")}${L && L.as_of ? `, ${esc(L.as_of)} ET` : ""}), refreshed every minute; the accounts themselves trade only at the close.</p>
    ${bookBox(d, b)}${alpacaBox(d.alpaca, d.books)}<p class="small muted">${esc(d.label)}</p>`;
}

export function paperSection() { return `<div id="pt-box"><p class="muted small">Loading the paper accounts.</p></div>`; }
export async function loadPaper(box, quiet = false) {
  const host = $("#pt-box", box);
  if (!host) return;
  try {
    const [d, l] = await Promise.all([api("/api/research-bot/paper/desk"), api("/api/research-bot/paper/live").catch(() => null)]);
    const sig = JSON.stringify([d, l]);
    if (quiet && (sig === seen || host.querySelector("figure.ic:hover"))) return;      // nothing new, or someone is reading a chart
    D = d; L = l; seen = sig; host.innerHTML = render(D);
  } catch (e) { if (!quiet) host.innerHTML = empty(`not in data: ${e.message}`); return; }
  if (host._wired) return;
  host._wired = true;
  wireIcharts(host);
  host.addEventListener("click", async (e) => {
    const p = e.target.closest("[data-pt]"), s = e.target.closest("[data-pt-stop], [data-pt-resume]");
    if (p) { pick = p.dataset.pt; host.innerHTML = render(D); }
    if (s) {
      const stop = !!s.dataset.ptStop, book = s.dataset.ptStop || s.dataset.ptResume;
      if (stop && !s.dataset.armed) { s.dataset.armed = "1"; s.textContent = "Press again to stop"; setTimeout(() => { if (s.isConnected) { delete s.dataset.armed; s.textContent = "Stop paper trading"; } }, 6000); return; }
      s.disabled = true;
      try { await post("/api/research-bot/paper/stop", { book, stop }); toast(stop ? "Paper trading stopped. Its history is kept and its value is frozen at the last close." : "Paper trading resumes from the next close."); seen = ""; await loadPaper(box); }
      catch (x) { s.disabled = false; toast(x.message); }
    }
  });
}
