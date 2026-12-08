"""Batch 126: FINRA short interest, a new information source (server, protocol v3.3 rules, v3.4 sample, auto queue,
stocks). Registered first; three trials, ledger 497 -> 500.

Lessons: the union and Form D shorts lose in sharp small-cap rallies (drop anatomy: 2020 rebound, 2020-21 squeeze,
spring 2021), and guards written on those episodes are hindsight. Short interest (the outstanding short position, twice
a month; si_probe: FINRA CDN files shrtYYYYMMDD.csv hold exchange-listed names, 2019 confirmed) measures squeeze fuel
directly and was never used (batches 42/56 used daily short VOLUME). Rules, fixed before any short-interest number is
read; a name's file row is known SI_LAG business days after its settlement date (publication lag, conservative):
  si_crowded20_short   short 20 sessions (2%/event, cap 50%, SPY hedge) when a pool name's days-to-cover enters the
                       top 2% of pool names on that file (not top 2% on the previous file); one per name per 60 days.
  si_cover20_long      long 20 sessions when short interest falls >= 30% from the previous file and previous
                       days-to-cover was >= 5 (shorts leaving); one per name per 60 days.
  hungry_union20_short_x15_hfit_lowsi  (variant of the exam-passed x15_hfit) the union events, minus those whose
                       name's latest known days-to-cover is at or above the pool's 90th percentile on that file;
                       names with no row are kept; then batch 118's book and overlay unchanged.
Under 200 events used or 252 sessions = "not in data" (trial counts). Expectations, written first: crowded shorts earn
modestly (literature: high short interest underperforms) but carry squeeze drops (0.3-0.8, drop beyond -20%);
covering longs near zero (0-0.5); the low-crowding union variant drops ~10-15% of events, keeps Sharpe within 0.1 of
2.01 and cuts the squeeze months; if its worst drop does not improve, short interest adds nothing to the union book.

  cd ~/abg-next && .venv/bin/python scripts/si_batch126.py fingerprint | fetch | run | selftest   (or the batch runner)
fetch writes research/short_interest/shrtYYYYMMDD.csv (pool rows only; .missing markers). Writes research/books/
batch126.json and batch126_<series>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from statistics import NormalDist

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import cost_stress as CS  # noqa: E402
import edge_stats as ES  # noqa: E402
import run_guard as RG  # noqa: E402
import sample26 as S26  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
import sec_supply_batch30 as B30  # noqa: E402
import burn_filters_batch65 as B65  # noqa: E402
import hungry_batch81 as B81  # noqa: E402
import hungry_union_batch92 as B92  # noqa: E402
import late_hungry_batch90 as B90  # noqa: E402
import sec_dilution_batch24 as B24  # noqa: E402
import expanding_fit_batch108 as B108  # noqa: E402
import downday_fit_batch106 as B106  # noqa: E402
import hybrid_union_batch118 as B118  # noqa: E402
import si_probe as SIP  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
MIN_EVENTS = 200
LEDGER_BEFORE = 497
SHORT20_X3 = {"hold": 20, "per_event": 0.06, "cap": 1.5, "side": -1}
SHORT20_X2 = {"hold": 20, "per_event": 0.04, "cap": 1.0, "side": -1}
SHORT20_X15 = {"hold": 20, "per_event": 0.03, "cap": 0.75, "side": -1}
OVERLAY = B118.OVERLAY
SI = {"cdn": SIP.CDN, "from": "2016-01-01", "to": S26.SAMPLE_END, "lag_bdays": 8, "crowded_top": 0.02, "lowsi_cut": 0.90,
      "cover_drop": 0.30, "cover_prev_dtc": 5.0, "dedupe_days": 60}
SPEC = {
    "batch": "batch126", "protocol": "v3.3 rules, v3.4 sample", "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "etf": S26.ETF,
    "overlay": OVERLAY, "si": SI,
    "books": {"si_crowded20_short": {"events": "crowded", "rule": SHORT20, "overlay": False, "ref": None},
              "si_cover20_long": {"events": "cover", "rule": {**SHORT20, "side": 1}, "overlay": False, "ref": None},
              "hungry_union20_short_x15_hfit_lowsi": {"events": "union_lowsi", "rule": SHORT20_X15, "overlay": True, "ref": "hungry_union20_short_x15_hfit"}},
    "references": {"hungry_union20_short_x15": "batch92_hungry_union20_short_x15.csv", "hungry_union20_short_x15_dfit": "batch104_hungry_union20_short_x15_dfit.csv",
                   "hungry_union20_short_x15_ddfit": "batch106_hungry_union20_short_x15_ddfit.csv", "hungry_union20_short": "batch92_hungry_union20_short.csv",
                   "hungry_union20_short_x15_hfit": "batch118_hungry_union20_short_x15_hfit.csv", "hungry_union20_short_x2_hfit": "batch118_hungry_union20_short_x2_hfit.csv"},
    "borrow_pa": 0.05, "min_events": MIN_EVENTS, "hindsight": [], "variants": ["hungry_union20_short_x15_hfit_lowsi"],
    "monthly_lines": {"realistic": 0.10, "stretch": 0.20},
    "exam_rule": "passes tier, or above the parent by more than one SE",
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "score_from": "2016-07-01",
    "ledger": {"before": LEDGER_BEFORE, "this_batch": 3, "alpha": 0.05},
}


def fetch(data: Path, keep: set[str]) -> dict:
    """Twice-monthly FINRA short-interest files (settlement near the 15th and month end), pool rows only."""
    import time
    import httpx
    out = data / "research" / "short_interest"
    out.mkdir(parents=True, exist_ok=True)
    rep = {"files": 0, "fetched": 0, "tries": 0, "months_without_two": []}
    months = pd.period_range(SI["from"], SI["to"], freq="M")
    with httpx.Client(timeout=60.0, follow_redirects=True) as cl:
        for i, m in enumerate(months):
            got = 0
            for lo, hi in ((9, 17), (23, 31)):
                days = [d for d in pd.bdate_range(m.start_time, m.end_time) if lo <= d.day <= hi][::-1]
                for d in days:
                    ymd = d.strftime("%Y%m%d")
                    f, miss = out / f"shrt{ymd}.csv", out / f"shrt{ymd}.missing"
                    if f.exists():
                        got += 1
                        break
                    if miss.exists():
                        continue
                    rep["tries"] += 1
                    time.sleep(0.1)
                    try:
                        r = cl.get(SI["cdn"].format(ymd=ymd))
                    except Exception:  # noqa: BLE001
                        r = None
                    if r is None or r.status_code != 200 or "|" not in r.text[:400]:
                        miss.write_text(str(getattr(r, "status_code", "error")))
                        continue
                    parse(r.text, keep).to_csv(f, index=False)
                    rep["fetched"] += 1
                    got += 1
                    break
            if got < 2:
                rep["months_without_two"].append(str(m))
            print(f"PROGRESS {i + 1}/{len(months)}", flush=True)
    rep["files"] = len(list(out.glob("shrt*.csv")))
    return rep


def parse(text: str, keep: set[str]) -> pd.DataFrame:
    rows = []
    lines = text.splitlines()
    head = [h.strip() for h in lines[0].split("|")] if lines else []
    ix = {k: head.index(k) for k in ("symbolCode", "settlementDate", "currentShortPositionQuantity", "previousShortPositionQuantity", "daysToCoverQuantity") if k in head}
    if len(ix) < 5:
        return pd.DataFrame(columns=["symbol", "settlement", "si", "si_prev", "dtc"])
    for ln in lines[1:]:
        p = ln.split("|")
        if len(p) < len(head) or p[ix["symbolCode"]].strip() not in keep:
            continue
        try:
            rows.append({"symbol": p[ix["symbolCode"]].strip(), "settlement": p[ix["settlementDate"]].strip(), "si": float(p[ix["currentShortPositionQuantity"]] or "nan"),
                         "si_prev": float(p[ix["previousShortPositionQuantity"]] or "nan"), "dtc": float(p[ix["daysToCoverQuantity"]] or "nan")})
        except ValueError:
            continue
    return pd.DataFrame(rows, columns=["symbol", "settlement", "si", "si_prev", "dtc"])


def load(data: Path) -> pd.DataFrame:
    fs = sorted((data / "research" / "short_interest").glob("shrt*.csv"))
    df = pd.concat([pd.read_csv(f, dtype={"symbol": str}) for f in fs], ignore_index=True) if fs else pd.DataFrame(columns=["symbol", "settlement", "si", "si_prev", "dtc"])
    df["settlement"] = pd.to_datetime(df["settlement"].astype(str).str[:10], errors="coerce")
    df = df.dropna(subset=["settlement"]).drop_duplicates(["symbol", "settlement"])
    df["known"] = df["settlement"] + pd.offsets.BDay(SI["lag_bdays"])
    return df.sort_values(["settlement", "symbol"]).reset_index(drop=True)


def dedupe(e: pd.DataFrame, days: int) -> pd.DataFrame:
    keep, last = [], {}
    for i, (sym, d) in enumerate(zip(e["symbol"], e["date"])):
        if sym in last and (d - last[sym]).days < days:
            continue
        last[sym] = d
        keep.append(i)
    return e.iloc[keep].reset_index(drop=True)


def si_events(df: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """crowded: dtc enters the top 2% of the file; cover: si down >= 30% vs previous with previous file dtc >= 5."""
    df = df.copy()
    df["rank"] = df.groupby("settlement")["dtc"].rank(pct=True)
    df["top"] = df["rank"] > 1 - SI["crowded_top"]
    df = df.sort_values(["symbol", "settlement"])
    g = df.groupby("symbol")
    df["top_prev"] = g["top"].shift(1).fillna(False).astype(bool)
    df["dtc_prev"] = g["dtc"].shift(1)
    crowded = df[df["top"] & ~df["top_prev"]]
    cover = df[(df["si"] <= (1 - SI["cover_drop"]) * df["si_prev"]) & (df["dtc_prev"] >= SI["cover_prev_dtc"])]
    out = {}
    for k, x in (("crowded", crowded), ("cover", cover)):
        e = x[["symbol", "known"]].rename(columns={"known": "date"}).sort_values("date").reset_index(drop=True)
        out[k] = dedupe(e, SI["dedupe_days"])
    return out


def lowsi(union: pd.DataFrame, df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Drop union events whose name's latest known dtc is at or above that file's 90th percentile of pool names."""
    df = df.copy()
    df["cut"] = df.groupby("settlement")["dtc"].transform(lambda x: x.quantile(SI["lowsi_cut"]))
    df["crowded"] = df["dtc"] >= df["cut"]
    k = df[["symbol", "known", "crowded"]].sort_values("known")
    u = union.assign(date=pd.to_datetime(union["date"])).sort_values("date").reset_index(drop=True)
    m = pd.merge_asof(u, k, left_on="date", right_on="known", by="symbol", direction="backward")
    drop = m["crowded"].fillna(False).astype(bool).to_numpy()
    rep = {"union": int(len(u)), "dropped_crowded": int(drop.sum()), "no_row": int(m["known"].isna().sum())}
    return u[~drop][["symbol", "date"]].reset_index(drop=True), rep


overlay = B118.overlay


def selftest() -> None:
    txt = "accountingYearMonthNumber|symbolCode|issueName|settlementDate|currentShortPositionQuantity|previousShortPositionQuantity|daysToCoverQuantity\n" \
          "20240112|AAA|A Inc|20240112|700|1000|6\n20240112|ZZZ|Z Inc|20240112|5|5|1\n"
    p = parse(txt, {"AAA"})
    assert list(p["symbol"]) == ["AAA"] and p["dtc"].iloc[0] == 6.0
    rows = []
    for j, st in enumerate(pd.to_datetime(["2024-01-12", "2024-01-31", "2024-02-15"])):
        for i in range(100):
            dtc = float(i) + (500.0 if (i == 0 and j == 1) else 0.0)
            si, prev = (100.0, 100.0) if not (i == 98 and j == 2) else (60.0, 100.0)
            rows.append({"symbol": f"S{i}", "settlement": st, "si": si, "si_prev": prev, "dtc": dtc})
    df = pd.DataFrame(rows)
    df["known"] = df["settlement"] + pd.offsets.BDay(SI["lag_bdays"])
    ev = si_events(df)
    assert set(ev["crowded"]["symbol"]) == {"S98", "S99", "S0"}, ev["crowded"]
    assert list(ev["cover"]["symbol"]) == ["S98"] and ev["cover"]["date"].iloc[0] == pd.Timestamp("2024-02-15") + pd.offsets.BDay(8)
    u = pd.DataFrame({"symbol": ["S95", "S5", "NEW"], "date": ["2024-02-20", "2024-02-20", "2024-02-20"]})
    kept, rep = lowsi(u, df)
    assert list(kept["symbol"]) == ["S5", "NEW"] and rep["dropped_crowded"] == 1 and rep["no_row"] == 1
    e = pd.DataFrame({"symbol": ["A", "A", "A"], "date": pd.to_datetime(["2024-01-01", "2024-02-01", "2024-04-01"])})
    assert len(dedupe(e, 60)) == 2
    B118.selftest()


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b65": B65.fingerprint(), "b81": B81.fingerprint(), "b92": B92.fingerprint(), "b108": B108.fingerprint(), "b106": B106.fingerprint(), "b118": B118.fingerprint(), "b30": B30.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 126 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "fetch", "run", "selftest"):
        sys.exit("usage: python scripts/si_batch126.py fingerprint | fetch | run | selftest")
    if argv[0] == "selftest":
        selftest()
        return
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from overlay_test import tbill
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 126 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    if argv[0] == "fetch":
        keep = set(json.loads((data / "research" / S26.POOL / "_pool.json").read_text())["ever_eligible"])
        print("FETCH " + json.dumps(fetch(data, keep)))
        return
    RG.require_clean()
    RG.assert_not_run(name="batch126", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch126.json"
    if res_file.exists():
        sys.exit("batch 126 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / S26.POOL
    etf_file = data / "research" / S26.ETF / "alp_close.pkl"
    xbrl = data / "research" / "sec_xbrl" / "filings_batch43.csv"
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", etf_file, data / "research" / "dtb3.csv", xbrl]
    missing = [str(p) for p in need if not p.exists()]
    if missing:
        sys.exit("missing: " + ", ".join(missing))
    si_files = sorted((data / "research" / "short_interest").glob("shrt*.csv"))
    if not si_files:
        sys.exit("no short-interest files: run the fetch step first")
    idx_files = sorted((data / "research" / "sec_index").glob("form_*.csv")) + sorted((data / "research" / "sec_index_supply").glob("form_*.csv")) + si_files
    prov = RG.provenance(Path(__file__), need + idx_files, base=data)
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    end = pd.Timestamp(S26.SAMPLE_END)
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    C, V = C[C.index <= end], V[V.index <= end]
    idx = C.index
    EC = pd.read_pickle(etf_file).sort_index().reindex(idx).ffill()
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy = EC["SPY"]
    spy_ret = spy.pct_change(fill_method=None)
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"]) & set(C.columns)
    cik_of = {sym: int(v["cik"]) for sym, v in sic.items() if sym in kept and v and v.get("cik")}
    ev30, _ = B30.all_events(data, sic, kept)
    F = pd.read_csv(xbrl, low_memory=False)

    def tidy(v: pd.DataFrame) -> pd.DataFrame:
        v = v[["symbol", "date"]].assign(date=lambda d: pd.to_datetime(d["date"]))
        return v[v["date"] <= end].drop_duplicates(["symbol", "date"]).sort_values("date").reset_index(drop=True)

    ev22, _ = B22.events(data, {k: v for k, v in sic.items() if k in kept})
    ev24, _ = B24.all_events(data, sic, kept)
    formd, rep_formd = B81.flags(tidy(ev30["form_d"]), F, cik_of)
    raises = pd.concat([tidy(ev30["form_d"]), tidy(ev24["unregistered_sale"]), tidy(ev24["shelf_takedown"])], ignore_index=True)
    late, rep_late = B90.flags(tidy(ev22["late_filer"]), F, cik_of, raises)
    union = B92.union(formd[formd["burn"] | formd["repeat"]], late[late["burn"] | late["raised"]])
    state_rep = {"form_d": rep_formd, "late_filer": rep_late, "union": int(len(union))}
    SIdf = load(data)
    SIdf = SIdf[SIdf["symbol"].isin(kept) & (SIdf["known"] <= end)]
    sev = si_events(SIdf)
    low, rep_low = lowsi(union, SIdf)
    selected = {"si_crowded20_short": sev["crowded"], "si_cover20_long": sev["cover"], "hungry_union20_short_x15_hfit_lowsi": low}
    state_rep["short_interest"] = {"files": int(SIdf["settlement"].nunique()), "first": str(SIdf["settlement"].min().date()) if len(SIdf) else None,
                                   "last": str(SIdf["settlement"].max().date()) if len(SIdf) else None, "pool_names": int(SIdf["symbol"].nunique()),
                                   "crowded_events": int(len(sev["crowded"])), "cover_events": int(len(sev["cover"])), "lowsi": rep_low}
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    missing_ref = [k for k, v in SPEC["references"].items() if not (folder / v).exists()]
    if missing_ref:
        sys.exit("missing stored reference series: " + ", ".join(missing_ref))
    ref_series = {k: pd.read_csv(folder / v, index_col=0, parse_dates=True)["ret"] for k, v in SPEC["references"].items()}
    books, books0, info, thin, parent_corr = {}, {}, {}, {}, {}
    full, _ = B22.event_book(union.sort_values("date"), C, V, spy, rf, SHORT20_X15, B22.SPEC["bps"], SPEC["borrow_pa"])
    fa, fb = full.align(ref_series["hungry_union20_short_x15"], join="inner")
    okf = fa.notna() & fb.notna()
    if okf.sum() <= 100 or float(fa[okf].corr(fb[okf])) < 0.999:
        sys.exit("rebuilt union x15 does not match its stored series (batch 92); nothing scored")
    for k, b in SPEC["books"].items():
        e = selected[k].sort_values("date")
        books[k], info[k] = B22.event_book(e, C, V, spy, rf, b["rule"], B22.SPEC["bps"], SPEC["borrow_pa"])
        books0[k], _ = B22.event_book(e, C, V, spy, rf, b["rule"], {"stock": 0.0, "SPY": 0.0}, SPEC["borrow_pa"])
        thin[k] = int(info[k].get("events_used") or 0) < MIN_EVENTS
        info[k]["events_selected"], info[k]["names_selected"] = int(len(e)), int(e["symbol"].nunique())
        if b["overlay"]:
            a2, b2 = books[k].align(ref_series["hungry_union20_short_x15"], join="inner")
            ok2 = a2.notna() & b2.notna()
            parent_corr[k] = round(float(a2[ok2].corr(b2[ok2])), 3) if ok2.sum() > 100 else None
            books[k], w = overlay(books[k], spy_ret, rf)
            books0[k], _ = overlay(books0[k], spy_ret, rf, {**OVERLAY, "bps": 0.0})
            info[k]["overlay_spy_weight"] = {"mean_since_2020": round(float(w.loc["2020-01-01":].mean()), 3), "min": round(float(w.min()), 3), "max": round(float(w.max()), 3)}
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "states": state_rep, "info": info, "parent_corr": parent_corr, "results": {}, "references": {}, "regimes": {}}
    rec = pd.DataFrame({**{k: v for k, v in books.items()}, **{k: v for k, v in ref_series.items()}}).loc["2020-01-01":]
    res["book_corr_recent"] = rec.corr().round(2).to_dict()

    def score_one(k: str, r: pd.Series, trial: bool) -> dict:
        r = r[r.index >= pd.Timestamp(SPEC["score_from"])].dropna()
        if len(r) < 252:
            return {"tier_v33": "not in data", "why": f"{len(r)} sessions of returns", "hindsight": not trial, "recent_wf_sharpe": None}
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "to": str(r.index[-1].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr")})
        if k in books0:
            sc["cost_text"] = CS.as_text(k, CS.stress(r, CS.cost_from_rerun(r, books0[k].reindex(r.index)), rf, spy_ret))
        rr = r[r.index >= pd.Timestamp(B19.SPEC["recent_from"])]
        yr = {}
        for y, g in rr.groupby(rr.index.year):
            up, dn = float(g[g > 0].sum()), float(-g[g < 0].sum())
            yr[int(y)] = round(up / dn, 3) if dn > 0 else None
        vals = [v for v in yr.values() if v is not None]
        sc["pf_by_year_recent"], sc["pf_year_mean"], sc["pf_year_worst"] = yr, (round(sum(vals) / len(vals), 3) if vals else None), (min(vals) if vals else None)
        mo = (1 + rr).resample("ME").prod() - 1                                  # Toluwani Dec 7: mean/median month; 10%/month realistic, 1.2x stretch
        sc["month_mean_recent"], sc["month_median_recent"] = round(float(mo.mean()), 4), round(float(mo.median()), 4)
        sc["monthly_10pct"], sc["monthly_1p2x"] = bool(mo.mean() >= SPEC["monthly_lines"]["realistic"]), bool(mo.mean() >= SPEC["monthly_lines"]["stretch"])
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["v32_significant"] = sig
        tier = ("not in data" if (trial and thin.get(k)) else "passes" if base and sig and rs >= 1.2 and ch.get("pf_rule")
                else "kept" if base and rs >= 1.0 else "close to goal" if base and rs >= 0.8 else "below")
        hind = (k in SPEC["hindsight"]) or not trial
        tag = " (hindsight)" if k in SPEC["hindsight"] else " (variant)" if (trial and k in SPEC["variants"]) else "" if trial else " (reference, no trial)"
        sc["tier_v33"] = tier + tag
        sc["hindsight"] = hind
        if trial and thin.get(k):
            sc["why"] = f"{info[k].get('events_used')} events used, under the {MIN_EVENTS} minimum fixed before the run"
        sc["parent_corr"] = parent_corr.get(k)
        res["regimes"][k] = regime_score(r, rf, spy_ret)
        return sc

    for k, r in books.items():
        res["results"][k] = score_one(k, r, True)
    for k, r in ref_series.items():
        res["references"][k] = score_one(k, r, False)
    for k, b in SPEC["books"].items():
        if not b["ref"]:
            continue
        v, p = res["results"][k], res["references"][b["ref"]]
        if v.get("recent_wf_sharpe") is not None and p.get("recent_wf_sharpe") is not None:
            lift = v["recent_wf_sharpe"] - p["recent_wf_sharpe"]
            v["lift_over_parent"] = round(lift, 3)
            v["exam_earned"] = bool(v["tier_v33"].startswith("passes") or lift > (v.get("recent_wf_se") or 9))
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch126_{k}.csv", header=True)
    row = RG.record(name="batch126", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 126: FINRA short interest (new source): si_crowded20_short, si_cover20_long, union x15_hfit minus crowded names; sample to 2026-11")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("STATES " + json.dumps(state_rep, default=str))
    print("INFO " + json.dumps(info, default=str))
    print("BOOKCORR " + json.dumps(res["book_corr_recent"]))
    keys = ("from", "to", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "pf_year_mean", "pf_year_worst", "pf_by_year_recent", "month_mean_recent", "month_median_recent", "monthly_10pct", "monthly_1p2x", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa",
            "beta", "alpha_t", "sharpe_diff_t", "dsr", "checks", "v32_significant", "tier_v33", "hindsight", "near_stretch", "stretch_2_0", "why", "cost_text",
            "parent_corr", "lift_over_parent", "exam_earned")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    for k, v in res["references"].items():
        print("REFERENCE " + json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "worst_window", "worst_excess", "robust")}
                                   for k, v in res["regimes"].items()}, default=str))
    print("STRETCH " + json.dumps({k: v.get("recent_wf_sharpe") for k, v in res["results"].items() if (v.get("recent_wf_sharpe") or 0) >= 1.8}))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
