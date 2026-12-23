// DAISY dashboard - the Lab's "Running now" tab: what the batch runner on the test site is doing this minute.
// View only: nothing here starts, stops or changes a batch. It asks /api/research-bot/lab/running every few
// seconds and moves the clocks and the bar in between. Every number comes from Python. Research, not advice.
import { $, api, esc, num, empty } from "./ui.js";

const POLL_MS = 4000;
let run = 0, last = null, skew = 0, shape = "";

const clock = (s) => {
  if (s == null || !isFinite(s)) return "not in data";
  s = Math.max(0, Math.round(s));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), ss = String(s % 60).padStart(2, "0");
  return h ? `${h}h ${String(m).padStart(2, "0")}m` : `${m}m ${ss}s`;
};
const hm = (iso) => {
  const d = new Date(iso);
  return isNaN(d) ? "" : d.toLocaleTimeString("en-US", { timeZone: "America/New_York", hour: "numeric", minute: "2-digit" }) + " ET";
};
const serverNow = () => Date.now() - skew;
const fut = (r) => (r.asset === "futures" ? ' <span class="pill" style="border-color:#c9a227;color:#c9a227">futures</span>' : "");
const STATE_WORDS = { done: "done", failed: "failed", waiting: "waiting", running: "running" };

function stepBar(steps) {
  return `<ol class="rn-steps">${(steps || []).map((s) => `<li class="rn-${esc(s.state)}"><i></i><span>${esc(s.words)}</span></li>`).join("")}</ol>`;
}
function nowBox(o) {
  const r = o.running;
  if (!r) {
    const k = o.runner || {};
    const d = (o.designing || [])[0];
    if (d && !(o.waiting || []).length) return `<div class="rn-now rn-idle"><p class="rn-kicker"><span class="live-dot"></span> Nothing is running · the next test is being designed</p>
      <h3>${esc(d.name)}${d.topic ? ` <span class="muted">· ${esc(d.topic)}</span>` : ""}</h3>
      <p class="small">${d.started ? `Design started ${esc(hm(d.started))}, <b id="rn-design" data-at="${esc(d.started)}"></b> ago.` : "Start time not in data."} ${d.waiting_on ? `Waiting on: ${esc(d.waiting_on)}.` : ""}${d.quiet ? " No update for over 12 hours." : ""}</p>
      <p class="small muted">It appears under Up next once it is registered, and runs by itself after that. ${k.installed ? `The runner checks every ${num(k.every_minutes, 0)} minutes. Next check <b id="rn-next"></b>.` : ""}</p></div>`;
    return `<div class="rn-now rn-idle"><p class="rn-kicker">Nothing is running right now</p><h3>${esc(o.headline)}</h3>
      <p class="small muted">${k.installed ? `The runner checks every ${num(k.every_minutes, 0)} minutes. Next check <b id="rn-next"></b>.` : "The runner has not run on this server yet: not in data."}</p></div>`;
  }
  const p = r.progress || {};
  return `<div class="rn-now"><p class="rn-kicker"><span class="live-dot"></span> Running now · ${esc(r.kind)}${r.asset === "futures" ? " · futures" : ""}</p>
    <h3>${esc(r.name)}${r.title ? ` <span class="muted">· ${esc(r.title)}</span>` : ""}</h3>
    <p class="small">${esc(r.about || "No description in data.")}</p>
    ${stepBar(r.steps)}
    <div class="rn-bar${p.share == null ? " rn-unknown" : ""}${p.over ? " rn-over" : ""}" role="progressbar" aria-label="Progress of ${esc(r.name)}" aria-valuemin="0" aria-valuemax="100"><i id="rn-fill"></i></div>
    <div class="rn-meta"><span><b id="rn-pct"></b> <span class="small muted" id="rn-kind"></span></span>
      <span class="small">Running for <b id="rn-el"></b></span><span class="small" id="rn-left"></span></div>
    <p class="small muted">${esc(p.words || "")}. Started ${esc(hm(r.started))}. Ledger before: ${r.ledger_before == null ? "not in data" : num(r.ledger_before, 0)} trials.</p>
    <div class="rn-loghead"><b>Live log</b> <span class="small muted" id="rn-quiet"></span></div>
    <pre class="rn-log" id="rn-log" tabindex="0" aria-label="Last lines of the running batch's log"></pre></div>`;
}
function chips(o) {
  const f = o.finished || [];
  if (!f.length) return `<p class="muted small">No batch has finished on this server yet.</p>`;
  return `<ul class="rn-chips">${f.map((r) => `<li class="rn-chip rn-c-${esc(r.status)}"><b>${esc(r.name)}${fut(r)}</b> <span class="pill">${esc(r.held ? "held for a person" : STATE_WORDS[r.status] || r.status)}</span>
      <span class="small">${esc(r.grade_line || r.why || r.about || "")}</span>
      <span class="small muted">${r.trials_added != null ? `${num(r.trials_added, 0)} trials, ledger ${num(r.ledger_after, 0)}. ` : ""}Took ${esc(clock(r.seconds))}, ended ${esc(hm(r.ended))}.</span></li>`).join("")}</ul>`;
}
function upNext(o) {
  const w = o.waiting || [], ds = o.designing || [];
  const plan = ds.length ? `<ul class="rn-next rn-plan">${ds.map((d) => `<li><span class="rn-n">✎</span><div><b>${esc(d.name)}</b> <span class="pill">being designed</span>${fut(d)}${d.topic ? ` <span class="small">${esc(d.topic)}</span>` : ""}
      <p class="small muted">${d.started ? `Since ${esc(hm(d.started))}. ` : ""}${d.waiting_on ? `Waiting on: ${esc(d.waiting_on)}. ` : ""}Not in the queue yet, so it cannot run.</p></div></li>`).join("")}</ul>` : "";
  if (!w.length && plan) return plan;
  if (!w.length) return `<p class="muted small">Nothing is waiting. The search adds the next batch after each result.</p>`;
  return `<ol class="rn-next">${w.map((r, i) => `<li><span class="rn-n">${i + 1}</span><div><b>${esc(r.name)}</b> <span class="pill">${esc(r.kind)}</span>${fut(r)}${r.title ? ` <span class="small">${esc(r.title)}</span>` : ""}
      <p class="small">${esc(r.about || "No description in data.")}</p>
      <p class="small muted">${r.ledger_before != null ? `Starts when the ledger reads ${num(r.ledger_before, 0)} trials.` : "Starts when its turn comes."}</p></div></li>`).join("")}</ol>
    ${o.waiting_count > w.length ? `<p class="small muted">And ${num(o.waiting_count - w.length, 0)} more.</p>` : ""}${plan}`;
}
function side(o) {
  const k = o.runner || {}, ls = o.live_sync, c = o.counts || {};
  const line = (a, b) => `<li><span class="small muted">${a}</span><span>${b}</span></li>`;
  return `<ul class="rn-side">
    ${line("Queue", `<b>${num(c.done, 0)}</b> done, <b>${num(c.failed, 0)}</b> failed, <b>${num(c.running, 0)}</b> running, <b>${num(c.waiting, 0)}</b> waiting`)}
    ${line("Runner", k.paused ? `paused: ${esc(k.paused)}` : k.quiet ? esc(k.quiet) : k.stale ? "has not checked in for a while" : k.installed ? "on" : "not in data")}
    ${line("Next check", `<b id="rn-next2"></b>`)}
    ${line("Last check", k.last_tick ? `${esc(hm(k.last_tick))}${k.why ? `: <span class="small">${esc(k.why)}</span>` : ""}` : "not in data")}
    ${line("Usual batch time", o.usual_seconds ? `${esc(clock(o.usual_seconds))} <span class="small muted">(middle of ${num(o.usual_from, 0)} finished)</span>` : "not in data")}
    ${line("Live follows test", ls ? `${esc(ls.words || ls.step || "")} <span class="small muted">(${esc(hm(ls.at))})</span>` : "not in data")}
  </ul>`;
}
function paintAll(host, o) {
  host.innerHTML = `<p class="rn-head"><b id="rn-headline"></b> <span class="small muted" id="rn-fresh"></span></p>
    <div class="rn-grid"><div id="rn-nowbox">${nowBox(o)}</div><div><h3>At a glance</h3><div id="rn-side">${side(o)}</div></div></div>
    <h3>Up next</h3><div id="rn-up">${upNext(o)}</div>
    <h3>Just finished</h3><div id="rn-done">${chips(o)}</div>
    ${(o.notes || []).map((n) => `<p class="muted small">${esc(n)}</p>`).join("")}`;
}
// the parts that change between two answers without changing the page's shape
function paintLive(host, o) {
  const set = (id, html) => { const el = $(id, host); if (el && el.innerHTML !== html) el.innerHTML = html; };
  set("#rn-headline", esc(o.headline));
  set("#rn-side", side(o));
  const r = o.running, log = $("#rn-log", host);
  if (r && log) {
    const text = (r.log || []).join("\n") || "No output yet.";
    if (log.textContent !== text) {
      const stick = log.scrollTop + log.clientHeight >= log.scrollHeight - 24;
      log.textContent = text;
      if (stick) log.scrollTop = log.scrollHeight;
      log.classList.remove("rn-flash"); void log.offsetWidth; log.classList.add("rn-flash");
    }
  }
  tick(host);
}
// once a second: the clocks, the countdown and the bar move on their own between two answers from the server
function tick(host) {
  const o = last;
  if (!o) return;
  const set = (id, text) => { const el = $(id, host); if (el && el.textContent !== text) el.textContent = text; };
  const now = serverNow(), r = o.running, k = o.runner || {};
  const nt = k.next_tick ? (Date.parse(k.next_tick) - now) / 1000 : null;
  const next = nt == null ? "not in data" : nt <= 0 ? "any moment now" : `in ${clock(nt)}`;
  set("#rn-next", next); set("#rn-next2", next);
  set("#rn-fresh", `Updated ${Math.max(0, Math.round((now - Date.parse(o.at)) / 1000))}s ago. Refreshes by itself.`);
  const dz = $("#rn-design", host);
  if (dz) set("#rn-design", clock((now - Date.parse(dz.dataset.at)) / 1000));
  if (!r) return;
  const p = r.progress || {}, el = (now - Date.parse(r.started)) / 1000;
  set("#rn-el", clock(el));
  let share = p.share;
  if (p.estimate && p.usual_seconds) share = Math.min(0.95, el / p.usual_seconds);
  const fill = $("#rn-fill", host), bar = fill && fill.parentElement;
  if (fill && share != null) { fill.style.width = `${(share * 100).toFixed(1)}%`; bar.setAttribute("aria-valuenow", String(Math.round(share * 100))); }
  set("#rn-pct", share == null ? "Working" : `${Math.round(share * 100)}%`);
  set("#rn-kind", p.estimate ? "estimate" : "counted by the script");
  const over = p.estimate && p.usual_seconds && el > p.usual_seconds;
  set("#rn-left", !p.estimate || !p.usual_seconds ? "" : over ? `Longer than the usual ${clock(p.usual_seconds)}: still working` : `About ${clock(p.usual_seconds - el)} left (estimate)`);
  if (bar) bar.classList.toggle("rn-over", !!over);
  if (r.log_quiet_seconds != null) set("#rn-quiet", `last output ${clock(r.log_quiet_seconds + (now - Date.parse(o.at)) / 1000)} ago`);
}
const shapeOf = (o) => JSON.stringify([o.designing, o.running && [o.running.name, o.running.steps, o.running.progress && o.running.progress.words],
  (o.waiting || []).map((r) => r.name), (o.finished || []).map((r) => [r.name, r.status, r.grade_line, r.held]), o.waiting_count]);

// its styles load with the tab, so the dashboard's first load stays small
function styles() {
  if (document.getElementById("rn-css")) return;
  const l = document.createElement("link");
  l.id = "rn-css"; l.rel = "stylesheet"; l.href = new URL("./running.css", import.meta.url).href;
  document.head.appendChild(l);
}
export function runningSection() { styles(); return `<div id="lab-running"><p class="muted small">Loading what the runner is doing.</p></div>`; }
export async function loadRunning(box) {
  const host = $("#lab-running", box);
  if (!host) return;
  const mine = ++run;
  last = null; shape = "";
  const pull = async () => {
    let o;
    try { o = await api("/api/research-bot/lab/running"); } catch (e) { if (!last) host.innerHTML = empty(`not in data: ${e.message}`); return; }
    if (mine !== run || !document.body.contains(host)) return;
    skew = Date.now() - Date.parse(o.at);
    last = o;
    const s = shapeOf(o);
    if (s !== shape) { shape = s; paintAll(host, o); const log = $("#rn-log", host); if (log) { log.textContent = ""; } }
    paintLive(host, o);
  };
  await pull();
  const alive = () => mine === run && document.body.contains(host) && /^#\/lab\/running/.test(location.hash);
  const a = setInterval(() => { if (!alive()) return clearInterval(a); if (!document.hidden) pull(); }, POLL_MS);
  const b = setInterval(() => { if (!alive()) return clearInterval(b); if (!document.hidden) tick(host); }, 1000);
}
