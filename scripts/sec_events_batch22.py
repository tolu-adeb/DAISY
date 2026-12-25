"""Batch 22 (docs/29, "Batch 22: SEC filing events x prices"), server, protocol v3.2. Registered before it runs.

Fresh data under v3.2: the SEC's own filing index (EDGAR full-index form.idx, every filing by form type and date) joined
to the clean stock pool's prices (scripts/clean_pool.py). Two events few price-only searches can see, rules fixed from
the literature before any return is read; nothing is fitted:

  late_filer_short     a company files NT 10-K or NT 10-Q (it cannot file its report on time: often accounting trouble).
                       Short the stock for 60 sessions, 2% of capital per event (total short capped at 50%), each short
                       matched by the same amount long SPY; T-bills on the rest. Borrow 5% a year (these are often hard to
                       borrow), 10 bps a side on stocks, 0.75 on SPY.
  late_filer20_short   neighbour: 20 sessions.
  activist_long        a Schedule 13D (an investor crossing 5% with intent to influence; "SC 13D" to Nov 2024, "SCHEDULE
                       13D" after) names the company. Long the stock for 60 sessions, 2% per event (total long capped at
                       100%), each matched by the same amount short SPY.
  activist20_long      neighbour: 20 sessions.
  blend_v22            batch 3's inverse-vol blend (10% target, gross cap 2) of SPY, tlt_month_end, rebal_flow_ls and the two
                       60-session books (fixed before the run).
Timing: a filing dated d can arrive after the close, so the position is taken on the close of the first session after
d and earns from the session after that. A stock is used only if it is in the clean pool, has an SEC ID mapped there,
closed at $2 or more and traded a 20-day median of $0.5 million or more on the decision day. A name that stops trading
takes the clean pool's delisting bar.
Window: the clean pool's bars, 2016-01 to 2025-06-30 (the holdout is not read). Scored with v3.1 (2020-on headline with
error, tiers, crash safety, beats SPY) and v3.2 (alpha t vs SPY at the unrounded bar, deflated Sharpe >= 0.95, 197
trials), cost stress 1x/2x/3x. Trials 5 (192 -> 197). Ledger row through run_guard.

  cd ~/abg-next && .venv/bin/python scripts/sec_events_batch22.py fetch       # data step: EDGAR form.idx 2015-2025
  cd ~/abg-next && .venv/bin/python scripts/sec_events_batch22.py fingerprint | run
Writes <data>/research/sec_index/form_<year>Q<q>.csv, research/books/batch22.json and batch22_<name>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import math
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
from etf_books_batch import SPEC as B3, blend  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch22", "protocol": "v3.2", "index_years": [2015, 2025], "holdout_from": "2025-07-01",
    "events": {"late_filer": ["NT 10-K", "NT 10-Q"], "activist": ["SC 13D", "SCHEDULE 13D"]},
    "books": {"late_filer_short": {"event": "late_filer", "side": -1, "hold": 60, "per_event": 0.02, "cap": 0.5},
              "late_filer20_short": {"event": "late_filer", "side": -1, "hold": 20, "per_event": 0.02, "cap": 0.5},
              "activist_long": {"event": "activist", "side": 1, "hold": 60, "per_event": 0.02, "cap": 1.0},
              "activist20_long": {"event": "activist", "side": 1, "hold": 20, "per_event": 0.02, "cap": 1.0}},
    "filters": {"min_price": 2.0, "min_dollar_volume": 5e5, "dv_window": 20},
    "bps": {"stock": 10.0, "SPY": 0.75}, "borrow_pa": {"late_filer": 0.05, "activist": 0.005}, "spread_pa": 0.015,
    "blend_books": ["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer_short", "activist_long"], "blend": B3["blend"],
    "prior_files": {"tlt_month_end": "etf3_book_tlt_month_end.csv", "rebal_flow_ls": "flow5_book_rebal_flow_ls.csv"},
    "score_from": "2016-07-01", "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 192, "this_batch": 5, "alpha": 0.05},
}
LINE = re.compile(r"^(\S.*?)\s{2,}(.*?)\s{2,}(\d+)\s{2,}(\d{4}-?\d{2}-?\d{2})\s{2,}(\S+)\s*$")


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 22 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def parse_index(text: str, forms: set[str]) -> pd.DataFrame:
    rows = []
    for ln in text.splitlines():
        if not ln[:12].strip() or ln.startswith(("Form Type", "-----", "Description", "Last Data", "Comments", "Anonymous", "Cloud")):
            continue
        m = LINE.match(ln)
        if m and m.group(1).strip() in forms:
            d = m.group(4).replace("-", "")
            rows.append({"form": m.group(1).strip(), "company": m.group(2).strip(), "cik": int(m.group(3)), "date": f"{d[:4]}-{d[4:6]}-{d[6:]}"})
    return pd.DataFrame(rows, columns=["form", "company", "cik", "date"])


def fetch(s, data: Path) -> dict:
    import httpx
    from abg.stocks.feeds import EDGAR_UA
    out = data / "research" / "sec_index"
    out.mkdir(parents=True, exist_ok=True)
    sh = {"User-Agent": getattr(s, "stocks_edgar_user_agent", None) or EDGAR_UA, "Accept-Encoding": "gzip, deflate"}
    forms = {f for v in SPEC["events"].values() for f in v}
    rep = {}
    with httpx.Client(timeout=120.0, follow_redirects=True) as cl:
        for y in range(SPEC["index_years"][0], SPEC["index_years"][1] + 1):
            for q in range(1, 5):
                f = out / f"form_{y}Q{q}.csv"
                if f.exists():
                    rep[f"{y}Q{q}"] = "cached"
                    continue
                time.sleep(0.2)
                r = cl.get(f"https://www.sec.gov/Archives/edgar/full-index/{y}/QTR{q}/form.idx", headers=sh)
                if r.status_code != 200:
                    rep[f"{y}Q{q}"] = f"HTTP {r.status_code}"
                    continue
                df = parse_index(r.text, forms)
                df.to_csv(f, index=False)
                rep[f"{y}Q{q}"] = {k: int(v) for k, v in df["form"].value_counts().items()}
    return rep


def events(data: Path, sic: dict) -> tuple[dict[str, pd.DataFrame], dict]:
    df = pd.concat([pd.read_csv(f) for f in sorted((data / "research" / "sec_index").glob("form_*.csv"))], ignore_index=True)
    sym_of = {}
    for sym, v in sic.items():
        if v and v.get("cik"):
            sym_of.setdefault(int(v["cik"]), sym)
    df["symbol"] = df["cik"].map(sym_of)
    df["date"] = pd.to_datetime(df["date"])
    out, rep = {}, {"rows": int(len(df)), "mapped": int(df["symbol"].notna().sum())}
    for ev, forms in SPEC["events"].items():
        e = df[df["form"].isin(forms) & df["symbol"].notna()].drop_duplicates(["symbol", "date"]).sort_values("date")
        out[ev] = e[["symbol", "date", "form"]]
        rep[ev] = {"events": int(len(e)), "names": int(e["symbol"].nunique()), "by_year": {int(k): int(v) for k, v in e["date"].dt.year.value_counts().sort_index().items()}}
    return out, rep


# The minimum-price rule reads the price quoted that day (Toluwani's yes, Dec 25 2026; docs/29 "Price filter report").
# The stored closes are restated for later reverse splits, so a $0.50 stock can read as $10 in the past. None = the old
# filter on stored prices, kept only so an old result can be rebuilt as it was.
QUOTED: pd.DataFrame | None = None


def use_quoted(data: Path) -> dict:
    """Load the back-test pool's raw daily closes (batch 212's Alpaca store) for the price filter. Raises when missing."""
    global QUOTED
    QUOTED = pd.read_pickle(data / "research" / "ohlc_pool" / "ohlc_raw.pkl")["close"]
    return {"price_filter": "price quoted that day", "names": int(QUOTED.shape[1]), "last": str(QUOTED.index.max().date())}


def filter_price(sym: str, day: pd.Timestamp, stored: float) -> float:
    """The price the filter tests: the raw close of that day, or the stored one where no raw bar exists."""
    if QUOTED is None or sym not in QUOTED.columns or day not in QUOTED.index:
        return stored
    q = QUOTED.at[day, sym]
    return stored if pd.isna(q) else float(q)


def quoted_frame(C: pd.DataFrame) -> pd.DataFrame:
    """filter_price for a whole frame of closes."""
    return C if QUOTED is None else QUOTED.reindex(index=C.index, columns=C.columns).astype(float).fillna(C)


def event_book(ev: pd.DataFrame, C: pd.DataFrame, V: pd.DataFrame, spy: pd.Series, rf: pd.Series, b: dict, bps: dict,
               borrow_pa: float) -> tuple[pd.Series, dict]:
    """Daily net returns of one event book on C's calendar."""
    f = SPEC["filters"]
    idx = C.index
    R = C.pct_change(fill_method=None)
    dv = (C * V).rolling(f["dv_window"], min_periods=f["dv_window"]).median()
    rspy = spy.reindex(idx).pct_change(fill_method=None).fillna(0.0).to_numpy()
    rfa = rf.reindex(idx).fillna(0.0).to_numpy()
    n = len(idx)
    pos = {}                                                # symbol -> list of [start_i, end_i]
    used, skipped = 0, 0
    for sym, d in zip(ev["symbol"], ev["date"]):
        if sym not in C.columns:
            skipped += 1
            continue
        k = idx.searchsorted(d, side="right")               # first session after the filing date: decide on its close
        if k >= n - 1:
            continue
        px, liq = filter_price(sym, idx[k], C[sym].iloc[k]), dv[sym].iloc[k]
        if not (px >= f["min_price"]) or not (liq >= f["min_dollar_volume"]):
            skipped += 1
            continue
        pos.setdefault(sym, []).append([k + 1, min(n, k + 1 + b["hold"])])   # held (earning) from k+1
        used += 1
    W = np.zeros((n, 0))
    cols = sorted(pos)
    if cols:
        W = np.zeros((n, len(cols)))
        for j, sym in enumerate(cols):
            for a, e in pos[sym]:
                W[a:e, j] += b["per_event"]
        live = R[cols].notna().to_numpy()
        W = W * live                                         # no weight after a name's last bar (its delisting bar included)
        tot = W.sum(axis=1)
        scale = np.where(tot > b["cap"], b["cap"] / np.where(tot > 0, tot, 1), 1.0)
        W = W * scale[:, None]
    Rn = R[cols].fillna(0.0).to_numpy() if cols else np.zeros((n, 0))
    side = b["side"]
    w_stock = W.sum(axis=1)
    stock_ret = (W * Rn).sum(axis=1)
    # a position earns from session a; its trade is on the close of session a-1
    trade = np.abs(np.diff(np.vstack([np.zeros((1, W.shape[1])), W]), axis=0)).sum(axis=1) if cols else np.zeros(n)
    trade_next = np.append(trade[1:], 0.0)                  # weight change into session i+1 is paid on session i's close
    hedge_next = np.abs(np.append(np.diff(w_stock), 0.0))
    ret = (rfa + side * (stock_ret - w_stock * rfa) - side * w_stock * (rspy - rfa)
           - trade_next * bps["stock"] / 1e4 - hedge_next * bps["SPY"] / 1e4
           - w_stock * (borrow_pa if side < 0 else 0.005) / 252 - w_stock * SPEC["spread_pa"] / 252)
    out = pd.Series(ret, index=idx)
    rep = {"events_used": used, "events_skipped": skipped, "names": len(cols), "avg_gross_stock": float(w_stock.mean()),
           "share_of_days_with_positions": float((w_stock > 0).mean())}
    return out, rep


def study(C, V, spy_close, tb, ev, prior) -> dict:
    import laptop_batch19 as B19
    cut = pd.Timestamp(SPEC["holdout_from"])
    C, V = C[C.index < cut], V[V.index < cut]
    idx = C.index
    rf = tb.reindex(idx).ffill().fillna(0.0) / 252
    spy = spy_close.reindex(idx).ffill()
    spy_ret = spy.pct_change(fill_method=None)
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    books, books0, info = {}, {}, {}
    for k, b in SPEC["books"].items():
        books[k], info[k] = event_book(ev[b["event"]], C, V, spy, rf, b, SPEC["bps"], SPEC["borrow_pa"][b["event"]])
        books0[k], _ = event_book(ev[b["event"]], C, V, spy, rf, b, {"stock": 0.0, "SPY": 0.0}, SPEC["borrow_pa"][b["event"]])
    P = pd.DataFrame({"SPY": spy_ret, **{k: v.reindex(idx) for k, v in prior.items()}, **books})[SPEC["blend_books"]]
    P = P[P.notna().all(axis=1).cumsum() > 0]
    books["blend_v22"] = blend(P, rf.reindex(P.index).fillna(0.0), SPEC["blend"])["ret"]
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "info": info, "results": {}}
    for k, r in books.items():
        r = r[r.index >= pd.Timestamp(SPEC["score_from"])].dropna()
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr")})
        if k in books0:
            z = books0[k].reindex(r.index)
            sc["cost_stress"] = CS.stress(r, CS.cost_from_rerun(r, z), rf, spy_ret)
            sc["cost_text"] = CS.as_text(k, sc["cost_stress"])
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["v32_significant"] = sig
        sc["tier_v32"] = ("passes" if base and sig and rs >= 1.2 else "kept" if base and rs >= 1.0 else "close to goal" if base and rs >= 0.8 else "below")
        res["results"][k] = sc
    res["_series"] = books
    return res


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run"):
        sys.exit("usage: python scripts/sec_events_batch22.py fetch | fingerprint | run")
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
        sys.exit(f"not registered: write 'Batch 22 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch22", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch22.json"
    if res_file.exists():
        sys.exit("batch 22 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / "wide_clean"
    if not (clean / "close.pkl").exists() or not list((data / "research" / "sec_index").glob("form_*.csv")):
        sys.exit("needs the clean pool (clean_pool.py build) and the SEC index (fetch) first")
    inputs = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", data / "research" / "dtb3.csv"] + \
        sorted((data / "research" / "sec_index").glob("form_*.csv"))
    prov = RG.provenance(Path(__file__), inputs, base=data)
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"])
    ev, ev_rep = events(data, {k: v for k, v in sic.items() if k in kept})
    prior = {k: pd.read_csv(folder / f, index_col=0, parse_dates=True)["ret"] for k, f in SPEC["prior_files"].items() if (folder / f).exists()}
    spy_close = BarStore.from_settings(s).frame("SPY")["close"].sort_index()
    res = study(C, V, spy_close, tbill(data / "research" / "dtb3.csv"), ev, prior)
    res["events"] = ev_rep
    res["provenance"] = prov
    series = res.pop("_series")
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in series.items():
        v.dropna().rename("ret").to_csv(folder / f"batch22_{k}.csv", header=True)
    row = RG.record(name="batch22", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 22: SEC filing events x prices")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("EVENTS " + json.dumps(ev_rep))
    print("INFO " + json.dumps(res["info"]))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "full_wf_sharpe",
            "full_max_dd", "crash_dd", "alpha_pa", "beta", "alpha_t", "sharpe_diff_t", "dsr", "checks", "v32_significant", "tier_v32", "cost_text")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
