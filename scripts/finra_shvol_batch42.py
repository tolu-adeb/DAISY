"""Batch 42: FINRA daily short-sale volume, a free data source no batch has used (protocol v3.3, server runner, auto queue).

FINRA publishes, every evening, the day's off-exchange short-sale volume by symbol (the Reg SHO daily short volume files,
consolidated NMS: Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market). Public, no key, since 2009; it is the
timeliest public measure of how much of a stock's trading is short selling. Rules fixed here before any return is read:
  svr_5  = short volume over the last 5 sessions / total (FINRA-reported) volume over the same 5 sessions;
  base   = median of svr_5 over the previous 60 sessions (at least 40 present);
  sv_usd = short volume x close, summed over the last 5 sessions; sv_base = median of the 5-session sum over the
           previous 60 sessions.
Eligible names each day: in the clean pool, price >= $2 and median 20-session dollar volume >= $0.5m (batch 22's filters).
  svr_top20_short      a name enters the top 1% of eligible names by svr_5 that day (not in it the day before) and
                       svr_5 >= 1.2 x base: short 20 sessions from the next close (heavy shorting predicts weakness);
  svr_bottom20_long    a name enters the bottom 1% by svr_5 and svr_5 <= 0.8 x base: long 20 sessions (light shorting);
  sv_spike20_short     sv_usd >= 3 x sv_base and the name enters the top 1% by sv_usd / median 20-session dollar volume
                       (an abnormal burst of short selling): short 20 sessions.
One event per name per 40 sessions in each book. The file for day t is published that evening, so an event on day t is
traded on the close of t+1 (the event book's rule). Sizing and costs as batch 22 (2% an event, short gross capped 50%,
long 100%, SPY hedge, borrow 5% on shorts, 10 bps a side). No blend. Scoring v3.3 (Sharpe 1.2 + profit-factor goal,
alpha t at the ledger bar, DSR, cost stress, regimes, per-year PF line, 2.0 stretch flag); fewer than MIN_EVENTS events
used reads "not in data" and the trial still counts. Data: FINRA CNMSshvol daily files 2016-04-01 to 2025-06-30 (fetch
step, cached under research/finra_shvol as CSV of the pool's rows; missing days reported), bars before 2025-07-01.
Trials 3 (294 -> 297).

  cd ~/abg-next && .venv/bin/python scripts/finra_shvol_batch42.py fetch | fingerprint | run   (or the batch runner)
Writes <data>/research/finra_shvol/, research/books/batch42.json and batch42_<book>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import time
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import cost_stress as CS  # noqa: E402
import edge_stats as ES  # noqa: E402
import run_guard as RG  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
LONG20 = {"hold": 20, "per_event": 0.02, "cap": 1.0, "side": 1}
MIN_EVENTS = 200
SPEC = {
    "batch": "batch42", "protocol": "v3.3", "base": "batch22 event book; FINRA Reg SHO daily short volume (CNMS)",
    "finra": {"from": "2016-04-01", "to": "2025-06-30", "url": "https://cdn.finra.org/equity/regsho/daily/CNMSshvol{ymd}.txt"},
    "signal": {"window": 5, "baseline": 60, "baseline_min": 40, "top_share": 0.01, "svr_ratio_min": 1.2, "svr_ratio_max": 0.8,
               "spike_x": 3.0, "dedupe_sessions": 40},
    "books": {"svr_top20_short": {"events": "svr_top", "rule": SHORT20}, "svr_bottom20_long": {"events": "svr_bottom", "rule": LONG20},
              "sv_spike20_short": {"events": "sv_spike", "rule": SHORT20}},
    "borrow_pa": 0.05, "min_events": MIN_EVENTS, "blends": {}, "hindsight": [],
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 294, "this_batch": 3, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b22": B22.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 42 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def parse_shvol(text: str, keep: set[str]) -> pd.DataFrame:
    rows = []
    for ln in text.splitlines():
        p = ln.split("|")
        if len(p) < 5 or not p[0].strip().isdigit():
            continue
        sym = p[1].strip()
        if sym not in keep:
            continue
        try:
            rows.append({"date": f"{p[0][:4]}-{p[0][4:6]}-{p[0][6:8]}", "symbol": sym, "short": int(p[2]), "total": int(p[4])})
        except ValueError:
            continue
    return pd.DataFrame(rows, columns=["date", "symbol", "short", "total"])


def fetch(s, data: Path) -> dict:
    import httpx
    from abg.stocks.feeds import EDGAR_UA
    out = data / "research" / "finra_shvol"
    out.mkdir(parents=True, exist_ok=True)
    sh = {"User-Agent": getattr(s, "stocks_edgar_user_agent", None) or EDGAR_UA}
    keep = set(json.loads((data / "research" / "wide_clean" / "_pool.json").read_text())["ever_eligible"])
    rep = {"fetched": 0, "cached": 0, "missing": 0, "missing_sample": [], "rows": 0}
    with httpx.Client(timeout=120.0, follow_redirects=True) as cl:
        for d in pd.bdate_range(SPEC["finra"]["from"], SPEC["finra"]["to"]):
            ymd = d.strftime("%Y%m%d")
            f = out / f"CNMSshvol{ymd}.csv"
            miss = out / f"CNMSshvol{ymd}.missing"
            if f.exists():
                rep["cached"] += 1
                continue
            if miss.exists():
                rep["missing"] += 1
                continue
            time.sleep(0.15)
            try:
                r = cl.get(SPEC["finra"]["url"].format(ymd=ymd), headers=sh)
            except Exception:  # noqa: BLE001
                r = None
            if r is None or r.status_code != 200 or "|" not in r.text[:200]:
                miss.write_text(str(r.status_code if r is not None else "error"))
                rep["missing"] += 1
                if len(rep["missing_sample"]) < 12:
                    rep["missing_sample"].append(ymd)
                continue
            df = parse_shvol(r.text, keep)
            df.to_csv(f, index=False)
            rep["fetched"] += 1
            rep["rows"] += int(len(df))
    return rep


def load_shvol(data: Path, C: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Short and total volume frames on C's calendar (0 where a name has no row that day; NaN on days with no file)."""
    files = sorted((data / "research" / "finra_shvol").glob("CNMSshvol*.csv"))
    parts = [pd.read_csv(f, dtype={"symbol": str}) for f in files]
    df = pd.concat([p for p in parts if len(p)], ignore_index=True) if parts else pd.DataFrame(columns=["date", "symbol", "short", "total"])
    df["date"] = pd.to_datetime(df["date"])
    df = df[df["symbol"].isin(C.columns)]
    S = df.pivot_table(index="date", columns="symbol", values="short", aggfunc="sum")
    T = df.pivot_table(index="date", columns="symbol", values="total", aggfunc="sum")
    days = pd.DatetimeIndex(sorted(set(df["date"])))
    S = S.reindex(index=C.index, columns=C.columns)
    T = T.reindex(index=C.index, columns=C.columns)
    have = C.index.isin(days)
    S.loc[have] = S.loc[have].fillna(0.0)
    T.loc[have] = T.loc[have].fillna(0.0)
    rep = {"files": len(files), "days_with_data": int(have.sum()), "sessions": int(len(C.index)),
           "first_day": str(days[0].date()) if len(days) else None, "last_day": str(days[-1].date()) if len(days) else None,
           "pool_names_seen": int(df["symbol"].nunique())}
    return S, T, rep


def all_events(S: pd.DataFrame, T: pd.DataFrame, C: pd.DataFrame, V: pd.DataFrame) -> tuple[dict[str, pd.DataFrame], dict]:
    g = SPEC["signal"]
    f = B22.SPEC["filters"]
    w, b = g["window"], g["baseline"]
    dv = (C * V).rolling(f["dv_window"], min_periods=f["dv_window"]).median()
    elig = (B22.quoted_frame(C) >= f["min_price"]) & (dv >= f["min_dollar_volume"])
    s5, t5 = S.rolling(w, min_periods=w).sum(), T.rolling(w, min_periods=w).sum()
    svr = (s5 / t5).where(t5 > 0)
    base = svr.shift(1).rolling(b, min_periods=g["baseline_min"]).median()
    sv_usd = (S * C).rolling(w, min_periods=w).sum()
    sv_base = sv_usd.shift(1).rolling(b, min_periods=g["baseline_min"]).median()
    sv_rel = (sv_usd / (dv * w)).where(dv > 0)
    svr_e, sv_rel_e = svr.where(elig), sv_rel.where(elig)
    top_cut = svr_e.quantile(1 - g["top_share"], axis=1)
    bot_cut = svr_e.quantile(g["top_share"], axis=1)
    spk_cut = sv_rel_e.quantile(1 - g["top_share"], axis=1)
    in_top = svr_e.ge(top_cut, axis=0) & (svr_e >= g["svr_ratio_min"] * base)
    in_bot = svr_e.le(bot_cut, axis=0) & (svr_e <= g["svr_ratio_max"] * base)
    in_spk = sv_rel_e.ge(spk_cut, axis=0) & (sv_usd >= g["spike_x"] * sv_base) & (sv_base > 0)
    out, rep = {}, {}
    for name, M in (("svr_top", in_top), ("svr_bottom", in_bot), ("sv_spike", in_spk)):
        M = M.fillna(False)
        enter = M & ~M.shift(1, fill_value=False)
        rows = [(d, sym) for d, row in enter.iterrows() for sym in row.index[row.to_numpy()]]
        e = pd.DataFrame(rows, columns=["date", "symbol"])
        e["date"] = pd.to_datetime(e["date"])
        e = e.sort_values(["date", "symbol"])
        keep, last = [], {}
        pos = {d: i for i, d in enumerate(C.index)}
        for j, (d, sym) in enumerate(zip(e["date"], e["symbol"])):
            if sym in last and pos[d] - last[sym] < g["dedupe_sessions"]:
                continue
            last[sym] = pos[d]
            keep.append(j)
        e = e.iloc[keep].assign(form=name)[["symbol", "date", "form"]]
        out[name] = e
        rep[name] = {"entries_before_dedupe": int(len(rows)), "events": int(len(e)), "names": int(e["symbol"].nunique()),
                     "by_year": {int(k): int(v) for k, v in e["date"].dt.year.value_counts().sort_index().items()}}
    rep["median_top_svr_cut"] = float(top_cut.median()) if top_cut.notna().any() else None
    rep["median_bottom_svr_cut"] = float(bot_cut.median()) if bot_cut.notna().any() else None
    rep["median_svr_pool"] = float(svr_e.stack().median()) if svr_e.notna().any().any() else None
    return out, rep


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run"):
        sys.exit("usage: python scripts/finra_shvol_batch42.py fetch | fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from overlay_test import tbill
    from abg.config import Settings
    from abg.stocks.store import BarStore
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if argv[0] == "fetch":
        print(json.dumps(fetch(s, data)))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 42 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch42", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch42.json"
    if res_file.exists():
        sys.exit("batch 42 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / "wide_clean"
    files = sorted((data / "research" / "finra_shvol").glob("CNMSshvol*.csv"))
    if not files:
        sys.exit("needs `fetch` first")
    inputs = [clean / "close.pkl", clean / "volume.pkl", data / "research" / "dtb3.csv"] + files
    prov = RG.provenance(Path(__file__), inputs, base=data)
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    cut = pd.Timestamp(B22.SPEC["holdout_from"])
    C, V = C[C.index < cut], V[V.index < cut]
    idx = C.index
    S, T, load_rep = load_shvol(data, C)
    ev, ev_rep = all_events(S, T, C, V)
    ev_rep = {"data": load_rep, **ev_rep}
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index().reindex(idx).ffill()
    spy_ret = spy.pct_change(fill_method=None)
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    books, books0, info, thin = {}, {}, {}, {}
    for k, b in SPEC["books"].items():
        e = ev[b["events"]]
        books[k], info[k] = B22.event_book(e, C, V, spy, rf, b["rule"], B22.SPEC["bps"], SPEC["borrow_pa"])
        books0[k], _ = B22.event_book(e, C, V, spy, rf, b["rule"], {"stock": 0.0, "SPY": 0.0}, SPEC["borrow_pa"])
        thin[k] = int(info[k].get("events_used") or 0) < MIN_EVENTS
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "events": ev_rep, "info": info, "results": {}, "regimes": {}}
    for k, r in books.items():
        r = r[r.index >= pd.Timestamp(B22.SPEC["score_from"])].dropna()
        if len(r) < 252:
            res["results"][k] = {"tier_v33": "not in data", "why": f"{len(r)} sessions of returns", "hindsight": False}
            continue
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr")})
        sc["cost_text"] = CS.as_text(k, CS.stress(r, CS.cost_from_rerun(r, books0[k].reindex(r.index)), rf, spy_ret))
        rec = r[r.index >= pd.Timestamp(B19.SPEC["recent_from"])]
        yr = {}
        for y, g in rec.groupby(rec.index.year):
            up, dn = float(g[g > 0].sum()), float(-g[g < 0].sum())
            yr[int(y)] = round(up / dn, 3) if dn > 0 else None
        vals = [v for v in yr.values() if v is not None]
        sc["pf_by_year_recent"], sc["pf_year_mean"], sc["pf_year_worst"] = yr, (round(sum(vals) / len(vals), 3) if vals else None), (min(vals) if vals else None)
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["v32_significant"] = sig
        sc["hindsight"] = False
        sc["tier_v33"] = ("not in data" if thin.get(k) else "passes" if base and sig and rs >= 1.2 and ch.get("pf_rule")
                          else "kept" if base and rs >= 1.0 else "close to goal" if base and rs >= 0.8 else "below")
        if thin.get(k):
            sc["why"] = f"{info[k].get('events_used')} events used, under the {MIN_EVENTS} minimum fixed before the run"
        res["results"][k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch42_{k}.csv", header=True)
    row = RG.record(name="batch42", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 42: FINRA daily short volume (ratio top/bottom, dollar spike)")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("EVENTS " + json.dumps(ev_rep, default=str))
    print("INFO " + json.dumps(info))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "pf_year_mean", "pf_year_worst", "pf_by_year_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa",
            "beta", "alpha_t", "sharpe_diff_t", "dsr", "checks", "v32_significant", "tier_v33", "near_stretch", "stretch_2_0", "why", "cost_text")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "worst_window", "worst_excess", "robust")}
                                   for k, v in res["regimes"].items()}, default=str))
    print("STRETCH " + json.dumps({k: v.get("recent_wf_sharpe") for k, v in res["results"].items() if (v.get("recent_wf_sharpe") or 0) >= 1.8}))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
