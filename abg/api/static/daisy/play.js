// DAISY dashboard - the test pitch (build a pitch and see how it would play out before filing it) and the
// signals log (entry, exit and cut signals on tagged and watchlist names, fed to the paper tracker).
// Test pitches are not filed. Signals are untested as a strategy. Research, not advice.
import { $, api, post, esc, state, toast, num, usd, pct, hero, section, table, kv, empty, pill } from "./ui.js";
import { scenSection, optPlay, riskCheck } from "./views2.js";

let after = null;
export function afterRender(view, box) { const f = after; after = null; if (f) f(box); }
const isAdmin = () => state.role === "admin";
const enc = encodeURIComponent;
const LABEL = `<p class="muted small">Test pitches are not filed and change nothing. Research, not advice. Past results do not predict the next trade.</p>`;
const pts = (xs) => (xs || []).length ? `<ul class="feed">${xs.map((p) => `<li>${esc(p.text)}</li>`).join("")}</ul>` : `<p class="muted small">None on these measures.</p>`;

function form(q = {}) {
  const v = (k) => esc(q[k] ?? "");
  return `<form id="tp-form" class="bot-form tp-form">
    <label>Ticker <input name="symbol" required maxlength="12" value="${v("symbol")}" autocomplete="off"></label>
    <label>Direction <select name="direction">${["buy", "sell", "watch"].map((d) => `<option value="${d}"${q.direction === d ? " selected" : ""}>${d[0].toUpperCase() + d.slice(1)}</option>`).join("")}</select></label>
    <label>Horizon (trading days) <input name="horizon_days" type="number" min="1" max="260" value="${v("horizon_days") || 20}"></label>
    <label>Entry (blank: last close) <input name="entry" type="number" step="any" min="0" value="${v("entry")}"></label>
    <label>Stop <input name="stop" type="number" step="any" min="0" value="${v("stop")}"></label>
    <label>First target <input name="t1" type="number" step="any" min="0" value="${v("t1")}"></label>
    <label>Stretch target <input name="t2" type="number" step="any" min="0" value="${v("t2")}"></label>
    <label>Your reasoning (kept with the draft; needed to file) <textarea name="thesis" rows="3" maxlength="1500">${v("thesis")}</textarea></label>
    <label>Analyst name (needed to file) <input name="analyst" maxlength="40" value="${v("analyst")}"></label>
    <button class="btn" type="submit">See how it plays out</button></form>`;
}

function result(t) {
  const f = t.factors || {}, ml = t.ml, r = t.replay || {};
  const b = { symbol: t.input.symbol, scenarios: t.scenarios, options_play: t.options_play, play: { options: { text: "" } } };
  const scen = scenSection(b);
  const mlLine = !ml ? "Not in data: the shadow model has not run on this server." : !ml.scored ? esc(ml.why || "Not in data.")
    : `${pct(ml.pct, 0)} mark of the names it scores, as of ${esc(ml.as_of)}${ml.in_top ? " (in its top group)" : ""}. ${(ml.reasons || []).length ? "What moves its score most: " + esc(ml.reasons.map((x) => (x && x.label ? `${x.label} (${x.effect > 0 ? "helps" : "hurts"})` : String(x))).join("; ")) + "." : ""}${ml.out_of_sample ? ` <span class="warn">Scored live and out of sample: ${esc((ml.flags || []).join("; "))}.</span>` : ""}`;
  const gates = (t.gates || []).map((g) => `<li><b>${esc(g.book.replace(/_/g, " "))}</b>: ${g.passes ? "every check passes" : `${g.checks.filter((c) => c.pass).length} of ${g.checks.length} pass`}
    <span class="muted small">(${esc(g.checks.map((c) => `${c.pass ? "✓" : c.pass === false ? "✗" : "?"} ${c.check}`).join("; "))})</span></li>`).join("");
  const rp = !r.available ? `<p class="muted">${esc(r.why || "Not in data.")}</p>` : `<p>${esc(r.text)}</p>`
    + (r.levels ? kv([["Target first", pct(r.target_first, 0)], ["Stop first", pct(r.stop_first, 0)], ["Ran out of time", pct(r.neither, 0)],
      ["Average per try", `${num(r.avg_r, 2)}R (${pct(r.avg_ret, 1)}), before costs`], ["Won", pct(r.win_rate, 0)], ["Start days", `${r.n.toLocaleString("en-US")}, ${esc(r.from)} to ${esc(r.to)}`]]) : "")
    + `<p class="muted small">${esc(r.label)}.</p>`;
  return `<div id="tp-out">`
    + section("How it plays out", `<p class="lede">${esc(t.verdict)}</p><p class="small">${pill("test pitch, not filed")} Last close ${usd(t.price)} on ${esc(t.as_of)} (${esc(t.price_source)}). Earnings: ${esc(t.earnings)}.</p>
      ${isAdmin() ? `<p><button class="btn" id="tp-save" type="button">Save draft</button> <button class="btn" id="tp-move" type="button">Move to pitch book</button></p><p class="muted small">${esc(t.promote)}</p>` : `<p class="muted small">An admin can save this as a draft or move it to the pitch book.</p>`}`, { wide: true })
    + section("ML shadow reading", `<p>${mlLine}</p><p class="muted small">Research, not a signal: the shadow model changes no pitch and no rule. <a href="#/ml">How the model has done</a>.</p>`)
    + section("For and against", `<div class="two"><div><h3>For</h3>${pts(f.for)}</div><div><h3>Against</h3>${pts(f.against)}</div></div>${(f.notes || []).length ? `<p class="muted small">${f.notes.map((x) => esc(x.text)).join(" ")}</p>` : ""}`, { alt: true })
    + section("Why it should (or might not) play out for this stock", pts((t.fit || []).map((x) => ({ text: x }))) + (t.company && t.company.about ? `<p class="small">${esc(t.company.about)}</p>` : ""))
    + section("Would a rule pitch it?", gates ? `<ul class="feed">${gates}</ul>` : `<p class="muted">Not in data: the name is not in the whole-market screen.</p>`, { alt: true })
    + section("Level checks", (t.checks || []).length ? `<ul class="feed">${t.checks.map((c) => `<li class="${c.ok ? "bot-pass" : "bot-fail"}"><b>${c.ok ? "Pass" : "Check"}</b> ${esc(c.text)}</li>`).join("")}</ul><p class="small">${t.passed} of ${t.of} pass. None of these blocks a pitch.</p>` : `<p class="muted">No levels to check.</p>`)
    + section("On its own past", rp, { alt: true })
    + (scen ? section(scen[0], scen[1]) : "")
    + section("Options alternative", optPlay(b), { alt: true })
    + (riskCheck(t.risk_check) ? section("Risk checklist", riskCheck(t.risk_check)) : "")
    + `</div>`;
}

export async function testpitch([sym]) {
  const saved = await api("/api/stocks/pitch-tests").catch(() => ({ rows: [] }));
  const q = { symbol: (sym || "").split("?")[0].toUpperCase() };
  const rows = (saved.rows || []).map((d) => [`<a href="#/testpitch/${enc(d.input.symbol)}" data-draft="${esc(d.id)}"><b>${esc(d.input.symbol)}</b></a>`, esc(d.input.direction),
    esc(String(d.at).slice(0, 16).replace("T", " ")), esc(d.verdict || ""), d.moved_to ? `<a href="#/pitch/${enc(d.moved_to)}">filed</a>` : (isAdmin() ? `<button class="btn small" type="button" data-del="${esc(d.id)}">Delete</button>` : "draft")]);
  after = (box) => {
    const fm = $("#tp-form", box), out = $("#tp-res", box);
    let last = null, input = null;
    const draftsById = Object.fromEntries((saved.rows || []).map((d) => [d.id, d]));
    const fill = (inp) => { for (const [k, v] of Object.entries(inp || {})) { const el = fm.elements[k]; if (el && v != null) el.value = v; } };
    const run = async () => {
      input = Object.fromEntries([...new FormData(fm).entries()].filter(([, v]) => v !== ""));
      const qs = new URLSearchParams(Object.fromEntries(Object.entries(input).filter(([k]) => !["thesis", "analyst"].includes(k))));
      out.innerHTML = `<p class="muted">Working it out…</p>`;
      try { last = await api(`/api/stocks/pitch-test?${qs}`); out.innerHTML = result(last); wire(); }
      catch (err) { out.innerHTML = `<p class="warn">${esc(err.message)}</p>`; }
    };
    const wire = () => {
      $("#tp-save", out)?.addEventListener("click", async () => {
        try { await post("/api/stocks/pitch-tests", { ...input, verdict: last.verdict }); toast("Draft saved."); } catch (err) { toast(err.message); }
      });
      $("#tp-move", out)?.addEventListener("click", async () => {
        if (!input.analyst || !input.thesis || input.thesis.length < 20) { toast("Add the analyst's name and a sentence of reasoning first."); return; }
        try {
          const r = await post("/api/stocks/analyst-pitch", input);
          await post("/api/stocks/pitch-tests", { ...input, verdict: last.verdict, moved_to: r.id }).catch(() => null);
          toast(`Filed as ${r.id}: ${r.passed} of ${r.of} checks passed.`); location.hash = `#/pitch/${enc(r.id)}`;
        } catch (err) { toast(err.message); }
      });
    };
    fm.addEventListener("submit", (e) => { e.preventDefault(); run(); });
    for (const a of box.querySelectorAll("[data-draft]")) a.addEventListener("click", (e) => { e.preventDefault(); fill(draftsById[a.dataset.draft].input); run(); });
    for (const btn of box.querySelectorAll("[data-del]")) btn.addEventListener("click", async () => {
      try { await api(`/api/stocks/pitch-tests/${enc(btn.dataset.del)}`, { method: "DELETE" }); btn.closest("tr").remove(); toast("Draft deleted."); } catch (err) { toast(err.message); }
    });
    if (q.symbol) run();
  };
  return hero("Test pitch", "Build a pitch and see how it plays out.", "Type a ticker and your levels. DAISY shows the ML shadow reading, the factors for and against, whether a rule would pitch it, the tested range, an options alternative and how these levels did on the stock's own past. Nothing is filed until someone moves it to the pitch book.", { short: true })
    + section("Your pitch", form(q) + LABEL)
    + `<div id="tp-res"></div>`
    + section("Saved drafts", rows.length ? table("Test pitches saved by admins", ["Ticker", "Direction", "Saved", "Verdict", ""], rows) : empty("No saved drafts yet."), { wide: true, alt: true });
}

// ------------------------------------------------------------------ the signals log
const ACT_CLASS = { buy: "up", sell: "down", review: "warn", result: "warn", live_stop: "warn", live_target: "warn", live_trigger: "warn" };
export async function signals() {
  const d = await api("/api/stocks/signals");
  const act = (r) => `<span class="${ACT_CLASS[r.action] || "muted"}"><b>${esc(r.action_words)}</b></span>`;
  const log = (d.log || []).map((r) => [esc(r.day), (r.symbols || []).length > 1 ? esc(r.symbol) : `<a href="#/explore/${enc(r.symbol)}">${esc(r.symbol)}</a>`, act(r), esc(r.source),
    `${esc(r.text)}${r.data && r.data.options ? `<br><span class="small">Or, as an option: ${esc(r.data.options)} ${pill("untested")}</span>` : ""}${r.data && r.data.ml_pct != null ? `<br><span class="muted small">ML shadow: ${pct(r.data.ml_pct, 0)} mark${r.data.ml_out_of_sample ? ", scored live and out of sample" : ""} (research, not a signal)</span>` : ""}`,
    r.paper_id ? `<a href="${esc(d.paper_link)}">#${r.paper_id}</a>` : "—"]);
  const books = (d.book_signals || []).map((r) => [esc(String(r.ts).slice(0, 16).replace("T", " ")), `<a href="#/explore/${enc(r.symbol)}">${esc(r.symbol)}</a>`,
    `<span class="${r.side === "long" ? "up" : "down"}"><b>${r.side === "long" ? "Long" : "Short"}</b></span>`,
    `<a href="#/bot/strategy/${enc(r.book_id)}/${r.version}">${esc(r.book)}</a> <span class="muted small">(${esc(r.desk || "")} desk)</span> ${r.untested ? pill("untested") : ""}`,
    r.price == null ? "not in data" : usd(r.price), r.stop == null ? "—" : usd(r.stop), r.target == null ? "none" : usd(r.target), esc(r.time_limit || "none"), esc(r.why || "")]);
  const sg = (c, k, v) => (v == null ? "not in data" : usd(v) + (c.suggested.includes(k) ? ` <span class="muted small">(suggested)</span>` : ""));
  const cardHtml = (r) => { const c = r.card; if (!c) return "";
    const rows = c.kind === "entry" ? [["Entry", `${usd(c.entry)}${c.entry_max ? ` to ${usd(c.entry_max)}` : ""}`], ["Stop", sg(c, "stop", c.stop)], ["Target", sg(c, "target", c.target)],
      ["Reward to risk", c.rr == null ? "not in data" : `${num(c.rr, 1)} to 1`], ["Time limit", c.horizon_days ? `${c.horizon_days} sessions` : "none set"]]
      : [["Reference price", usd(c.exit_ref)], ["Level", c.level == null ? "—" : usd(c.level)]];
    return `<article class="sig-card sig-${esc(c.kind)}"><header><b>${esc(r.symbol)}</b> <span class="${ACT_CLASS[r.action] || "muted"}">${esc(c.do)}</span> <span class="muted small">${esc(r.day)}</span> ${pill("untested")}</header>
      ${kv(rows)}<p class="small">Why: ${esc(c.why)}.${c.note ? " " + esc(c.note) : ""}</p></article>`; };
  const cards = (d.log || []).filter((r) => r.card).slice(0, 12).map(cardHtml).join("");
  const tags = (d.tags || []).map((t) => [`<b>${esc(t.symbol)}</b>`, esc(t.list) + (t.by === d.auto_by ? ` <span class="muted small">(auto)</span>` : ""), esc(t.state),
    t.trigger ? `close ${esc(t.trigger_kind)} ${usd(t.trigger)}` : "watch only", t.stop ? usd(t.stop) : "—", t.target ? usd(t.target) : "—",
    t.horizon_days ? `${t.horizon_days} days` : "—", esc(t.expires || "—"), esc(t.note || ""),
    isAdmin() ? `${["waiting", "entered"].includes(t.state) ? `<button class="btn small" type="button" data-cut="${t.id}">Cut</button> ` : ""}<button class="btn small" type="button" data-deltag="${t.id}">Delete</button>` : ""]);
  after = (box) => {
    const fm = $("#tag-form", box);
    fm?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const body = Object.fromEntries([...new FormData(fm).entries()].filter(([, v]) => v !== ""));
      try { await post("/api/stocks/signals/tags", body); toast("Tagged."); location.hash = `#/signals?r=${Date.now()}`; } catch (err) { toast(err.message); }
    });
    const sw = $("#sig-auto", box);
    sw?.addEventListener("click", async () => {
      const on = sw.getAttribute("aria-checked") !== "true";
      try { const r = await post("/api/stocks/signals/settings", { auto_portfolio: on }); toast(on ? `Portfolio mode on: ${r.added} holding(s) tagged.` : `Portfolio mode off: ${r.removed} auto tag(s) removed.`); location.hash = `#/signals?r=${Date.now()}`; } catch (err) { toast(err.message); }
    });
    const lv = $("#sig-live", box);
    lv?.addEventListener("click", async () => {
      const on = lv.getAttribute("aria-checked") !== "true";
      try { await post("/api/stocks/signals/settings", { live_check: on }); toast(on ? "Live look on." : "Live look off."); location.hash = `#/signals?r=${Date.now()}`; } catch (err) { toast(err.message); }
    });
    $("#sig-look", box)?.addEventListener("click", async () => {
      try {
        const r = await post("/api/stocks/signals/check-live", {});
        toast(r.error ? `No prices: the feed answered ${r.error}.` : `${r.new} new line(s) from ${r.quotes} of ${r.names} name(s) with a price today.`);
        location.hash = `#/signals?r=${Date.now()}`;
      } catch (err) { toast(err.message); }
    });
    $("#sig-check", box)?.addEventListener("click", async () => {
      try { const r = await post("/api/stocks/signals/check", {}); toast(`${r.new.length} new signal(s) on the ${r.day} close.`); location.hash = `#/signals?r=${Date.now()}`; } catch (err) { toast(err.message); }
    });
    for (const b of box.querySelectorAll("[data-cut]")) b.addEventListener("click", async () => {
      try { await post(`/api/stocks/signals/tags/${b.dataset.cut}`, { state: "cut" }); toast("Cut."); location.hash = `#/signals?r=${Date.now()}`; } catch (err) { toast(err.message); }
    });
    for (const b of box.querySelectorAll("[data-deltag]")) b.addEventListener("click", async () => {
      try { await api(`/api/stocks/signals/tags/${b.dataset.deltag}`, { method: "DELETE" }); b.closest("tr").remove(); toast("Tag deleted."); } catch (err) { toast(err.message); }
    });
  };
  const ls = d.live_state, rec = d.live_record || { rows: [] };
  const agreed = (x) => x.agreed === true ? `<span class="up">yes</span>` : x.agreed === false ? `<span class="down">no</span>` : `<span class="muted">waiting for the close</span>`;
  const recRows = (rec.rows || []).map((x) => [esc(x.day), `<b>${esc(x.symbol)}</b>`, esc((d.actions || {})[x.action] || x.action), x.level != null ? usd(x.level) : "—",
    x.live_px != null ? usd(x.live_px) : "—", x.close_px != null ? usd(x.close_px) : "—", agreed(x)]);
  const liveBox = section("Live look", `<p>${isAdmin() ? `<button class="switch" id="sig-live" type="button" role="switch" aria-checked="${d.live_check ? "true" : "false"}"><span class="switch-track"><span class="switch-dot"></span></span><span class="caps">Live look ${d.live_check ? "on" : "off"}</span></button>` : `<span class="caps">Live look ${d.live_check ? "on" : "off"}</span>`}
      <span class="small muted">Every ${esc(d.live_minutes)} minutes from 9:35 AM to 4:00 PM ET, each tagged name with a stop, target or trigger is compared with its live price. ${pill("untested")}</span>${isAdmin() ? ` <button class="btn small" id="sig-look" type="button">Look now</button>` : ""}</p>
    <p class="small">${ls ? `Last look: ${esc(ls.day)} at ${esc(ls.clock)} ET. ${ls.quotes} of ${ls.names} name(s) had a price today (${esc(ls.source)}), ${ls.new} new line(s).${ls.error ? ` The feed answered ${esc(ls.error)}.` : ""}${ls.market_open ? "" : " The market was closed."}` : "No live look has run yet."}</p>`
    + (recRows.length ? table(`Did the close agree? ${rec.agreed} yes, ${rec.not_agreed} no, ${rec.pending} waiting`, ["Day", "Name", "Live look", "Level", "Price at the look", "Close", "Close agreed"], recRows)
        + `<p class="muted small">${esc(rec.words || "")}</p>` : empty("No live lines yet. They appear here, and in the log above marked Live, when a tagged name trades through one of its levels."))
    + `<p class="muted small">${esc(d.live_label || "")}</p>`, { wide: true });
  return hero("Signals", (d.log || []).length ? `${(d.log || []).length} signal(s) logged.` : "No signals logged yet.",
    `Buy, sell, options and cut signals on the names you tag, the watchlist and the rule pitches, ${esc(d.schedule)}. Every Buy goes to the paper tracker so the signals keep an honest record. Discord: ${d.discord ? "on" : "off"}.`, { short: true })
    + section("What to do", (cards ? `<div class="sig-cards">${cards}</div>` : empty("No signal has fired yet, so there is nothing to act on.")) + `<p class="small muted">${esc(d.card_label || "")}</p>`, { wide: true })
    + section("From the books", (books.length ? table("Paper signals from the bots' books, newest first", ["When", "Name", "Side", "Book", "Entry", "Stop", "Target", "Time limit", "Why"], books, { numeric: [4, 5, 6] })
      : empty("No book has signalled in the last 7 days. Nothing is armed yet, so this stays empty until a strategy runs on live bars.")) + `<p class="small muted">${esc(d.book_words || "")} Paper only: no order is placed. <a href="#/bots/day">Day desk</a> · <a href="#/bots/swing">Swing desk</a></p>`, { wide: true })
    + ((d.paper_plan || []).length ? section("Kept books: next paper trades", table("Month-end windows for the kept books", ["Month", "Book", "Paper trade", "Signal set at close of", "In at close of", "Out at close of", "Status"],
        d.paper_plan.map((w) => [esc(w.month || ""), esc(w.book), esc(w.trade), esc(w.signal_close || "not in data"), esc(w.entry_close || "not in data"), esc(w.exit_close || "not in data"), `${esc(w.status || "")} ${pill("untested")}`]))
        + `<p class="small muted">Paper only: no order is placed. These books failed their own pass bars and are not tested on the holdout; the paper record is the test. <a href="#/bots/swing">See them on the Swing desk</a>.</p>`, { wide: true }) : "")
    + section("Signals log", (log.length ? table("Newest first", ["Close", "Name", "Action", "From", "Signal", "Paper"], log) : empty("Nothing yet. Tag a name below, or wait for the next daily pass."))
      + (isAdmin() ? `<p><button class="btn" id="sig-check" type="button">Check now</button></p>` : "")
      + `<p class="muted small">${esc(d.label)} Paper tracker: ${esc(d.paper_rules)} <a href="${esc(d.paper_link)}">Open it</a>.</p>`, { wide: true })
    + liveBox
    + section("Tagged names", `<p>${isAdmin() ? `<button class="switch" id="sig-auto" type="button" role="switch" aria-checked="${d.auto_portfolio ? "true" : "false"}"><span class="switch-track"><span class="switch-dot"></span></span><span class="caps">Portfolio mode ${d.auto_portfolio ? "on" : "off"}</span></button>` : `<span class="caps">Portfolio mode ${d.auto_portfolio ? "on" : "off"}</span>`}
        <span class="small muted">${esc(d.auto_words || "")} A holding linked to a pitch takes that pitch's stop and first target; one without is watched against its 200-day average.</span></p>` + (tags.length ? table("Names to look out for", ["Name", "List", "State", "Entry trigger", "Stop", "Target", "Horizon", "Ends", "Note", ""], tags) : empty("No tags yet."))
      + (isAdmin() ? `<form id="tag-form" class="bot-form"><h3>Tag a name</h3>
        <label>Ticker <input name="symbol" required maxlength="12"></label>
        <label>Lives on <select name="list"><option value="watchlist">Watchlist</option><option value="plan">Plan</option><option value="portfolio">Portfolio (held)</option></select></label>
        <label>Buy when the close is <select name="trigger_kind"><option value="above">above</option><option value="below">below</option></select></label>
        <label>Trigger price (blank: watch only) <input name="trigger" type="number" step="any" min="0"></label>
        <label>Stop <input name="stop" type="number" step="any" min="0"></label>
        <label>Target <input name="target" type="number" step="any" min="0"></label>
        <label>Horizon after entry (trading days) <input name="horizon_days" type="number" min="1" max="260"></label>
        <label>Stop watching after <input name="expires" type="date"></label>
        <label>Note <input name="note" maxlength="300"></label>
        <button class="btn" type="submit">Tag it</button></form>` : `<p class="small muted">Only admins can tag names.</p>`)
      + `<p class="muted small">The rules: ${esc("a waiting tag gives Buy when the close crosses its trigger, and Cut when it closes at or under the stop first or passes its end date; an entered tag (or one on the portfolio list) gives Sell at the stop, the target or the end of its horizon, and Review once if it closes under its 200-day average. Rule pitches give Buy and Sell; watchlist names give Cut when they leave the list.")}</p>`, { wide: true, alt: true });
}
