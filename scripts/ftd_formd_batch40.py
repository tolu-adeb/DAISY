"""Batch 40: fails-to-deliver spikes (a data source no batch has used) and the timing of the Form D filing (protocol v3.3,
server runner, auto queue).

Two questions, four registered trials, rules fixed here before any return is read.
Fails to deliver. The SEC publishes every settlement day's outstanding fails to deliver by security, in a file for each
half month, about two weeks after the half month ends (first half at about month end, second half at about the 15th of
the next month). Public, no key. For each file and pool company: ratio = average failed balance in dollars (fails x
close) over the file's settlement days / average daily dollar volume over the same days. A spike is a file in which a
company's ratio is in the top 2% of the pool for that file AND at least 3x its own median ratio over the previous six
files (at least four of them present); one event per company per 60 calendar days. The event date is the file's last
settlement date + 16 calendar days, a conservative stand-in for the publication date (the file does not state it).
  ftd_spike20_short   short 20 sessions from the close of the first session after the event date (the fails mark
                      hard-to-borrow, heavily shorted names that keep falling);
  ftd_spike20_long    long 20 sessions, the opposite reading (constrained shorts, squeeze and reversal). Two hypotheses
                      on the same events; at most one can be right and both count.
Form D timing. The document states the date of first sale; the form is due within 15 days of it. From batch 39's cached
documents (research/sec_formd), Form D events on the pool split by the filing lag (filing date minus first-sale date):
  formd_fresh20_short  lag of 4 calendar days or less, or the sale yet to occur: the form is the first public word;
  formd_stale20_short  lag over 15 days (past the deadline): the sale is old news by the time the form appears.
  (5 to 15 days is left out.) If the edge is information, fresh beats stale; if it is supply, the two should match.
Shorts and longs use batch 22's sizing and costs (2% an event, short gross capped at 50%, long at 100%, SPY hedge,
borrow 5% on shorts, 10 bps a side). formd20_short is rebuilt from its stored series as the reference (not a trial);
the Form D books are labelled "variant" and replace nothing without an exam. No blend. Scoring v3.3 (Sharpe 1.2 +
profit-factor goal, alpha t at the ledger bar, DSR, cost stress, regimes, per-year PF line, 2.0 stretch flag); fewer
than MIN_EVENTS events used reads "not in data" and the trial still counts. Data: SEC fails-to-deliver files 2016-01 to
2025-06 (fetch step, cached under research/ftd as CSV of the pool's rows), research/sec_formd, bars before 2025-07-01.
Trials 4 (286 -> 290).

  cd ~/abg-next && .venv/bin/python scripts/ftd_formd_batch40.py fetch | fingerprint | run   (or the batch runner)
Writes <data>/research/ftd/, research/books/batch40.json and batch40_<book>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import sys
import time
import xml.etree.ElementTree as ET
import zipfile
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
import formd_content_batch39 as B39  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
LONG20 = {"hold": 20, "per_event": 0.02, "cap": 1.0, "side": 1}
MIN_EVENTS = 200
SPEC = {
    "batch": "batch40", "protocol": "v3.3", "base": "batch39 (14d29b056300ca04); batch22 event book",
    "ftd": {"months": ["2016-01", "2025-06"], "urls": ["https://www.sec.gov/files/data/fails-deliver-data/cnsfails{ym}{h}.zip",
                                                      "https://www.sec.gov/files/node/add/data_distribution/cnsfails{ym}{h}.zip"],
            "ratio": "mean(fails x close) / mean(close x volume) over the file's settlement days",
            "top_share": 0.02, "spike_vs_own_median": 3.0, "baseline_files": 6, "baseline_min_files": 4,
            "dedupe_days": 60, "publication_lag_days": 16},
    "formd": {"fresh_max_lag_days": 4, "stale_min_lag_days": 16},
    "books": {"ftd_spike20_short": {"events": "ftd", "rule": SHORT20}, "ftd_spike20_long": {"events": "ftd", "rule": LONG20},
              "formd_fresh20_short": {"events": "formd_fresh", "rule": SHORT20}, "formd_stale20_short": {"events": "formd_stale", "rule": SHORT20}},
    "reference": {"formd20_short": "batch30_formd20_short.csv"}, "variant_of": {"formd_fresh20_short": "formd20_short", "formd_stale20_short": "formd20_short"},
    "borrow_pa": 0.05, "min_events": MIN_EVENTS, "blends": {}, "hindsight": [],
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 286, "this_batch": 4, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b22": B22.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 40 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def _half_months() -> list[str]:
    a, b = SPEC["ftd"]["months"]
    out = []
    for p in pd.period_range(a, b, freq="M"):
        out += [f"{p.strftime('%Y%m')}a", f"{p.strftime('%Y%m')}b"]
    return out


def parse_ftd(raw: bytes, keep: set[str]) -> pd.DataFrame:
    """One cnsfails file (pipe-delimited, cp1252) to rows date, symbol, fails, price for the symbols in `keep`."""
    rows = []
    for ln in raw.decode("cp1252", errors="replace").splitlines():
        parts = ln.split("|")
        if len(parts) < 6 or not parts[0].strip().isdigit():
            continue
        sym = parts[2].strip()
        if sym not in keep:
            continue
        try:
            q = int(parts[3])
        except ValueError:
            continue
        try:
            px = float(parts[5])
        except ValueError:
            px = np.nan
        d = parts[0].strip()
        rows.append({"date": f"{d[:4]}-{d[4:6]}-{d[6:8]}", "symbol": sym, "fails": q, "price": px})
    return pd.DataFrame(rows, columns=["date", "symbol", "fails", "price"])


def fetch(s, data: Path) -> dict:
    import httpx
    from abg.stocks.feeds import EDGAR_UA
    out = data / "research" / "ftd"
    out.mkdir(parents=True, exist_ok=True)
    sh = {"User-Agent": getattr(s, "stocks_edgar_user_agent", None) or EDGAR_UA, "Accept-Encoding": "gzip, deflate"}
    keep = set(json.loads((data / "research" / "wide_clean" / "_pool.json").read_text())["ever_eligible"])
    rep = {"fetched": 0, "cached": 0, "missing": [], "rows": 0}
    with httpx.Client(timeout=180.0, follow_redirects=True) as cl:
        for tag in _half_months():
            f = out / f"cnsfails{tag}.csv"
            if f.exists():
                rep["cached"] += 1
                continue
            ok = False
            for u in SPEC["ftd"]["urls"]:
                time.sleep(0.2)
                try:
                    r = cl.get(u.format(ym=tag[:6], h=tag[6]), headers=sh)
                except Exception:  # noqa: BLE001
                    continue
                if r.status_code != 200 or not r.content[:2] == b"PK":
                    continue
                with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                    name = [n for n in z.namelist() if not n.endswith("/")][0]
                    df = parse_ftd(z.read(name), keep)
                df.to_csv(f, index=False)
                rep["fetched"] += 1
                rep["rows"] += int(len(df))
                ok = True
                break
            if not ok:
                rep["missing"].append(tag)
    return rep


def ftd_events(data: Path, C: pd.DataFrame, V: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    files = sorted((data / "research" / "ftd").glob("cnsfails*.csv"))
    idx = C.index
    DV = C * V
    per_file, last_dates = [], []
    for f in files:
        df = pd.read_csv(f, dtype={"symbol": str})
        if df.empty:
            continue
        df["date"] = pd.to_datetime(df["date"])
        df = df[df["symbol"].isin(C.columns) & df["date"].isin(idx)]
        days = sorted(set(df["date"]))
        if not days:
            continue
        F = df.pivot_table(index="date", columns="symbol", values="fails", aggfunc="sum").reindex(days).fillna(0.0)
        F = F.reindex(columns=C.columns).fillna(0.0)
        fail_usd = (F * C.loc[days]).mean()
        dv = DV.loc[days].mean()
        ratio = (fail_usd / dv).where(dv > 0)
        per_file.append(ratio.rename(f.stem))
        last_dates.append(days[-1])
    if not per_file:
        return pd.DataFrame(columns=["symbol", "date", "form"]), {"files": 0}
    R = pd.DataFrame(per_file)                                  # files x symbols
    base = R.shift(1).rolling(SPEC["ftd"]["baseline_files"], min_periods=SPEC["ftd"]["baseline_min_files"]).median()
    top = R.quantile(1 - SPEC["ftd"]["top_share"], axis=1)
    spike = R.ge(top, axis=0) & (R >= SPEC["ftd"]["spike_vs_own_median"] * base) & base.notna() & (R > 0)
    rows = []
    for i, (fname, row) in enumerate(spike.iterrows()):
        ev_date = last_dates[i] + pd.Timedelta(days=SPEC["ftd"]["publication_lag_days"])
        for sym in row.index[row.to_numpy()]:
            rows.append({"symbol": sym, "date": ev_date, "form": "FTD", "ratio": float(R.iloc[i][sym]), "file": fname})
    e = pd.DataFrame(rows, columns=["symbol", "date", "form", "ratio", "file"]).sort_values(["date", "symbol"])
    keep, last = [], {}
    for j, (sym, d) in enumerate(zip(e["symbol"], e["date"])):
        if sym in last and (d - last[sym]).days < SPEC["ftd"]["dedupe_days"]:
            continue
        last[sym] = d
        keep.append(j)
    e = e.iloc[keep]
    rep = {"files": len(per_file), "first_file": per_file[0].name, "last_file": per_file[-1].name,
           "pool_names_with_any_fail": int((R.fillna(0) > 0).any().sum()),
           "median_top_cut_ratio": float(top.median()), "spikes_before_dedupe": int(spike.to_numpy().sum()),
           "events": int(len(e)), "names": int(e["symbol"].nunique()),
           "by_year": {int(k): int(v) for k, v in e["date"].dt.year.value_counts().sort_index().items()} if len(e) else {}}
    return e[["symbol", "date", "form"]], rep


def first_sale(path: Path) -> tuple[pd.Timestamp | None, bool]:
    """(date of first sale, yet to occur) from a Form D primary_doc.xml."""
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError:
        return None, False
    for el in root.iter():
        if el.tag.split("}")[-1] == "dateOfFirstSale":
            val, yet = None, False
            for ch in el:
                t = ch.tag.split("}")[-1]
                if t == "value" and (ch.text or "").strip():
                    try:
                        val = pd.Timestamp((ch.text or "").strip())
                    except ValueError:
                        val = None
                if t == "yetToOccur":
                    yet = (ch.text or "").strip().lower() == "true"
            return val, yet
    return None, False


def formd_events(data: Path, sym_of: dict) -> tuple[dict[str, pd.DataFrame], dict]:
    df = B39.index_rows(data)
    df = df[df["cik"].isin(sym_of)].drop_duplicates("accession").copy()
    df["symbol"] = df["cik"].map(sym_of)
    df["date"] = pd.to_datetime(df["date"])
    rows, n_missing, n_nolag = [], 0, 0
    for sym, d, acc in zip(df["symbol"], df["date"], df["accession"]):
        p = data / "research" / "sec_formd" / "docs" / f"{acc}.xml"
        if not p.exists():
            n_missing += 1
            continue
        fs, yet = first_sale(p)
        if fs is None and not yet:
            n_nolag += 1
            continue
        lag = None if yet else int((d - fs).days)
        rows.append({"symbol": sym, "date": d, "form": "D", "lag_days": lag, "yet_to_occur": yet})
    e = pd.DataFrame(rows, columns=["symbol", "date", "form", "lag_days", "yet_to_occur"])
    fresh = e[e["yet_to_occur"] | (e["lag_days"] <= SPEC["formd"]["fresh_max_lag_days"])]
    stale = e[~e["yet_to_occur"] & (e["lag_days"] >= SPEC["formd"]["stale_min_lag_days"])]
    out = {"formd_fresh": fresh[["symbol", "date", "form"]].drop_duplicates(["symbol", "date"]).sort_values("date"),
           "formd_stale": stale[["symbol", "date", "form"]].drop_duplicates(["symbol", "date"]).sort_values("date")}
    lags = e.loc[~e["yet_to_occur"], "lag_days"]
    rep = {"index_events_on_pool": int(len(df)), "docs_missing": n_missing, "no_first_sale_date": n_nolag, "with_lag": int(len(e)),
           "yet_to_occur": int(e["yet_to_occur"].sum()),
           "lag_quantiles_days": {q: float(lags.quantile(q)) for q in (0.1, 0.25, 0.5, 0.75, 0.9)} if len(lags) else {},
           "fresh_events": int(len(out["formd_fresh"])), "stale_events": int(len(out["formd_stale"])),
           "middle_left_out": int(len(e) - len(fresh) - len(stale))}
    return out, rep


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run"):
        sys.exit("usage: python scripts/ftd_formd_batch40.py fetch | fingerprint | run")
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
        sys.exit(f"not registered: write 'Batch 40 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch40", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch40.json"
    if res_file.exists():
        sys.exit("batch 40 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / "wide_clean"
    ftd_files = sorted((data / "research" / "ftd").glob("cnsfails*.csv"))
    docs = sorted((data / "research" / "sec_formd" / "docs").glob("*.xml"))
    ref = folder / SPEC["reference"]["formd20_short"]
    if not ftd_files or not docs or not ref.exists():
        sys.exit("needs `fetch` (fails-to-deliver files), batch 39's Form D documents and batch 30's stored formd20_short series first")
    inputs = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", data / "research" / "dtb3.csv", ref] + ftd_files + docs
    prov = RG.provenance(Path(__file__), inputs, base=data)
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    cut = pd.Timestamp(B22.SPEC["holdout_from"])
    C, V = C[C.index < cut], V[V.index < cut]
    idx = C.index
    sym_of = B39.pool_ciks(data)
    ev_ftd, ftd_rep = ftd_events(data, C, V)
    ev_fd, fd_rep = formd_events(data, sym_of)
    ev = {"ftd": ev_ftd, **ev_fd}
    ev_rep = {"ftd": ftd_rep, "formd_timing": fd_rep}
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index().reindex(idx).ffill()
    spy_ret = spy.pct_change(fill_method=None)
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    books, books0, info, thin = {}, {}, {}, {}
    for k, b in SPEC["books"].items():
        e = ev[b["events"]][["symbol", "date", "form"]].sort_values("date")
        books[k], info[k] = B22.event_book(e, C, V, spy, rf, b["rule"], B22.SPEC["bps"], SPEC["borrow_pa"])
        books0[k], _ = B22.event_book(e, C, V, spy, rf, b["rule"], {"stock": 0.0, "SPY": 0.0}, SPEC["borrow_pa"])
        thin[k] = int(info[k].get("events_used") or 0) < MIN_EVENTS
    reference = {"formd20_short": pd.read_csv(ref, index_col=0, parse_dates=True)["ret"].reindex(idx)}
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "events": ev_rep, "info": info, "results": {}, "regimes": {}, "reference": {}}
    for k, r in {**books, **reference}.items():
        is_ref = k in reference
        r = r[r.index >= pd.Timestamp(B22.SPEC["score_from"])].dropna()
        if len(r) < 252:
            (res["reference"] if is_ref else res["results"])[k] = {"tier_v33": "not in data", "why": f"{len(r)} sessions of returns", "hindsight": False}
            continue
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr")})
        if k in books0:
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
        var = SPEC["variant_of"].get(k)
        sc["variant_of"] = var
        tier = ("not in data" if thin.get(k) else "passes" if base and sig and rs >= 1.2 and ch.get("pf_rule")
                else "kept" if base and rs >= 1.0 else "close to goal" if base and rs >= 0.8 else "below")
        sc["tier_v33"] = tier + (" (variant)" if var and tier != "not in data" else "")
        if thin.get(k):
            sc["why"] = f"{info[k].get('events_used')} events used, under the {MIN_EVENTS} minimum fixed before the run"
        if var:
            sc["corr_with_formd20"] = float(rec.corr(reference["formd20_short"].reindex(rec.index)))
        (res["reference"] if is_ref else res["results"])[k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch40_{k}.csv", header=True)
    row = RG.record(name="batch40", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 40: fails-to-deliver spikes and Form D filing lag")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("EVENTS " + json.dumps(ev_rep, default=str))
    print("INFO " + json.dumps(info))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "pf_year_mean", "pf_year_worst", "pf_by_year_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa",
            "beta", "alpha_t", "sharpe_diff_t", "dsr", "checks", "v32_significant", "tier_v33", "variant_of", "corr_with_formd20", "near_stretch",
            "stretch_2_0", "why", "cost_text")
    for k, v in res["reference"].items():
        print("REFERENCE " + json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "worst_window", "worst_excess", "robust")}
                                   for k, v in res["regimes"].items()}, default=str))
    print("STRETCH " + json.dumps({k: v.get("recent_wf_sharpe") for k, v in res["results"].items() if (v.get("recent_wf_sharpe") or 0) >= 1.8}))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
