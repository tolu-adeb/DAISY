// DAISY dashboard - the paper trading tracker on the Lab: which books are on paper, which are mirrored to the Alpaca
// PAPER account, Alpaca's plan, sent orders and holdings, and every account against SPY on the same days.
// Every number comes from /api/research-bot/paper/desk (computed in Python from the nightly paper files). Display only:
// nothing here decides or sends anything. Research, not a signal. Research, not advice.
import { $, api, post, esc, num, table, empty, state, toast, hero, section } from "./ui.js";
import { ichart, wireIcharts } from "./ichart.js";

const COLORS = ["#4e9af1", "#e8a33d", "#3fb68b", "#d0679d", "#8f7cf0", "#5cc4d8", "#c8b43a", "#e2725b", "#7fb24a", "#b07ad6", "#d98c5f", "#56a8a0", "#c46b6b", "#8a9bb0"];
const money = (x) => (x == null ? "not in data" : `${x < 0 ? "−" : ""}$${Math.abs(x).toLocaleString("en-US", { maximumFractionDigits: 0 })}`);
const pc = (x, d = 2) => (x == null ? `<span class="muted">not in data</span>` : `<span class="${x > 0 ? "up" : x < 0 ? "down" : ""}">${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x * 100).toFixed(d)}%</span>`);
const pcT = (x, d = 2) => (x == null ? "not in data" : `${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x * 100).toFixed(d)}%`);
const et = (ts) => { const d = new Date(ts); return isNaN(d) ? String(ts) : d.toLocaleString("en-US", { timeZone: "America/New_York", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) + " ET"; };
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

function tradeLog(b) {
  const tr = b.trades || [];
  return tr.length ? table(`Paper trade log (${tr.length} order${tr.length === 1 ? "" : "s"}, newest first)`, ["Day", "Side", "Symbol", "Shares or weight", "Price", "Value", "Account after", "Day's change", "Why", "Result"],
      tr.map((o) => [`${esc(o.day || "not in data")}${o.planned ? " (planned)" : ""}`, esc(o.side || ""), esc(o.symbol), o.shares != null ? num(o.shares, 1) : o.weight != null ? `${(o.weight * 100).toFixed(0)}%` : "not in data",
        o.price == null ? (o.planned ? "at that close" : "not in data") : `$${num(o.price, 2)}`, o.notional == null ? "not in data" : money(o.notional), o.planned ? "after that close" : money(o.balance), o.planned ? "" : o.balance_change == null ? "not in data" : `${o.balance_change < 0 ? "−" : "+"}$${Math.abs(o.balance_change).toLocaleString("en-US", { maximumFractionDigits: 0 })} (${pcT(o.balance_change_pct)})`, esc(o.reason || ""), esc(o.status || "")]), { numeric: [3, 4, 5, 6, 7] })
    : `<p class="muted small">${esc(b.trades_note || "Trade log: not in data.")}</p>`;
}
function bookBox(d, b) {
  if (!b) return "";
  if (b.waiting) return `<div class="pt-book">${b.about && b.about.what ? `<p class="small">${esc([].concat(b.about.what).join(" "))}</p>` : ""}<h3>${esc(b.name)} <span class="pill">${esc(b.waiting_pill)}</span></h3><p class="small">${esc(b.waiting)}</p>${b.tier ? `<p class="small muted">${esc(b.tier)}</p>` : ""}<p class="small muted">Its account, chart and holdings show here after its first tracked session.</p>${(b.trades || []).length ? tradeLog(b) : ""}</div>`;
  const s = [{ name: b.name, color: COLORS[d.books.indexOf(b) % COLORS.length], pts: b.curve }];
  if (b.nq_curve && b.nq_curve.length) s.push({ name: "NQ buy and hold, same days", color: "var(--ema200)", pts: b.nq_curve });
  if (b.spy_curve.length) s.push({ name: "SPY, same days", color: "var(--muted)", dash: true, width: b.nq_curve ? 1 : 2, pts: b.spy_curve });
  const pos = b.positions == null ? `<p class="muted small">This account follows the book's tracked daily return, so its holdings are not listed share by share.</p>`
    : b.positions.length ? table("Holding at the last close", ["Symbol", "Shares", "Price", "Value", "Share of account"], b.positions.map((p) => [esc(p.symbol), num(p.shares, 1), `$${num(p.price, 2)}`, money(p.value), `${(p.weight * 100).toFixed(0)}%`]), { numeric: [1, 2, 3, 4] })
    : `<p class="muted small">All cash at the last close.</p>`;
  const tr = b.trades || [], para = (x) => (Array.isArray(x) ? x.join(" ") : x);
  const ords = tradeLog(b);
  const dl = b.decisions || [], pc = (x) => `${(x * 100).toFixed(1)}%`, names = (xs, f) => xs.length ? xs.slice(0, 8).map(f).join(", ") + (xs.length > 8 ? ` and ${xs.length - 8} more` : "") : "none";
  const decs = dl.length ? table(`Decision log (${dl.length} day${dl.length === 1 ? "" : "s"}, newest first)`, ["For session", "Decided on close", "Holds", "What changed", "Logged"],
      dl.map((r) => [esc(r.for_session), esc(r.decided_on_close || "not in data"), `${r.names} name${r.names === 1 ? "" : "s"}, ${pc(r.long)} long, ${pc(-r.short)} short`,
        r.first ? `First decision on file: ${esc(names(r.added, (a) => `${a.symbol} ${pc(a.weight)}`))}` : !r.added.length && !r.dropped.length && !r.resized.length ? "No change: kept the same holdings"
          : [r.added.length ? `Added ${esc(names(r.added, (a) => `${a.symbol} ${pc(a.weight)}`))}` : "", r.dropped.length ? `Dropped ${esc(names(r.dropped, (x) => x))}` : "",
             r.resized.length ? `Resized ${esc(names(r.resized, (x) => `${x.symbol} ${pc(x.from)} to ${pc(x.to)}`))}` : ""].filter(Boolean).join(". "),
        r.logged_at ? `${esc(et(r.logged_at))}${r.late ? " (late)" : ""}` : "not in data"]))
      + `<p class="muted small">Each night the book writes down what it will hold for the session after next, before that trade. Why a single name came in (its filing or signal) is not stored: not in data. What it does, above, gives the rule.</p>`
    : `<p class="muted small">Decision log: not in data. This book has no daily holdings file; its account follows the tracked daily return.</p>`;
  const ab = b.about || {}, what = para(ab.what), sum = para(ab.summary);
  const about = `<div class="pt-about"><h4>What it does</h4><p class="small">${what ? esc(what) : "not in data"}</p>${sum ? `<p class="small muted">${esc(sum)}</p>` : ""}</div>`;
  let alp = "";
  if (b.on_alpaca) {
    const sl = b.alpaca_slice ? Object.entries(b.alpaca_slice).map(([k, v]) => `${num(v, 0)} ${esc(k)}`).join(", ") || "none" : "none yet";
    const pl = b.alpaca_plan ? table("Its part of the plan for the next close", ["Symbol", "Target shares", "Held now", "Order"], b.alpaca_plan.rows.map((r) => [esc(r.symbol), num(r.target_shares, 0), num(r.slice_shares, 0), r.order_shares ? `${r.order_shares > 0 ? "buy" : "sell"} ${num(Math.abs(r.order_shares), 0)}` : r.left_as_drift ? "drift, left alone" : "none"]), { numeric: [1, 2] }) : "";
    alp = `<h4>On Alpaca paper</h4><p class="small">Shares this book holds in the Alpaca paper account (${esc(d.alpaca.slices_are || "none yet")}): <b>${sl}</b>.</p>${pl}`;
  }
  const st = b.stopped ? `<p class="warn small">Paper trading stopped ${esc(et(b.stopped.at))} by ${esc(b.stopped.by || "admin")}: its value is frozen after the ${esc(b.stopped.last_session_in)} close. The history is kept.</p>` : "";
  const btn = isAdmin() ? `<div class="lab-actions">${b.stopped ? `<button class="btn small" type="button" data-pt-resume="${esc(b.id)}">Resume paper trading</button>` : `<button class="btn small" type="button" data-pt-stop="${esc(b.id)}">Stop paper trading</button>`}</div>` : "";
  return `<div class="pt-book"><h3>${esc(b.name)} <span class="pill">${esc(b.stopped ? "stopped" : b.where)}</span> <a class="link-caps small" href="#/paperbook/${encodeURIComponent(b.id)}">Open its full page →</a></h3>
    <p class="small muted">On paper since ${esc(b.track_from || "not in data")}, last close ${esc(b.as_of || "not in data")}, ${b.sessions} sessions. ${b.tier ? esc(b.tier) : ""}</p>${st}${btn}
    ${about}${chart(`book-${b.id}`, s, "$", `${b.name} paper account value against ${b.nq_curve ? "NQ buy and hold" : "SPY"}`)}${b.nq_curve && !b.nq_curve.length ? `<p class="muted small">NQ buy and hold over the same days: not in data yet.</p>` : ""}
    ${ords}${pos}${decs}${alp}
    ${b.flags.length ? b.flags.map((f) => `<p class="warn small">${esc(f)}</p>`).join("") : ""}</div>`;
}

// the guardrail layer (abg/research_bot/guard.py): one kill switch for every Alpaca paper sender, the limits every order
// is checked against, and the nightly reconciliation of Alpaca's positions with the books
function guardBox(a) {
  const k = a.kill || { on: false }, n = a.nightly_reconcile, lim = a.guard_limits || {};
  const btn = isAdmin() ? (k.on ? `<button class="btn small" type="button" data-pt-kill="off">Turn the kill switch off</button>`
    : `<button class="btn small" type="button" data-pt-kill="on">Stop all Alpaca paper orders</button>`) : "";
  const acc = n && n.accounts ? Object.entries(n.accounts).map(([id, x]) => `<li><b>${esc(id === "etf" ? "ETF books account" : "blend_v25a account")}</b>: ${esc(x.status)}${(x.rows || []).filter((r) => r.ok !== true).slice(0, 8).map((r) => ` <span class="small muted">${esc(r.symbol)} Alpaca ${num(r.alpaca, 0)} vs books ${num(r.books, 0)}</span>`).join(";")}</li>`).join("") : "";
  const L = (x) => (x ? `order up to ${Math.round(x.max_order * 100)}% of the account, at most ${x.max_positions} positions, gross up to ${x.max_gross}x, price within ${Math.round(x.collar * 100)}% of the latest trade, no send after a ${Math.round(-x.day_loss * 100)}% day loss` : "not in data");
  const v = a.v25a;
  const v25 = v ? `<p class="small"><b>blend_v25a's own account:</b> ${esc(v.mode)} for the close of ${esc(v.trade_close)}, ${num((v.orders || []).length, 0)} orders, ${num(v.names, 0)} names${v.weight_left_out ? `, ${(v.weight_left_out * 100).toFixed(1)}% of its weight left out (shorts Alpaca cannot borrow)` : ""}.</p>` : "";
  return `<div class="pt-guard${k.on ? " pt-guard-on" : ""}"><h3>Guardrails <span class="pill">${k.on ? "kill switch ON" : "armed"}</span></h3>
    <p class="small">${k.on ? `<b class="down">Every Alpaca paper sender is stopped</b> (${esc(k.why || "")}${k.by ? `, by ${esc(k.by)}` : ""}${k.at ? `, ${esc(et(k.at))}` : ""}). The paper accounts inside DAISY keep tracking.`
      : "Every order to an Alpaca paper account passes one check outside the strategies first, and only one sender can send at a time."}</p>${btn}
    <p class="small muted">ETF books: ${esc(L(lim.etf))}. blend_v25a: ${esc(L(lim.blend_v25a))}.</p>
    <p class="small"><b>Nightly reconciliation</b> ${n ? `(${esc(et(n.at))})` : ""}: ${acc ? `<ul class="small">${acc}</ul>` : "not run yet. It runs each night at 11:15 PM ET on the test server."}</p>${v25}</div>`;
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

// what paper is showing so far (paper_desk.paper_lessons, recomputed in Python from the nightly files on every load):
// each book's paper return against its back-test pace and usual range, and SPY on the same days. Display only.
// Interactive: hover a dot for its numbers, click a dot to open that book's account below, click a family to focus it,
// switch the scale between plain return and "how unusual" (paper minus pace, in usual ranges), show or hide duplicates.
let lfam = null, lview = "ret", ldup = false;
// the filing shorts three ways (scripts/short_real_costs.py): assumed costs, real quotes and borrow fees, and only stocks Alpaca will lend easily
function realCostsBox(c) {
  if (!c) return `<h4>Filing shorts at real costs</h4><p class="muted small">not in data yet: written by the next nightly run.</p>`;
  const S = [["assumed", "Assumed costs", "var(--muted)"], ["real", "Real costs", "var(--accent)"], ["borrowable", "Only stocks easy to borrow, real costs", "#3fb68b"]];
  const v = c.rows.flatMap((r) => S.map(([k]) => r[k])), lo = Math.min(0, ...v), hi = Math.max(0, ...v), W = 640, left = 230, rowH = 42, X = (x) => left + 50 + ((x - lo) / (hi - lo || 1)) * (W - left - 100);
  const bars = c.rows.map((r, i) => `<text x="${left - 8}" y="${i * rowH + 24}" text-anchor="end" fill="var(--text)">${esc(r.name.length > 36 ? `${r.name.slice(0, 35)}…` : r.name)}</text>` + S.map(([k, n, col], j) => { const y = i * rowH + 4 + j * 11, x = r[k];
    return `<rect x="${Math.min(X(0), X(x))}" y="${y}" width="${Math.max(1, Math.abs(X(x) - X(0)))}" height="9" fill="${col}"><title>${esc(`${r.name}, ${n.toLowerCase()}: ${pcT(x)}`)}</title></rect><text x="${x < 0 ? X(x) - 4 : X(x) + 4}" y="${y + 8}" text-anchor="${x < 0 ? "end" : "start"}" fill="var(--text)" style="font-size:9px">${pcT(x, 1)}</text>`; }).join("")).join("");
  return `<h4>Filing shorts at real costs</h4><p class="small">${S.map(([, n, col]) => `<span style="display:inline-block;width:10px;height:10px;background:${col}"></span> ${n}`).join(" &nbsp; ")}</p>
    <svg viewBox="0 0 ${W} ${c.rows.length * rowH}" role="img" aria-label="Each filing short's paper return at assumed costs, at real costs, and holding only easy-to-borrow stocks" style="width:100%;max-width:${W}px;font-size:11px">${bars}</svg>
    <p class="small muted">Same logged trades in all three, before cash interest. Real costs are the quoted spread at each order's close and that day's borrow fee. The easy-to-borrow copies count as forward paper from ${esc(c.forward_from)}; earlier days are rebuilt.</p>
    <details><summary class="small">The numbers</summary>${table("Filing shorts at real costs", ["Book", "Sessions", "Assumed costs", "Real costs", "Spread paid", "Borrow and funding paid", "Easy to borrow only", "Easy to borrow, forward only", "Share easy to borrow", "Quotes missing"],
      c.rows.map((r) => [esc(r.name), String(r.sessions), pc(r.assumed), pc(r.real), `${(r.spread_cost * 100).toFixed(2)}%`, `${(r.borrow_cost * 100).toFixed(2)}%`, pc(r.borrowable), r.forward_sessions ? pc(r.borrowable_forward) : `<span class="muted small">not started</span>`, r.borrowable_share == null ? "not in data" : `${Math.round(r.borrowable_share * 100)}%`, String(r.quotes_missing)]), { numeric: [1, 2, 3, 4, 5, 6, 7, 8, 9] })}</details>`;
}
function lessonsBox(l) {
  if (!l || !l.available) return `<h3>What paper is showing</h3><p class="muted small">${esc((l && l.why) || "not in data yet")}</p>`;
  const z = lview === "z", adj = lview === "adj", fs = l.families, W = 640, rowH = 30, top = 22, left = 230, right = 16, H = top + rowH * fs.length + 24;
  const shown = (r) => (ldup || !r.same_as) && (z ? r.z != null : adj ? r.adjusted != null : r.paper != null), xv = (r) => (z ? r.z : adj ? r.adjusted : r.paper);
  const vals = z ? [-2.5, 2.5, ...l.books.filter(shown).map(xv)] : adj ? l.books.filter(shown).map(xv) : l.books.flatMap((r) => [r.paper, r.pace != null && r.range != null ? r.pace - r.range : null, r.pace != null && r.range != null ? r.pace + r.range : null, r.spy]).filter((x) => x != null);
  const lo = Math.min(z ? -2.5 : -0.01, ...vals), hi = Math.max(z ? 2.5 : 0.01, ...vals), X = (v) => left + ((v - lo) / (hi - lo)) * (W - left - right);
  const step = z ? 1 : 0.01, ticks = []; for (let t = Math.ceil(lo / step); t <= Math.floor(hi / step); t++) ticks.push(t * step);
  const tl = (t) => (z ? `${t > 0 ? "+" : ""}${Math.round(t)}` : `${t > 0 ? "+" : ""}${Math.round(t * 100)}%`);
  const spy = ([...l.books].filter((r) => r.spy != null).sort((a, b) => b.sessions - a.sessions)[0] || {}).spy;   // SPY over the longest record's days
  const rows = fs.map((f, i) => { const y = top + rowH * i + rowH / 2, dim = lfam && lfam !== f.family ? ' opacity="0.25"' : "";
    const band = adj ? "" : z ? `<rect x="${X(-2)}" y="${y - 8}" width="${X(2) - X(-2)}" height="16" rx="4" fill="var(--surface-2)" stroke="var(--stroke)"/><line x1="${X(0)}" x2="${X(0)}" y1="${y - 8}" y2="${y + 8}" stroke="var(--muted)" stroke-width="2"/>`
      : f.pace != null && f.range != null ? `<rect x="${X(f.pace - f.range)}" y="${y - 8}" width="${X(f.pace + f.range) - X(f.pace - f.range)}" height="16" rx="4" fill="var(--surface-2)" stroke="var(--stroke)"/><line x1="${X(f.pace)}" x2="${X(f.pace)}" y1="${y - 8}" y2="${y + 8}" stroke="var(--muted)" stroke-width="2"/>` : "";
    const dots = l.books.filter((r) => r.family === f.family && shown(r)).map((r) => `<circle data-lb="${esc(r.id)}" cx="${X(xv(r))}" cy="${y}" r="5" fill="var(--accent)" fill-opacity="${r.same_as ? 0.35 : 0.75}" stroke="var(--bg)" style="cursor:pointer"/>`).join("");
    return `<g data-lfam="${esc(f.family)}"${dim}><rect x="0" y="${y - rowH / 2}" width="${left - 4}" height="${rowH}" fill="transparent" style="cursor:pointer"/>${band}
      <text x="${left - 8}" y="${y + 4}" text-anchor="end" fill="var(--text)" style="cursor:pointer;${lfam === f.family ? "font-weight:700" : ""}">${esc(f.family)} (${f.distinct}${f.sessions < l.sessions ? `, ${f.sessions} day${f.sessions === 1 ? "" : "s"}` : ""})</text>${dots}</g>`; }).join("");
  const svg = `<svg class="pt-lsvg" viewBox="0 0 ${W} ${H}" role="img" aria-label="${z ? "Each book's distance from its back-test pace, in usual ranges" : "Paper return per book against its back-test's usual range and SPY"}" style="width:100%;max-width:${W}px;font-size:11px">
    ${ticks.map((t) => `<line x1="${X(t)}" x2="${X(t)}" y1="${top - 6}" y2="${H - 20}" stroke="var(--stroke)" ${Math.abs(t) < 1e-9 ? 'stroke-width="1.5"' : ""}/><text x="${X(t)}" y="${H - 6}" text-anchor="middle" fill="var(--muted)">${tl(t)}</text>`).join("")}${rows}
    ${!z && !adj && spy != null ? `<line x1="${X(spy)}" x2="${X(spy)}" y1="${top - 6}" y2="${H - 20}" stroke="var(--warn)" stroke-width="2" stroke-dasharray="4 3" pointer-events="none"/><text x="${X(spy) + 4}" y="${top - 9}" fill="var(--text)">SPY ${pcT(spy, 1)}</text>` : ""}</svg>`;
  const controls = `<div class="pt-lctl small"><label><input type="radio" name="pt-lview" value="ret"${z || adj ? "" : " checked"}> Return so far</label>
    <label><input type="radio" name="pt-lview" value="z"${z ? " checked" : ""}> How unusual (paper minus back-test pace, in usual ranges)</label>
    <label><input type="radio" name="pt-lview" value="adj"${adj ? " checked" : ""}> Market-adjusted (return left after the market's move)</label>
    <label><input type="checkbox" id="pt-ldup"${ldup ? " checked" : ""}> Show books with identical returns</label>${lfam ? ` <button class="btn small" type="button" data-lfam="">Show every family</button>` : ""}</div>`;
  const fr = fs.map((f) => `<tr class="pt-lrow${lfam === f.family ? " on" : ""}" data-lfam="${esc(f.family)}" style="cursor:pointer">${[esc(f.family), f.books === f.distinct ? String(f.books) : `${f.distinct} (${f.books} books)`, String(f.sessions), pc(f.paper), pc(f.pace), f.range == null ? `<span class="muted small">not in data</span>` : `±${(f.range * 100).toFixed(2)}%`, pc(f.spy), `${f.beat_spy} of ${f.vs_spy_n}`, pc(f.adjusted), String(f.outside)].map((c, j) => `<td${j ? ' class="n"' : ""}>${c}</td>`).join("")}</tr>`).join("");
  const t = `<div class="table-wrap"><table><caption>By family: click one to focus it (books with identical returns so far counted once)</caption><thead><tr>${["Family", "Books", "Sessions", "Paper, median", "Back-test pace", "Usual range (±)", "SPY, same days", "Beat SPY", "Market-adjusted, median", "Outside usual range"].map((h, j) => `<th scope="col"${j ? ' class="n"' : ""}>${h}</th>`).join("")}</tr></thead><tbody>${fr}</tbody></table></div>`;
  const bl = l.books.filter((r) => !lfam || r.family === lfam);
  const per = table(lfam ? `${lfam}: every book` : "Every book", ["Book", "Sessions", "Paper", "Back-test pace", "Usual range (±)", "How unusual", "SPY, same days", "Beta", "Market-adjusted", "Past days rewritten", "Verdict"],
    bl.map((r) => [`<button type="button" class="lab-pick" data-pt="${esc(r.id)}">${esc(r.name)}</button>${r.same_as ? ` <span class="muted small">(same returns as ${esc(r.same_as)} so far)</span>` : ""}`, String(r.sessions), pc(r.paper), pc(r.pace), r.range == null ? `<span class="muted small">not in data</span>` : `±${(r.range * 100).toFixed(2)}%`, r.z == null ? `<span class="muted small">not in data</span>` : num(r.z, 2), pc(r.spy), r.beta == null ? `<span class="muted small">not in data</span>` : `${num(r.beta, 2)} <span class="muted small">to ${esc(r.beta_vs)}</span>`, pc(r.adjusted), r.revised_days ? `${r.revised_days} day${r.revised_days === 1 ? "" : "s"}, ${pcT(r.revised_by)} in total` : `<span class="muted small">none</span>`, esc(r.verdict)]), { numeric: [1, 2, 3, 4, 5, 6, 7, 8] });
  return `<div class="pt-lessons"><h3>What paper is showing <span class="pill">${l.too_early ? "too early to judge" : `${l.sessions} sessions`}</span></h3>
    <p><b>${esc(l.headline)}</b></p>${controls}<div class="pt-lwrap" style="position:relative">${svg}<div class="pt-ltip small" hidden></div></div>
    <p class="small muted">${adj ? "Each dot is one book's return after taking out beta times the market's daily move (SPY; NQ for futures). Right of 0 means it made money beyond its market lean. With only a few weeks, beta itself is rough." : z ? "Each dot is one book: 0 means exactly on its back-test pace, and the gray bar (−2 to +2) is ordinary luck." : "Each dot is one book's paper return so far. The gray bar is its family's usual range from the back-test over the same number of days (the middle line is the back-test's pace); dots inside it are ordinary luck. The dashed line is SPY over the same days."} Hover a dot for its numbers, click it to open its account below, click a family to focus it. Recomputed from the nightly paper files every time this page loads.</p>
    <p class="small">${esc(l.honest)}</p><p class="small">${esc(l.fills)}</p>${l.revisions ? `<p class="small">${esc(l.revisions)}</p>` : ""}${l.replay_check ? `<p class="small">${esc(l.replay_check)}</p>` : ""}${(l.notes || []).length ? `<h4>Data notes</h4><ul class="small">${l.notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>` : ""}<p class="small muted">${esc(l.rule)}</p>
    ${realCostsBox(l.real_costs)}
    ${t}<details${lfam ? " open" : ""}><summary class="small">${lfam ? `Every book in ${esc(lfam)}` : "Every book's line"}</summary>${per}</details></div>`;
}
function lessonsTip(host, e) {
  const tip = host.querySelector(".pt-ltip"), c = e.target.closest && e.target.closest("circle[data-lb]");
  if (!tip) return;
  if (!c) { tip.hidden = true; return; }
  const r = ((D && D.lessons && D.lessons.books) || []).find((x) => x.id === c.dataset.lb);
  if (!r) return;
  tip.innerHTML = `<b>${esc(r.name)}</b><br>Paper: ${pc(r.paper)} over ${r.sessions} session${r.sessions === 1 ? "" : "s"}<br>Back-test pace: ${pc(r.pace)} (usual range ±${r.range == null ? "not in data" : (r.range * 100).toFixed(2) + "%"})<br>How unusual: ${r.z == null ? "not in data" : num(r.z, 2)}<br>SPY, same days: ${pc(r.spy)}<br>Beta: ${r.beta == null ? "not in data" : `${num(r.beta, 2)} to ${esc(r.beta_vs)}`}; market-adjusted: ${pc(r.adjusted)}${r.revised_days ? `<br>Past days rewritten: ${r.revised_days} (${pcT(r.revised_by)} in total)` : ""}<br><span class="muted">${esc(r.verdict)}${r.same_as ? `; same returns as ${esc(r.same_as)} so far` : ""}</span><br><span class="muted">Click to open its account</span>`;
  const w = c.closest(".pt-lwrap").getBoundingClientRect(), b = c.getBoundingClientRect();
  tip.hidden = false;
  tip.style.cssText = `position:absolute;z-index:5;max-width:280px;padding:8px 10px;border:1px solid var(--stroke);border-radius:8px;background:var(--surface);box-shadow:0 4px 14px rgba(0,0,0,.15);pointer-events:none;left:${Math.min(b.left - w.left + 10, w.width - 290)}px;top:${b.top - w.top + 14}px`;
}

const PSORTS = { default: "Suggested order", ret: "Since start", px: "Profit x so far", vs: "Ahead of SPY", sessions: "Most sessions" };
const PKEY = { ret: (x) => x.total_return, px: (x) => x.profit_x, vs: (x) => x.vs_spy, sessions: (x) => (x.waiting ? null : x.sessions) };
// the fast books scored by the trade (paper_desk.per_trade, computed in Python on every load). Display only.
function fastBox(f) {
  if (!f || !f.available) return "";
  const na = `<span class="muted small">not in data</span>`, sg = (v, d) => `${v > 0 ? "+" : ""}${num(v, d)}`;
  const rows = f.rows.map((r) => [`<button type="button" class="lab-pick" data-pt="${esc(r.id)}">${esc(r.name)}</button>${r.why ? ` <span class="muted small">(${esc(r.why)})</span>` : ""}`,
    String(r.trades), r.avg_r == null ? na : `${sg(r.avg_r, 2)}R`, r.win_rate == null ? na : `${Math.round(r.win_rate * 100)}%`, r.worst_run == null ? na : String(r.worst_run),
    r.t == null ? na : sg(r.t, 1), r.trades && r.more != null ? String(r.more) : r.trades ? "–" : na, r.unit ? esc(r.unit) : na]);
  return `<h3>Fast books, scored by the trade</h3>${table("Day rules, futures rules and signal books", ["Book", "Trades", "Average per trade", "Winners", "Longest losing run", "t", "Trades still needed", "What 1R is"], rows, { numeric: [1, 2, 3, 4, 5, 6] })}<p class="small muted">${esc(f.note)}</p>`;
}
let psort = (() => { try { return localStorage.getItem("paper-sort") || "default"; } catch (e) { return "default"; } })();
const sorted = (bs) => { const k = PKEY[psort]; return k ? [...bs].sort((a, b) => { const x = k(a), y = k(b); return x == null ? 1 : y == null ? -1 : y - x; }) : bs; };
function render(d) {
  if (!d.available) return empty(d.why || "not in data yet");
  const bs = sorted(d.books);
  const b = d.books.find((x) => x.id === pick) || null;       // nothing open until a row is tapped
  const nA = d.books.filter((x) => x.on_alpaca).length, nW = d.books.filter((x) => x.waiting).length;
  const tiles = `<div class="pt-tiles"><div><span class="small muted">Alpaca paper</span><b>${esc(d.alpaca.mode)}</b></div>
    <div><span class="small muted">Books on paper</span><b>${d.books.length}</b><span class="small muted">${nA} also on Alpaca${nW ? `, ${nW} not started yet` : ""}</span></div>
    <div><span class="small muted">Best since start</span><b>${esc(d.books[0] ? [...d.books].sort((x, y) => (y.total_return ?? -9) - (x.total_return ?? -9))[0].name : "none")}</b></div>
    <div><span class="small muted">Last paper close</span><b>${esc(d.books.map((x) => x.as_of).filter(Boolean).sort().pop() || "not in data")}</b></div></div>`;
  const lv = (x) => { const m = L && L.available && (L.books || {})[x.id]; if (x.stopped) return `<span class="muted small">stopped</span>`; if (x.waiting) return `<span class="muted small">not started</span>`;
    return m && m.available && m.today_pct != null && x.equity != null ? `${money(x.equity * (1 + m.today_pct))} <span class="small">${pc(m.today_pct)}</span>${(m.why_partial || m.delayed) ? ` <span class="muted small" title="${esc([m.why_partial, m.delayed ? `${pc(m.delayed, 0)} of holdings priced from SIP bars 16 minutes delayed` : ""].filter(Boolean).join(" · "))}">ⓘ</span>` : ""}` : `<span class="muted small" title="${esc((m && m.why) || "")}">${L && L.available ? "no live price" : "not in data"}</span>`; };
  const usd = (v) => v == null ? `<span class="muted small">not in data</span>` : `${v < 0 ? "−" : "+"}${money(Math.abs(v))}`;
  const pnl = (x) => { const m = L && L.available && (L.books || {})[x.id];       // net of the tracked costs: value minus the $100,000 start
    if (x.waiting || x.pnl == null || x.equity == null) return usd(null);
    return m && m.available && m.today_pct != null && !x.stopped ? `${usd(x.pnl + x.equity * m.today_pct)} <span class="small muted">live</span>` : `${usd(x.pnl)} <span class="small muted">at close</span>`; };
  const rows = bs.map((x) => [`<button type="button" class="lab-pick${x.id === pick ? " on" : ""}" data-pt="${esc(x.id)}">${esc(x.name)}</button>`,
    x.waiting ? `<span class="pt-where pt-wait">${esc(x.waiting_pill)}</span>` : x.stopped ? `<span class="pt-where">Stopped</span>` : x.on_alpaca ? `<span class="pt-where pt-al">${esc(x.where)}</span>` : `<span class="pt-where">${esc(x.where)}</span>`,
    money(x.equity), lv(x), pnl(x), pc(x.total_return), x.profit_x == null ? `<span class="muted small">not in data</span>` : `${num(x.profit_x, 3)}x`, pc(x.spy_return), pc(x.vs_spy), String(x.sessions), String(x.n_orders)]);
  const heads = ["Book", "Where it trades", "Value at last close", "Value now (live)", "Net P&amp;L", "Since start", "Profit x so far", "SPY, same days", "Ahead of SPY", "Sessions", "Orders"];
  const body = rows.map((r, i) => `<tr class="pt-row${bs[i].id === pick ? " on" : ""}" data-pt="${esc(bs[i].id)}">${r.map((c, j) => `<td${j >= 2 ? ' class="n"' : ""}>${c}</td>`).join("")}</tr>`
    + (bs[i].id === pick ? `<tr class="pt-open"><td colspan="${heads.length}">${bookBox(d, b)}</td></tr>` : "")).join("");
  return `<p class="small">${esc(d.note)}</p>${tiles}
    <h3>Every paper account against SPY</h3>${allChart(d)}
    ${lessonsBox(d.lessons)}
    ${fastBox(d.per_trade)}
    <label class="lab-sort small">Sort <select id="pt-sort">${Object.entries(PSORTS).map(([k, v]) => `<option value="${k}"${psort === k ? " selected" : ""}>${v}</option>`).join("")}</select></label>${psort !== "default" ? ` <span class="small muted">Books without that number go last.</span>` : ""}
    <div class="table-wrap"><table><caption>Paper accounts</caption><thead><tr>${heads.map((h) => `<th scope="col">${h}</th>`).join("")}</tr></thead><tbody>${body}</tbody></table></div>
    <p class="small muted">Tap a book's row to open what it does, its chart, holdings and trade log; tap again to close. "Value now" marks each account's holdings to live prices (${esc(L && L.source ? L.source : "Alpaca IEX")}${L && L.as_of ? `, ${esc(L.as_of)} ET` : ""}), refreshed every minute; the accounts themselves trade only at the close. "Net P&amp;L" is the account's value minus its $100,000 start, after the costs each book's record already takes off: live in market hours, else at the last paper close.</p>
    ${guardBox(d.alpaca)}${alpacaBox(d.alpaca, d.books)}<p class="small muted">${esc(d.label)}</p>`;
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
  host.addEventListener("mouseover", (e) => lessonsTip(host, e));
  host.addEventListener("change", (e) => {
    if (e.target.name === "pt-lview" || e.target.id === "pt-ldup") { if (e.target.name === "pt-lview") lview = e.target.value; else ldup = e.target.checked; host.innerHTML = render(D); return; }
    if (e.target.id !== "pt-sort") return; psort = e.target.value; try { localStorage.setItem("paper-sort", psort); } catch (x) { /* a convenience only */ } host.innerHTML = render(D); });
  host.addEventListener("click", async (e) => {
    const lb = e.target.closest("circle[data-lb]"), lf = e.target.closest("[data-lfam]");
    if (lb) { pick = lb.dataset.lb; host.innerHTML = render(D); const row = host.querySelector(".pt-open"); if (row) row.scrollIntoView({ behavior: "smooth", block: "start" }); return; }
    if (lf) { lfam = !lf.dataset.lfam || lfam === lf.dataset.lfam ? null : lf.dataset.lfam; host.innerHTML = render(D); return; }
    const p = e.target.closest("[data-pt]"), s = e.target.closest("[data-pt-stop], [data-pt-resume]");
    if (p && !e.target.closest(".pt-open")) {
      const fromL = !!e.target.closest(".pt-lessons");
      pick = pick === p.dataset.pt && !fromL ? null : p.dataset.pt; host.innerHTML = render(D);
      if (fromL) { const row = host.querySelector(".pt-open"); if (row) row.scrollIntoView({ behavior: "smooth", block: "start" }); }
      return;
    }
    const kb = e.target.closest("[data-pt-kill]");
    if (kb) {
      const on = kb.dataset.ptKill === "on";
      if (on && !kb.dataset.armed) { kb.dataset.armed = "1"; kb.textContent = "Press again to stop every Alpaca paper order"; setTimeout(() => { if (kb.isConnected) { delete kb.dataset.armed; kb.textContent = "Stop all Alpaca paper orders"; } }, 6000); return; }
      kb.disabled = true;
      try { await post("/api/research-bot/paper/kill", { on, why: on ? "stopped from the site" : "" }); toast(on ? "Kill switch on: no Alpaca paper order goes until it is turned off." : "Kill switch off: Alpaca paper sending can resume at the next close."); seen = ""; await loadPaper(box); }
      catch (x) { kb.disabled = false; toast(x.message); }
      return;
    }
    if (s) {
      const stop = !!s.dataset.ptStop, book = s.dataset.ptStop || s.dataset.ptResume;
      if (stop && !s.dataset.armed) { s.dataset.armed = "1"; s.textContent = "Press again to stop"; setTimeout(() => { if (s.isConnected) { delete s.dataset.armed; s.textContent = "Stop paper trading"; } }, 6000); return; }
      s.disabled = true;
      try { await post("/api/research-bot/paper/stop", { book, stop }); toast(stop ? "Paper trading stopped. Its history is kept and its value is frozen at the last close." : "Paper trading resumes from the next close."); seen = ""; await loadPaper(box); }
      catch (x) { s.disabled = false; toast(x.message); }
    }
  });
}

// one paper book on its own page (#/paperbook/<id>): a summary from its stored numbers, what was done (the research
// records that name it, as written there), then the same account, trades, holdings and decisions as the tap panel
export async function paperbook([id] = [], box) {
  let o;
  try { o = await api(`/api/research-bot/paper/page/${encodeURIComponent(id || "")}`); }
  catch (e) { return hero("Paper trading", "Book not found.", `not in data: ${e.message}`, { short: true, extra: `<a class="link-caps" href="#/lab/paper">Back to paper trading</a>` }); }
  const b = o.book, sp = o.sparkle, r = o.records, ap = o.approval;
  const spark = `<div class="pt-sparkle"><p><span class="pill">${esc(sp.chip)}</span> <b>✨ Summary</b></p><p>${esc(sp.text)}</p><p class="muted small">Made by ${esc(sp.made_by)}.</p></div>`;
  const appr = ap ? `<p class="small">Put on paper from the Lab by <b>${esc(ap.by || "not given")}</b> on ${esc(et(ap.at))}${ap.label ? ` (${esc(ap.label)})` : ""}${ap.from_live ? ", on the live site" : ""}.</p>`
    : `<p class="small muted">No Lab approval line: it is on paper through the nightly tracker's own list (a kept book, or by owner veto).</p>`;
  const st = o.stored || {};
  const facts = [["Tier", st.tier], ["Sharpe so far", st.sharpe_so_far == null ? null : `${num(st.sharpe_so_far, 2)} (± ${num(st.sharpe_std_error, 2)})`], ["Worst drop so far", st.max_drawdown == null ? null : `${(st.max_drawdown * 100).toFixed(1)}%`],
    ["Back-test Sharpe (10 years)", st.backtest_10y_sharpe == null ? null : num(st.backtest_10y_sharpe, 2)], ["Status", st.status || st.error]].filter(([, v]) => v != null && v !== "");
  const done = r.sections.length
    ? r.sections.map((x, i) => `<details class="pt-rec"${i === 0 ? " open" : ""}><summary><b>${esc(x.title)}</b></summary><div class="small pt-rec-text">${esc(x.text)}</div></details>`).join("")
      + (r.sections_total > r.sections.length ? `<p class="muted small">${r.sections_total} write-ups name this book; the first 3 and the latest are shown.</p>` : "")
    : empty("not in data: no research write-up names this book.");
  const led = r.ledger.length ? table("Trials counted for it (the ledger)", ["Batch", "Trials added", "Ledger after", "Ran", "Note"], r.ledger.map((x) => [esc(x.name), esc(x.trials_added), esc(x.trials_after), esc(String(x.ran_at || "").slice(0, 10)), esc(x.note || "")]), { numeric: [1, 2] }) : "";
  box.innerHTML = hero("Paper trading", esc(b.name), esc(st.words ? [].concat(st.words).join(" ") : "One paper book in full: what it is, what was done, and every trade."), { short: true, extra: `<a class="link-caps" href="#/lab/paper">← All paper books</a>` })
    + section("Summary", spark + appr + (facts.length ? `<dl class="pt-facts">${facts.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(String(v))}</dd>`).join("")}</dl>` : ""), { wide: true })
    + section("What was done", `<p class="small muted">Every research write-up that names this book, oldest first, as written in ${esc(r.source)}. Tap one to read it.</p>${done}${led}`, { wide: true })
    + section("The paper account", bookBox({ books: [b], alpaca: o.alpaca || {} }, b), { wide: true })
    + `<section><div class="wrap"><p class="muted small">${esc(o.label)}</p></div></section>`;
  if (!document.getElementById("pt-page-css")) {
    const css = document.createElement("style"); css.id = "pt-page-css";
    css.textContent = ".pt-sparkle{border:1px solid var(--line);border-radius:10px;padding:12px 16px;margin-bottom:12px}.pt-rec{border-top:1px solid var(--line);padding:8px 0}.pt-rec-text{white-space:pre-wrap;margin-top:6px}.pt-facts{display:grid;grid-template-columns:max-content 1fr;gap:4px 16px}.pt-facts dt{color:var(--muted)}";
    document.head.appendChild(css);
  }
  wireIcharts(box);
}
