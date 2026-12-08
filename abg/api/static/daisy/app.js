// DAISY dashboard - shell: routes, the nav, theme, the Deep dive switch, sign-in.
import { $, $$, api, post, state, toast, wireTips, esc } from "./ui.js";
import * as V from "./views.js";
import * as V2 from "./views2.js";
import * as B from "./bots.js";
import * as LAB from "./lab.js";
import { wireLive } from "./live.js";
import * as PL from "./play.js";
import * as ML from "./ml.js";
import { paperbook } from "./papertrack.js";

const ROUTES = {
  today: V.today, watchlist: V.watchlist, pitches: V.pitches, pitch: V.pitch, portfolio: V2.portfolio, scorecard: V.scorecard,
  explore: V2.explore, news: V2.news, research: V2.research, settings: V.settings, glossary: V.glossary,
  station: V2.station, thesis: V2.thesis, present: V2.present, bots: B.bots, bot: B.bot, testpitch: PL.testpitch, signals: PL.signals, ml: ML.ml, lab: LAB.lab, labtest: LAB.labtest, paperbook,
};
const NAV = { pitches: "pitch", pitch: "pitch", glossary: "settings", station: "station", thesis: "station", present: "station", bots: "research", bot: "research", testpitch: "pitch", signals: "signals", ml: "research", lab: "research", labtest: "research", paperbook: "research" };
const TITLES = { today: "Today", watchlist: "Watchlist", pitches: "Pitches", pitch: "Pitch", portfolio: "Portfolio", scorecard: "Scorecard",
  explore: "Explore", news: "News", research: "Strategy and research", settings: "Settings", glossary: "Glossary",
  station: "Thesis Station", thesis: "Thesis", present: "Present", bots: "Research bot", bot: "Research bot", testpitch: "Test pitch", signals: "Signals", ml: "The ML layer", lab: "Lab", labtest: "Strategy", paperbook: "Paper book" };
let seq = 0;

async function render() {
  const [name0 = "today", ...rest] = (location.hash.replace(/^#\/?/, "") || "today").split("/");
  const name = name0.split("?")[0];
  const view = ROUTES[name] ? name : "today";
  const mine = ++seq;
  for (const a of $$("[data-nav]")) {
    if (a.dataset.nav === (NAV[view] || view)) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  }
  $("#nav-links").classList.remove("open");
  $("#nav-menu").setAttribute("aria-expanded", "false");
  document.title = `${TITLES[view]} — DAISY Stock Intelligence Terminal`;
  const box = $("#view");
  document.documentElement.toggleAttribute("data-present", view === "present");
  box.setAttribute("aria-busy", "true");
  // after a short wait, clear the old page so a slow load never shows the previous name under a new address
  const slow = setTimeout(() => { if (mine === seq) box.innerHTML = `<section class="hero short"><div class="grid" style="width:100%"><div class="wide"><span class="caps eyebrow">${esc(TITLES[view])}${rest.length ? " · " + esc(decodeURIComponent(rest[0])) : ""}</span>
      <h1>Loading…</h1><p class="lede muted">Reading the desk's latest data.</p></div></div></section>`; }, 250);
  try {
    const html = await ROUTES[view](rest.map(decodeURIComponent), box);
    if (mine !== seq) return;                       // a newer navigation won
    if (typeof html === "string") box.innerHTML = html;
    V.afterRender?.(view, box);
    V2.afterRender?.(view, box);
    B.afterRender?.(view, box);
    PL.afterRender?.(view, box);
    ML.afterRender?.(view, box);
    LAB.afterRender?.(view, box);
    for (const im of $$("img[data-light]", box)) im.addEventListener("error", () => { if (im.src !== im.dataset.light) im.src = im.dataset.light; }, { once: true });
    wireTips(box);
    wireLive(view, box, rest.map(decodeURIComponent));
  } catch (e) {
    if (mine !== seq) return;
    box.innerHTML = `<section class="hero short"><div class="grid" style="width:100%"><div class="wide"><span class="caps eyebrow">Something went wrong</span>
      <h1>We couldn't load this page.</h1><p class="lede">${esc(e.message)}</p><p class="muted">The rest of the dashboard still works. Try again in a minute, or go back.</p>
      <p><button class="btn" id="retry" type="button">Try again</button> <a class="link-caps" href="#/today">Back to Today</a></p></div></div></section>`;
    $("#retry", box)?.addEventListener("click", render);
  } finally {
    clearTimeout(slow);
    box.removeAttribute("aria-busy");
  }
  if (!location.hash.includes("?keep")) { window.scrollTo(0, 0); $("#main").focus({ preventScroll: true }); }
}

// ------------------------------------------------------------------ theme, depth, menu
function setTheme(t) {
  document.documentElement.dataset.theme = t;
  try { localStorage.setItem("daisy-theme", t); } catch { /* private window */ }
}
function setDeep(on) {
  if (on) document.documentElement.dataset.deep = "1"; else delete document.documentElement.dataset.deep;
  $("#deep").setAttribute("aria-checked", on ? "true" : "false");
  try { localStorage.setItem("daisy-deep", on ? "1" : "0"); } catch { /* private window */ }
}
$("#theme").addEventListener("click", () => { setTheme(document.documentElement.dataset.theme === "light" ? "dark" : "light"); if ($("img[data-light]") || $(".chart")) render(); });
$("#deep").addEventListener("click", () => setDeep(document.documentElement.dataset.deep !== "1"));
$("#deep").setAttribute("aria-checked", document.documentElement.dataset.deep === "1" ? "true" : "false");
$("#nav-menu").addEventListener("click", () => {
  const open = $("#nav-links").classList.toggle("open");
  $("#nav-menu").setAttribute("aria-expanded", open ? "true" : "false");
});
$("#go-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const q = $("#go-q").value.trim().toUpperCase().replace(/[^A-Z0-9.\-]/g, "");
  if (!q) return;
  $("#go-q").value = ""; $("#go-q").blur();
  location.hash = `#/explore/${encodeURIComponent(q)}`;
});
document.addEventListener("keydown", (e) => {                       // "/" jumps to the ticker box, as on most terminals
  if (e.key !== "/" || e.metaKey || e.ctrlKey || e.altKey || /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || "")) return;
  e.preventDefault(); $("#go-q").focus();
});
document.addEventListener("keydown", (e) => { if (e.key === "Escape") { $("#nav-links").classList.remove("open"); $("#nav-menu").setAttribute("aria-expanded", "false"); } });

// soft parallax on the hero's drop; off under prefers-reduced-motion
const calm = window.matchMedia("(prefers-reduced-motion: reduce)");
let ticking = false;
window.addEventListener("scroll", () => {
  if (calm.matches || ticking) return;
  ticking = true;
  requestAnimationFrame(() => {
    const d = $(".drop");
    if (d) d.style.transform = `translate3d(0, ${Math.min(160, window.scrollY * 0.18)}px, 0)`;
    ticking = false;
  });
}, { passive: true });

// ------------------------------------------------------------------ sign-in (the token goes into an HttpOnly cookie; it is never kept in the page)
document.addEventListener("daisy:signin", () => { const d = $("#signin"); if (!d.open) d.showModal(); });
$("#signin-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const err = $("#signin-err");
  err.hidden = true;
  try {
    const r = await fetch("/api/auth/login", { method: "POST", headers: { "Content-Type": "application/json" },
      credentials: "same-origin", body: JSON.stringify({ token: $("#signin-token").value }) });
    if (!r.ok) throw new Error("That token was not accepted.");
    $("#signin-token").value = "";
    $("#signin").close();
    await boot();
  } catch (x) { err.textContent = x.message; err.hidden = false; }
});
export async function signOut() { await post("/api/auth/logout"); toast("Signed out."); location.hash = "#/today"; location.reload(); }

async function boot() {
  try {
    const me = await api("/api/auth/me");
    state.role = me.role; state.protected = me.protected;
    if (me.role === "none") { document.dispatchEvent(new CustomEvent("daisy:signin")); return; }
    state.glossary = await api("/api/stocks/glossary");
  } catch { /* render() will say what failed */ }
  await render();
}
window.addEventListener("hashchange", render);
boot();
