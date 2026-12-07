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
MAX_UPLOAD = 5 * 1024 * 1024           # a file sent inside a JSON body as base64 (the older route)
MAX_FILE = 1024 * 1024 * 1024          # a file sent on its own (streamed to disk): 1 GB, zip files included
MAX_FILES = 200                        # files read together for one strategy, zip members included
ZIP_MAX_MEMBERS = 500                  # zip guards: members, unpacked total, one member's size, and how far one may expand
ZIP_MAX_TOTAL = 4 * 1024 * 1024 * 1024
ZIP_MAX_RATIO = 200
DISK_SPARE = 3 * 1024 * 1024 * 1024    # an upload stops if it would leave the server with less than 3 GB free
OK_EXT = ("pdf", "docx", "txt", "md", "csv", "tsv")
READ_CAP = 200 * 1024 * 1024           # what one file is read up to (the stored file is kept whole)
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
# NQ and ES 1-minute bars (Databento) are on the server for research batches (Dec 7 2026); other contracts are not in data.
FUTURES_DATA = ("NQ and ES futures: 1-minute bars on the server, searched 2020 to March 2026; April to October 2026 is the sealed "
                "futures exam, and later dates are never read. Other futures contracts are not in data.")


def nq_es(t: str) -> bool:
    """An idea about NQ or ES (Nasdaq-100 or S&P 500 futures, minis or micros): those prices are in data."""
    import re as _re
    return bool(_re.search(r"\b(m?nq|m?es|nasdaq|s&p|e-mini|emini|spx|ndx)\b", str(t).lower()))


NOT_IN_DATA = (("option", "options prices"), ("implied vol", "options prices"), ("crypto", "crypto prices"), ("bitcoin", "crypto prices"),
               ("futures", "futures prices"), ("forex", "currency prices"), ("short interest", "short interest"), ("borrow fee", "borrow fees"),
               ("order book", "order book data"), ("level 2", "order book data"), ("tick data", "tick data"), ("intraday", "intraday stock bars (index ETFs only)"),
               ("earnings estimate", "analyst estimates"), ("sentiment", "news and social sentiment history"), ("fundamental", "company fundamentals history"),
               ("p/e", "company fundamentals history"), ("book value", "company fundamentals history"))


INTRADAY_MARKS = ("1-minute", "5-minute", "one-minute", "five-minute", "minute bar", "minute chart", "30-minute", "intraday", "day trade", "day-trade",
                  "vwap", "opening range", "scalp", "futures", "limit order", "stop:", "target:", " points", "regular session", "london hours")


# --------------------------------------------------------------------------- reading a document
def safe_name(name: str) -> str:
    return re.sub(r"[^\w.-]", "_", str(name or "upload"))[-80:].lstrip(".") or "upload"


def uploads(data_dir: Path) -> Path:
    f = Path(data_dir) / "research_bot" / "lab_uploads"
    f.mkdir(parents=True, exist_ok=True)
    return f


def disk_ok(folder: Path, more: int = 0) -> bool:
    import shutil
    return shutil.disk_usage(folder).free - more >= DISK_SPARE


def is_zip(name: str, head: bytes) -> bool:
    return str(name).lower().endswith(".zip") and head[:2] == b"PK"


def unzip(data_dir: Path, path: Path, label: str) -> tuple[list[dict], list[str]]:
    """The readable files inside a stored zip, each written next to the others in the uploads folder. Returns (stored
    files as {ref, file, bytes}, skipped with a reason). Guards: member count, unpacked total, one member's expansion
    ratio, names that climb out of the folder or are absolute, links, nested zips and file types the Lab cannot read."""
    out, skipped, total = [], [], 0
    folder = uploads(data_dir)
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError):
        return [], [f"{label}: not a readable zip file"]
    with z:
        infos = [i for i in z.infolist() if not i.is_dir()]
        if len(infos) > ZIP_MAX_MEMBERS:
            skipped.append(f"{label}: {len(infos)} files inside; only the first {ZIP_MAX_MEMBERS} are looked at")
            infos = infos[:ZIP_MAX_MEMBERS]
        for i in infos:
            n = i.filename.replace("\\", "/")
            base = n.rsplit("/", 1)[-1]
            if n.startswith("/") or ".." in n.split("/") or re.match(r"^[A-Za-z]:", n):
                skipped.append(f"{n}: unsafe path inside the zip"); continue
            if n.startswith("__MACOSX/") or base.startswith("._") or base in (".DS_Store", "Thumbs.db"):
                continue
            if (i.external_attr >> 16) & 0o170000 == 0o120000:
                skipped.append(f"{n}: a link, not a file"); continue
            ext = base.lower().rsplit(".", 1)[-1] if "." in base else ""
            if ext == "zip":
                skipped.append(f"{n}: a zip inside a zip is not opened"); continue
            if ext not in OK_EXT:
                skipped.append(f"{n}: .{ext or 'no extension'} is not a file type the Lab reads"); continue
            if i.file_size > MAX_FILE or (i.compress_size and i.file_size / max(i.compress_size, 1) > ZIP_MAX_RATIO and i.file_size > 10_000_000):
                skipped.append(f"{n}: too large once unpacked"); continue
            if total + i.file_size > ZIP_MAX_TOTAL:
                skipped.append(f"{n}: the zip unpacks to more than {ZIP_MAX_TOTAL // 1024 ** 3} GB; the rest is skipped"); break
            if not disk_ok(folder, i.file_size):
                skipped.append(f"{n}: not enough free disk on the server; the rest is skipped"); break
            h, size, tmp = hashlib.sha256(), 0, folder / f".part_{hashlib.sha256(n.encode()).hexdigest()[:12]}"
            with z.open(i) as src, tmp.open("wb") as dst:
                while True:
                    chunk = src.read(1 << 20)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > i.file_size or size > MAX_FILE:          # a member that grows past what it declared
                        break
                    h.update(chunk); dst.write(chunk)
            if size > i.file_size or size > MAX_FILE:
                tmp.unlink(missing_ok=True); skipped.append(f"{n}: larger than the zip says; skipped"); continue
            total += size
            nm = safe_name(f"{Path(label).stem}__{n.replace('/', '__')}")
            ref = f"{h.hexdigest()[:16]}_{nm}"
            tmp.replace(folder / ref)
            out.append({"ref": ref, "file": nm, "bytes": size, "from_zip": label})
    return out, skipped


def read_stored(data_dir: Path, ref: str) -> dict:
    """Text from a file already stored in the uploads folder (sent on its own or unpacked from a zip)."""
    if not re.fullmatch(r"[0-9a-f]{16}_[\w.-]+", str(ref or "")):
        raise ValueError("not a stored upload")
    p = uploads(data_dir) / ref
    if not p.is_file():                                          # a file sent on the live site: read it there (read-only)
        from .livemirror import live_dir
        lv = live_dir(data_dir)
        if lv is not None and (lv / "research_bot" / "lab_uploads" / ref).is_file():
            p = lv / "research_bot" / "lab_uploads" / ref
    if not p.is_file():
        raise ValueError("that upload is no longer on the server: add the file again")
    name, size = ref[17:], p.stat().st_size
    ext = name.lower().rsplit(".", 1)[-1] if "." in name else ""
    if size > READ_CAP and ext in ("pdf", "docx"):              # read into memory whole: kept stored, not read past the cap
        return {"file": name, "sha": ref[:16], "bytes": size, "text": "", "truncated": False,
                "could_not_read": f"could not read: a {ext.upper()} over {READ_CAP // 1024 ** 2} MB is stored but not read. Split it or paste the part that matters."}
    with p.open("rb") as fh:                                    # a text or CSV file is read up to the cap and marked cut
        raw = fh.read(READ_CAP)
    out = _read_raw(raw, name, ref[:16], store=None)
    if size > READ_CAP:
        out.update(bytes=size, truncated=True)
    return out


def read_upload(data_dir: Path, name: str, b64: str) -> dict:
    """Text from an uploaded file (PDF, .docx, .txt, .md). The file is kept in the data folder only. A scanned PDF
    (pictures of pages, no text layer) reads "could not read" rather than a guess."""
    name = safe_name(name)
    try:
        raw = base64.b64decode(b64 or "", validate=True)
    except ValueError:
        raise ValueError("the file did not arrive whole: try again")
    if not raw:
        raise ValueError("the file is empty")
    if len(raw) > MAX_UPLOAD:
        raise ValueError(f"the file is {len(raw) / 1e6:.1f} MB; the limit is {MAX_UPLOAD // 1_000_000} MB")
    sha = hashlib.sha256(raw).hexdigest()[:16]
    return _read_raw(raw, name, sha, store=uploads(data_dir))


def _read_raw(raw: bytes, name: str, sha: str, store: Path | None) -> dict:
    ext = name.lower().rsplit(".", 1)[-1] if "." in name else ""
    if store is not None:
        (store / f"{sha}_{name}").write_bytes(raw)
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
    cap = LOG_TEXT if ext in ("csv", "tsv") else MAX_TEXT
    return {"file": name, "sha": sha, "bytes": len(raw), "text": "" if why else text[:cap], "truncated": len(text) > cap,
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
    if card.get("intraday"):
        return "An intraday strategy (entries and exits inside one day): it needs a hand-written test on minute bars."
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
    marks = [w for w in INTRADAY_MARKS if w in t] + (["a time of day"] if re.search(r"\b\d{1,2}:\d{2}\s*(?:am|pm)\b", t) else [])
    if len(marks) >= 2:                                      # entries and exits inside one day: none of the five engines does that
        missing = sorted({what for w, what in NOT_IN_DATA if w in t and not (what == "futures prices" and nq_es(t))})
        return {"kind": "none", "params": {}, "by": "keywords", "not_in_data": missing, "intraday": True,
                "notes": ["read as intraday from: " + ", ".join(marks[:6])],
                "why": ("This reads as an intraday strategy: entries and exits inside one day, at set levels or times, with stops and targets. "
                        "The Lab's engines all trade at the daily close, so none of them can build it; it needs a hand-written test on minute bars. "
                        "In data for that: 5-minute bars for SPY, QQQ and IWM from 2016, and the 1-minute archive to March 2026. " + FUTURES_DATA)}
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
    missing = sorted({what for w, what in NOT_IN_DATA if w in t and not (what == "futures prices" and nq_es(t))})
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
    if card.get("intraday"):
        c, errs = {**c, "intraday": True}, []
    k = KINDS.get(c["kind"])
    return {**card, **c, "notes": list(dict.fromkeys((card.get("notes") or []) + errs)), "words": describe(c),
            "kind_words": k["words"] if k else "Intraday strategy: needs a hand-written test on minute bars" if card.get("intraday") else "Needs a new test script",
            "data": k["data"] if k else "minute bars (5-minute index ETFs from 2016; 1-minute archive to March 2026)" if card.get("intraday") else "to be checked",
            "buildable": bool(k), "fingerprint": fingerprint(c) if k else None, "trials": 1 if k else 0,
            "param_ranges": {p: ({"choices": d[1]} if isinstance(d[1], list) else {"min": d[1], "max": d[2]}) for p, d in (k["params"].items() if k else [])}}


# --------------------------------------------------------------------------- compare (free: reads stored results only)
FAMILY_FILES = {"calendar": ("etf3", "etf_books", "calendar", "month", "batch12", "batch13"), "etf_rotation": ("rotation", "sector", "etf", "flow"),
                "stock_momentum": ("mom", "stock_batch", "stock_ls", "composite", "resid"), "stock_reversal": ("rev", "resid", "stock_ls"),
                "event": ("batch22", "batch24", "batch25", "batch28", "batch30", "late_filer", "sale", "dilution", "supply")}
LEADERS = ("blend_v25a", "blend_v24", "blend_v29")


def compare(card: dict, tests: list[dict]) -> dict:
    """The closest stored results for the card's family and the current leaders, side by side. Costs no trial."""
    keys = ("batch27", "batch29", "intraday", "orb", "noise") if card.get("intraday") else FAMILY_FILES.get(card.get("kind"), ())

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
    """Approved builds live in the research folder the batch runner reads. On the live site that folder is the test
    site's (live's research/books is a link into it), so a build approved on live is seen by the runner too."""
    from .ops import research_home
    d = research_home(Path(data_dir)) / "lab_builds"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _old_builds_dir(data_dir: Path) -> Path:
    return Path(data_dir) / "research_bot" / "lab_builds"            # where builds were kept before Dec 7 2026 (site-local)


def build_file(data_dir: Path, rid: str) -> Path:
    """The build's file: the shared folder, or the old site-local one when it is only there."""
    new, old = builds_dir(data_dir) / f"{rid}.json", _old_builds_dir(data_dir) / f"{rid}.json"
    return old if old.exists() and not new.exists() else new


def save_build(data_dir: Path, rid: str, card: dict, by: str) -> dict:
    c, errs = normalize(card)
    if c["kind"] not in KINDS:
        raise ValueError("this card is not a kind the Lab can build: it needs a new test script")
    b = {"id": rid, "card": c, "words": describe(c), "fingerprint": fingerprint(c), "engine": ENGINE_VERSION, "trials": 1,
         "status": "approved", "approved_by": by or "admin", "approved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
         "note": "Waits for the batch runner on the test site. It is registered (fingerprint, ledger count, bar) just before it runs."}
    (builds_dir(data_dir) / f"{rid}.json").write_text(json.dumps(b, indent=1))
    return b


def adopt_live(data_dir: Path) -> list[str]:
    """Called by the batch runner on the test site. A build approved on the live site is written in live's own data
    folder when live cannot write into the test site's research folder; the runner then never saw it. This copies each
    such approved build into the shared folder (the test site's own), once. It reads live's folder and never writes there."""
    import os
    live = Path(os.environ.get("ABG_LIVE_DATA", "~/abg-data")).expanduser()
    src = _old_builds_dir(live)
    if not src.exists() or live.resolve() == Path(data_dir).resolve():
        return []
    took, have = [], builds_dir(data_dir)
    for f in sorted(src.glob("*.json")):
        try:
            b = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if b.get("status") == "approved" and re.fullmatch(r"[\w.-]{1,60}", f.stem) and not (have / f.name).exists():
            (have / f.name).write_text(json.dumps(b, indent=1))
            took.append(f.stem)
    return took


def builds(data_dir: Path) -> dict:
    from .livemirror import live_dir
    out = {}
    old, lv = _old_builds_dir(data_dir), live_dir(data_dir)
    lold = _old_builds_dir(lv) if lv is not None else None              # builds approved on live, before the runner adopts them
    for f in ((sorted(lold.glob("*.json")) if lold is not None and lold.exists() else []) + (sorted(old.glob("*.json")) if old.exists() else [])
              + sorted(builds_dir(data_dir).glob("*.json"))):        # the shared file wins
        try:
            out[f.stem] = json.loads(f.read_text())
        except ValueError:
            continue
    return out


# --------------------------------------------------------------------------- track record check (a past trade log)
LOG_COLS = {"date": ("date", "trade_date", "trade_date_et", "entry_date", "open_date", "datetime", "opened", "day"),
            "ticker": ("ticker", "symbol", "sym", "stock", "instrument", "contract", "market", "asset"),
            "side": ("side", "direction", "action", "type", "position"),
            "entry": ("entry", "entry_price", "buy", "open", "open_price", "price in", "entry px", "fill_price", "avg_entry"),
            "exit": ("exit", "exit_price", "sell", "close", "close_price", "price out", "exit px", "avg_exit"),
            "exit_date": ("exit_date", "close_date", "closed", "date out"), "size": ("size", "qty", "quantity", "shares", "amount", "contracts"),
            "points": ("result_pts", "points", "pts", "result_points", "pnl_points", "net_points", "points_result"),
            "time": ("time", "entry_time", "fill_time", "fill_time_et", "entry time", "open_time", "first_call_time_et", "time_et"),
            "exit_time": ("exit_time", "close_time", "exit time", "exit_time_et"),
            "caller": ("caller", "trader", "author", "source", "channel", "strategy", "setup")}
LOG_LABEL = "Past log, not pre-registered: a track record check, never a pass. It cannot pass the rules on its own."
LOG_TEXT = 100_000_000                    # a CSV log is read whole (the reader keeps up to LOG_ROWS trades), not cut at MAX_TEXT
LOG_ROWS = 50_000

# Futures DAISY has no prices for: dollars per point, the ETF that follows the same index (for a rough check only),
# the tick size, and the assumed round-trip cost in points (one tick of slippage each side plus commission).
FUTURES = {"NQ": (20, "QQQ", 0.25, 4.5), "MNQ": (2, "QQQ", 0.25, 1.5), "ES": (50, "SPY", 0.25, 4.5), "MES": (5, "SPY", 0.25, 1.5),
           "YM": (5, "DIA", 1.0, 4.5), "MYM": (0.5, "DIA", 1.0, 1.5), "RTY": (50, "IWM", 0.1, 4.5), "M2K": (5, "IWM", 0.1, 1.5),
           "CL": (1000, "USO", 0.01, 4.5), "MCL": (100, "USO", 0.01, 1.5), "GC": (100, "GLD", 0.1, 4.5), "MGC": (10, "GLD", 0.1, 1.5)}
_FUT_RE = re.compile(r"^/?(MNQ|NQ|MES|ES|MYM|YM|M2K|RTY|MCL|CL|MGC|GC)(?:[FGHJKMNQUVXZ]\d{1,2}|1!|!)?$")
FUTURE_HEADS = ("instrument", "contract", "market")
FAMILY = {"MNQ": "NQ", "MES": "ES", "MYM": "YM", "M2K": "RTY", "MCL": "CL", "MGC": "GC"}   # a micro counts as one full contract, as signal records do


def fut_root(ticker: str, header: str = "") -> str | None:
    """'NQ', '/NQZ6', 'MNQ1!' -> the futures root. ES, CL and GC are also stock tickers: those count as futures only when
    the column is named like a futures column (instrument, contract, market) or the log has a points column."""
    m = _FUT_RE.match(str(ticker or "").upper().strip())
    if not m:
        return None
    root = m.group(1)
    if root in ("ES", "CL", "GC") and header not in FUTURE_HEADS and str(ticker).upper().strip() == root:
        return None
    return root


def cost_points(root: str) -> float:
    mult, _, tick, comm = FUTURES[root]
    return round(2 * tick + comm / mult, 4)


def _clock(v) -> str | None:
    """'9:35:04 AM', '14:05', '2026-09-01T09:35' -> '09:35:04'. None when no time is in the cell."""
    t = str(v or "").strip()
    m = re.search(r"(\d{1,2}):(\d{2})(?::(\d{2}))?\s*([AaPp][Mm])?", t)
    if not m:
        return None
    h, mi, se = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
    if m.group(4):
        h = h % 12 + (12 if m.group(4).lower() == "pm" else 0)
    return f"{h:02d}:{mi:02d}:{se:02d}" if h < 24 and mi < 60 else None


def split_both(text: str) -> tuple[str, str]:
    """A text that holds a write-up AND a trade log (his "both" choice): returns (the write-up, the log). The log starts
    at the first line that reads as a log header (a date and a ticker column); with none, the whole text is the write-up."""
    lines = str(text or "").splitlines()
    dates, tickers = set(LOG_COLS["date"]), set(LOG_COLS["ticker"])
    for i, ln in enumerate(lines[:2000]):
        cells = {c.strip().strip('"').lower() for c in ln.replace("\t", ",").split(",")}
        if len(cells) >= 2 and cells & dates and cells & tickers:
            return "\n".join(lines[:i]).strip(), "\n".join(lines[i:])
    return str(text or "").strip(), ""


def parse_log(text: str) -> tuple[list[dict], list[str]]:
    """Rows of a CSV trade log or signal list. Column names are matched loosely; the reader confirms the rows."""
    import csv
    lines = str(text or "").splitlines()
    lines = [ln for ln in lines if ln.strip()]
    if len(lines) < 2:
        raise ValueError("the log needs a header row and at least one trade")
    rd = csv.DictReader(io.StringIO("\n".join(lines)), delimiter="\t" if lines[0].count("\t") > lines[0].count(",") else ",")
    heads = {h: h.strip().lower() for h in rd.fieldnames or []}
    pick = {}
    for k, names in LOG_COLS.items():                       # the first name in the list that is a header wins
        pick[k] = next((h for n in names for h, low in heads.items() if low == n), None)
    if not pick["date"] or not pick["ticker"]:
        raise ValueError("could not find a date and a ticker column (expected names like date, ticker, side, entry, exit)")
    rows, warns = [], []
    for i, r in enumerate(rd, 2):
        def num(k):
            v = str(r.get(pick[k]) or "").replace("$", "").replace(",", "").replace("\u2212", "-").strip() if pick[k] else ""
            try:
                return float(v) if v else None
            except ValueError:
                return None
        side = str(r.get(pick["side"]) or "long").strip().lower() if pick["side"] else "long"
        side = "short" if side.startswith(("short", "sell short", "s")) and not side.startswith("sell to close") else "long"
        raw_d = str(r.get(pick["date"]) or "").strip()
        try:
            d = datetime.fromisoformat(raw_d.replace("/", "-")[:19]).date().isoformat()
        except ValueError:
            try:
                d = datetime.strptime(raw_d[:10], "%m-%d-%Y").date().isoformat()
            except ValueError:
                if num("points") is None and (num("entry") is None or num("exit") is None):
                    warns.append(f"line {i}: date {raw_d!r} not read" if raw_d else f"line {i}: no date")
                    continue
                d = None
                warns.append(f"line {i}: no date (counted in the totals, not in the day-by-day figures)")
        xd = None
        if pick["exit_date"] and r.get(pick["exit_date"]):
            try:
                xd = datetime.fromisoformat(str(r.get(pick["exit_date"])).strip().replace("/", "-")[:19]).date().isoformat()
            except ValueError:
                warns.append(f"line {i}: exit date not read")
        raw_t = str(r.get(pick["ticker"]) or "").upper().strip()
        t = re.sub(r"[^A-Z0-9.!/]", "", raw_t)
        root = fut_root(t, heads.get(pick["ticker"], "")) or (fut_root(t, "instrument") if pick["points"] else None)
        t = root or re.sub(r"[^A-Z.]", "", t)
        if not t:
            warns.append(f"line {i}: no ticker")
            continue
        tm = _clock(r.get(pick["time"])) if pick["time"] else _clock(raw_d)
        xt = _clock(r.get(pick["exit_time"])) if pick["exit_time"] else None
        rows.append({"line": i, "date": d, "ticker": t, "side": side, "entry": num("entry"), "exit": num("exit"), "exit_date": xd,
                     "size": num("size"), "points": num("points"), "time": tm, "exit_time": xt, "future": bool(root),
                     "caller": str(r.get(pick["caller"]) or "").strip()[:40] if pick["caller"] else ""})
    return rows[:LOG_ROWS], warns[:50]


def score_logged(rows: list[dict], frame=None) -> dict:
    """Score trades on the log's OWN prices (or its points column), for futures and intraday calls that DAISY's daily
    stock bars cannot replay. Futures are counted per 1 contract, in points and dollars, after an assumed round-trip cost
    (one tick of slippage each side plus commission). With ``frame``, a rough check compares each futures price with the
    ETF that follows the same index (scaled by the log's own median ratio): it only catches typos, not bad fills."""
    out, skipped = [], []
    for r in rows:
        sign = 1 if r["side"] == "long" else -1
        fut = bool(r.get("future")) and r["ticker"] in FUTURES     # ES, CL, GC without a futures column stay stocks
        fam = FAMILY.get(r["ticker"], r["ticker"])
        if r.get("points") is not None:
            pts = r["points"]
        elif r.get("entry") is not None and r.get("exit") is not None:
            pts = sign * (r["exit"] - r["entry"])
        else:
            skipped.append({**r, "why": "no exit price and no points: an intraday call cannot be scored without its exit"})
            continue
        cost = cost_points(fam) if fut else (2 * 10 / 1e4 * r["entry"] if r.get("entry") else 0.0)
        net = pts - cost
        ret = net / r["entry"] if r.get("entry") else None
        dollars = net * FUTURES[fam][0] if fut else None
        mismatch = (r.get("points") is not None and r.get("entry") is not None and r.get("exit") is not None
                    and abs(r["points"] - sign * (r["exit"] - r["entry"])) > 0.5 * (FUTURES[r["ticker"]][2] if fut else 0.01) + 1e-9)
        out.append({**r, "is_future": fut, "family": fam if fut else r["ticker"], "pts": round(pts, 4), "net_pts": round(net, 4), "cost_pts": round(cost, 4), "usd_1": None if dollars is None else round(dollars, 2),
                    "ret": None if ret is None else round(ret, 6), "points_differ": bool(mismatch)})
    out.sort(key=lambda t: (t["date"] or "9999", t.get("time") or ""))
    futs = [t for t in out if t["is_future"]]

    def stats(ts, key):
        vals = [t[key] for t in ts if t.get(key) is not None]
        if not vals:
            return None
        w = [v for v in vals if v > 0]
        lo = [-v for v in vals if v < 0]
        eq = peak = dd = 0.0
        for v in vals:
            eq += v
            peak = max(peak, eq)
            dd = min(dd, eq - peak)
        top = sorted(vals, reverse=True)[:10]
        days: dict = {}
        for t in ts:
            if t.get(key) is not None and t.get("date"):
                days[t["date"]] = days.get(t["date"], 0.0) + t[key]
        return {"trades": len(vals), "wins": len(w), "losses": len(lo), "flat": len(vals) - len(w) - len(lo),
                "hit_rate": round(len(w) / (len(w) + len(lo)), 3) if w or lo else None,
                "profit_factor": round(sum(w) / sum(lo), 3) if lo and sum(lo) > 0 else None,
                "avg_win": round(sum(w) / len(w), 3) if w else None, "avg_loss": round(-sum(lo) / len(lo), 3) if lo else None,
                "net": round(sum(vals), 3), "worst_drop": round(dd, 3),
                "top10_share": round(sum(top) / sum(vals), 3) if sum(vals) > 0 else None,
                "days": len(days), "green_days": sum(1 for v in days.values() if v > 0), "worst_day": round(min(days.values()), 3) if days else None}

    def by(key, ts, unit):
        groups: dict = {}
        for t in ts:
            groups.setdefault(t.get(key) or "not in data", []).append(t)
        return [{"name": k, **(stats(v, unit) or {})} for k, v in sorted(groups.items(), key=lambda kv: -len(kv[1]))]

    fams = sorted({t["family"] for t in futs})
    head = "net_pts" if len(fams) == 1 else "usd_1" if futs else "ret"
    main = [t for t in out if t["family"] == fams[0]] if len(fams) == 1 else out
    gross = None
    if futs:
        g = stats(main, "pts" if head == "net_pts" else "usd_1")
        if head == "usd_1":                                   # gross dollars: add the cost back
            g = stats([{**t, "g": (t["pts"]) * FUTURES[t["family"]][0]} for t in futs], "g")
        gross = {k: g[k] for k in ("profit_factor", "net", "hit_rate")} if g else None
    # the rough plausibility check against the matching ETF's daily range (futures trade nearly 24 hours, so wide)
    rough = {"checked": 0, "flagged": [], "note": "not run: no daily prices for the matching ETF"}
    if frame is not None and futs:
        flagged, checked = [], 0
        for root in fams:
            etf = FUTURES[root][1]
            try:
                f = frame(etf)
            except Exception:  # noqa: BLE001
                f = None
            if f is None or len(f) == 0:
                continue
            days = {str(x)[:10]: k for k, x in enumerate(f.index)}
            ratio_of = [t for t in futs if t["family"] == FAMILY.get(root, root)]
            ratios = [t["entry"] / float(f["close"].iloc[days[t["date"]]]) for t in ratio_of if t.get("entry") and t["date"] in days]
            if len(ratios) < 5:
                continue
            ratios.sort()
            ratio = ratios[len(ratios) // 2]
            for t in ratio_of:
                if t["date"] not in days:
                    continue
                k = days[t["date"]]
                lo = min(float(f["low"].iloc[max(0, k - 1)]), float(f["low"].iloc[k])) * ratio * 0.97
                hi = max(float(f["high"].iloc[max(0, k - 1)]), float(f["high"].iloc[k])) * ratio * 1.03
                for nm in ("entry", "exit"):
                    px = t.get(nm)
                    if px is not None:
                        checked += 1
                        if not (lo <= px <= hi):
                            flagged.append({**t, "why": f"{nm} {px:g} is far from where {etf} traded that day (scaled range {lo:,.0f} to {hi:,.0f})"})
        rough = {"checked": checked, "flagged": flagged[:10], "n_flagged": len(flagged),
                 "note": "Rough check only: each futures price against the matching ETF's range that day and the day before, scaled by the log's median ratio, 3% either side. It catches typos, not bad fills."}
    dates = [t["date"] for t in out if t["date"]]
    spy = None
    if frame is not None and dates:
        try:
            sf = frame("QQQ" if any(FUTURES[t["ticker"]][1] == "QQQ" for t in futs) else "SPY")
            sd = [str(x)[:10] for x in sf.index]
            a = next(k for k, d in enumerate(sd) if d >= min(dates))
            b = max(k for k, d in enumerate(sd) if d <= max(dates))
            spy = {"symbol": "QQQ" if any(FUTURES[t["ticker"]][1] == "QQQ" for t in futs) else "SPY",
                   "ret": round(float(sf["close"].iloc[b] / sf["close"].iloc[a] - 1), 4)}
        except Exception:  # noqa: BLE001
            spy = None
    return {"mode": "as_logged", "label": LOG_LABEL, "trades": len(rows), "used": len(out), "skipped": len(skipped), "examples_skipped": skipped[:10],
            "unit": (f"{fams[0]} points per 1 contract" if head == "net_pts" else "dollars per 1 full-size contract" if futs else "% per trade"),
            "futures": fams, "overall": stats(main, head), "gross": gross,
            "usd_per_contract": stats(futs, "usd_1") if futs else None,
            "by_instrument": [{**b, **{"in": "points"}} for b in by("family", out, "net_pts" if futs else "ret")],
            "by_caller": by("caller", main, head) if any(t.get("caller") for t in out) else [],
            "undated": sum(1 for t in out if not t["date"]),
            "points_differ": sum(1 for t in out if t["points_differ"]),
            "costs": {r: {"points_round_trip": cost_points(r), "usd_round_trip": round(cost_points(r) * FUTURES[r][0], 2)} for r in fams}
                     or {"bps_a_side": 10},
            "rough_check": rough, "benchmark_same_span": spy, "span": (min(dates), max(dates)) if dates else None,
            "intraday": any(t.get("time") for t in out),
            "note": ("Scored on the log's own prices: these trades are not replayed here (DAISY's NQ and ES 1-minute bars are "
                     "research data used by hand-written batches, not by this check; other contracts are not in data). Points are per 1 contract after the assumed costs (a micro counts as one "
                     "full-size contract, as signal records do); a points column, "
                     "when the log has one, is used as written (it already includes partial exits). Trades are summed in time order, so the "
                     "worst drop is measured from a running peak, in the unit shown." if futs else
                     "Scored on the log's own entry and exit prices with 10 bp a side of costs, because the log has times of day: "
                     "a daily-bar replay would turn intraday trades into close-to-close holds.")}


def log_line(c: dict) -> str:
    """One line for a stored strategy: what the track record check found."""
    o = c.get("overall") if c.get("mode") == "as_logged" else c
    pf = (o or {}).get("profit_factor")
    if c.get("mode") == "as_logged":
        return (f"{c.get('used')} trades scored as logged ({c.get('unit')}), after costs: profit factor {pf if pf is not None else 'not in data'}, "
                f"net {(o or {}).get('net') if (o or {}).get('net') is not None else 'not in data'}, hit rate {(o or {}).get('hit_rate') if (o or {}).get('hit_rate') is not None else 'not in data'}")[:200]
    return f"{c.get('used')} trades replayed on daily prices: profit factor {pf if pf is not None else 'not in data'}, compounded {c.get('compounded') if c.get('compounded') is not None else 'not in data'}"[:200]


def check_log(rows: list[dict], frame, cost_bps: float = 10.0, hold_days_if_no_exit: int = 1) -> dict:
    """Futures, or a log with times of day, are scored on the log's own prices (``score_logged``): DAISY has no futures
    prices, and a daily replay would turn a 20-minute call into a close-to-close hold. Stock rows of a daily log are
    replayed as below; a mixed log returns both parts.
    """
    if any(r.get("future") or r.get("time") for r in rows):
        own = [bool(r.get("future") or r.get("time")) for r in rows]
        intraday = [r for r, o in zip(rows, own) if o]
        rest = [r for r, o in zip(rows, own) if not o]
        out = score_logged(intraday, frame)
        if rest:
            out["daily_part"] = _replay(rest, frame, cost_bps, hold_days_if_no_exit)
        return out
    return _replay(rows, frame, cost_bps, hold_days_if_no_exit)


def _replay(rows: list[dict], frame, cost_bps: float = 10.0, hold_days_if_no_exit: int = 1) -> dict:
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
        if not r["date"] or r["date"] not in days:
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
    return {"mode": "replayed", "label": LOG_LABEL, "trades": len(rows), "replayed": len(out), "used": len(good), "unmatched": len(unmatched), "impossible_fills": len(impossible),
            "hit_rate": round(len(wins) / len(good), 3) if good else None,
            "profit_factor": round(sum(wins) / sum(losses), 3) if losses and sum(losses) > 0 else None,
            "avg_trade": round(sum(t["ret"] for t in good) / len(good), 5) if good else None,
            "compounded": round(eq - 1, 4) if good else None, "spy_same_span": spy, "span": span, "worst_drop": round(dd, 4) if good else None,
            "cost_bps_a_side": cost_bps, "examples_unmatched": unmatched[:10], "examples_impossible": impossible[:10],
            "note": ("Trades are compounded one after another in exit order, each at full size: overlapping trades are not netted. "
                     "A trade with no exit price is closed at the next session's close (or its exit date's close).")}
