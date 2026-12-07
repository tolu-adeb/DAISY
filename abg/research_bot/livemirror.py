"""Records written on the live site, shown on the test site at once (Toluwani, Dec 7 2026).

The test site reads live's own record files straight from live's data folder (ABG_LIVE_DATA, default ~/abg-data) and
merges them with its own, every time a page asks. It only reads there: nothing is copied, nothing is written in live's
folder, and nothing from the test site ever goes the other way. On the live site itself (or when the folder is not on
this machine) every function here returns nothing, so live reads only its own files, as before.

Covered: Ask the Lab requests (ideas, approvals, decisions, renames, added files), the Lab's hide/show lines, under-test
paper approvals, paper stop/resume lines, and the files sent with a request.
"""
from __future__ import annotations

import os
from pathlib import Path


def live_dir(data_dir: Path) -> Path | None:
    """Live's data folder when this site is not live and the folder is readable here, else None."""
    if os.environ.get("ABG_LIVE_MIRROR", "yes").lower() in ("no", "off", "0"):
        return None
    try:
        live = Path(os.environ.get("ABG_LIVE_DATA", "~/abg-data")).expanduser()
        own = Path(data_dir).expanduser()
        if Path(own).name == "abg-data" or not live.is_dir() or live.resolve() == own.resolve():
            return None
        return live
    except OSError:
        return None


def twin(data_dir: Path, own_file: Path) -> Path | None:
    """The same record file in live's folder (same path under the data folder), when it exists."""
    live = live_dir(data_dir)
    if live is None:
        return None
    try:
        rel = Path(own_file).expanduser().relative_to(Path(data_dir).expanduser())
    except ValueError:
        return None
    f = live / rel
    try:
        if f.resolve() == Path(own_file).expanduser().resolve() or not f.is_file():   # a shared (linked) file is read once
            return None
    except OSError:
        return None
    return f


def lines(data_dir: Path, own_file: Path) -> list[str]:
    """Live's lines first, then this site's, so a decision made here on a live request comes after it."""
    out: list[str] = []
    t = twin(data_dir, own_file)
    for f in ([t] if t else []) + [Path(own_file)]:
        try:
            if f.is_file():
                out += f.read_text().splitlines()
        except OSError:
            continue
    return out


def ro_db(data_dir: Path, rel: str):
    """Live's sqlite file opened read-only (rows as sqlite3.Row), or None. A fresh connection each call: cheap, and it
    always sees live's latest saved rows."""
    import sqlite3
    live = live_dir(data_dir)
    if live is None:
        return None
    f = live / rel
    try:
        if not f.is_file() or f.resolve() == (Path(data_dir).expanduser() / rel).resolve():
            return None
        c = sqlite3.connect(f"file:{f}?mode=ro", uri=True, timeout=2.0, check_same_thread=False)
        c.row_factory = sqlite3.Row
        return c
    except (OSError, sqlite3.Error):
        return None


def ro_rows(data_dir: Path, rel: str, sql: str, args: tuple = ()) -> list:
    """Rows from live's sqlite file (read-only), or [] when there is none or the read fails."""
    import sqlite3
    c = ro_db(data_dir, rel)
    if c is None:
        return []
    try:
        return c.execute(sql, args).fetchall()
    except sqlite3.Error:
        return []
    finally:
        c.close()


LIVE_TAG = " (live)"
READ_ONLY = "This record was logged on the live site. The test site shows it read-only: change it on the live site."
