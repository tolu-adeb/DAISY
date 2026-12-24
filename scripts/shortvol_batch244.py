"""Batch 244: FINRA daily short-sale volume on liquid names (server; Dec 24 2026 non-price round, item 6 of Toluwani's
list). Registered first; two trials, ledger 634 -> 636; steps fetch (FINRA files) + run.

Data: FINRA's Consolidated NMS daily short sale volume files, free, from 2018-08-01
(https://cdn.finra.org/equity/regsho/daily/CNMSshvolYYYYMMDD.txt; pipe-delimited Date|Symbol|ShortVolume|
ShortExemptVolume|TotalVolume|Market, a trailer row last). They cover trades reported to FINRA facilities (off-exchange),
not exchange trades: a large sample of each day's volume, not all of it. Published the same evening, so a signal built
on a close is known before the next session.
Idea, "published" (Diether, Lee and Werner 2009; Boehmer, Jones and Zhang 2008): heavy short selling predicts lower
returns over the following days; light short selling predicts higher.
  score = -( short share of volume over the last 5 sessions  -  the same share over the 60 sessions before those )
  shortvol_low_long5   each week's last session: among the 500 most traded names (liquid_round222.universe on that day),
                       long the 50 with the highest score (unusually LIGHT shorting) for 5 sessions, 2% each, SPY hedged.
  shortvol_ls5         long those 50 and short the 50 with the lowest score (unusually heavy shorting), 1% each, each leg
                       capped at 50% and SPY hedged.
Graded by round212 (per-event real spread, 5% borrow, drop limit -35%, decided on the close AFTER the signal date). The
long-short also reports its break-even fee and its Sharpe at today's median IBKR fee (reference, not the grade). Weekly
turnover is high: at the flat 10 bp rule the long book pays about 10% a year, so the flat column will look worse than real.
Expectations, written first: Sharpe 0-0.6 real, lower flat; correlation with the hungry union near 0. The effect is known
to be short-lived (1-5 days) and our entry is a session late, so below is the most likely result.

  cd ~/abg-next && .venv/bin/python scripts/shortvol_batch244.py fingerprint | fetch | run | selftest
Writes research/finra_shvol/shvol.pkl, research/books/batch244.json and batch244_<book>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import liquid_round222 as L  # noqa: E402
import round212 as R  # noqa: E402
import run_guard as RG  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
NAME = "batch244"
NOTE = "docs/29 batch 244: FINRA daily short volume, weekly, liquid names (published; non-price round)"
LONG5 = {"hold": 5, "per_event": 0.02, "cap": 1.0, "side": 1}
LEG_L = {"hold": 5, "per_event": 0.01, "cap": 0.5, "side": 1}
LEG_S = {"hold": 5, "per_event": 0.01, "cap": 0.5, "side": -1}
SPEC = {"batch": NAME, "source": {"url": "https://cdn.finra.org/equity/regsho/daily/CNMSshvol{ymd}.txt", "from": "2018-08-01",
                                  "store": "research/finra_shvol/shvol.pkl", "min_share_of_sessions": 0.9},
        "signal": {"recent": 5, "base": 60, "min_base_sessions": 40}, "universe_top_dv": L.ROUND["top_dv"], "n_side": L.ROUND["n_side"],
        "books": {"shortvol_low_long5": {"rule": LONG5}, "shortvol_ls5": {"legs": [LEG_L, LEG_S]}}, "ledger": {"before": 634, "this_batch": 2}}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "round": R.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(rf"Batch {NAME[5:]} fingerprint: `([0-9a-f]{{16}})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def parse(text: str, keep: set) -> pd.DataFrame | None:
    """One daily file -> rows (Symbol, ShortVolume, TotalVolume) for the kept symbols; None when it has no data rows."""
    lines = [x for x in text.splitlines() if x.count("|") >= 4]
    if len(lines) < 2 or not lines[0].lower().startswith("date|symbol"):
        return None
    df = pd.read_csv(io.StringIO("\n".join(lines)), sep="|", dtype=str)
    df.columns = [c.strip().replace(" ", "") for c in df.columns]
    df = df[df["Symbol"].isin(keep)]
    if df.empty:
        return None
    out = df[["Symbol"]].copy()
    out["ShortVolume"] = pd.to_numeric(df["ShortVolume"], errors="coerce")
    out["TotalVolume"] = pd.to_numeric(df["TotalVolume"], errors="coerce")
    return out.groupby("Symbol", as_index=False).sum()             # a symbol can have one row per market code


def fetch(data: Path) -> dict:
    import httpx
    src = SPEC["source"]
    out = data / src["store"]
    part = out.with_suffix(".part.pkl")
    clean = data / "research" / R.S26.POOL
    idx = pd.read_pickle(clean / "close.pkl").index
    days = idx[(idx >= pd.Timestamp(src["from"])) & (idx <= pd.Timestamp(R.S26.SAMPLE_END))]
    if out.exists():
        got = pd.read_pickle(out)
        if len(got["short"]) >= src["min_share_of_sessions"] * len(days):
            return {"shvol": "cached", "sessions": int(len(got["short"]))}
    keep = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"])
    rows = pd.read_pickle(part) if part.exists() else {}
    miss, t0 = 0, time.time()
    with httpx.Client(timeout=60.0, headers={"User-Agent": "Mozilla/5.0 (research script)"}, follow_redirects=True) as cl:
        for i, d in enumerate(days):
            if d in rows:
                continue
            r = None
            for wait in (0, 2, 6):
                time.sleep(0.15 + wait)
                try:
                    r = cl.get(src["url"].format(ymd=d.strftime("%Y%m%d")))
                except httpx.HTTPError:
                    r = None
                    continue
                if r.status_code in (200, 403, 404):
                    break
            df = parse(r.text, keep) if r is not None and r.status_code == 200 else None
            if df is None:
                miss += 1
            else:
                rows[d] = df
            if i % 200 == 0:
                pd.to_pickle(rows, part)
                print(json.dumps({"shvol_days": i + 1, "of": len(days), "missing": miss, "seconds": round(time.time() - t0)}), flush=True)
    pd.to_pickle(rows, part)
    if len(rows) < src["min_share_of_sessions"] * len(days):
        sys.exit(f"only {len(rows)} of {len(days)} sessions downloaded (kept in {part.name}); run fetch again")
    S = pd.DataFrame({d: v.set_index("Symbol")["ShortVolume"] for d, v in rows.items()}).T.sort_index().astype("float32")
    T = pd.DataFrame({d: v.set_index("Symbol")["TotalVolume"] for d, v in rows.items()}).T.sort_index().astype("float32")
    out.parent.mkdir(parents=True, exist_ok=True)
    pd.to_pickle({"short": S, "total": T}, out)
    part.unlink(missing_ok=True)
    return {"shvol": "fetched", "sessions": int(len(S)), "symbols": int(S.shape[1]), "missing_sessions": int(len(days) - len(S)),
            "first": str(S.index.min().date()), "last": str(S.index.max().date())}


def score(S: pd.DataFrame, T: pd.DataFrame, idx: pd.DatetimeIndex) -> pd.DataFrame:
    """-(recent short share - base short share); NaN without recent volume or with a thin base window."""
    g = SPEC["signal"]
    have = T.reindex(idx).notna()
    S, T = S.reindex(idx).fillna(0.0).where(have), T.reindex(idx).fillna(0.0).where(have)
    rs, rt = S.rolling(g["recent"], min_periods=g["recent"]).sum(), T.rolling(g["recent"], min_periods=g["recent"]).sum()
    bs = S.rolling(g["base"], min_periods=g["min_base_sessions"]).sum().shift(g["recent"])
    bt = T.rolling(g["base"], min_periods=g["min_base_sessions"]).sum().shift(g["recent"])
    return -(rs / rt.where(rt > 0) - bs / bt.where(bt > 0))


def week_ends(idx: pd.DatetimeIndex) -> pd.DatetimeIndex:
    w = idx.to_series().dt.to_period("W")
    return idx[w.ne(w.shift(-1)).to_numpy()][:-1]                   # the sample's last (possibly part) week is left out


def build(ctx: dict, sv: dict):
    idx = ctx["idx"]
    cols = sorted(set(sv["short"].columns) & set(ctx["C"].columns))
    sc = score(sv["short"][cols], sv["total"][cols], idx)
    we = week_ends(idx)
    we = we[(we >= sv["short"].index.min()) & (we <= pd.Timestamp(R.S26.SAMPLE_END))]
    uni = L.universe(ctx["C"], ctx["V"], we)
    top, bot = L.pick(sc, uni, True), L.pick(sc, uni, False)
    state = {"weeks": int(top["date"].nunique()) if len(top) else 0, "long_events": int(len(top)), "short_events": int(len(bot)),
             "shvol_sessions": int(len(sv["short"])), "shvol_symbols_in_pool": len(cols)}
    L.LEGS.clear()
    return {"shortvol_low_long5": top}, {"shortvol_low_long5": LONG5}, {"shortvol_ls5": L._ls(top, bot, ctx, "shortvol_ls5", LEG_L, LEG_S)}, state


def selftest() -> None:
    txt = "Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market\n20240102|AAA|100|0|400|Q\n20240102|AAA|50|0|100|N\n20240102|ZZZ|1|0|2|Q\n2\n"
    df = parse(txt, {"AAA"})
    assert df.to_dict("records") == [{"Symbol": "AAA", "ShortVolume": 150, "TotalVolume": 500}], df
    assert parse("Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market\n0\n", {"AAA"}) is None and parse("<html>403</html>", {"AAA"}) is None
    idx = pd.bdate_range("2020-01-01", periods=120)
    T = pd.DataFrame(1000.0, idx, ["A", "B", "C"])
    S = pd.DataFrame(400.0, idx, ["A", "B", "C"])
    S.loc[idx[-5:], "A"] = 800.0                                   # A: heavy shorting in the last week
    S.loc[idx[-5:], "B"] = 100.0                                   # B: light
    sc = score(S, T, idx).iloc[-1]
    assert abs(sc["A"] + 0.4) < 1e-6 and abs(sc["B"] - 0.3) < 1e-6 and abs(sc["C"]) < 1e-6, sc
    assert score(S, T, idx).iloc[30].isna().all()                  # under 40 base sessions: no score
    we = week_ends(pd.bdate_range("2024-01-01", "2024-01-19"))
    assert [d.strftime("%m-%d") for d in we] == ["01-05", "01-12"], we
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "fetch", "run", "selftest"):
        sys.exit(f"usage: python scripts/{Path(__file__).name} fingerprint | fetch | run | selftest")
    if argv[0] == "selftest":
        R.selftest()
        selftest()
        return
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": NAME, "fingerprint": fingerprint(), "registered": registered(), "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if argv[0] == "fetch":
        print(json.dumps({"fetch": fetch(data)}, default=str))
        return
    folder = R.guard(NAME, fingerprint(), registered(), SPEC["ledger"]["before"], data)
    store = data / SPEC["source"]["store"]
    if not store.exists():
        sys.exit("short volume store missing: run the fetch step first")
    ctx = R.load(s, data)
    sets, rules, extra, state = build(ctx, pd.read_pickle(store))
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    res = R.grade_all(NAME, sets, rules, ctx, n_tr, extra)
    res["real_cost"].update(L.ls_fee_reference(ctx))
    res["folder"] = folder
    prov = RG.provenance(Path(__file__), [store], base=data)
    R.finish(NAME, Path(__file__), fingerprint(), SPEC["ledger"]["this_batch"], SPEC, res, state, prov, NOTE)


if __name__ == "__main__":
    main()
