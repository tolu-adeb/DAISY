"""The Lab's strategy builder: a summary (pasted, or read from an uploaded PDF, Word or text file) becomes a strategy
card that maps onto test engines DAISY already has; a free comparison with what was tested before; and, after an admin's
yes, a registered build that the batch runner tests under the same rules as every batch (scripts/lab_build.py).

UNTESTED feature (Dec 5 2026): built on the test site first. Nothing here runs a test, sends an order or changes a rule:
  * reading a summary only proposes a card; the reader edits it;
  * comparing costs no trial: it only reads results already stored;
  * a build runs only after an admin approves it, and is registered (fingerprint, ledger count, evidence bar, written to a
    hash-chained log) before any return is computed. Its ledger row is committed by a research thread like any batch's.
Uploaded files stay in <data>/research_bot/lab_uploads/ (never the repo). Research, not advice.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ENGINE_VERSION = "lab-build-1"
MAX_UPLOAD = 5 * 1024 * 1024
MAX_TEXT = 20_000
SECTORS = ["XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY"]
STYLES = ["SPY", "QQQ", "IWM", "DIA", "EFA", "EEM", "TLT", "IEF", "GLD"]
CAL_SYMBOLS = ["SPY", "QQQ", "IWM", "TLT", "IEF", "GLD"] + SECTORS
EVENTS = {"late_filer": "NT 10-K / NT 10-Q: a company says its report will be late",
          "shelf": "S-3 shelf registrations", "form_d": "Form D private offerings",
          "followon": "follow-on share offerings (424B4 after the first)", "lockup": "IPO lockup ends (first 424B4 + 180 days)"}

# each kind: what it means, its parameters (default, min, max or choices) and the data it uses
KINDS = {
    "calendar": {"words": "Calendar timing: hold one ETF on certain days of the month",
                 "data": "daily ETF closes: in data",
                 "params": {"symbol": ("SPY", CAL_SYMBOLS), "days_before_month_end": (4, 0, 10), "days_after_month_start": (0, 0, 10),
                            "side": ("long", ["long", "short"])}},
    "etf_rotation": {"words": "ETF rotation: each period hold the best-performing ETFs of a group",
                     "data": "daily ETF closes: in data",
                     "params": {"universe": ("sectors", ["sectors", "styles"]), "lookback_days": (126, 21, 252), "skip_days": (0, 0, 21),
                                "top_n": (3, 1, 5), "rebalance": ("monthly", ["monthly", "weekly"]), "trend_filter_days": (0, 0, 250)}},
    "stock_momentum": {"words": "Stock momentum: buy the stocks that rose most (optionally short those that fell most)",
                       "data": "daily stock closes and volumes (clean pool): in data",
                       "params": {"lookback_days": (252, 21, 252), "skip_days": (21, 0, 21), "top_pct": (10, 2, 30),
                                  "side": ("long", ["long", "long_short"]), "rebalance": ("monthly", ["monthly", "weekly"]), "hedge_spy": (True, [True, False])}},
    "stock_reversal": {"words": "Short-term reversal: buy the stocks that fell most over the last few days",
                       "data": "daily stock closes and volumes (clean pool): in data",
                       "params": {"lookback_days": (5, 1, 21), "bottom_pct": (5, 1, 20), "hold_days": (5, 1, 21), "hedge_spy": (True, [True, False])}},
    "event": {"words": "SEC filing events: trade a stock for some days after a filing",
              "data": "EDGAR filing index and daily stock closes: in data for the listed events",
              "params": {"event": ("late_filer", list(EVENTS)), "hold_days": (20, 5, 40), "side": ("short", ["short", "long"])}},
}
NOT_IN_DATA = (("option", "options prices"), ("implied vol", "options prices"), ("crypto", "crypto prices"), ("bitcoin", "crypto prices"),
               ("futures", "futures prices"), ("forex", "currency prices"), ("short interest", "short interest"), ("borrow fee", "borrow fees"),
               ("order book", "order book data"), ("level 2", "order book data"), ("tick data", "tick data"), ("intraday", "intraday stock bars (index ETFs only)"),
               ("earnings estimate", "analyst estimates"), ("sentiment", "news and social sentiment history"), ("fundamental", "company fundamentals history"),
               ("p/e", "company fundamentals history"), ("book value", "company fundamentals history"))


# --------------------------------------------------------------------------- reading a document
def read_upload(data_dir: Path, name: str, b64: str) -> dict:
    """Text from an uploaded file (PDF, .docx, .txt, .md). The file is kept in the data folder only. A scanned PDF
    (pictures of pages, no text layer) reads "could not read" rather than a guess."""
    name = re.sub(r"[^\w.-]", "_", str(name or "upload"))[-80:]
    try:
        raw = base64.b64decode(b64 or "", validate=True)
    except ValueError:
        raise ValueError("the file did not arrive whole: try again")
    if not raw:
        raise ValueError("the file is empty")
    if len(raw) > MAX_UPLOAD:
        raise ValueError(f"the file is {len(raw) / 1e6:.1f} MB; the limit is {MAX_UPLOAD // 1_000_000} MB")
    ext = name.lower().rsplit(".", 1)[-1] if "." in name else ""
    sha = hashlib.sha256(raw).hexdigest()[:16]
    folder = Path(data_dir) / "research_bot" / "lab_uploads"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{sha}_{name}").write_bytes(raw)
    text, why = "", None
    try:
        if ext == "pdf" or raw[:5] == b"%PDF-":
            from pypdf import PdfReader
            pages = PdfReader(io.BytesIO(raw)).pages
            text = "\n".join((p.extract_text() or "") for p in pages[:60])
            if len(text.strip()) < 40:
                why = "could not read: this PDF has no text layer (it looks scanned). Paste the text instead."
        elif ext in ("xlsx", "xls"):
            why = "could not read: Excel files are not supported yet. Save the sheet as CSV and upload that."
        elif ext == "docx" or raw[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                xml = z.read("word/document.xml").decode("utf-8", "replace")
            xml = re.sub(r"</w:p>", "\n", xml)
            text = re.sub(r"<[^>]+>", "", xml)
            text = re.sub(r"&amp;", "&", re.sub(r"&lt;", "<", re.sub(r"&gt;", ">", text)))
        elif ext in ("txt", "md", "csv", "tsv", "") or raw[:1].isascii():
            text = raw.decode("utf-8", "replace")
        else:
            why = f"could not read: .{ext} files are not supported (PDF, Word .docx, .txt or .md)"
    except Exception as e:  # noqa: BLE001 - a broken file reads as "could not read", never a guess
        why = f"could not read this file ({type(e).__name__})"
    text = text.strip() if ext in ("csv", "tsv") else re.sub(r"[ \t]+", " ", text).strip()
    return {"file": name, "sha": sha, "bytes": len(raw), "text": "" if why else text[:MAX_TEXT], "truncated": len(text) > MAX_TEXT,
            "could_not_read": why}


# --------------------------------------------------------------------------- the strategy card
def normalize(spec: dict) -> tuple[dict, list[str]]:
    """A clean card: known kind, every parameter inside its range (out-of-range values are clamped and reported)."""
    errs = []
    kind = str((spec or {}).get("kind") or "")
    if kind not in KINDS:
        return {"kind": "none", "params": {}}, [f"not a kind the Lab can build yet: it needs a new test script"]
    out = {}
    for k, d in KINDS[kind]["params"].items():
        v = (spec.get("params") or {}).get(k, d[0])
        if isinstance(d[1], list):
            if isinstance(d[0], bool):
                v = str(v).lower() in ("true", "1", "yes") if not isinstance(v, bool) else v
            if v not in d[1]:
                errs.append(f"{k}: {v!r} is not one of {d[1]}; set to {d[0]!r}")
                v = d[0]
        else:
            try:
                v = int(round(float(v)))
            except (TypeError, ValueError):
                errs.append(f"{k}: {v!r} is not a number; set to {d[0]}")
                v = d[0]
            if not d[1] <= v <= d[2]:
                errs.append(f"{k}: {v} is outside {d[1]} to {d[2]}; clamped")
                v = max(d[1], min(d[2], v))
        out[k] = v
    return {"kind": kind, "params": out}, errs


def fingerprint(card: dict) -> str:
    return hashlib.sha256(json.dumps({"engine": ENGINE_VERSION, **card}, sort_keys=True).encode()).hexdigest()[:16]


def describe(card: dict) -> str:
    k, p = card.get("kind"), card.get("params") or {}
    if k == "calendar":
        return (f"{'Buy' if p['side'] == 'long' else 'Short'} {p['symbol']} for the last {p['days_before_month_end']} sessions of each month"
                + (f" and the first {p['days_after_month_start']} of the next" if p["days_after_month_start"] else "") + "; cash otherwise.")
    if k == "etf_rotation":
        return (f"Each {'month' if p['rebalance'] == 'monthly' else 'week'}, hold the {p['top_n']} {'sector' if p['universe'] == 'sectors' else 'style and asset-class'} ETFs with the best return over "
                f"{p['lookback_days']} sessions{f' (skipping the last {p['skip_days']})' if p['skip_days'] else ''}, equal weight"
                + (f"; move to TLT when SPY is under its {p['trend_filter_days']}-day average" if p["trend_filter_days"] else "") + ".")
    if k == "stock_momentum":
        return (f"Each {'month' if p['rebalance'] == 'monthly' else 'week'}, buy the top {p['top_pct']}% of liquid stocks by {p['lookback_days']}-session return"
                f"{f' skipping the last {p['skip_days']}' if p['skip_days'] else ''}" + (f", short the bottom {p['top_pct']}%" if p["side"] == "long_short" else "")
                + (", hedged with SPY" if p["hedge_spy"] and p["side"] == "long" else "") + ".")
    if k == "stock_reversal":
        return (f"Each day, buy the bottom {p['bottom_pct']}% of liquid stocks by {p['lookback_days']}-session return and hold {p['hold_days']} sessions"
                + (", hedged with SPY" if p["hedge_spy"] else "") + ".")
    if k == "event":
        return f"{'Short' if p['side'] == 'short' else 'Buy'} each stock after a {EVENTS[p['event']]} filing for {p['hold_days']} sessions, 2% each, hedged with SPY."
    return "Not a kind the Lab can build yet: it needs a new test script."


def _num(text: str, pats: list[str], default=None):
    for p in pats:
        m = re.search(p, text)
        if m:
            return float(m.group(1))
    return default


def read_keywords(text: str) -> dict:
    """The plain reader: keywords and numbers. Used when the site's AI is off or fails, and always as a cross-check."""
    t = f" {str(text or '').lower()} "
    months = _num(t, [r"(\d+)[- ]month (?:return|momentum|performance|lookback|high)", r"past (\d+) months", r"last (\d+) months"])
    days = _num(t, [r"(\d+)[- ]day (?:return|momentum|performance|lookback|low|high|drop|decline)", r"past (\d+) (?:trading )?days", r"last (\d+) (?:trading )?days"])
    hold = _num(t, [r"hold(?:ing)?(?: it| them| for| period of)?(?: for)? (\d+) (?:trading )?days", r"(\d+)[- ]day hold"])
    top = _num(t, [r"top (\d+)(?!%)", r"best (\d+)", r"(\d+) best"])
    pct = _num(t, [r"top (\d+)%", r"(\d+)% of", r"bottom (\d+)%", r"worst (\d+)%"])
    look = int(months * 21) if months else int(days) if days else None
    kind, params = None, {}
    if any(w in t for w in ("late filer", "nt 10-k", "nt 10-q", "late filing", "s-3", "shelf", "form d", "private placement", "follow-on", "secondary offering",
                            "lockup", "lock-up", "8-k", "sec filing", "edgar")):
        kind = "event"
        ev = ("lockup" if "lock" in t else "followon" if ("follow-on" in t or "secondary" in t) else "form_d" if ("form d" in t or "private" in t)
              else "shelf" if ("s-3" in t or "shelf" in t) else "late_filer")
        params = {"event": ev, "hold_days": hold or 20, "side": "long" if re.search(r"\b(buy|long)\b", t) and "short" not in t else "short"}
    elif any(w in t for w in ("month-end", "month end", "turn of the month", "turn-of-the-month", "end of the month", "last days of the month")) or re.search(
            r"(?:last|first) \d+ (?:trading )?(?:days|sessions) of (?:each|every|the) month", t):
        sym = next((s for s in CAL_SYMBOLS if f" {s.lower()} " in t or f" {s.lower()}," in t or f"({s.lower()})" in t), "SPY")
        params = {"symbol": sym, "days_before_month_end": int(_num(t, [r"last (\d+) (?:trading )?days", r"(\d+) days before"], 4)),
                  "days_after_month_start": int(_num(t, [r"first (\d+) (?:trading )?days"], 0)), "side": "short" if " short " in t else "long"}
        kind = "calendar"
    elif any(w in t for w in ("sector", "etf rotation", "rotate", "rotation", "asset class")):
        kind = "etf_rotation"
        params = {"universe": "styles" if any(w in t for w in ("asset class", "bond", "gold", "international")) else "sectors",
                  "lookback_days": look or 126, "top_n": int(top) if top else 3, "rebalance": "weekly" if "week" in t else "monthly",
                  "trend_filter_days": int(_num(t, [r"(\d+)[- ]day (?:moving )?average", r"(\d+)[- ]day sma", r"(\d+)[- ]dma"], 0))}
    elif not any(w in t for w in ("momentum", "relative strength", "trend following")) and any(w in t for w in ("reversal", "mean reversion", "mean-reversion", "oversold", "biggest losers", "fell the most", "dip", "pullback",
                                "biggest drop", "biggest decline", "fell most", "dropped the most", "worst performers", "-day drop", "-day decline")):
        kind = "stock_reversal"
        params = {"lookback_days": look or 5, "bottom_pct": int(pct) if pct else 5, "hold_days": hold or 5, "hedge_spy": "unhedged" not in t}
    elif any(w in t for w in ("momentum", "relative strength", "winners", "trend following", "rose the most", "best performing stocks", "52-week high")):
        kind = "stock_momentum"
        params = {"lookback_days": look or 252, "skip_days": 21 if ("skip" in t or "excluding the last month" in t) else 0, "top_pct": int(pct) if pct else 10,
                  "side": "long_short" if ("short the" in t or "long-short" in t or "long/short" in t) else "long",
                  "rebalance": "weekly" if "week" in t else "monthly", "hedge_spy": not ("unhedged" in t or "no hedge" in t)}
    missing = sorted({what for w, what in NOT_IN_DATA if w in t})
    card, errs = normalize({"kind": kind, "params": params}) if kind else ({"kind": "none", "params": {}}, ["no building block matched the summary"])
    return {**card, "by": "keywords", "not_in_data": missing, "notes": errs}


AI_SYSTEM = ("You turn a trading strategy summary into a JSON card for a back-test engine. Kinds and parameters: "
             + json.dumps({k: {p: (d[1] if isinstance(d[1], list) else [d[1], d[2]]) for p, d in v["params"].items()} for k, v in KINDS.items()})
             + f". event values mean: {json.dumps(EVENTS)}. If the strategy fits none of the kinds, use kind \"none\". "
             "Reply with JSON only: {\"kind\": ..., \"params\": {...}, \"not_in_data\": [data the summary needs that is not daily US stock/ETF closes "
             "or SEC filings], \"why\": one sentence on the mapping and anything the card cannot express}.")


def read_ai(text: str, settings) -> tuple[dict | None, str]:
    """The site's AI reader (Claude), only when AI is on and a key is set. Its card is checked by normalize().
    Returns (card or None, a plain reason shown on the card)."""
    if not getattr(settings, "ai_enabled", False):
        return None, "the site AI is off on this server, so keywords read it"
    if not getattr(settings, "anthropic_api_key", None):
        return None, "no AI key on this server, so keywords read it"
    import httpx
    body = {"model": settings.anthropic_model, "max_tokens": 600, "system": AI_SYSTEM, "messages": [{"role": "user", "content": text[:MAX_TEXT]}]}
    try:
        r = httpx.post(f"{settings.anthropic_base_url.rstrip('/')}/v1/messages", json=body, timeout=40.0,
                       headers={"x-api-key": settings.anthropic_api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
        out = "".join(b.get("text", "") for b in r.json().get("content") or [] if b.get("type") == "text")
        m = re.search(r"\{.*\}", out, re.S)
        if r.status_code != 200:
            return None, f"the AI did not answer (HTTP {r.status_code}), so keywords read it"
        j = json.loads(m.group(0)) if m else None
    except Exception as e:  # noqa: BLE001 - optional: the keyword reader still answers
        return None, f"the AI did not answer ({type(e).__name__}), so keywords read it"
    if not isinstance(j, dict):
        return None, "the AI's reply was not a card, so keywords read it"
    card, errs = normalize(j)
    return {**card, "by": "AI", "not_in_data": [str(x)[:80] for x in (j.get("not_in_data") or [])][:8], "notes": errs, "why": str(j.get("why") or "")[:400]}, "read by the site AI and cross-checked with keywords"


def read_summary(text: str, settings=None) -> dict:
    text = str(text or "").strip()[:MAX_TEXT]
    if len(text) < 20:
        raise ValueError("Paste a summary of a sentence or more, or upload a file.")
    kw = read_keywords(text)
    ai, how = read_ai(text, settings) if settings is not None else (None, "keywords only")
    if ai and ai["kind"] == "none":
        how = "the AI found no buildable kind; keywords read it"
    card = ai if ai and ai["kind"] != "none" else kw
    card["reader"] = how
    card["not_in_data"] = sorted(set(card.get("not_in_data") or []) | set(kw["not_in_data"]))
    card["keyword_reading"] = {"kind": kw["kind"], "params": kw["params"]} if ai else None
    return finish(card)


def finish(card: dict) -> dict:
    c, errs = normalize(card)
    k = KINDS.get(c["kind"])
    return {**card, **c, "notes": list(dict.fromkeys((card.get("notes") or []) + errs)), "words": describe(c),
            "kind_words": k["words"] if k else "Needs a new test script", "data": k["data"] if k else "to be checked",
            "buildable": bool(k), "fingerprint": fingerprint(c) if k else None, "trials": 1 if k else 0,
            "param_ranges": {p: ({"choices": d[1]} if isinstance(d[1], list) else {"min": d[1], "max": d[2]}) for p, d in (k["params"].items() if k else [])}}


# --------------------------------------------------------------------------- compare (free: reads stored results only)
FAMILY_FILES = {"calendar": ("etf3", "etf_books", "calendar", "month", "batch12", "batch13"), "etf_rotation": ("rotation", "sector", "etf", "flow"),
                "stock_momentum": ("mom", "stock_batch", "stock_ls", "composite", "resid"), "stock_reversal": ("rev", "resid", "stock_ls"),
                "event": ("batch22", "batch24", "batch25", "batch28", "batch30", "late_filer", "sale", "dilution", "supply")}
LEADERS = ("blend_v25a", "blend_v24", "blend_v29")


def compare(card: dict, tests: list[dict]) -> dict:
    """The closest stored results for the card's family and the current leaders, side by side. Costs no trial."""
    keys = FAMILY_FILES.get(card.get("kind"), ())

    def row(t):
        g = t.get("pf_goal") or {}
        return {"id": t["id"], "name": (t.get("card") or {}).get("plain_name") or t["name"], "batch": t.get("batch"), "sharpe": t.get("headline", t.get("sharpe")),
                "cagr": t.get("cagr"), "spy_cagr": t.get("spy_cagr"), "pf_monthly": g.get("monthly"), "max_dd": t.get("max_dd"), "t": t.get("t"), "t_bar": t.get("t_bar"),
                "verdict": t.get("verdict"), "group": (t.get("card") or {}).get("group")}
    fam = [t for t in tests if any(k in f"{t['file']} {t['name']}".lower() for k in keys)]
    fam.sort(key=lambda t: -(t.get("headline") if t.get("headline") is not None else -9))
    lead = [t for n in LEADERS for t in tests if t["name"] == n][:3]
    return {"family": [row(t) for t in fam[:6]], "family_count": len(fam), "leaders": [row(t) for t in lead],
            "note": "Stored results only: comparing costs no trial. A build adds one trial and is scored on the same rules."}


# --------------------------------------------------------------------------- approved builds (the runner's second queue)
def builds_dir(data_dir: Path) -> Path:
    d = Path(data_dir) / "research_bot" / "lab_builds"
    d.mkdir(parents=True, exist_ok=True)
    return d


def save_build(data_dir: Path, rid: str, card: dict, by: str) -> dict:
    c, errs = normalize(card)
    if c["kind"] not in KINDS:
        raise ValueError("this card is not a kind the Lab can build: it needs a new test script")
    b = {"id": rid, "card": c, "words": describe(c), "fingerprint": fingerprint(c), "engine": ENGINE_VERSION, "trials": 1,
         "status": "approved", "approved_by": by or "admin", "approved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
         "note": "Waits for the batch runner on the test site. It is registered (fingerprint, ledger count, bar) just before it runs."}
    (builds_dir(data_dir) / f"{rid}.json").write_text(json.dumps(b, indent=1))
    return b


def builds(data_dir: Path) -> dict:
    out = {}
    for f in sorted(builds_dir(data_dir).glob("*.json")):
        try:
            out[f.stem] = json.loads(f.read_text())
        except ValueError:
            continue
    return out


# --------------------------------------------------------------------------- track record check (a past trade log)
LOG_COLS = {"date": ("date", "entry_date", "open_date", "time", "datetime", "entry time", "opened"), "ticker": ("ticker", "symbol", "sym", "stock"),
            "side": ("side", "direction", "action", "type", "position"), "entry": ("entry", "entry_price", "buy", "open", "open_price", "price in", "entry px"),
            "exit": ("exit", "exit_price", "sell", "close", "close_price", "price out", "exit px"),
            "exit_date": ("exit_date", "close_date", "exit time", "closed", "date out"), "size": ("size", "qty", "quantity", "shares", "amount")}
LOG_LABEL = "Past log, not pre-registered: a track record check, never a pass. It cannot pass the rules on its own."


def parse_log(text: str) -> tuple[list[dict], list[str]]:
    """Rows of a CSV trade log or signal list. Column names are matched loosely; the reader confirms the rows."""
    import csv
    lines = [ln for ln in str(text or "").splitlines() if ln.strip()]
    if len(lines) < 2:
        raise ValueError("the log needs a header row and at least one trade")
    rd = csv.DictReader(io.StringIO("\n".join(lines)), delimiter="\t" if lines[0].count("\t") > lines[0].count(",") else ",")
    heads = {h: h.strip().lower() for h in rd.fieldnames or []}
    pick = {k: next((h for h, low in heads.items() if low in names), None) for k, names in LOG_COLS.items()}
    if not pick["date"] or not pick["ticker"]:
        raise ValueError("could not find a date and a ticker column (expected names like date, ticker, side, entry, exit)")
    rows, warns = [], []
    for i, r in enumerate(rd, 2):
        def num(k):
            v = str(r.get(pick[k]) or "").replace("$", "").replace(",", "").strip() if pick[k] else ""
            try:
                return float(v) if v else None
            except ValueError:
                return None
        side = str(r.get(pick["side"]) or "long").strip().lower() if pick["side"] else "long"
        side = "short" if side.startswith(("short", "sell short", "s")) and not side.startswith("sell to close") else "long"
        try:
            d = datetime.fromisoformat(str(r.get(pick["date"])).strip().replace("/", "-")[:19]).date().isoformat()
        except ValueError:
            try:
                d = datetime.strptime(str(r.get(pick["date"])).strip()[:10], "%m-%d-%Y").date().isoformat()
            except ValueError:
                warns.append(f"line {i}: date {r.get(pick['date'])!r} not read")
                continue
        xd = None
        if pick["exit_date"] and r.get(pick["exit_date"]):
            try:
                xd = datetime.fromisoformat(str(r.get(pick["exit_date"])).strip().replace("/", "-")[:19]).date().isoformat()
            except ValueError:
                warns.append(f"line {i}: exit date not read")
        t = re.sub(r"[^A-Z.]", "", str(r.get(pick["ticker"]) or "").upper())
        if not t:
            warns.append(f"line {i}: no ticker")
            continue
        rows.append({"line": i, "date": d, "ticker": t, "side": side, "entry": num("entry"), "exit": num("exit"), "exit_date": xd, "size": num("size")})
    return rows[:2000], warns[:50]


def check_log(rows: list[dict], frame, cost_bps: float = 10.0, hold_days_if_no_exit: int = 1) -> dict:
    """Replay each logged trade on DAISY's own daily bars (``frame(sym)`` -> DataFrame with high/low/close by day).
    A logged price outside that day's low-high range is an impossible fill; a ticker or day without bars is unmatched.
    Missing prices are taken at that day's close. Costs ``cost_bps`` a side."""
    out, unmatched, impossible = [], [], []
    cache: dict = {}
    for r in rows:
        f = cache.get(r["ticker"])
        if f is None:
            try:
                f = frame(r["ticker"])
            except Exception:  # noqa: BLE001
                f = None
            cache[r["ticker"]] = f if f is not None else False
        if f is None or f is False or len(f) == 0:
            unmatched.append({**r, "why": "no bars for this ticker"})
            continue
        days = [str(x)[:10] for x in f.index]
        if r["date"] not in days:
            unmatched.append({**r, "why": "no bar on the entry day (not a trading day, or before the data starts)"})
            continue
        i = days.index(r["date"])
        j = days.index(r["exit_date"]) if r.get("exit_date") in days else min(len(days) - 1, i + hold_days_if_no_exit)
        if r.get("exit_date") and r["exit_date"] not in days:
            unmatched.append({**r, "why": "no bar on the exit day"})
            continue
        e = r["entry"] if r["entry"] is not None else float(f["close"].iloc[i])
        x = r["exit"] if r["exit"] is not None else float(f["close"].iloc[j])
        bad = []
        for k, px, row_i in (("entry", r["entry"], i), ("exit", r["exit"], j)):
            if px is not None:
                lo, hi = float(f["low"].iloc[row_i]), float(f["high"].iloc[row_i])
                if not (lo * 0.995 <= px <= hi * 1.005):
                    bad.append(f"{k} {px:g} outside that day's range {lo:g} to {hi:g}")
        if bad:
            impossible.append({**r, "why": "; ".join(bad)})
        sign = 1 if r["side"] == "long" else -1
        ret = sign * (x / e - 1) - 2 * cost_bps / 1e4
        out.append({**r, "entry_used": round(e, 4), "exit_used": round(x, 4), "exit_day": days[j], "ret": round(ret, 5), "impossible": bool(bad)})
    good = [t for t in out if not t["impossible"]]
    wins = [t["ret"] for t in good if t["ret"] > 0]
    losses = [-t["ret"] for t in good if t["ret"] <= 0]
    eq, peak, dd = 1.0, 1.0, 0.0
    for t in sorted(good, key=lambda t: t["exit_day"]):
        eq *= 1 + t["ret"]
        peak = max(peak, eq)
        dd = min(dd, eq / peak - 1)
    span = (min(t["date"] for t in good), max(t["exit_day"] for t in good)) if good else None
    spy = None
    if span:
        try:
            sf = frame("SPY")
            sd = [str(x)[:10] for x in sf.index]
            a = next(k for k, d in enumerate(sd) if d >= span[0])
            b = max(k for k, d in enumerate(sd) if d <= span[1])
            spy = round(float(sf["close"].iloc[b] / sf["close"].iloc[a] - 1), 4)
        except Exception:  # noqa: BLE001
            spy = None
    return {"label": LOG_LABEL, "trades": len(rows), "replayed": len(out), "used": len(good), "unmatched": len(unmatched), "impossible_fills": len(impossible),
            "hit_rate": round(len(wins) / len(good), 3) if good else None,
            "profit_factor": round(sum(wins) / sum(losses), 3) if losses and sum(losses) > 0 else None,
            "avg_trade": round(sum(t["ret"] for t in good) / len(good), 5) if good else None,
            "compounded": round(eq - 1, 4) if good else None, "spy_same_span": spy, "span": span, "worst_drop": round(dd, 4) if good else None,
            "cost_bps_a_side": cost_bps, "examples_unmatched": unmatched[:10], "examples_impossible": impossible[:10],
            "note": ("Trades are compounded one after another in exit order, each at full size: overlapping trades are not netted. "
                     "A trade with no exit price is closed at the next session's close (or its exit date's close).")}
