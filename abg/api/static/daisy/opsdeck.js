// DAISY dashboard - the Lab's "Ops deck" tab: the maintenance bot's fixes, each with a plain-words debrief, and
// Toluwani's Approve / Deny buttons for the ones that wait on him. Small fixes merge by themselves only when the
// auto-merge switch is on; major ones always wait; blocked ones are never merged by the bot. Every rule is computed in
// Python (abg/research_bot/maint.py); this page only shows it and records a choice. Research, not advice.
import { $, api, post, esc, toast, empty } from "./ui.js";

const SIZE = { small: ["Small", "od-small"], major: ["Major", "od-major"], blocked: ["Blocked", "od-blocked"] };
const STATUS = { waiting: "Waiting", merging: "Merging now", merged: "Merged", reverted: "Reverted", denied: "Denied", closed: "Closed" };
const CHECK = { success: "tests pass", failure: "tests fail", pending: "tests running" };
let O = null;

export function opsSection() {
  return `<div id="lab-ops"><p class="muted small">Loading the Ops deck.</p></div>`;
}

function debrief(d) {
  if (!d || d.missing) return `<p class="small od-warn">No debrief in this pull request, so it will not be merged.</p>`;
  const row = (k, v) => (v ? `<div class="od-row"><dt>${k}</dt><dd>${esc(v)}</dd></div>` : "");
  return `<dl class="od-debrief">${row("What broke", d.what_broke)}${row("Why", d.cause)}${row("The fix", d.fix)}${row("Tests", d.tests)}${row("Spotted by", d.seen_by)}${row("What you will notice", d.user_facing)}</dl>`;
}

let ADMIN = false;
function card(c) {
  const [sz, cls] = SIZE[c.size] || ["Unread", "od-blocked"];
  const buttons = !ADMIN ? (c.can_decide && c.status === "waiting" ? `<p class="small muted">Sign in as an admin to approve or deny.</p>` : "") : c.can_decide && c.status === "waiting"
    ? `<div class="od-act"><button type="button" class="btn solid" data-od="approve" data-pr="${c.number}" data-sha="${esc(c.sha || "")}">Approve</button>
       <button type="button" class="btn quiet" data-od="deny" data-pr="${c.number}" data-sha="${esc(c.sha || "")}">Deny</button></div>` : "";
  const rb = c.rollback ? `<p class="small ${c.rollback.ok ? "od-warn" : "od-bad"}">Rolled back ${esc(c.rollback.at)}: ${esc(c.rollback.words)}.</p>` : "";
  const dec = c.decision ? `<span class="small muted">You chose ${esc(c.decision.decision)} on ${esc(String(c.decision.at).slice(0, 16).replace("T", " "))} ET.</span>` : "";
  return `<article class="od-card od-st-${esc(c.status)}">
    <header><span class="od-size ${cls}" title="${esc((c.size_why || []).join("; "))}">${sz}</span>
      <span class="od-status">${esc(STATUS[c.status] || c.status)}</span>
      ${c.checks ? `<span class="small muted">${esc(CHECK[c.checks] || c.checks)}</span>` : ""}
      <a class="small" href="${esc(c.url)}" target="_blank" rel="noopener">#${c.number} on GitHub</a></header>
    <h3>${esc(c.title || "")}</h3>
    ${c.waits_for ? `<p class="small"><b>Waiting for:</b> ${esc(c.waits_for)}</p>` : ""}
    ${debrief(c.debrief)}
    <details><summary class="small">Why it counts as ${sz.toLowerCase()} · ${c.files.length} file(s)</summary>
      <ul class="small">${(c.size_why || []).map((r) => `<li>${esc(r)}</li>`).join("")}</ul>
      <p class="small muted">${c.files.map(esc).join(", ")}</p></details>
    ${rb}
    <p class="small muted">Opened ${esc(c.opened)}${c.merged ? ` · merged ${esc(c.merged)}${c.merged_by ? ` (${esc(c.merged_by)})` : ""}` : ""}</p>
    ${buttons}${dec}
  </article>`;
}

const RESCUE = { proposed: "Waiting for your Approve (auto-merge is off)", reverted: "Reverted: the test site comes back, then live follows",
  failed: "The revert did not apply: a person has to look", denied: "You denied the revert: live stays held until a fix lands",
  "needs a person": "No code commit to revert was found: a person has to look", "not needed": "Next moved on; nothing to revert" };
function rescueBox(r) {
  if (!r || ["not needed"].includes(r.status) && !r.done) return "";
  const list = (r.commits || []).map((c) => `<li><code>${esc(c.sha.slice(0, 7))}</code> ${esc(c.subject)}</li>`).join("");
  const btn = r.status === "proposed" && ADMIN ? `<div class="od-act"><button type="button" class="btn solid" data-od="approve" data-pr="0" data-sha="${esc(r.held)}">Approve the revert</button>
    <button type="button" class="btn quiet" data-od="deny" data-pr="0" data-sha="${esc(r.held)}">Deny</button></div>` : "";
  return `<article class="od-card od-rescue ${r.status === "proposed" ? "od-st-waiting" : ""}"><header><span class="od-size od-small">Small</span><span class="od-status">Test site broke after a push</span>
    <span class="small muted">${esc(String(r.at || "").slice(5, 16).replace("T", " "))} ET</span></header>
    <h3>Live is held on the last good version (${esc(String(r.good || "?").slice(0, 7))}); next is at ${esc(String(r.held).slice(0, 7))}.</h3>
    <dl class="od-debrief"><div class="od-row"><dt>What broke</dt><dd>${esc(r.why || "")}</dd></div>
    <div class="od-row"><dt>The fix</dt><dd>Undo these code commits on next so the test site serves what live already runs. The commits stay in history; the fix bot or their author lands a corrected version later.</dd></div>
    <div class="od-row"><dt>Status</dt><dd>${esc(RESCUE[r.status] || r.status)}${r.words ? `: ${esc(r.words)}` : ""}</dd></div></dl>
    ${list ? `<ul class="small">${list}</ul>` : ""}${btn}</article>`;
}

function render(o) {
  ADMIN = !!o.admin;
  const sw = o.switch || {}, w = o.watch || {}, issues = (w.issues || []);
  const wait = o.cards.filter((c) => c.status === "waiting"), rest = o.cards.filter((c) => c.status !== "waiting");
  const iss = issues.length
    ? `<ul class="od-issues">${issues.map((i) => `<li><span class="od-dot ${i.confirmed ? "od-dot-bad" : "od-dot-new"}"></span><span>${esc(i.words)}</span><span class="small muted">${i.confirmed ? "confirmed" : "seen once"} · since ${esc(String(i.first_seen).slice(5, 16).replace("T", " "))} ET</span></li>`).join("")}</ul>`
    : `<p class="small">Nothing found on the last pass.</p>`;
  return `<div class="od-top">
      <div class="od-tile"><span class="od-k">Auto-merge of small fixes</span><b class="${sw.automerge ? "od-on" : ""}">${sw.automerge ? "ON" : "OFF"}</b>
        ${ADMIN ? `<button type="button" class="btn small ${sw.automerge ? "quiet" : "solid"}" data-od-switch="${sw.automerge ? "off" : "on"}">Turn ${sw.automerge ? "off" : "on"}</button>` : ""}</div>
      <div class="od-tile"><span class="od-k">Waiting on you</span><b>${o.waiting_on_you}</b></div>
      <div class="od-tile"><span class="od-k">Bot merges today</span><b>${o.merged_today} of ${o.cap}</b></div>
      <div class="od-tile"><span class="od-k">Bad patches, 14 days</span><b class="${o.bad_patches ? "od-badtxt" : ""}">${o.bad_patches} of ${o.bad_limit}</b></div>
    </div>
    ${sw.pending ? `<p class="small muted">Your "${esc(sw.pending)}" is recorded here; the test site applies it within about 5 minutes.</p>` : ""}
    ${sw.paused ? `<p class="od-pause"><b>Bot merging is paused.</b> ${esc(sw.paused)} ${ADMIN ? `<button type="button" class="btn small solid" data-od-resume="1">Resume</button>` : ""}</p>` : ""}
    ${rescueBox(o.rescue)}
    <h3>What the watch found</h3>
    <p class="small muted">Every 15 minutes the test site checks both sites' health, builds every Lab and paper page once, checks the data is fresh, and looks for Lab rows stuck in one state, failed builds and server errors. ${w.at ? `Last pass ${esc(String(w.at).slice(11, 16))} ET.` : "Not run on this server yet: not in data."}</p>
    ${iss}
    <h3>Waiting for a decision</h3>
    ${wait.length ? wait.map(card).join("") : `<p class="small">No fix is waiting.</p>`}
    <h3>Fix history</h3>
    ${rest.length ? rest.map(card).join("") : empty("No fix pull request yet. The fix bot runs nightly.")}
    <details class="od-rules"><summary><b>How fixes are sorted</b></summary>
      <p class="small"><span class="od-size od-small">Small</span> ${esc(o.rules.small)}. Merges by itself only while auto-merge is on.</p>
      <p class="small"><span class="od-size od-major">Major</span> ${esc(o.rules.major)}. Always waits for your Approve or Deny.</p>
      <p class="small"><span class="od-size od-blocked">Blocked</span> ${esc(o.rules.blocked)}.</p>
      <p class="small">Every merge also needs its tests to pass and a debrief. At most ${o.cap} bot merges a day. A merged fix whose tests then fail is reverted automatically; ${o.bad_limit} bad patches in 14 days pause bot merging until you resume it.</p></details>
    <p class="small muted">${esc(o.note)} Fix list read from GitHub ${esc(o.read_at || "not yet")}.${o.github_error ? ` ${esc(o.github_error)}.` : ""}</p>`;
}

export async function loadOps(box, quiet = false) {
  const host = $("#lab-ops", box);
  if (!host) return;
  try { O = await api("/api/research-bot/ops/deck"); } catch (e) { if (!quiet) host.innerHTML = empty(`not in data: ${e.message}`); return; }
  if (quiet && host.querySelector("details[open]")) return;
  host.innerHTML = render(O);
  css();
}

// one listener on the page; returns true when it handled the click
export async function opsClick(e, box) {
  const b = e.target.closest("[data-od], [data-od-switch], [data-od-resume]");
  if (!b || !$("#lab-ops", box)) return false;
  const by = (() => { try { return localStorage.getItem("lab-my-name") || "admin"; } catch (x) { return "admin"; } })();
  try {
    if (b.dataset.od) {
      await post("/api/research-bot/ops/fix-decision", { pr: Number(b.dataset.pr), decision: b.dataset.od, sha: b.dataset.sha, by });
      toast(b.dataset.od === "approve" ? "Approved. The test site merges it within about 5 minutes if its tests pass." : "Denied. The bot closes it on its next run.");
    } else if (b.dataset.odSwitch) {
      await post("/api/research-bot/ops/maint-switch", { on: b.dataset.odSwitch === "on", by });
      toast(b.dataset.odSwitch === "on" ? "Auto-merge of small fixes is on." : "Auto-merge is off. Every fix waits for you.");
    } else {
      await post("/api/research-bot/ops/maint-switch", { resume: true, by });
      toast("Bot merging resumed.");
    }
  } catch (x) { toast(/403|admin/i.test(x.message) ? "Sign in as an admin to decide." : x.message); }
  loadOps(box);
  return true;
}

function css() {
  if (document.getElementById("od-css")) return;
  const s = document.createElement("style");
  s.id = "od-css";
  s.textContent = `
  .od-top { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; margin: 8px 0 18px; }
  .od-tile { border: var(--hair) solid var(--stroke); border-radius: 10px; padding: 12px 14px; display: grid; gap: 6px; }
  .od-tile b { font: 600 1.5rem/1.1 var(--sans); } .od-k { font-size: .75rem; color: var(--muted); }
  .od-on { color: var(--up); } .od-badtxt { color: var(--down); }
  .od-tile .btn { justify-self: start; }
  .od-pause { border-left: 3px solid var(--down); padding: 8px 12px; }
  .od-card { border: var(--hair) solid var(--stroke); border-radius: 12px; padding: 14px 16px; margin: 10px 0; }
  .od-card header { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
  .od-card h3 { margin: 8px 0 6px; font-size: 1.05rem; }
  .od-st-waiting { border-color: var(--accent-fill); } .od-st-reverted { border-color: var(--down); }
  .od-size { font: 600 .6875rem/1 var(--sans); padding: 4px 8px; border-radius: 999px; border: 1px solid; text-transform: uppercase; letter-spacing: .04em; }
  .od-small { color: var(--up); } .od-major { color: #d9a400; } .od-blocked { color: var(--down); }
  .od-status { font-weight: 600; font-size: .8125rem; }
  .od-debrief { display: grid; gap: 4px; margin: 8px 0; }
  .od-row { display: grid; grid-template-columns: 150px 1fr; gap: 10px; } .od-row dt { color: var(--muted); font-size: .8125rem; } .od-row dd { margin: 0; font-size: .875rem; }
  @media (max-width: 600px) { .od-row { grid-template-columns: 1fr; } }
  .od-act { display: flex; gap: 10px; margin-top: 10px; }
  .od-warn { color: #d9a400; } .od-bad { color: var(--down); }
  .od-issues { list-style: none; padding: 0; display: grid; gap: 6px; }
  .od-issues li { display: grid; grid-template-columns: 14px 1fr auto; gap: 10px; align-items: center; padding: 6px 0; border-top: var(--hair) solid var(--stroke); }
  .od-dot { width: 10px; height: 10px; border-radius: 50%; display: inline-block; } .od-dot-bad { background: var(--down); } .od-dot-new { background: var(--muted); }
  .od-rules { margin-top: 18px; }`;
  document.head.appendChild(s);
}
