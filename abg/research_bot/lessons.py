"""The search threads' running lessons (docs/lessons-stocks.md, docs/lessons-futures.md) read for the Lab's lessons tabs.
The files stay as technical as the search needs; this splits them into sections, gives each point a short headline (its
bold lead or first sentence, brackets dropped) with the technical rest kept as detail, turns the batch log into
"learned -> next" steps, reads the ingredients table, and lists the jargon the file uses with a plain meaning.
Read only; a missing file reads "not in data"."""
from __future__ import annotations

import re
from pathlib import Path

DOCS = Path(__file__).resolve().parents[2] / "docs"
FILES = {"stocks": "lessons-stocks.md", "futures": "lessons-futures.md"}

# section kind by heading words, and what that kind means in one plain line
KINDS = [("paper", r"paper taught|learned from paper|from paper"), ("works", r"works|holds"), ("closed", r"does ?n[o']t|doesn't|closed"), ("limits", r"limit"),
         ("next", r"next|adapt"), ("ingredients", r"ingredient"), ("log", r"latest|log")]
PLAIN_KIND = {"paper": "What forward paper trading showed that the back-tests did not: real costs, data gaps, and which kinds of edge hold up live. Written weekly. No rule is changed because of it.",
              "works": "Ideas that made money in back-tests that were written down before they ran.",
              "closed": "Ideas tested and dropped. They lost money after costs or were luck. They are not tried again.",
              "limits": "What still holds the search back.",
              "next": "How the next tests are being chosen from what was learned.",
              "ingredients": "Weak-alone books kept because they move differently, so a mix can use them. Longer bar = higher Sharpe.",
              "log": "One line per batch: what it taught, then what the next batch does about it. Newest last.",
              "other": ""}

# jargon -> plain meaning; only the words a file actually uses are shown
GLOSSARY = [
    (r"\bSharpe\b", "Sharpe", "Return per unit of bumpiness. SPY is about 0.6; our goal is 1.2; 2.0 is the stretch."),
    (r"\bdrop\b|\bdd\b|drawdown", "Worst drop", "The biggest fall from a high point before recovering. Our limit is -20%."),
    (r"\bbeta\b", "Beta", "How much a book moves with the market. Negative in down months means it cushions a crash."),
    (r"\bhedg", "Hedge", "A small opposite position (here SPY) held to cancel out market moves."),
    (r"\bshorts?\b", "Short", "Betting a price falls: sell borrowed shares now, buy them back later."),
    (r"Form D", "Form D", "A notice a company files when it sells shares privately. New shares coming tends to push the price down."),
    (r"8-K", "8-K", "A filing a company must make when something important happens (each item number is a kind of event)."),
    (r"10-K|10-Q|10-K/Q", "10-K / 10-Q", "Yearly and quarterly reports with the accounts."),
    (r"\bNT\b|late fil", "Late filing", "A notice that a company will miss its report deadline, often a bad sign."),
    (r"burn", "Cash burn", "A company losing cash each year; it usually has to raise more by selling shares."),
    (r"pre-registered|set up before", "Pre-registered", "The rule and pass mark were written down before the test ran, so it can't be tuned to the answer."),
    (r"hindsight", "Hindsight", "Picked after seeing results, so the back-test flatters it. Only paper trading can prove it."),
    (r"holdout|exam", "Exam", "One look at data kept aside, or nearby settings, to check a result wasn't luck."),
    (r"neighbour", "Neighbour", "A nearby setting of the same rule. A real edge should survive small changes."),
    (r"walk-forward", "Walk-forward", "Fit on the past, test on the next year, step forward, repeat: no peeking."),
    (r"\bcorr", "Correlation", "How alike two books move: 1 = the same, 0 = unrelated. Low is good for mixing."),
    (r"\bnull\b", "Null", "What pure chance would give. Beating it is the minimum."),
    (r"\bmix", "Mix", "Several books run together. Counted as hindsight because the parts were picked after the results."),
    (r"owner veto", "Owner veto", "Toluwani put it on paper even though it narrowly missed a rule."),
    (r"\bpaper\b", "Paper trading", "Running the rule forward with pretend money. The only clean exam."),
    (r"\bNQ\b", "NQ", "Nasdaq-100 futures (tech-heavy)."),
    (r"\bES\b", "ES", "S&P 500 futures."),
    (r"\bSPY\b", "SPY", "The S&P 500 fund: the market we must beat."),
    (r"\bVWAP\b", "VWAP", "The day's average price weighted by volume."),
    (r"scalp", "Scalp", "A trade held for minutes. Costs eat small gains."),
    (r"\bpoints?\b|\bpts\b", "Point", "One NQ point is $20 a contract (ES: $50)."),
    (r"\bgamma\b", "Dealer gamma", "How options dealers must buy or sell as prices move; can push or calm the market."),
]


def _kind(title: str) -> str:
    return next((k for k, rx in KINDS if re.search(rx, title, re.I)), "other")


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("**", "").replace("`", "")).strip()


def _head(raw: str) -> tuple[str, str]:
    """Headline + the technical rest. Headline = the bold lead, else the first sentence with brackets dropped."""
    m = re.match(r"\*\*(.+?)\*\*\s*(.*)", raw)
    if m:
        return _clean(m.group(1)), _clean(m.group(2))
    s = _clean(raw)
    m = re.match(r"(.+?\.)(\s|$)(.*)", s)
    first, rest = (m.group(1), m.group(3)) if m else (s, "")
    head = re.sub(r"\s*\([^)]*\)", "", first).strip()
    if len(head) > 110 and ":" in head:
        head = head.split(":", 1)[0] + "."
    if len(head) > 140:                                          # a long list: its first three entries
        head = ", ".join(head.split(", ")[:3]) + " and others."
    return head, s if head != first else rest


def _log(raw: str) -> dict:
    s = _clean(raw)
    m = re.match(r"(b\d+|\d+|[^:]{1,40}):\s*(.*)", s)
    tag, body = (m.group(1), m.group(2)) if m else ("", s)
    tag = re.sub(r"^b?(\d+)$", r"Batch \1", tag)
    learned, _, nxt = body.partition("->")
    return {"tag": tag, "learned": learned.strip(), "next": nxt.strip()}


def _num(s: str) -> float | None:
    m = re.search(r"-?\d+(\.\d+)?", s)
    return float(m.group(0)) if m else None


def parse(text: str) -> dict:
    title, intro, sections, cur = "", [], [], None
    for line in text.splitlines():
        if line.startswith("# "):
            title = _clean(line[2:])
        elif line.startswith("## "):
            k = _kind(line)
            cur = {"title": _clean(line[3:]), "kind": k, "plain": PLAIN_KIND[k], "items": [], "table": None}
            sections.append(cur)
        elif cur is None:
            if line.strip():
                intro.append(line.strip())
        elif line.startswith("|"):
            cells = [_clean(c) for c in line.strip().strip("|").split("|")]
            if all(re.fullmatch(r":?-+:?", c) for c in cells):
                continue
            if cur["table"] is None:
                cur["table"] = {"head": cells, "rows": []}
            else:
                cur["table"]["rows"].append(cells)
        elif re.match(r"\s*(-|\d+\.)\s", line):
            cur["items"].append(re.sub(r"^\s*(-|\d+\.)\s+", "", line))
        elif line.strip() and cur["items"]:                      # wrapped line of the last point
            cur["items"][-1] += " " + line.strip()
        elif line.strip() and cur["table"] is None:
            cur["note"] = _clean(cur.get("note", "") + " " + line)
    for s in sections:
        s["items"] = [_log(r) if s["kind"] == "log" else dict(zip(("head", "more"), _head(r))) for r in s["items"]]
    for s in sections:                                           # the ingredients table as bars: Sharpe column read as a number
        t = s["table"]
        if t:
            col = next((i for i, h in enumerate(t["head"]) if "sharpe" in h.lower()), None)
            t["sharpe_col"] = col
            t["sharpe"] = [(_num(r[col]) if col is not None and col < len(r) else None) for r in t["rows"]]
    words = [{"term": name, "means": means} for rx, name, means in GLOSSARY if re.search(rx, text, re.I if name not in ("NQ", "ES", "SPY", "VWAP", "8-K") else 0)]
    return {"title": title, "intro": _clean(" ".join(intro)), "sections": sections, "words": words}


def view(kind: str) -> dict:
    f = DOCS / FILES.get(kind, "")
    if kind not in FILES or not f.is_file():
        return {"kind": kind, "missing": True, "note": "not in data"}
    out = parse(f.read_text())
    paper = next((s for s in out["sections"] if s["kind"] == "paper"), None)
    return {"kind": kind, "file": f"docs/{f.name}", **out,
            "paper": paper or {"kind": "paper", "title": "What paper taught us", "plain": PLAIN_KIND["paper"], "items": [], "missing": True,
                               "note": "not in data: the first weekly entry is written once there are a few weeks of paper results."}}
