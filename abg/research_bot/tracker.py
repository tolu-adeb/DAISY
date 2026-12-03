"""Tracker tables (SQLite, in the test data directory only).

strategy    one row per (id, version): definition, style, status. A rule change is a new version.
mix         one row per (id, version): members with weights, and the combining rules.
signal      every signal a strategy or mix sent: time, instrument, side, intended price, stop, target, reason.
paper_fill  the paper tracker: ideal and realistic fills per signal. Written by the bot only; nobody edits it.
live_trade  trades members actually took, entered by an admin; linked to a signal when there is one.
Trackers are kept per version, so results from different rules never mix.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
STATUSES = ("research", "paper", "signal", "retired")

SCHEMA = """
CREATE TABLE IF NOT EXISTS strategy (
  id TEXT NOT NULL, version INTEGER NOT NULL, name TEXT NOT NULL, style TEXT NOT NULL, side TEXT NOT NULL,
  family TEXT, params TEXT NOT NULL, rules TEXT NOT NULL, rules_hash TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'research', created TEXT NOT NULL, PRIMARY KEY (id, version)
);
CREATE TABLE IF NOT EXISTS mix (
  id TEXT NOT NULL, version INTEGER NOT NULL, name TEXT NOT NULL, members TEXT NOT NULL, rules TEXT NOT NULL,
  rules_hash TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'research', created TEXT NOT NULL, PRIMARY KEY (id, version)
);
CREATE TABLE IF NOT EXISTS signal (
  id INTEGER PRIMARY KEY AUTOINCREMENT, owner_kind TEXT NOT NULL, owner_id TEXT NOT NULL, owner_version INTEGER NOT NULL,
  ts TEXT NOT NULL, symbol TEXT NOT NULL, side TEXT NOT NULL, price REAL NOT NULL, stop REAL, target REAL,
  max_bars INTEGER, session_exit INTEGER NOT NULL DEFAULT 0, reason TEXT, data TEXT, created TEXT NOT NULL,
  UNIQUE (owner_kind, owner_id, owner_version, ts, symbol, side)
);
CREATE INDEX IF NOT EXISTS signal_owner ON signal(owner_kind, owner_id, owner_version, ts);
CREATE TABLE IF NOT EXISTS paper_fill (
  signal_id INTEGER PRIMARY KEY REFERENCES signal(id), status TEXT NOT NULL,
  ideal_entry_ts TEXT, ideal_entry REAL, ideal_exit_ts TEXT, ideal_exit REAL, ideal_reason TEXT, ideal_r REAL, ideal_ret REAL,
  real_entry_ts TEXT, real_entry REAL, real_exit_ts TEXT, real_exit REAL, real_reason TEXT, real_r REAL, real_ret REAL,
  cost_bps REAL, latency_bars INTEGER, updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS live_trade (
  id INTEGER PRIMARY KEY AUTOINCREMENT, owner_kind TEXT NOT NULL, owner_id TEXT NOT NULL, owner_version INTEGER NOT NULL,
  signal_id INTEGER REFERENCES signal(id), own_idea INTEGER NOT NULL DEFAULT 0, symbol TEXT NOT NULL, side TEXT NOT NULL,
  entry_ts TEXT NOT NULL, entry_price REAL NOT NULL, size REAL NOT NULL, exit_ts TEXT, exit_price REAL, notes TEXT,
  entered_by TEXT, created TEXT NOT NULL, updated TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS live_owner ON live_trade(owner_kind, owner_id, owner_version);
"""


def now_iso() -> str:
    return datetime.now(NY).isoformat(timespec="seconds")


def _hash(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:16]


class Tracker:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.db = sqlite3.connect(str(self.path), check_same_thread=False, timeout=10.0)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        self.db.commit()

    @classmethod
    def for_data_dir(cls, data_dir: Path | str) -> "Tracker":
        return cls(Path(data_dir) / "research_bot" / "tracker.sqlite3")

    def close(self):
        with self._lock:
            self.db.close()

    def q(self, sql: str, args: tuple = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def _x(self, sql: str, args: tuple = ()) -> int:
        with self._lock:
            cur = self.db.execute(sql, args)
            self.db.commit()
            return cur.lastrowid

    # ------------------------------------------------------------------ definitions (versioned)
    def _upsert_def(self, table: str, sid: str, cols: dict, rules: dict) -> int:
        h = _hash(rules)
        cur = self.q(f"SELECT version, rules_hash FROM {table} WHERE id=? ORDER BY version DESC LIMIT 1", (sid,))
        if cur and cur[0]["rules_hash"] == h:
            return cur[0]["version"]
        v = (cur[0]["version"] + 1) if cur else 1
        names = ["id", "version", *cols, "rules_hash", "created"]
        vals = [sid, v, *cols.values(), h, now_iso()]
        self._x(f"INSERT INTO {table} ({','.join(names)}) VALUES ({','.join('?' * len(names))})", tuple(vals))
        return v

    def define_strategy(self, sid: str, name: str, style: str, side: str, family: str, params: dict,
                        rules_words: str) -> int:
        """Returns the version. Same rules -> same version; any change in params or rule text -> a new one."""
        rules = {"params": params, "words": rules_words, "style": style, "side": side, "family": family}
        return self._upsert_def("strategy", sid, {"name": name, "style": style, "side": side, "family": family,
                                                  "params": json.dumps(params, sort_keys=True), "rules": rules_words},
                                rules)

    def define_mix(self, mid: str, name: str, members: list[dict], rules: dict) -> int:
        allr = {"members": members, "rules": rules}
        return self._upsert_def("mix", mid, {"name": name, "members": json.dumps(members, sort_keys=True),
                                             "rules": json.dumps(rules, sort_keys=True)}, allr)

    def set_status(self, table: str, sid: str, version: int, status: str) -> None:
        if table not in ("strategy", "mix") or status not in STATUSES:
            raise ValueError("bad table or status")
        self._x(f"UPDATE {table} SET status=? WHERE id=? AND version=?", (status, sid, version))

    def strategies(self) -> list[dict]:
        return self.q("SELECT * FROM strategy ORDER BY id, version")

    def mixes(self) -> list[dict]:
        return self.q("SELECT * FROM mix ORDER BY id, version")

    # ------------------------------------------------------------------ signals and the paper tracker
    def add_signal(self, kind: str, oid: str, ver: int, sig) -> int | None:
        """Idempotent: the same signal twice is stored once. Returns the signal id."""
        row = sig.as_row() if hasattr(sig, "as_row") else dict(sig)
        with self._lock:
            self.db.execute(
                "INSERT OR IGNORE INTO signal (owner_kind, owner_id, owner_version, ts, symbol, side, price, stop, target,"
                " max_bars, session_exit, reason, data, created) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (kind, oid, ver, row["ts"], row["symbol"], row["side"], row["price"], row.get("stop"), row.get("target"),
                 row.get("max_bars"), int(bool(row.get("session_exit"))), row.get("reason"),
                 json.dumps({k: row.get(k) for k in ("adv_usd", "meta")}, default=str), now_iso()))
            self.db.commit()
        got = self.q("SELECT id FROM signal WHERE owner_kind=? AND owner_id=? AND owner_version=? AND ts=? AND symbol=?"
                     " AND side=?", (kind, oid, ver, row["ts"], row["symbol"], row["side"]))
        return got[0]["id"] if got else None

    def record_fill(self, signal_id: int, f: dict) -> None:
        """The paper tracker writes here. Closed fills are final: a closed row is never rewritten."""
        old = self.q("SELECT status FROM paper_fill WHERE signal_id=?", (signal_id,))
        if old and old[0]["status"] == "closed":
            return
        i, r = f.get("ideal") or {}, f.get("realistic") or {}
        vals = (signal_id, f.get("status"), i.get("entry_ts"), i.get("entry"), i.get("exit_ts"), i.get("exit"),
                i.get("exit_reason"), i.get("r"), i.get("ret"), r.get("entry_ts"), r.get("entry"), r.get("exit_ts"),
                r.get("exit"), r.get("exit_reason"), r.get("r"), r.get("ret"), f.get("cost_bps_per_side"),
                f.get("latency_bars"), now_iso())
        self._x("INSERT OR REPLACE INTO paper_fill VALUES (" + ",".join("?" * len(vals)) + ")", vals)

    def signals(self, kind: str, oid: str, ver: int) -> list[dict]:
        return self.q("SELECT s.*, p.status fill_status, p.ideal_entry, p.ideal_exit, p.ideal_r, p.ideal_ret,"
                      " p.ideal_exit_ts, p.real_entry_ts, p.real_entry, p.real_exit_ts, p.real_exit, p.real_reason,"
                      " p.real_r, p.real_ret FROM signal s LEFT JOIN paper_fill p ON p.signal_id = s.id"
                      " WHERE s.owner_kind=? AND s.owner_id=? AND s.owner_version=? ORDER BY s.ts",
                      (kind, oid, ver))

    # ------------------------------------------------------------------ the live tracker (admin entries)
    LIVE_FIELDS = ("signal_id", "own_idea", "symbol", "side", "entry_ts", "entry_price", "size", "exit_ts",
                   "exit_price", "notes", "entered_by")

    def add_live(self, kind: str, oid: str, ver: int, t: dict) -> int:
        clean = _live_clean(t)
        if clean.get("signal_id"):
            ok = self.q("SELECT 1 FROM signal WHERE id=? AND owner_kind=? AND owner_id=? AND owner_version=?",
                        (clean["signal_id"], kind, oid, ver))
            if not ok:
                raise ValueError("that signal does not belong to this strategy version")
        names = ["owner_kind", "owner_id", "owner_version", *clean, "created", "updated"]
        vals = [kind, oid, ver, *clean.values(), now_iso(), now_iso()]
        return self._x(f"INSERT INTO live_trade ({','.join(names)}) VALUES ({','.join('?' * len(names))})", tuple(vals))

    def edit_live(self, tid: int, t: dict) -> None:
        clean = _live_clean(t, partial=True)
        if not clean:
            return
        sets = ",".join(f"{k}=?" for k in clean)
        self._x(f"UPDATE live_trade SET {sets}, updated=? WHERE id=?", (*clean.values(), now_iso(), tid))

    def delete_live(self, tid: int) -> None:
        self._x("DELETE FROM live_trade WHERE id=?", (tid,))

    def live(self, kind: str, oid: str, ver: int) -> list[dict]:
        return self.q("SELECT * FROM live_trade WHERE owner_kind=? AND owner_id=? AND owner_version=? ORDER BY entry_ts",
                      (kind, oid, ver))


def _live_clean(t: dict, partial: bool = False) -> dict:
    out = {}
    for k in Tracker.LIVE_FIELDS:
        if k not in t:
            continue
        v = t[k]
        if k in ("entry_price", "size", "exit_price"):
            v = None if v in (None, "") else float(v)
            if v is not None and (v != v or v < 0 or (k != "exit_price" and v == 0)):
                raise ValueError(f"{k} must be a positive number")
        elif k == "signal_id":
            v = None if v in (None, "") else int(v)
        elif k == "own_idea":
            v = int(bool(v))
        elif k == "side":
            v = str(v).lower()
            if v not in ("long", "short"):
                raise ValueError("side must be long or short")
        elif k == "symbol":
            v = str(v).upper().strip()[:12]
        elif v is not None:
            v = str(v)[:500]
        out[k] = v
    if not partial:
        for k in ("symbol", "side", "entry_ts", "entry_price", "size"):
            if out.get(k) in (None, ""):
                raise ValueError(f"{k} is required")
        if not out.get("signal_id"):
            out["own_idea"] = 1
    return out
