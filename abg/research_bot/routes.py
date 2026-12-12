"""Research bot pages' API (test site). Reading is open to viewers; every write needs the admin token
(the server's auth middleware guards every POST, PUT and DELETE). The paper tracker has no write route:
nobody edits it."""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException, Request

from . import side as SD
from .tracker import Tracker

router = APIRouter(prefix="/api/research-bot")
LABEL = "Research, not a signal. Research, not advice."


def _dir(request: Request) -> Path:
    return Path(request.app.state.settings.data_dir).expanduser() / "research_bot"


def _tracker(request: Request) -> Tracker:
    t = getattr(request.app.state, "research_tracker", None)
    if t is None:
        t = Tracker.for_data_dir(Path(request.app.state.settings.data_dir).expanduser())
        request.app.state.research_tracker = t
    return t


def _owner(tr: Tracker, kind: str, oid: str, ver: int) -> dict:
    if kind not in ("strategy", "mix"):
        raise HTTPException(404, "unknown kind")
    rows = tr.q(f"SELECT * FROM {kind} WHERE id=? AND version=?", (oid, ver))
    if not rows:
        raise HTTPException(404, f"no {kind} {oid} v{ver}")
    return rows[0]


@router.get("/strategies")
async def strategies(request: Request):
    tr = _tracker(request)
    out = []
    for kind, rows in (("strategy", tr.strategies()), ("mix", tr.mixes())):
        for r in rows:
            sig = tr.q("SELECT COUNT(*) n FROM signal WHERE owner_kind=? AND owner_id=? AND owner_version=?",
                       (kind, r["id"], r["version"]))[0]["n"]
            live = tr.q("SELECT COUNT(*) n FROM live_trade WHERE owner_kind=? AND owner_id=? AND owner_version=?",
                        (kind, r["id"], r["version"]))[0]["n"]
            out.append({"kind": kind, "id": r["id"], "version": r["version"], "name": r["name"],
                        "style": r.get("style") or "mix", "status": r["status"], "signals": sig, "live_trades": live})
    last = _dir(request) / "last_run.json"
    return {"label": LABEL, "items": out,
            "last_run": json.loads(last.read_text()) if last.exists() else None}


@router.get("/lab")
async def lab(request: Request, sharpe: float = 1.2, max_dd: float = -0.20, beat_spy: bool = True, detail: str | None = None):
    """The Lab page: every stored test with a rating against the reader's goals. Read-only; the goals change the view only."""
    import asyncio
    from . import lab as LB
    return await asyncio.to_thread(LB.view, Path(request.app.state.settings.data_dir).expanduser(), sharpe, max_dd, beat_spy, detail)   # off the main lane: it takes ~0.5 s


@router.get("/lab/new")
async def lab_new(request: Request, days: int = 14):
    """The Lab's "What's new" debrief: batches, builds, exams, paper, reports and data, newest first. Read-only."""
    import asyncio
    from . import whatsnew as WN
    return await asyncio.to_thread(WN.view, Path(request.app.state.settings.data_dir).expanduser(), days)


@router.get("/lab/lessons")
async def lab_lessons(kind: str = "stocks"):
    """What a search has learned (docs/lessons-<kind>.md), split for the Lab's plain-English lessons tab. Read-only."""
    from . import lessons as LS
    return LS.view(kind)


@router.get("/lab/running")
async def lab_running(request: Request):
    """Running now: the batch runner's current batch, its progress, the queue and the last results. Read-only."""
    import asyncio
    from . import batches as BT
    return await asyncio.to_thread(BT.view, Path(request.app.state.settings.data_dir).expanduser())


@router.get("/lab/draft")
async def lab_draft(idea: str = "", variants: int = 1):
    """Ask the Lab, read-only: the family an idea looks like, its data, the trials it would add and the bar after."""
    from . import lab as LB
    return LB.draft(idea[:600], variants)


@router.post("/lab/request")
async def lab_request(request: Request, body: dict = Body(...)):
    """Queue a test idea. It does not run: it waits for an admin's yes, then for registration in docs/29."""
    from . import lab as LB
    try:
        return LB.add_request(Path(request.app.state.settings.data_dir).expanduser(), body.get("idea"), body.get("by"),
                              body.get("goals") if isinstance(body.get("goals"), dict) else None,
                              int(body.get("variants") or 1), body.get("parent") or None,
                              body.get("card") if isinstance(body.get("card"), dict) else None,
                              body.get("source") if isinstance(body.get("source"), dict) else None, body.get("title") or None)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/lab/rename")
async def lab_rename(request: Request, body: dict = Body(...)):
    """Give a queued idea a title and an author (admin only by the write rule). One log line; nothing runs."""
    from . import lab as LB
    try:
        return LB.rename(Path(request.app.state.settings.data_dir).expanduser(), str(body.get("id") or ""), body.get("title") or "", body.get("by") or "")
    except KeyError:
        raise HTTPException(404, "no such request")
    except ValueError as e:
        raise HTTPException(400, str(e))


def _lab_tests(request: Request) -> list[dict]:
    from . import lab as LB
    return LB.view(Path(request.app.state.settings.data_dir).expanduser())["tests"]


def _log_check(request: Request, text: str) -> dict:
    from . import builder as BD
    from abg.stocks.store import BarStore
    rows, warns = BD.parse_log(text)
    if not rows:
        raise ValueError("No trades read. A trade log needs at least a date and a ticker column (CSV or tab separated)." + (" " + "; ".join(warns[:3]) if warns else ""))
    store = BarStore.from_settings(request.app.state.settings)
    out = BD.check_log(rows, lambda sym: store.frame(sym))
    out["warnings"] = warns
    return out


def _read_or_log(request: Request, text: str, name: str = "", mode: str = "") -> dict:
    """A summary becomes a strategy card plus a free comparison; a trade log or signal list becomes a track record check."""
    from . import builder as BD
    looks_log = mode == "tradelog"
    if not looks_log and mode != "summary" and name.lower().endswith((".csv", ".tsv", ".txt")):
        try:
            looks_log = bool(BD.parse_log(text)[0])
        except ValueError:
            looks_log = False
    if looks_log:
        return {"mode": "tradelog", "check": _log_check(request, text)}
    card = BD.read_summary(text, request.app.state.settings)
    return {"mode": "summary", "card": card, "compare": BD.compare(card, _lab_tests(request))}


@router.post("/lab/read")
async def lab_read(request: Request, body: dict = Body(...)):
    """Read a pasted strategy summary into an editable card and compare it with stored results. Nothing runs; no trial."""
    try:
        return _read_or_log(request, str(body.get("text") or ""), "", str(body.get("mode") or "summary"))
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/lab/upload")
async def lab_upload(request: Request, body: dict = Body(...)):
    """A document (PDF, Word .docx, text or Markdown) or a trade log (CSV), sent as base64. Kept under the data folder,
    never in git. Nothing runs; no trial."""
    from . import builder as BD
    try:
        up = BD.read_upload(Path(request.app.state.settings.data_dir).expanduser(), str(body.get("name") or "upload.txt"), str(body.get("b64") or ""))
        if up.get("could_not_read"):
            return {"mode": "unread", "upload": up}
        return {**_read_or_log(request, up["text"], up["file"], str(body.get("mode") or "")), "upload": {k: v for k, v in up.items() if k != "text"}}
    except ValueError as e:
        raise HTTPException(400, str(e))


def _read_files(request: Request, files: list, mode: str = "") -> tuple[list[dict], list[dict], list[str]]:
    """Each uploaded file: a trade log gets its own check, a document's text joins the summary. Returns (files, checks, texts)."""
    from . import builder as BD
    data = Path(request.app.state.settings.data_dir).expanduser()
    meta, checks, texts = [], [], []
    for f in (files or [])[:BD.MAX_FILES]:
        if not isinstance(f, dict):
            continue
        up = BD.read_stored(data, str(f["ref"])) if f.get("ref") else BD.read_upload(data, str(f.get("name") or "upload.txt"), str(f.get("b64") or ""))
        if f.get("from_zip"):
            up["from_zip"] = str(f["from_zip"])[:80]
        row = {k: up.get(k) for k in ("file", "sha", "bytes", "truncated", "could_not_read", "from_zip") if k != "from_zip" or up.get(k)}
        if up.get("could_not_read"):
            meta.append({**row, "kind": "not read"})
            continue
        if mode == "both":                             # one file may hold a write-up and a log: each part is read its own way
            words, log = BD.split_both(up["text"])
            kinds = []
            if log:
                try:
                    chk = _log_check(request, log)
                    checks.append({"file": up["file"], "check": chk})
                    kinds.append(("trade log", BD.log_line(chk)))
                except ValueError:
                    words = up["text"]
            if words:
                texts.append(f"[{up['file']}]\n{words}")
                kinds.insert(0, ("document", None))
            meta.append({**row, "kind": " and ".join(k for k, _ in kinds) or "not read", **({"summary": kinds[-1][1]} if kinds and kinds[-1][1] else {})})
            continue
        is_log = mode == "tradelog" or up["file"].lower().endswith((".csv", ".tsv"))
        if not is_log and up["file"].lower().endswith(".txt") and mode != "summary":
            try:
                is_log = bool(BD.parse_log(up["text"])[0])
            except ValueError:
                is_log = False
        if is_log:
            try:
                chk = _log_check(request, up["text"])
                checks.append({"file": up["file"], "check": chk})
                meta.append({**row, "kind": "trade log", "summary": BD.log_line(chk)})
            except ValueError as e:
                meta.append({**row, "kind": "not read", "could_not_read": str(e)[:200]})
        else:
            texts.append(f"[{up['file']}]\n{up['text']}")
            meta.append({**row, "kind": "document"})
    return meta, checks, texts


@router.post("/lab/file")
async def lab_file(request: Request, name: str = ""):
    """One file for "Read it", sent as the raw request body (not base64) and streamed to the uploads folder, so large
    files never sit in memory. A zip is unpacked here with guards. Returns the stored files to pass to /lab/read-many.
    Kept under the data folder, never in git. Nothing runs; no trial."""
    import hashlib
    from . import builder as BD
    folder = BD.uploads(Path(request.app.state.settings.data_dir).expanduser())
    nm = BD.safe_name(name)
    ext = nm.lower().rsplit(".", 1)[-1] if "." in nm else ""
    if ext not in (*BD.OK_EXT, "zip"):
        raise HTTPException(400, f"{nm}: .{ext or 'no extension'} is not a file type the Lab reads (PDF, Word .docx, .txt, .md, .csv, .tsv or a .zip of them)")
    declared = int(request.headers.get("content-length") or 0)
    if declared > BD.MAX_FILE:
        raise HTTPException(413, f"{nm} is {declared / 1e9:.1f} GB; one file can be up to {BD.MAX_FILE // 1024 ** 3} GB")
    if not BD.disk_ok(folder, declared):
        raise HTTPException(507, "The server is short of free disk space, so the file was not stored.")
    h, size, head = hashlib.sha256(), 0, b""
    tmp = folder / f".part_{hashlib.sha256(f'{nm}{id(request)}'.encode()).hexdigest()[:12]}"
    try:
        with tmp.open("wb") as fh:
            async for chunk in request.stream():
                if not chunk:
                    continue
                size += len(chunk)
                if size > BD.MAX_FILE:
                    raise HTTPException(413, f"{nm} is over {BD.MAX_FILE // 1024 ** 3} GB")
                if size % (256 << 20) < len(chunk) and not BD.disk_ok(folder):
                    raise HTTPException(507, "The server ran short of free disk space while storing the file.")
                head = head or chunk[:4]
                h.update(chunk)
                fh.write(chunk)
        if not size:
            raise HTTPException(400, f"{nm} is empty")
        if ext == "zip":
            if not BD.is_zip(nm, head):
                raise HTTPException(400, f"{nm} is not a zip file")
            kept = folder / f"{h.hexdigest()[:16]}_{nm}"
            tmp.replace(kept)
            files, skipped = BD.unzip(Path(request.app.state.settings.data_dir).expanduser(), kept, nm)
            return {"zip": nm, "bytes": size, "files": files, "skipped": skipped}
        ref = f"{h.hexdigest()[:16]}_{nm}"
        tmp.replace(folder / ref)
        return {"files": [{"ref": ref, "file": nm, "bytes": size}], "skipped": []}
    finally:
        tmp.unlink(missing_ok=True)


@router.post("/lab/read-many")
async def lab_read_many(request: Request, body: dict = Body(...)):
    """Several files (documents and trade logs) plus pasted text and notes for ONE strategy. Each trade log gets its own
    track record check; the documents, the pasted summary and the notes are read together into one strategy card.
    Files are kept under the data folder, never in git. Nothing runs; no trial."""
    from . import builder as BD
    mode = str(body.get("mode") or "")
    text, notes = str(body.get("text") or "").strip(), str(body.get("notes") or "").strip()[:4000]
    try:
        meta, checks, texts = _read_files(request, body.get("files") or [], mode)
        if text and mode == "both":
            words, log = BD.split_both(text)
            if log:
                try:
                    checks.append({"file": "pasted log", "check": _log_check(request, log)})
                except ValueError:
                    words = text
            if words:
                texts.insert(0, words)
        elif text and mode == "tradelog":
            checks.append({"file": "pasted log", "check": _log_check(request, text)})
        elif text:
            texts.insert(0, text)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if notes:
        texts.append("[notes]\n" + notes)
    out = {"mode": "many", "files": meta, "checks": checks, "notes": notes}
    if texts:
        card = BD.read_summary("\n\n".join(texts)[:BD.MAX_TEXT], request.app.state.settings)
        out.update(card=card, compare=BD.compare(card, _lab_tests(request)))
    if not texts and not checks:
        raise HTTPException(400, "Nothing to read: paste a summary, add notes or choose files.")
    return out


@router.post("/lab/attach")
async def lab_attach(request: Request, body: dict = Body(...)):
    """Add files and notes to a queued strategy (admin only by the write rule). Logs are checked; nothing runs."""
    from . import lab as LB
    try:
        meta, checks, _ = _read_files(request, body.get("files") or [], str(body.get("mode") or ""))
        return LB.attach(Path(request.app.state.settings.data_dir).expanduser(), str(body.get("id") or ""), meta,
                         str(body.get("notes") or ""), body.get("by") or "")
    except KeyError:
        raise HTTPException(404, "no such request")
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/lab/compare")
async def lab_compare(request: Request, body: dict = Body(...)):
    """Re-check an edited card (clamped to the engine's ranges) and compare it again. Nothing runs; no trial."""
    from . import builder as BD
    card = BD.finish(body.get("card") if isinstance(body.get("card"), dict) else {})
    return {"card": card, "compare": BD.compare(card, _lab_tests(request))}


@router.post("/lab/decide")
async def lab_decide(request: Request, body: dict = Body(...)):
    from . import lab as LB
    try:
        return LB.decide(Path(request.app.state.settings.data_dir).expanduser(), str(body.get("id") or ""), str(body.get("decision") or ""), body.get("by") or "")
    except KeyError:
        raise HTTPException(404, "no such request")
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/lab/paper")
async def lab_paper(request: Request, body: dict = Body(...)):
    """Start an under-test paper account for one listed test (admin only by the write rule). One log line; never an order."""
    from . import lab as LB
    try:
        return LB.approve_paper(Path(request.app.state.settings.data_dir).expanduser(), str(body.get("id") or ""), body.get("by") or "")
    except KeyError:
        raise HTTPException(404, "no such test")
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/lab/hide")
async def lab_hide(request: Request, body: dict = Body(...)):
    """Hide a test from the Lab's lists, or show it again (admin only by the write rule). A view choice: the record,
    verdict and trial count are unchanged."""
    from . import lab as LB
    try:
        return LB.set_hidden(Path(request.app.state.settings.data_dir).expanduser(), str(body.get("id") or ""), bool(body.get("hide", True)), body.get("by") or "")
    except KeyError:
        raise HTTPException(404, "no such test")
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/lab/stop-paper")
async def lab_stop_paper(request: Request, body: dict = Body(...)):
    """Stop or resume one book's paper trading (admin only by the write rule). One log line, history kept, never an
    order; the Alpaca plan sets a stopped book's targets to zero."""
    from . import lab as LB
    try:
        return LB.stop_paper(Path(request.app.state.settings.data_dir).expanduser(), str(body.get("id") or ""), bool(body.get("stop", True)), body.get("by") or "")
    except KeyError:
        raise HTTPException(404, "no such test")
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/paper/stop")
async def paper_stop(request: Request, body: dict = Body(...)):
    """Stop or resume one paper account by its book id, from the paper tracker (admin only by the write rule)."""
    from . import paper_desk as PD
    from . import paper_live as PL
    d = Path(request.app.state.settings.data_dir).expanduser()
    try:
        return PD.set_stop(d, str(body.get("book") or ""), bool(body.get("stop", True)), body.get("by") or "", known=set(PL.accounts(d)))
    except KeyError:
        raise HTTPException(404, "no such paper account")
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/paper/kill")
async def paper_kill(request: Request, body: dict = Body(...)):
    """Turn the Alpaca paper kill switch on or off (admin only by the write rule). Every Alpaca paper sender checks it
    before it sends; the internal DAISY paper accounts keep tracking. Never an order."""
    from . import guard as GD
    return GD.set_kill(Path(request.app.state.settings.data_dir).expanduser(), bool(body.get("on", True)), body.get("by") or "", body.get("why") or "")


@router.get("/runner")
async def runner(request: Request):
    """The batch auto-runner's queue, statuses and log tails on this site (admin only). Read-only: it starts nothing."""
    import importlib.util
    from ..ops import auth
    if auth.role(request.app.state.settings, request) != "admin":
        raise HTTPException(403, "admin only")
    src = Path(__file__).resolve().parents[2] / "scripts" / "batch_runner.py"
    if not src.exists():
        raise HTTPException(404, "the runner is not installed on this site")
    spec = importlib.util.spec_from_file_location("batch_runner", src)
    BR = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(BR)
    from .ops import research_home
    rd = research_home(Path(request.app.state.settings.data_dir).expanduser()) / "runner"
    if not rd.exists():
        return {"paper_only": True, "places_orders": False, "queue": [], "last_tick": None, "paused": None, "note": "the runner has not run on this site"}
    return BR.status(rd)


@router.get("/ops")
async def ops_view(request: Request):
    """The test site's ops queue results, batch grades, policy state and latest digest (admin only). Read-only.
    On a site where the queue never ran it shows a digest built now from its own folder."""
    import asyncio
    from ..ops import auth
    from . import live_sync as LS
    from . import ops as OPS
    if auth.role(request.app.state.settings, request) != "admin":
        raise HTTPException(403, "admin only")
    d = Path(request.app.state.settings.data_dir).expanduser()
    last = OPS.research_home(d) / "ops" / "last_tick.json"
    return {"places_orders": False, "jobs": {k: v[1] for k, v in OPS.JOBS.items()}, "results": OPS.results(d),
            "last_tick": json.loads(last.read_text()) if last.exists() else None, "grades": OPS.grades(d),
            "policy": OPS.policy_state(d), "digest": OPS.latest_digest(d) or await asyncio.to_thread(OPS.digest, d),
            "live_sync": LS.state(d)}


@router.get("/ops/deck")
async def ops_deck(request: Request):
    """The Ops deck: the maintenance bot's fix pull requests with their debriefs, what each waits for, the auto-merge
    switch and the watch's findings. Read from files only; nothing here merges."""
    from ..ops import auth
    from . import maint as MT
    out = MT.deck(Path(request.app.state.settings.data_dir).expanduser())
    out["admin"] = auth.role(request.app.state.settings, request) == "admin"     # buttons only for an admin, on both sites
    return out


def _admin_only(request: Request) -> None:
    from ..ops import auth
    if auth.role(request.app.state.settings, request) != "admin":
        raise HTTPException(403, "admin only")


@router.post("/ops/fix-decision")
async def ops_fix_decision(request: Request, body: dict = Body(...)):
    """Approve or deny one fix pull request (admin only by the write rule). An approval covers the commit shown; the
    test site's ops tick merges it within about 5 minutes if its tests pass. A denial is closed by the bot."""
    from . import maint as MT
    _admin_only(request)
    try:
        rec = MT.decide(Path(request.app.state.settings.data_dir).expanduser(), int(body.get("pr")), str(body.get("decision")),
                        str(body.get("by") or "admin"), str(body.get("sha") or ""), str(body.get("note") or ""))
    except (TypeError, ValueError) as e:
        raise HTTPException(400, str(e)) from e
    return {"ok": True, "decision": rec}


@router.post("/ops/maint-switch")
async def ops_maint_switch(request: Request, body: dict = Body(...)):
    """Turn the bot's auto-merge of SMALL fixes on or off, or resume after a pause (admin only by the write rule)."""
    from . import maint as MT
    _admin_only(request)
    d = Path(request.app.state.settings.data_dir).expanduser()
    by = str(body.get("by") or "admin")
    if body.get("resume"):
        return MT.resume(d, by)
    return MT.set_switch(d, bool(body.get("on")), by)


@router.get("/paper/orders")
async def paper_orders_log(request: Request):
    """Every paper order of every strategy on paper, newest first: read-only."""
    import asyncio
    from . import order_log as OL
    return await asyncio.to_thread(OL.view, Path(request.app.state.settings.data_dir).expanduser())


@router.get("/desks")
async def desks(request: Request):
    """The Bots section's Day desk and Swing desk views: read-only, from the tracker and the result files."""
    import asyncio
    from . import desks as DK
    return await asyncio.to_thread(DK.desks, Path(request.app.state.settings.data_dir).expanduser(), _tracker(request))


@router.get("/market-scan")
async def market_scan(request: Request):
    """The market trend scanner's newest reading (display only; untested until batch 199 reports). Read-only."""
    from . import market_scan as MS
    data = Path(request.app.state.settings.data_dir).expanduser()
    return {"scan": MS.latest(data), "status": MS.status(data), "on": bool(request.app.state.settings.market_scan)}


@router.get("/paper/live")
async def paper_live(request: Request):
    """The paper accounts marked to live prices (display only; they trade at the close). Read-only market data."""
    import asyncio
    from . import paper_live as PL
    return await asyncio.to_thread(PL.live, Path(request.app.state.settings.data_dir).expanduser(), request.app.state.settings)


@router.get("/paper/desk")
async def paper_desk(request: Request):
    """The paper trading tracker on the Lab: which books are on paper, which are mirrored to Alpaca paper, Alpaca's plan,
    sent orders and slices, and each account against SPY on the same days. Read-only."""
    import asyncio
    from . import paper_desk as PD
    return await asyncio.to_thread(PD.view, Path(request.app.state.settings.data_dir).expanduser())


@router.get("/paper/page/{bid}")
async def paper_page(request: Request, bid: str):
    """One paper book on its own page: account, trades, summary and what was done (from docs/29 and the ledger). Read-only."""
    import asyncio
    from . import paper_desk as PD
    out = await asyncio.to_thread(PD.page, Path(request.app.state.settings.data_dir).expanduser(), bid)
    if out is None:
        raise HTTPException(404, f"no paper book {bid}: not in data")
    return out


@router.get("/paper/book/{bid}")
async def paper_book(request: Request, bid: str):
    """One kept paper book in full: account, orders, rating and why. Read-only."""
    import asyncio
    from . import paper_live as PL
    out = await asyncio.to_thread(PL.book, Path(request.app.state.settings.data_dir).expanduser(), bid, _tracker(request))
    if out is None:
        raise HTTPException(404, f"no kept paper book {bid}")
    return out


@router.get("/report/{sid}")
async def report(request: Request, sid: str):
    p = _dir(request) / "reports" / f"{Path(sid).name}.json"
    if not p.exists():
        raise HTTPException(404, "no report yet: not in data")
    return json.loads(p.read_text())


@router.get("/tracker/{kind}/{oid}/{ver}")
async def tracker(request: Request, kind: str, oid: str, ver: int):
    tr = _tracker(request)
    owner = _owner(tr, kind, oid, ver)
    sigs = tr.signals(kind, oid, ver)
    live = tr.live(kind, oid, ver)
    return {"label": LABEL, "kind": kind, "owner": owner, "signals": sigs[-200:], "signals_total": len(sigs),
            "live": live, "side_by_side": SD.side_by_side(sigs, live)}


@router.post("/live/{kind}/{oid}/{ver}")
async def add_live(request: Request, kind: str, oid: str, ver: int, body: dict = Body(...)):
    tr = _tracker(request)
    _owner(tr, kind, oid, ver)
    try:
        tid = tr.add_live(kind, oid, ver, body)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "id": tid}


@router.put("/live/{tid}")
async def edit_live(request: Request, tid: int, body: dict = Body(...)):
    tr = _tracker(request)
    if not tr.q("SELECT 1 FROM live_trade WHERE id=?", (tid,)):
        raise HTTPException(404, "no such trade")
    try:
        tr.edit_live(tid, body)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.delete("/live/{tid}")
async def delete_live(request: Request, tid: int):
    _tracker(request).delete_live(tid)
    return {"ok": True}
