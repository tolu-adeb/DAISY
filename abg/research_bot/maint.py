"""The maintenance bot's server half and the Ops deck (Toluwani, Dec 7 2026: "a maintenance bot for the site that runs
tests and patches bugs", "push and pull these patches alongside a debrief of fixes in an op deck", "an approve/deny fix
button in that deck so that I still have some control ... whilst smaller fixes run auto").

Who does what:
  * GitHub Actions (.github/workflows/tests.yml) runs the test suite on every push to ``next``, on every fix pull
    request and nightly. Free for a public repository.
  * The test site's ops tick calls :func:`tick` every 5 minutes. It runs :func:`watch` (site health, every Lab and desk
    view built once, data freshness, user-experience signals such as Lab rows stuck in one state, failed builds and
    server errors), reads the fix pull requests from GitHub, and merges or reverts them under the rules below.
  * A nightly cloud scheduled task (Claude, on Toluwani's plan, docs/maint/BOT.md) reads the watch issues and the
    failing tests, writes a fix plus a test that catches the bug, and opens a pull request from a ``maint/`` branch into
    ``next`` with a plain-words debrief in its body. It never pushes to ``next`` itself.

The rules (:func:`classify`, computed here, never by the bot):
  * blocked: touches a file the bot may never change (policy, rules, ledger, keys, data, workflows, its own rules).
    Never merged, even with an approval: a person makes that change by hand.
  * major: touches scoring, grading, strategy, valuation, paper or order code, or dependencies; or is bigger than
    the small limits. Waits for Toluwani's Approve or Deny in the Ops deck, and the digest tells him about it.
  * small: at most 3 code files and 80 changed lines outside tests, only in display or plumbing code, and it adds or
    changes a test. Merges by itself only when the auto-merge switch is ON (it starts OFF); otherwise it waits like a
    major one.
Every merge also needs the pull request's checks green. At most 3 bot merges a day. A merge whose tests then fail on
``next``, or that the live sync rolls back, is reverted and counts as a bad patch; two bad patches in 14 days pause all
bot merging until Toluwani resumes it. The switch and the pause live in the test site's data folder, not the repository,
so the bot cannot flip them.

Read-only toward GitHub except the merge and revert pushes, which use the runner's deploy key. No order is placed, no
rule changes. Research, not advice.
"""
from __future__ import annotations

import datetime as dt
import fnmatch
import hashlib
import json
import re
import urllib.request
from pathlib import Path

from . import ops as OPS

NY = OPS.NY
REPO = "tolu-adeb/DAISY"
BRANCH_PREFIX = "maint/"
DAILY_CAP = 3
BAD_LIMIT, BAD_DAYS = 2, 14
SMALL_FILES, SMALL_LINES = 3, 80
STUCK_HOURS = 6
REFRESH_MIN = 15                     # unauthenticated GitHub API: 60 calls an hour, so the cache is refreshed sparingly

BLOCKED = [
    "docs/automation_policy.yaml", "docs/ledger.csv", "docs/batch_queue.json", "docs/ops_queue.json", "docs/29*",
    "docs/maint/*", "abg/research_bot/maint.py", "tests/test_maint.py", ".github/*", "deploy/*", "*.env", ".env*",
    "*secret*", "*token*", "*.key", "*.pem", "research/*", "data/*", "configs/*", "scripts/*batch*", "scripts/exam*",
    "scripts/runner_publish.py", "scripts/paper_*", "abg/research_bot/guard.py", "abg/research_bot/live_sync.py",
    "abg/research_bot/families/*", "abg/ops/auth.py",
]
MAJOR = [
    # scoring, grading and strategy logic always count as major (the coordinator's note of Dec 7, Toluwani's ask)
    "abg/research_bot/tester.py", "abg/research_bot/search.py", "abg/research_bot/mix.py", "abg/research_bot/costs.py",
    "abg/research_bot/batches.py", "abg/research_bot/desks.py", "abg/research_bot/lab.py", "abg/research_bot/builder.py",
    "abg/research_bot/intraday.py", "abg/research_bot/paper*.py", "abg/research_bot/tracker.py", "abg/research_bot/run.py",
    "abg/research_bot/report.py", "abg/research_bot/side.py", "abg/research_bot/ops.py",
    "abg/tradebook/*", "abg/stocks/*", "abg/pitch/*", "abg/portfolio/*", "abg/risk*", "abg/broker*", "abg/engine*",
    "abg/providers/*", "scripts/*", "pyproject.toml", "swingdesk/*", "abg/ops/*",
]
SMALL_OK = ["abg/api/static/*", "abg/research_bot/routes.py", "abg/research_bot/whatsnew.py", "docs/*.md", "README.md"]


def _match(path: str, pats: list[str]) -> str | None:
    return next((p for p in pats if fnmatch.fnmatch(path, p)), None)


def classify(files: list[dict]) -> dict:
    """``files``: [{"path", "added", "deleted"}] as GitHub lists a pull request's files. Returns size small, major or
    blocked with the reasons in plain words. Computed here; the bot's own label is never trusted."""
    paths = [str(f.get("path") or f.get("filename") or "") for f in files]
    blocked = [(p, _match(p, BLOCKED)) for p in paths if _match(p, BLOCKED)]
    if blocked:
        return {"size": "blocked", "reasons": [f"{p} is a file the bot may never change ({m})" for p, m in blocked]}
    code = [f for f, p in zip(files, paths) if not p.startswith("tests/")]
    tests = [p for p in paths if p.startswith("tests/")]
    lines = sum(int(f.get("added") or f.get("additions") or 0) + int(f.get("deleted") or f.get("deletions") or 0) for f in code)
    reasons = []
    for f in code:
        p = str(f.get("path") or f.get("filename"))
        m = _match(p, MAJOR)
        if m:
            reasons.append(f"{p} is scoring, grading, strategy, money or dependency code")
        elif not _match(p, SMALL_OK):
            reasons.append(f"{p} is outside the display and plumbing files")
    if len(code) > SMALL_FILES:
        reasons.append(f"{len(code)} code files changed (small is at most {SMALL_FILES})")
    if lines > SMALL_LINES:
        reasons.append(f"{lines} code lines changed (small is at most {SMALL_LINES})")
    if not tests:
        reasons.append("no test added or changed")
    if reasons:
        return {"size": "major", "reasons": reasons, "code_lines": lines}
    return {"size": "small", "reasons": [f"{len(code)} display or plumbing file(s), {lines} lines, with a test"], "code_lines": lines}


# --------------------------------------------------------------------------- the debrief inside each pull request
_DEBRIEF = re.compile(r"<!--\s*daisy-debrief\s*(\{.*?\})\s*-->", re.S)
DEBRIEF_KEYS = ("what_broke", "cause", "fix", "tests", "seen_by", "user_facing")


def parse_debrief(body: str | None) -> dict:
    m = _DEBRIEF.search(body or "")
    if not m:
        return {"missing": True}
    try:
        d = json.loads(m.group(1))
    except ValueError:
        return {"missing": True}
    return {k: str(d.get(k))[:600] for k in DEBRIEF_KEYS if d.get(k) is not None}


# --------------------------------------------------------------------------- files in the test site's data folder
def mdir(data: Path) -> Path:
    d = OPS.ops_dir(data) / "maint"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _jl(f: Path) -> list[dict]:
    out = []
    for line in (f.read_text().splitlines() if f.exists() else []):
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def _append(f: Path, rec: dict) -> dict:
    prev = _jl(f)
    rec = {**rec, "prev": prev[-1].get("hash") if prev else None}
    rec["hash"] = hashlib.sha256(json.dumps(rec, sort_keys=True).encode()).hexdigest()[:16]
    with f.open("a") as fh:
        fh.write(json.dumps(rec) + "\n")
    return rec


# The live site reads the test site's maint folder through its research/books symlink, but its service may only write
# its own data folder (ProtectHome=read-only, ReadWritePaths=$DATA_DIR): an Approve pressed on live failed with
# "Read-only file system" (Dec 8 2026). So a choice that cannot reach the shared folder goes to the site's own inbox,
# <data>/research_bot/maint_inbox.jsonl; the deck reads it at once and the test site's ops tick moves it across.
def inbox(data: Path) -> Path:
    return Path(data) / "research_bot" / "maint_inbox.jsonl"


def _live_data() -> Path:
    import os
    return Path(os.environ.get("ABG_LIVE_DATA", "~/abg-data")).expanduser()


def _record(data: Path, name: str, rec: dict) -> dict:
    try:
        return _append(mdir(data) / name, rec)
    except OSError:
        f = inbox(data)
        f.parent.mkdir(parents=True, exist_ok=True)
        return _append(f, {**rec, "file": name})


def _records(data: Path, name: str) -> list[dict]:
    """The shared file's lines plus this site's inbox lines not yet moved across, oldest first."""
    have = _jl(mdir(data) / name)
    seen = {r.get("hash") for r in have} | {r.get("from_inbox") for r in have}
    extra = [r for r in _jl(inbox(data)) if r.get("file") == name and r.get("hash") not in seen]
    return sorted(have + extra, key=lambda r: str(r.get("at", "")))


def import_inbox(data: Path, src: Path | None = None) -> int:
    """Test site's ops tick: move the live site's (and this site's) inbox lines into the shared files, once each."""
    n = 0
    for f in {inbox(src or _live_data()), inbox(data)}:
        for r in _jl(f):
            name = r.get("file")
            if name not in ("decisions.jsonl", "switch.jsonl"):
                continue
            have = _jl(mdir(data) / name)
            if r.get("hash") in {x.get("from_inbox") for x in have}:
                continue
            rec = {k: v for k, v in r.items() if k not in ("file", "prev", "hash")}
            _append(mdir(data) / name, {**rec, "from_inbox": r.get("hash")})
            if name == "switch.jsonl":
                _apply_switch(data, rec)
            n += 1
    return n


def _apply_switch(data: Path, rec: dict) -> None:
    a, p = mdir(data) / "AUTOMERGE", mdir(data) / "PAUSE"
    if rec.get("resumed"):
        if p.exists():
            p.unlink()
    elif rec.get("automerge"):
        a.write_text(f"{rec.get('at')} by {str(rec.get('by'))[:40]}")
    elif a.exists():
        a.unlink()


def switch(data: Path) -> dict:
    f = mdir(data) / "AUTOMERGE"
    p = mdir(data) / "PAUSE"
    out = {"automerge": f.exists(), "since": f.read_text().strip()[:80] if f.exists() else None,
           "paused": p.read_text().strip()[:300] if p.exists() else None, "pending": None}
    waiting = [r for r in _jl(inbox(data)) if r.get("file") == "switch.jsonl"
               and r.get("hash") not in {x.get("from_inbox") for x in _jl(mdir(data) / "switch.jsonl")}]
    if waiting:                                            # pressed on this site; the test site applies it within 5 minutes
        r = waiting[-1]
        out["pending"] = "resume" if r.get("resumed") else ("on" if r.get("automerge") else "off")
    return out


def set_switch(data: Path, on: bool, by: str, now: dt.datetime | None = None) -> dict:
    now = now or dt.datetime.now(NY)
    rec = {"at": now.isoformat(timespec="seconds"), "automerge": on, "by": by[:40]}
    try:
        _apply_switch(data, rec)
        _append(mdir(data) / "switch.jsonl", rec)
    except OSError:
        _record(data, "switch.jsonl", rec)
    return switch(data)


def resume(data: Path, by: str, now: dt.datetime | None = None) -> dict:
    now = now or dt.datetime.now(NY)
    rec = {"at": now.isoformat(timespec="seconds"), "resumed": True, "by": by[:40]}
    try:
        _apply_switch(data, rec)
        _append(mdir(data) / "switch.jsonl", rec)
    except OSError:
        _record(data, "switch.jsonl", rec)
    return switch(data)


def decide(data: Path, pr: int, decision: str, by: str, sha: str, note: str = "", now: dt.datetime | None = None) -> dict:
    """An Approve covers the exact commit Toluwani saw: if the bot pushes more to the branch, it has to be approved again."""
    if decision not in ("approve", "deny"):
        raise ValueError("decision is approve or deny")
    if not re.fullmatch(r"[0-9a-f]{7,40}", str(sha or "")):
        raise ValueError("sha of the reviewed commit is needed")
    now = now or dt.datetime.now(NY)
    return _record(data, "decisions.jsonl", {"at": now.isoformat(timespec="seconds"), "pr": int(pr), "decision": decision,
                                             "sha": sha, "by": by[:40], "note": note[:300]})


def decisions(data: Path) -> dict[int, dict]:
    out = {}
    for r in _records(data, "decisions.jsonl"):
        out[int(r["pr"])] = r                                  # the latest decision on a pull request stands
    return out


# --------------------------------------------------------------------------- GitHub, read-only and cached
def _gh(path: str, timeout: int = 20):
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/{path}",
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "daisy-ops-deck"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def _checks(sha: str, gh=_gh) -> str:
    """success, failure or pending for a commit, from its check runs (GitHub Actions). A cancelled run proves nothing:
    a newer push cancels it (Dec 8 2026: fix #3 was reverted because its run on next was cancelled by a ledger push),
    so it is left out and the commit reads pending until a run finishes."""
    runs = [r for r in (gh(f"commits/{sha}/check-runs?per_page=50") or {}).get("check_runs") or [] if r.get("conclusion") != "cancelled"]
    if not runs:
        return "pending"
    if any(r.get("conclusion") in ("failure", "timed_out", "action_required") for r in runs):
        return "failure"
    return "success" if all(r.get("status") == "completed" for r in runs) else "pending"


def refresh(data: Path, now: dt.datetime | None = None, gh=_gh, force: bool = False) -> dict:
    """Read the fix pull requests (head branch maint/...) into maint/prs.json. Files are cached per head commit."""
    now = now or dt.datetime.now(NY)
    f = mdir(data) / "prs.json"
    old = json.loads(f.read_text()) if f.exists() else {"prs": {}}
    if not force and old.get("at") and (now - dt.datetime.fromisoformat(old["at"])).total_seconds() < REFRESH_MIN * 60:
        return old
    try:
        pulls = gh("pulls?state=all&base=next&per_page=30&sort=created&direction=desc")
    except Exception as e:  # noqa: BLE001 - the deck shows the last good read
        old["error"] = f"GitHub not reachable: {type(e).__name__}"
        return old
    prs = {}
    for p in pulls:
        ref = (p.get("head") or {}).get("ref") or ""
        if not ref.startswith(BRANCH_PREFIX):
            continue
        n, sha = int(p["number"]), p["head"]["sha"]
        was = old["prs"].get(str(n)) or {}
        rec = {"number": n, "title": p.get("title"), "url": p.get("html_url"), "branch": ref, "sha": sha,
               "state": "merged" if p.get("merged_at") else p.get("state"), "created": p.get("created_at"),
               "merged_at": p.get("merged_at"), "closed_at": p.get("closed_at"), "debrief": parse_debrief(p.get("body")),
               "revert_of": (re.search(r"revert-of:\s*#?(\d+)", p.get("body") or "") or [None, None])[1]}
        if was.get("sha") == sha and "files" in was:
            rec["files"], rec["class"] = was["files"], was["class"]
        else:
            try:
                fl = gh(f"pulls/{n}/files?per_page=100")
                rec["files"] = [{"path": x["filename"], "added": x.get("additions", 0), "deleted": x.get("deletions", 0)} for x in fl]
                rec["class"] = classify(rec["files"])
            except Exception as e:  # noqa: BLE001
                rec["files"], rec["class"] = [], {"size": "major", "reasons": [f"files not read: {type(e).__name__}"]}
        if rec["state"] == "open":
            try:
                rec["checks"] = _checks(sha, gh) if was.get("sha") != sha or was.get("checks") != "success" else "success"
            except Exception:  # noqa: BLE001
                rec["checks"] = "pending"
        else:
            rec["checks"] = was.get("checks")
        prs[str(n)] = rec
    out = {"at": now.isoformat(timespec="seconds"), "prs": prs}
    f.write_text(json.dumps(out, indent=1))
    return out


# --------------------------------------------------------------------------- the watch: tests the site as a user would
def _stuck_rows(data: Path, now: dt.datetime) -> list[dict]:
    from . import lab as LB
    out = []
    for r in LB.queue(data):
        st = r.get("status")
        b = (r.get("build") or {}).get("status")
        when = r.get("decided_at") or r.get("at")
        if not when:
            continue
        try:
            t = dt.datetime.fromisoformat(str(when).replace("Z", "+00:00"))
        except ValueError:
            continue
        hours = (now - t.astimezone(NY)).total_seconds() / 3600
        if b == "failed":
            out.append({"kind": "build_failed", "key": r["id"], "words": f"Lab build \"{r.get('title') or r['id']}\" failed: {str((r.get('build') or {}).get('error') or '')[:160]}"})
        elif st == "approved" and hours > STUCK_HOURS and (r.get("card") or {}).get("buildable"):
            out.append({"kind": "stuck_row", "key": r["id"], "words": f"Lab row \"{r.get('title') or r['id']}\" approved {hours:.0f} h ago and still not built"})
        elif st == "approved" and not r.get("title"):
            out.append({"kind": "no_title", "key": r["id"], "words": f"Lab row {r['id']} has no title"})
    return out


def _views(data: Path) -> list[dict]:
    """Build every page's data once, the way a visitor's browser asks for it. An exception is a broken page."""
    from . import lab as LB
    from . import paper_desk as PD
    from . import whatsnew as WN
    out = []
    for name, fn in (("Lab", lambda: LB.view(data)), ("Lab queue", lambda: LB.queue(data)), ("Paper trading", lambda: PD.view(data)),
                     ("What's new", lambda: WN.view(data)), ("Status digest", lambda: OPS.digest(data))):
        try:
            fn()
        except Exception as e:  # noqa: BLE001 - this is the finding
            out.append({"kind": "page_error", "key": name, "words": f"the {name} page fails to build: {type(e).__name__}: {OPS.scrub(str(e))[:160]}"})
    return out


def _server_errors(unit: str = "abg-next") -> list[dict]:
    # the exact form the test site's sudoers line allows (blocks/live-sync-setup.sh): the last 100 lines
    code, txt = OPS._sh(["sudo", "-n", "journalctl", "-u", unit, "-n", "100", "--no-pager"], timeout=60)
    if code != 0:
        return []
    tb = txt.count("Traceback (most recent call last)")
    e500 = len(re.findall(r"\" 500\b", txt))
    if not (tb or e500):
        return []
    last = [ln for ln in txt.splitlines() if re.search(r"Error|Exception", ln)][-1:] or [""]
    return [{"kind": "server_error", "key": unit, "words": f"{unit}: {tb} tracebacks and {e500} server errors in its last 100 log lines. Last: {OPS.scrub(last[0])[-200:]}"}]


def watch(data: Path, now: dt.datetime | None = None, write: bool = True, server_errors=_server_errors, health=None) -> dict:
    """One watch pass. An issue is 'confirmed' once it is seen on two passes in a row; only confirmed issues reach the
    digest and the fix bot (one bad minute is not a bug)."""
    now = now or dt.datetime.now(NY)
    health = health or OPS._health
    found = []
    for name, port in (("test site", OPS.TEST_PORT), ("live site", OPS.LIVE_PORT)):
        h = health(port)
        if h != "200":
            found.append({"kind": "health", "key": name, "words": f"the {name} health check answered {h}"})
    d = OPS.digest(data, now)
    for k in ("data", "daily_pass", "paper"):
        v = d["lights"].get(k) or {}
        if v.get("light") in ("error", "failed"):
            found.append({"kind": "freshness", "key": k, "words": v["words"]})
    found += _views(data) + _stuck_rows(data, now) + server_errors()
    f = mdir(data) / "watch.json"
    old = {i["id"]: i for i in (json.loads(f.read_text()).get("issues", []) if f.exists() else [])}
    issues = []
    for x in found:
        iid = hashlib.sha256(f"{x['kind']}|{x['key']}".encode()).hexdigest()[:10]
        was = old.get(iid)
        issues.append({**x, "id": iid, "first_seen": was["first_seen"] if was else now.isoformat(timespec="seconds"),
                       "passes": (was["passes"] + 1) if was else 1, "confirmed": bool(was)})
    out = {"at": now.isoformat(timespec="seconds"), "issues": issues,
           "headline": f"{sum(i['confirmed'] for i in issues)} confirmed issue(s)" if issues else "nothing found"}
    if write:
        f.write_text(json.dumps(out, indent=1))
    return out


# --------------------------------------------------------------------------- merging and reverting (test site only)
def _today_merges(data: Path, now: dt.datetime) -> list[dict]:
    """One per pull request: a second record for the same one (Dec 8 2026: fix #4 was recorded twice because the
    GitHub read still listed it open) does not use up the daily cap."""
    out = {}
    for r in _jl(mdir(data) / "merges.jsonl"):
        if r.get("kind") == "merge" and str(r.get("at", ""))[:10] == now.date().isoformat():
            out.setdefault(r.get("pr"), r)
    return list(out.values())


def _merged(data: Path) -> dict:
    """Pull requests this server merged (the latest record each), for the minutes before the GitHub read catches up."""
    out = {}
    for r in _jl(mdir(data) / "merges.jsonl"):
        if r.get("kind") == "merge":
            out[r.get("pr")] = r
        elif r.get("kind") == "revert":
            out.pop(r.get("pr"), None)
    return out


def bad_patches(data: Path, now: dt.datetime) -> list[dict]:
    cut = (now - dt.timedelta(days=BAD_DAYS)).isoformat()
    return [r for r in _jl(mdir(data) / "merges.jsonl") if r.get("kind") == "revert" and str(r.get("at", "")) >= cut]


def plan(data: Path, prs: dict, now: dt.datetime) -> list[dict]:
    """What each open fix pull request waits for, and which ones may merge now. Pure: no git, no network."""
    sw, dec = switch(data), decisions(data)
    room = DAILY_CAP - len(_today_merges(data, now))
    out = []
    done = _merged(data)
    for p in sorted(prs.values(), key=lambda p: p["number"]):
        if p.get("state") != "open":
            continue
        if p["number"] in done and done[p["number"]].get("head") in (None, p.get("sha")):
            continue                                       # merged here; the GitHub read has not caught up yet
        size = (p.get("class") or {}).get("size", "major")
        rec = dec.get(p["number"]) or {}
        d = rec.get("decision")
        if d == "approve" and not str(p.get("sha", "")).startswith(str(rec.get("sha") or "-")):
            d = None                                           # approved an older commit: the new one needs a new look
        why = None
        if size == "blocked":
            why = "blocked: it touches a file the bot may never change; a person has to make this change"
        elif d == "deny":
            why = "denied by you; the bot closes it on its next run"
        elif p.get("checks") != "success":
            why = "waiting for its tests to pass" if p.get("checks") != "failure" else "its tests fail; the bot will retry or close it"
        elif p.get("debrief", {}).get("missing"):
            why = "no debrief in the pull request; not merged without one"
        elif sw["paused"]:
            why = f"bot merging is paused: {sw['paused'][:120]}"
        elif size == "major" and d != "approve":
            why = "major: waiting for your Approve or Deny"
        elif size == "small" and d != "approve" and not sw["automerge"]:
            why = "small: waiting for your Approve (auto-merge is off)"
        elif room <= 0:
            why = f"daily cap of {DAILY_CAP} bot merges reached; tomorrow"
        out.append({"number": p["number"], "size": size, "decision": d, "merge": why is None, "why": why or "merging now"})
        if why is None:
            room -= 1
    return out


def _merge_push(p: dict) -> tuple[bool, str, str | None]:
    """Merge one fix branch into next from the runner's publish clone and push with its deploy key."""
    import sys
    sys.path.insert(0, str(OPS.ROOT / "scripts"))
    import runner_publish as RP
    if RP.enabled():
        return False, RP.enabled(), None
    with RP.locked():
        RP._clone()
        RP._g("fetch", "-q", "origin", "next", p["branch"], check=True)
        head = RP._g("rev-parse", f"origin/{p['branch']}").stdout.strip()
        if head != p["sha"]:
            return False, "the branch moved since its tests ran; waiting for the new tests", None
        if RP._g("merge-base", "--is-ancestor", head, "origin/next").returncode == 0:
            return False, "already on next", None
        RP._g("checkout", "-q", "-B", "next", "origin/next", check=True)
        m = RP._g("merge", "--no-ff", "-q", "-m", f"Merge fix #{p['number']}: {p.get('title') or ''}"[:200], head)
        if m.returncode != 0:
            RP._g("merge", "--abort")
            return False, "does not merge cleanly into next; the bot will rebase it", None
        changed = set(RP._g("diff", "--name-only", "HEAD^1", "HEAD").stdout.split())
        if changed != {f["path"] for f in p.get("files") or []}:
            RP._g("reset", "-q", "--hard", "origin/next")
            return False, "the merge changes other files than the pull request lists; held for a person", None
        if RP._g("push", "-q", "origin", "next").returncode != 0:
            RP._g("reset", "-q", "--hard", "origin/next")
            return False, "push to next refused; tried again next tick", None
        return True, "merged and pushed", RP._g("rev-parse", "HEAD").stdout.strip()


def _revert_push(merge_sha: str, number: int) -> tuple[bool, str, str | None]:
    import sys
    sys.path.insert(0, str(OPS.ROOT / "scripts"))
    import runner_publish as RP
    if RP.enabled():
        return False, RP.enabled(), None
    with RP.locked():
        RP._clone()
        RP._g("fetch", "-q", "origin", "next", check=True)
        RP._g("checkout", "-q", "-B", "next", "origin/next", check=True)
        r = RP._g("revert", "--no-edit", "-m", "1", merge_sha)
        if r.returncode != 0:
            RP._g("revert", "--abort")
            return False, "the revert does not apply cleanly; paging you", None
        RP._g("commit", "--amend", "-q", "-m", f"Revert fix #{number}: its tests failed on next (maintenance bot)")
        if RP._g("push", "-q", "origin", "next").returncode != 0:
            RP._g("reset", "-q", "--hard", "origin/next")
            return False, "push of the revert refused", None
        return True, "reverted", RP._g("rev-parse", "HEAD").stdout.strip()


# --------------------------------------------------------------------------- rescue: a push that breaks the test site
def rescue_plan(data: Path, now: dt.datetime, git=None) -> dict | None:
    """When the live sync holds a commit because the test site did not come up on it (Toluwani, Dec 7 2026: "auto fix
    ... if something on the test site didn't work when it was pushed out ... before the live site is updated"), plan
    to revert, on next, the commits since the version live serves that touch served code. Live already runs the
    version this goes back to, so the revert counts as small. Ledger rows and result files are never reverted."""
    from . import live_sync as LS
    git = git or (lambda *a: LS._git(OPS.ROOT, *a))
    st = LS.state(data) or {}
    held = st.get("held") or {}
    code, head = git("rev-parse", "HEAD")
    head = head.strip() if code == 0 else None
    f = mdir(data) / "rescue.json"
    old = json.loads(f.read_text()) if f.exists() else None
    if not head or head not in held or not str(held[head]).startswith("test site"):
        if old and old.get("status") == "proposed":            # next moved on (a fix or a person): nothing to rescue
            old.update(status="not needed", closed=now.isoformat(timespec="seconds"))
            f.write_text(json.dumps(old, indent=1))
        return None
    if old and old.get("held") == head:
        return old
    good = st.get("live_sha") or st.get("main_sha")
    code, txt = git("log", "--format=%H%x09%s", f"{good}..{head}") if good else (1, "")
    if code != 0 or not txt.strip():
        rec = {"held": head, "good": good, "commits": [], "status": "needs a person", "why": "could not list the commits since live's version"}
    else:
        commits = []
        for line in txt.strip().splitlines():
            sha, _, subj = line.partition("\t")
            c2, names = git("show", "--name-only", "--format=", sha)
            paths = names.split() if c2 == 0 else []
            if any(p == "pyproject.toml" or p.startswith(LS.SERVED) for p in paths):
                commits.append({"sha": sha, "subject": subj[:120], "files": paths[:20]})
        rec = {"held": head, "good": good, "commits": commits, "status": "proposed" if commits else "needs a person",
               "why": str(held[head])[:300]}
    rec["at"] = now.isoformat(timespec="seconds")
    f.write_text(json.dumps(rec, indent=1))
    return rec


def _rescue_push(rec: dict) -> tuple[bool, str, str | None]:
    import sys
    sys.path.insert(0, str(OPS.ROOT / "scripts"))
    import runner_publish as RP
    if RP.enabled():
        return False, RP.enabled(), None
    with RP.locked():
        RP._clone()
        RP._g("fetch", "-q", "origin", "next", check=True)
        RP._g("checkout", "-q", "-B", "next", "origin/next", check=True)
        for c in rec["commits"]:                               # newest first, as git log lists them
            r = RP._g("revert", "--no-edit", c["sha"])
            if r.returncode != 0:
                RP._g("revert", "--abort")
                RP._g("reset", "-q", "--hard", "origin/next")
                return False, f"reverting {c['sha'][:7]} does not apply cleanly", None
        if RP._g("push", "-q", "origin", "next").returncode != 0:
            RP._g("reset", "-q", "--hard", "origin/next")
            return False, "push of the revert refused", None
        return True, f"reverted {len(rec['commits'])} commit(s) so the test site comes back", RP._g("rev-parse", "HEAD").stdout.strip()


def _pause(data: Path, why: str, now: dt.datetime) -> None:
    (mdir(data) / "PAUSE").write_text(f"{now.isoformat(timespec='seconds')}: {why}")


def tick(data: Path, now: dt.datetime | None = None, gh=_gh, merge_fn=_merge_push, revert_fn=_revert_push, post=None,
         do_watch: bool = True, rescue_fn=_rescue_push) -> dict:
    """Called by the ops tick on the test site: watch, read the fix pull requests, merge what the rules allow, and revert
    a merged fix whose tests fail on next."""
    now = now or dt.datetime.now(NY)
    why = OPS.refuse_live(data)
    if why:
        return {"did": "nothing", "why": why}
    res = {}
    try:                                                   # choices pressed on the live site's Ops deck
        res["inbox"] = import_inbox(data)
    except OSError as e:
        res["inbox"] = f"not read: {type(e).__name__}"
    wf = mdir(data) / "watch.json"
    if do_watch and (not wf.exists() or (now.timestamp() - wf.stat().st_mtime) >= REFRESH_MIN * 60 - 30):
        w = watch(data, now)
        res["watch"] = w["headline"]
    prs = refresh(data, now, gh)
    res["prs"] = len(prs.get("prs", {}))
    # 1. a merged fix whose tests fail on next, or after which the live sync held or rolled back, is reverted: a bad patch
    from . import live_sync as LS
    ls = (LS.state(data) or {}).get("last") or {}
    merges = _jl(mdir(data) / "merges.jsonl")
    reverted = {r.get("pr") for r in merges if str(r.get("kind", "")).startswith("revert")}
    open_merges = [r for r in merges if r.get("kind") == "merge" and r.get("pr") not in reverted][-3:]
    for i, m in enumerate(open_merges):
        try:
            state = _checks(m["sha"], gh)
        except Exception:  # noqa: BLE001 - asked again next tick
            state = "pending"
        held = ls.get("step") == "held" and str(ls.get("at", "")) >= str(m["at"]) and i == len(open_merges) - 1
        if state != "failure" and not held:
            continue
        why = "its tests failed on next" if state == "failure" else "the live sync held live back after it"
        ok, words, sha = revert_fn(m["sha"], m["pr"])
        _append(mdir(data) / "merges.jsonl", {"at": now.isoformat(timespec="seconds"), "kind": "revert" if ok else "revert_failed",
                                              "pr": m["pr"], "sha": sha, "words": words, "why": why})
        if post:
            post(f"Fix #{m['pr']} {words}: {why}.", "Maintenance bot")
        if not ok:
            _pause(data, f"could not revert fix #{m['pr']}: {words}", now)
        elif len(bad_patches(data, now)) >= BAD_LIMIT:
            _pause(data, f"{BAD_LIMIT} bad patches in {BAD_DAYS} days; resume in the Ops deck", now)
            if post:
                post("Bot merging is paused after two bad patches. Resume it in the Ops deck when you are ready.", "Maintenance bot")
    # 2. a push broke the test site: revert it (small) so the test site, then live, get a working version again
    rec = rescue_plan(data, now) if rescue_fn is not None else None
    if rec and rec.get("status") == "proposed":
        sw = switch(data)
        d = decisions(data).get(0) or {}
        ok_by = ("your approval" if d.get("decision") == "approve" and str(rec["held"]).startswith(str(d.get("sha") or "-")) else
                 "auto (small)" if sw["automerge"] and not sw["paused"] else None)
        if d.get("decision") == "deny" and str(rec["held"]).startswith(str(d.get("sha") or "-")):
            rec["status"] = "denied"
        elif ok_by:
            ok, words, sha = rescue_fn(rec)
            rec.update(status="reverted" if ok else "failed", words=words, revert_sha=sha, by=ok_by, done=now.isoformat(timespec="seconds"))
            if post:
                post(f"The test site broke on {rec['held'][:7]}: {words}. Live stayed on the last good version and follows once the test site is healthy.", "Maintenance bot")
        elif not rec.get("paged") and post:
            post(f"The test site broke on {rec['held'][:7]}; live is held on the last good version. Approve the revert in the Ops deck, or the fix bot proposes a fix within the hour.", "Maintenance bot")
            rec["paged"] = True
        (mdir(data) / "rescue.json").write_text(json.dumps(rec, indent=1))
        res["rescue"] = rec["status"]
    # 3. merge what the rules allow
    out = []
    for step in plan(data, prs.get("prs", {}), now):
        if not step["merge"]:
            continue
        p = prs["prs"][str(step["number"])]
        try:
            ok, words, sha = merge_fn(p)
        except Exception as e:  # noqa: BLE001
            ok, words, sha = False, f"{type(e).__name__}: {OPS.scrub(str(e))[:160]}", None
        if ok:
            _append(mdir(data) / "merges.jsonl", {"at": now.isoformat(timespec="seconds"), "kind": "merge", "pr": p["number"], "sha": sha, "head": p.get("sha"),
                                                  "size": step["size"], "by": "auto (small)" if step["decision"] != "approve" else "your approval"})
            if post:
                post(f"Fix #{p['number']} merged into next ({step['size']}): {p.get('title')}. Live follows in about 15 minutes.", "Maintenance bot")
        out.append({"pr": p["number"], "ok": ok, "words": words})
    res["merged"] = out
    return res


# --------------------------------------------------------------------------- the Ops deck's data
def _when(s: str | None) -> str:
    if not s:
        return ""
    try:
        return dt.datetime.fromisoformat(str(s).replace("Z", "+00:00")).astimezone(NY).strftime("%a %b %d, %I:%M %p ET")
    except ValueError:
        return str(s)


def deck(data: Path, now: dt.datetime | None = None) -> dict:
    """Everything the Ops deck shows, from files only (no network on a page load)."""
    now = now or dt.datetime.now(NY)
    f = mdir(data) / "prs.json"
    prs = (json.loads(f.read_text()) if f.exists() else {"prs": {}}) or {"prs": {}}
    steps = {s["number"]: s for s in plan(data, prs.get("prs", {}), now)}
    merges = _jl(mdir(data) / "merges.jsonl")
    done = _merged(data)
    dec = decisions(data)
    cards = []
    for p in sorted(prs.get("prs", {}).values(), key=lambda p: -p["number"]):
        n = p["number"]
        mrec = next((m for m in reversed(merges) if m.get("pr") == n and m.get("kind") == "merge"), None)
        rv = next((m for m in reversed(merges) if m.get("pr") == n and m.get("kind", "").startswith("revert")), None)
        st = p.get("state")
        if st == "open" and n in done and done[n].get("head") in (None, p.get("sha")):
            st = "merged"                                  # merged by this server minutes ago
            p = {**p, "merged_at": p.get("merged_at") or done[n].get("at")}
        status = ("reverted" if rv and rv.get("kind") == "revert" else "merged" if st == "merged" else
                  "denied" if (dec.get(n) or {}).get("decision") == "deny" else "closed" if st == "closed" else
                  "waiting" if not (steps.get(n) or {}).get("merge") else "merging")
        cards.append({"number": n, "sha": p.get("sha"), "title": p.get("title"), "url": p.get("url"), "size": (p.get("class") or {}).get("size"),
                      "size_why": (p.get("class") or {}).get("reasons", []), "checks": p.get("checks"), "status": status,
                      "waits_for": (steps.get(n) or {}).get("why") if st == "open" else None,
                      "decision": dec.get(n), "debrief": p.get("debrief") or {}, "files": [x["path"] for x in p.get("files") or []],
                      "opened": _when(p.get("created")), "merged": _when(p.get("merged_at")),
                      "merged_by": (mrec or {}).get("by"), "rollback": ({"words": rv.get("why"), "at": _when(rv.get("at")), "ok": rv.get("kind") == "revert"} if rv else None),
                      "can_decide": st == "open" and (p.get("class") or {}).get("size") != "blocked"})
    w = mdir(data) / "watch.json"
    sw = switch(data)
    rf = mdir(data) / "rescue.json"
    rescue = json.loads(rf.read_text()) if rf.exists() else None
    return {"switch": sw, "rescue": rescue, "cap": DAILY_CAP, "merged_today": len(_today_merges(data, now)), "bad_patches": len(bad_patches(data, now)),
            "bad_limit": BAD_LIMIT, "watch": json.loads(w.read_text()) if w.exists() else None, "read_at": _when(prs.get("at")),
            "github_error": prs.get("error"), "cards": cards,
            "waiting_on_you": sum(1 for c in cards if c["status"] == "waiting" and c["waits_for"] and "your" in c["waits_for"])
                              + (1 if rescue and rescue.get("status") == "proposed" else 0),
            "rules": {"small": f"at most {SMALL_FILES} code files and {SMALL_LINES} changed lines, only display or plumbing code, with a test",
                      "major": "anything touching scoring, grading, strategy, valuation, paper, orders or dependencies, or bigger than small",
                      "blocked": "rules, the policy, the ledger, keys, data, workflows and the bot's own rules: never merged by the bot"},
            "note": "Merged fixes reach live about 15 minutes after the test site, through the live sync's health check and rollback."}


def state_for_bot(data: Path) -> dict:
    """The part of the server state the nightly fix bot reads from runner-results: confirmed issues and decisions."""
    w = mdir(data) / "watch.json"
    issues = [i for i in (json.loads(w.read_text()).get("issues", []) if w.exists() else []) if i.get("confirmed")]
    return {"issues": [{k: i[k] for k in ("id", "kind", "key", "words", "first_seen")} for i in issues][:20],
            "decisions": {str(k): {"decision": v["decision"], "note": v.get("note", "")} for k, v in decisions(data).items()},
            "switch": switch(data), "rescue": (json.loads((mdir(data) / "rescue.json").read_text()) if (mdir(data) / "rescue.json").exists() else None)}
