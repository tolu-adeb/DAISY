// DAISY dashboard - the Lab's Order log tab: every paper order of every strategy on paper, newest first, with filters.
// Every row and word comes from /api/research-bot/paper/orders (computed in Python from the paper files). Display only:
// nothing here sends or changes an order. Research, not a signal. Research, not advice.
import { $, api, esc, num, table, empty } from "./ui.js";

const OF = { book: "all", side: "all", q: "" };
let D = null;
const money = (x) => (x == null ? "" : `$${Number(x).toLocaleString("en-US", { maximumFractionDigits: 0 })}`);
export function orderSection() { return `<div id="ol-box"><p class="muted small">Loading the order log.</p></div>`; }
function rowsOf(d) {
  const w = OF.q.toLowerCase().split(/\s+/).filter(Boolean);
  return d.rows.filter((r) => (OF.book === "all" || r.book === OF.book) && (OF.side === "all" || (OF.side === "buy" ? /^buy/.test(r.side) : /^sell/.test(r.side)))
    && w.every((x) => `${r.symbol} ${r.name} ${r.side} ${r.reason} ${r.day}`.toLowerCase().includes(x)));
}
function draw(d) {
  if (!d.rows.length) return `<p class="small">${esc(d.note)}</p>` + empty(d.why || "No paper order yet.");
  const xs = rowsOf(d), shown = xs.slice(0, 500);
  const chips = [["all", "All strategies", d.count]].concat(d.books.map((b) => [b.id, b.name, b.orders]))
    .map(([k, v, n]) => `<button type="button" class="lab-chip${OF.book === k ? " on" : ""}" data-ol-book="${esc(k)}" aria-pressed="${OF.book === k}">${esc(v)} <span class="lab-count">${n}</span></button>`).join("");
  const sides = [["all", "Buys and sells"], ["buy", "Buys"], ["sell", "Sells"]].map(([k, v]) => `<option value="${k}"${OF.side === k ? " selected" : ""}>${v}</option>`).join("");
  const rows = shown.map((r) => [esc(r.day || "not in data") + ` <span class="muted small">${esc(r.time && r.time !== "close" ? r.time : "close")}</span>`,
    `${esc(r.name)}<br><span class="muted small">${r.desk === "day" ? "Day desk" : "Swing desk"}</span>`, `<b>${esc(r.symbol)}</b>`,
    `<span class="${/^buy/.test(r.side) ? "up" : "down"}">${esc(r.side)}</span>`,
    r.shares != null ? num(r.shares, r.shares < 10 ? 2 : 0) : r.weight != null ? `${num(r.weight * 100, 0)}% of the leg` : "not in data",
    r.price != null ? `$${num(r.price, 2)}` : "not in data", money(r.notional), esc(r.reason), esc(r.status),
    r.alpaca == null ? `<span class="muted small">DAISY only</span>` : esc(r.alpaca)]);
  return `<p class="small">${esc(d.note)}</p>
    <div class="lab-chips" role="group" aria-label="Show one strategy">${chips}</div>
    <div class="lab-tools"><input type="search" id="ol-q" placeholder="Search by ticker, strategy, side, reason or date" value="${esc(OF.q)}" aria-label="Search the orders">
    <label class="lab-sort">Show <select id="ol-side">${sides}</select></label></div>
    <p class="small muted" aria-live="polite">${xs.length} order${xs.length === 1 ? "" : "s"} shown${xs.length > shown.length ? `, the newest ${shown.length} listed` : ""}, newest first.</p>
    ${xs.length ? table("Paper orders", ["Day", "Strategy", "Ticker", "Side", "Size", "Price", "Value", "Reason", "Status", "Alpaca paper"], rows, { numeric: [4, 5, 6] }) : `<p class="muted">Nothing matches. Clear the search or pick All strategies.</p>`}
    <p class="small muted">Swing orders are decided on one close and filled at the next session's close, as the back-tests trade. "DAISY only" means the order lives in DAISY's own paper account and nothing goes to Alpaca.</p>`;
}
export async function loadOrders(box, quiet = false) {
  const el = $("#ol-box", box);
  if (!el) return;
  try { D = await api("/api/research-bot/paper/orders"); } catch (e) { if (!quiet) el.innerHTML = `<p class="warn small">The order log did not load: ${esc(e.message)}</p>`; return; }
  if (quiet && el.contains(document.activeElement)) return;
  el.innerHTML = draw(D);
  if (el._wired) return;
  el._wired = true;
  el.addEventListener("click", (e) => { const b = e.target.closest("[data-ol-book]"); if (b) { OF.book = b.dataset.olBook; el.innerHTML = draw(D); } });
  el.addEventListener("input", (e) => {
    if (e.target.id !== "ol-q") return;
    OF.q = e.target.value.trim();
    const p = e.target.selectionStart;
    el.innerHTML = draw(D);
    const q = $("#ol-q", el);
    q.focus(); q.setSelectionRange(p, p);
  });
  el.addEventListener("change", (e) => { if (e.target.id === "ol-side") { OF.side = e.target.value; el.innerHTML = draw(D); } });
}
