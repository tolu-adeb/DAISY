// "Stock lessons" / "Futures lessons": the search threads' running lessons files, read in plain English.
// Each point leads with a short headline; the technical rest stays one tap away. The ingredients table is drawn as bars.
import { $, api, esc, empty } from "./ui.js";

const ICON = { works: ["✓", "var(--up)"], closed: ["✕", "var(--down)"], limits: ["!", "var(--warn)"], next: ["→", "var(--accent)"], ingredients: ["◆", "var(--accent)"], log: ["•", "var(--muted)"], other: ["•", "var(--muted)"] };
const NAME = { works: "What works", closed: "What doesn't (closed)", limits: "What holds us back", next: "What we test next", ingredients: "Ingredients kept for mixes", log: "Batch by batch: learned → next" };

export const lessonsSection = (kind) => `<div id="lab-lessons" data-kind="${kind}"><p class="muted small">Loading what the search has learned.</p></div>`;

function points(s) {
  return `<ul class="ls-points">${s.items.map((i) => `<li><b>${esc(i.head)}</b>${i.more ? `<details><summary class="small muted">the detail</summary><p class="small muted">${esc(i.more)}</p></details>` : ""}</li>`).join("")}</ul>`;
}
function steps(s) {
  return `<ol class="ls-steps">${s.items.map((i) => `<li><span class="caps muted">${esc(i.tag)}</span><span class="small">${esc(i.learned)}</span>${i.next ? `<span class="small ls-then">→ ${esc(i.next)}</span>` : ""}</li>`).join("")}</ol>`;
}
function bars(s) {
  const t = s.table; if (!t) return "";
  const c = t.sharpe_col, top = Math.max(1, ...t.sharpe.filter((x) => x != null));
  const other = t.head.map((h, j) => j).filter((j) => j !== c && !/file/i.test(t.head[j]) && j > 0);
  return `<div class="ls-bars">${t.rows.map((r, i) => { const v = t.sharpe[i];
    return `<div class="ls-bar"><span class="ls-name">${esc(r[0])}</span><span class="ls-track">${v == null ? `<span class="small muted">not in data</span>` : `<i style="width:${Math.max(2, (100 * Math.max(0, v)) / top).toFixed(0)}%"></i><b class="num">${v.toFixed(2)}</b>`}</span>
      <span class="small muted">${other.map((j) => `${esc(t.head[j])}: ${esc(r[j] || "")}`).join(" · ")}</span></div>`; }).join("")}</div>`;
}
function box(o) {
  if (o.missing) return empty(`not in data: the lessons file for ${esc(o.kind)} is not on this server yet.`);
  const secs = o.sections.map((s) => { const [ic, col] = ICON[s.kind] || ICON.other;
    return `<div class="ls-sec ls-${s.kind}" style="--ls:${col}"><h3><span class="ls-ic">${ic}</span> ${esc(NAME[s.kind] || s.title)}</h3>
      ${s.plain ? `<p class="small">${esc(s.plain)}</p>` : ""}${s.note ? `<p class="small muted">${esc(s.note)}</p>` : ""}
      ${s.kind === "log" ? steps(s) : s.kind === "ingredients" ? bars(s) : points(s)}</div>`; }).join("");
  const words = o.words.length ? `<details class="ls-words" open><summary><b>Words used here</b></summary><dl>${o.words.map((w) => `<dt>${esc(w.term)}</dt><dd class="small">${esc(w.means)}</dd>`).join("")}</dl></details>` : "";
  return `<p class="small">${esc(o.title)}. Read straight from <code>${esc(o.file)}</code>, which the search updates after every batch, so this page is always current. Tap "the detail" for the numbers.</p>
    <div class="ls-grid"><div>${secs}</div><aside>${words}</aside></div>`;
}
export async function loadLessons(host0) {
  const host = $("#lab-lessons", host0);
  if (!host) return;
  try { host.innerHTML = box(await api(`/api/research-bot/lab/lessons?kind=${host.dataset.kind}`)); } catch (e) { host.innerHTML = empty(`not in data: ${e.message}`); }
}
