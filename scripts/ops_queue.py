"""The test site's ops queue, grader and daily digest (abg/research_bot/ops.py). Test site only. Research, not advice.

A systemd timer runs ``tick`` every 5 minutes:
  1. refuses the live site's folder and anything without ABG_OPS_QUEUE=yes;
  2. pulls ``next`` (fast-forward only) so a newly committed ``docs/ops_queue.json`` is seen;
  3. runs each queue id once, from the allow-list only, output scrubbed of secrets;
  4. grades every runner batch that finished and has no grade yet;
  5. builds the daily digest once a day from 7:30 AM New York time;
  6. with ABG_LIVE_SYNC=yes, moves live (~/abg) and GitHub main to what the test site serves (abg/research_bot/live_sync.py).
With ABG_OPS_DISCORD=yes it posts one short line per job, grade and digest to the desk's (test) Discord channel.

    python scripts/ops_queue.py tick | status | digest | grade <batch> | jobs
    python scripts/ops_queue.py sign-policy "<your name>"      (Toluwani only, by hand: signs docs/automation_policy.yaml)
"""
from __future__ import annotations

import datetime as dt
import fcntl
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from abg.research_bot import ops as OPS  # noqa: E402

DIGEST_AT = dt.time(7, 30)
RECONCILE_AT = dt.time(23, 15)


def settings():
    from abg.config import Settings
    return Settings()


def poster(s):
    if os.environ.get("ABG_OPS_DISCORD", "").lower() != "yes":
        return None
    from abg.stocks import discord_style as DS
    url = DS.channel(s, "ops")
    if not url:
        return None
    tag = getattr(s, "stocks_tag", "RESEARCH")

    def post(text: str, title: str = "Ops") -> None:
        import httpx
        try:
            r = httpx.post(url, json={"username": "DAISY ops", "allowed_mentions": {"parse": []},
                                      "content": (DS.header("ops", title, tag=tag) + "\n" + text)[:1990]}, timeout=20)
            if r.status_code >= 400:
                print(json.dumps({"discord": f"HTTP {r.status_code}"}))          # the status only: the URL holds a token
        except Exception as e:                                                   # noqa: BLE001
            print(json.dumps({"discord": type(e).__name__}))
    return post


def tick() -> dict:
    s = settings()
    data = Path(s.data_dir).expanduser().resolve()
    why = OPS.refuse_live(data)
    if why or os.environ.get("ABG_OPS_QUEUE", "").lower() != "yes":
        return {"did": "nothing", "why": why or "ABG_OPS_QUEUE is not yes"}
    od = OPS.ops_dir(data)
    lock = (od / "lock").open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return {"did": "nothing", "why": "another tick is still running"}
    code, why_pull = OPS.pull_next(ROOT)
    post = poster(s)
    res = {"pull": "ok" if code == 0 else "failed: " + why_pull[-200:]}
    jobs = OPS.run_pending(data)
    res["jobs"] = [{k: r.get(k) for k in ("id", "job", "status")} for r in jobs]
    for r in jobs:                                         # the ops channel hears about a job only when it did not succeed
        if post and r.get("status") != "success":
            post(f"{r.get('id')} · {r.get('job', '?')} · {r['status']}\n{(r.get('output') or r.get('why') or '')[:1400]}", "Job needs a look")
    graded = []
    rd = data / "research" / "runner"
    for f in sorted(rd.glob("*.json")) if rd.exists() else []:
        if f.name.endswith(".grade.json") or f.name == "last_tick.json" or ".failed-" in f.name:
            continue
        try:
            st = json.loads(f.read_text())
        except ValueError:
            continue
        if st.get("status") == "done" and not (rd / f"{f.stem}.grade.json").exists():
            g = OPS.grade_batch(data, f.stem, write=True)
            graded.append(g["line"])
            if post and any(x["group"] in ("proven", "hindsight") for x in g["rows"]) or post and g["exam"]:
                post(g["line"], "Batch graded")
    res["graded"] = graded
    now = dt.datetime.now(OPS.NY)
    rc = data / "research" / "paper" / "reconcile.json"            # nightly reconciliation, once the 22:40 paper run is done
    if now.time() >= RECONCILE_AT and (not rc.exists() or dt.datetime.fromtimestamp(rc.stat().st_mtime, OPS.NY).date() < now.date()):
        code, txt = OPS.JOBS["reconcile"][0](data, {})
        res["reconcile"] = txt.strip()[-300:]
        if post and ("do not match" in txt or code != 0):
            post(f"Reconciliation: {txt.strip()[-1200:]}", "Alpaca paper does not match the books")
    if now.time() >= DIGEST_AT and not (od / "digest" / f"{now.date().isoformat()}.json").exists():
        d = OPS.digest(data, now, write=True)
        res["digest"] = d["headline"]
        if post:
            post(OPS.digest_text(d), "Daily digest")
    if os.environ.get("ABG_LIVE_SYNC", "").lower() == "yes":   # live follows the test site (Toluwani, Dec 6 2026)
        from abg.research_bot import live_sync as LS
        try:
            res["live_sync"] = LS.sync(data, post=post)
        except Exception as e:                                                   # noqa: BLE001 - tried again next tick
            res["live_sync"] = {"step": "error", "words": f"{type(e).__name__}: {e}"[:200]}
    if os.environ.get("ABG_MAINT", "").lower() == "yes":      # the maintenance bot's server half (Toluwani, Dec 7 2026)
        from abg.research_bot import maint as MT
        try:
            res["maint"] = MT.tick(data, now, post=post)
        except Exception as e:                                                   # noqa: BLE001 - tried again next tick
            res["maint"] = {"error": f"{type(e).__name__}: {e}"[:200]}
    try:                                                   # what the server is doing, on runner-results (only on change)
        sys.path.insert(0, str(ROOT / "scripts"))
        import runner_publish as RP
        payload, key = OPS.server_state(data, now)
        res["state"] = RP.publish_state(payload, key, od / "state_published.key")
    except Exception as e:                                                       # noqa: BLE001 - tried again next tick
        res["state"] = f"{type(e).__name__}: {e}"[:200]
    (od / "last_tick.json").write_text(json.dumps({"at": now.isoformat(timespec="seconds"), **res}))
    return res


def main(argv: list[str]) -> None:
    cmd = argv[0] if argv else "status"
    if cmd == "tick":
        print(json.dumps(tick()))
        return
    if cmd == "jobs":
        print(json.dumps({k: v[1] for k, v in OPS.JOBS.items()}, indent=1))
        return
    data = Path(settings().data_dir).expanduser().resolve()
    if cmd == "status":
        last = OPS.ops_dir(data) / "last_tick.json"
        print(json.dumps({"last_tick": json.loads(last.read_text()) if last.exists() else None,
                          "results": [{k: r.get(k) for k in ("id", "job", "status", "ended")} for r in OPS.results(data, 10)],
                          "policy": OPS.policy_state(data)}, indent=1))
    elif cmd == "digest":
        print(OPS.digest_text(OPS.digest(data, write=not OPS.refuse_live(data))))
    elif cmd == "grade" and len(argv) > 1:
        print(json.dumps(OPS.grade_batch(data, argv[1], write=not OPS.refuse_live(data)), indent=1))
    elif cmd == "sign-policy" and len(argv) > 1:
        print(json.dumps(OPS.sign_policy(data, argv[1])))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
