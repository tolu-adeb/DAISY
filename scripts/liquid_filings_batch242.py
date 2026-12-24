"""Batch 242: the SEC filing events, on liquid names only (server; Dec 24 2026, first of the non-price round Toluwani
asked for Dec 23 10:49 PM ET: "do all the first 12 in the best order"). Registered first; five trials, ledger 629 -> 634.

Why: every edge so far came from filings on SMALL names, where real spreads and borrow fees (25-286% a year) eat it. Do the
same events carry any edge in names that are cheap to trade and to borrow? Same event lists as batches 22 / 24 / 30 (built
by their own code), kept only when the name was among the 1,000 most traded pool names (20-session median dollar volume,
close >= $5) at the last month end BEFORE the filing date (batch 214's universe: median real half-spread 2 bps a side).
  liq_formd20_short      Form D (private placement)             short 20 sessions, 2% an event, gross cap 50%
  liq_unreg20_short      8-K item 3.02 (unregistered sale)      same
  liq_takedown20_short   shelf takedown (424B after a shelf)    same
  liq_late20_short       NT 10-K / NT 10-Q (late filer)         same
  liq_activist20_long    SC 13D (activist stake)                long 20 sessions, 2% an event, gross cap 100%
Rules are the original batches' (no retuning). Graded by round212 (per-event real spread, 5% borrow, drop limit -35%, SPY
hedged, decided on the close after the filing date); each short also reports its break-even borrow fee against today's
IBKR fees. Under 200 events used reads "not in data" and the trial still counts. Labels: Form D / 3.02 "known effect, new
design"; late filers and 13D "published". Auditor data (Form AP) is not a trial here: STATES reports how many liquid-name
events carry a small auditor, to show whether a test is even possible.
Expectations, written first: large names file these rarely, so 1-3 books read "not in data"; where there are events the
effect is weaker than in small names (more analysts, faster pricing): Sharpe -0.3 to 0.5, correlation with the hungry
union 0.1-0.4 for the shorts. A pass would surprise me.

  cd ~/abg-next && .venv/bin/python scripts/liquid_filings_batch242.py fingerprint | fetch | run | selftest
Writes research/books/batch242.json and batch242_<book>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import liquid_round222 as L  # noqa: E402
import round212 as R  # noqa: E402
import run_guard as RG  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
NAME = "batch242"
NOTE = "docs/29 batch 242: SEC filing events on the 1,000 most traded names (non-price round, real costs)"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
LONG20 = {"hold": 20, "per_event": 0.02, "cap": 1.0, "side": 1}
SPEC = {"batch": NAME, "universe_top_dv": 1000, "min_price": L.ROUND["min_price"], "dv_window": L.ROUND["dv_window"],
        "books": {"liq_formd20_short": {"event": "form_d", "rule": SHORT20}, "liq_unreg20_short": {"event": "unregistered_sale", "rule": SHORT20},
                  "liq_takedown20_short": {"event": "shelf_takedown", "rule": SHORT20}, "liq_late20_short": {"event": "late_filer", "rule": SHORT20},
                  "liq_activist20_long": {"event": "activist", "rule": LONG20}},
        "ledger": {"before": 629, "this_batch": 5}}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "round": R.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(rf"Batch {NAME[5:]} fingerprint: `([0-9a-f]{{16}})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def liquid_only(ev: pd.DataFrame, uni: dict) -> pd.DataFrame:
    """Events whose name is in the universe of the last month end strictly before the event date."""
    me = pd.DatetimeIndex(sorted(uni))
    sets = {d: set(v) for d, v in uni.items()}
    pos = me.searchsorted(pd.to_datetime(ev["date"]).to_numpy(), side="left") - 1
    keep = [p >= 0 and s in sets[me[p]] for s, p in zip(ev["symbol"], pos)]
    return ev[pd.Series(keep, index=ev.index)].reset_index(drop=True) if len(ev) else ev


def raw_events(ctx: dict) -> dict:
    """The original batches' event lists (symbol, date), cut at the sample end."""
    import sec_dilution_batch24 as B24
    import sec_events_batch22 as B22
    import sec_supply_batch30 as B30
    data, sic, kept = ctx["data"], ctx["sic"], ctx["kept"]
    end = pd.Timestamp(R.S26.SAMPLE_END)
    ev22, _ = B22.events(data, {k: v for k, v in sic.items() if k in kept})
    ev24, _ = B24.all_events(data, sic, kept)
    ev30, _ = B30.all_events(data, sic, kept)
    src = {"form_d": ev30["form_d"], "unregistered_sale": ev24["unregistered_sale"], "shelf_takedown": ev24["shelf_takedown"],
           "late_filer": ev22["late_filer"], "activist": ev22["activist"]}

    def tidy(v: pd.DataFrame) -> pd.DataFrame:
        v = v[["symbol", "date"]].assign(date=lambda d: pd.to_datetime(d["date"]))
        return v[v["date"] <= end].drop_duplicates(["symbol", "date"]).sort_values("date").reset_index(drop=True)
    return {k: tidy(v) for k, v in src.items()}


def small_auditor_count(ev: pd.DataFrame, ctx: dict) -> int | str:
    """How many of these events carry a small auditor (batch 136's rule); a count for STATES, not a trial."""
    try:
        import auditor_batch136 as B136
        fa = pd.read_csv(ctx["data"] / B136.SPEC["source"]["store"], parse_dates=["filing_date"])
        st = B136.auditor_state(ev, fa, ctx["cik_of"])
        return int(st["small"].sum())
    except Exception as e:                                  # a count for the report only: never fail the batch on it
        return f"not in data ({type(e).__name__})"


def build(ctx: dict, raw: dict | None = None):
    me = L.month_ends(ctx["idx"])
    uni = L.universe(ctx["C"], ctx["V"], me, top=SPEC["universe_top_dv"])
    raw = raw_events(ctx) if raw is None else raw
    sets, rules, state = {}, {}, {}
    for book, b in SPEC["books"].items():
        e = liquid_only(raw[b["event"]], uni)
        sets[book], rules[book] = e, b["rule"]
        state[book] = {"events_all_pool": int(len(raw[b["event"]])), "events_liquid": int(len(e)), "names_liquid": int(e["symbol"].nunique()) if len(e) else 0}
    return sets, rules, state


def selftest() -> None:
    d1, d2 = pd.Timestamp("2020-01-31"), pd.Timestamp("2020-02-28")
    uni = {d1: pd.Index(["A", "B"]), d2: pd.Index(["B", "C"])}
    ev = pd.DataFrame({"symbol": ["A", "A", "C", "C", "B", "A"],
                       "date": pd.to_datetime(["2020-01-15", "2020-02-10", "2020-02-10", "2020-03-02", "2020-02-28", "2020-01-31"])})
    got = liquid_only(ev, uni)
    # Jan 15: no month end before it -> dropped; A on Feb 10 uses Jan 31 (in); C on Feb 10 uses Jan 31 (out); C on Mar 2 uses
    # Feb 28 (in); B ON Feb 28 uses Jan 31 (strictly before; in); A on Jan 31 has no earlier month end -> dropped
    assert list(zip(got["symbol"], got["date"].dt.strftime("%m-%d"))) == [("A", "02-10"), ("C", "03-02"), ("B", "02-28")], got
    assert len(liquid_only(ev.iloc[:0], uni)) == 0
    assert sum(1 for _ in SPEC["books"]) == SPEC["ledger"]["this_batch"]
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
        print(json.dumps({"fetch": R.fetch_ohlc(s, data)}, default=str))
        return
    folder = R.guard(NAME, fingerprint(), registered(), SPEC["ledger"]["before"], data)
    ctx = R.load(s, data)
    sets, rules, state = build(ctx)
    allev = pd.concat([sets[k] for k in sets if rules[k]["side"] < 0], ignore_index=True).drop_duplicates(["symbol", "date"])
    state["liquid_short_events_with_small_auditor"] = small_auditor_count(allev, ctx) if len(allev) else 0
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    res = R.grade_all(NAME, sets, rules, ctx, n_tr)
    res["folder"] = folder
    prov = RG.provenance(Path(__file__), [data / R.COMMON["ohlc"]["store"]], base=data)
    R.finish(NAME, Path(__file__), fingerprint(), SPEC["ledger"]["this_batch"], SPEC, res, state, prov, NOTE)


if __name__ == "__main__":
    main()
