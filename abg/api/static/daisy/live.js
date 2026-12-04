// DAISY dashboard - live prices (display only). After a page renders, every stock symbol on it gets a small live
// price from /api/stocks/quotes (Alpaca's free IEX feed), refreshed each minute while the page stays open. The rules,
// signals and pitches still use the daily close, and the chip says so. Present mode is left alone so the demo path
// does not change while someone is presenting.
import { $, $$, api, esc, usd } from "./ui.js";

const SKIP = new Set(["present"]), EVERY = 60000;
let run = 0;
const symOf = (el) => { const m = String(el.dataset.liveSym || el.textContent || "").trim().match(/([A-Z][A-Z.]{0,5})$/); return m ? m[1] : null; };
const pageSym = (view, rest) => {
  if (view === "explore" && rest[0]) return String(rest[0]).toUpperCase();
  if ((view === "thesis" || view === "pitch") && rest[0]) { const m = String(rest[0]).match(/-([A-Z][A-Z.]{0,5})$/); return m ? m[1] : null; }
  return null;
};
const chg = (x) => (x == null ? "" : ` <span class="${x >= 0 ? "up" : "down"}">${x >= 0 ? "+" : "−"}${Math.abs(x * 100).toFixed(1)}%</span>`);

async function tick(box, mine, main) {
  if (mine !== run || !document.body.contains(box) || document.hidden) return;
  const spots = $$(".sym, [data-live-sym]", box).map((el) => [el, symOf(el)]).filter(([, s]) => s);
  const syms = [...new Set(spots.map(([, s]) => s).concat(main ? [main] : []))].slice(0, 60);
  if (!syms.length) return;
  let d;
  try { d = await api(`/api/stocks/quotes?symbols=${encodeURIComponent(syms.join(","))}`); } catch { return; }
  if (mine !== run || !d.available) return;
  for (const [el, s] of spots) {
    const q = d.quotes[s]; if (!q) continue;
    let chip = el.parentElement.querySelector(`:scope > .live-px[data-for="${s}"]`);
    if (!chip) { chip = document.createElement("span"); chip.className = "live-px num"; chip.dataset.for = s; el.after(chip); }
    chip.innerHTML = `${esc(usd(q.price))}${chg(q.change)} <span class="live-tag">live</span>`;
    chip.title = `Live price from ${d.source} at ${d.as_of} ET. The rules and signals use the daily close.`;
  }
  if (main) {
    const hero = $(".hero .wide, .hero", box), q = d.quotes[main];
    if (hero) {
      let line = $(".live-line", hero);
      if (!line) { line = document.createElement("p"); line.className = "live-line"; hero.appendChild(line); }
      line.innerHTML = q ? `<span class="live-dot"></span><b>${esc(main)} ${esc(usd(q.price))}</b>${chg(q.change)} today · live from ${esc(d.source)} at ${esc(d.as_of)} ET <span class="muted small">· prices elsewhere on this page are from the last close, and the rules use the close</span>`
        : `<span class="muted small">No live trade for ${esc(main)} yet today on ${esc(d.source)}: prices on this page are from the last close.</span>`;
    }
  }
}
export function wireLive(view, box, rest) {
  const mine = ++run;
  if (SKIP.has(view)) return;
  const main = pageSym(view, rest || []);
  tick(box, mine, main);
  const id = setInterval(() => { if (mine !== run) return clearInterval(id); tick(box, mine, main); }, EVERY);
}
