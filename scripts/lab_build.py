"""Run one approved Lab build (abg/research_bot/builder.py): a strategy card on DAISY's general test engine, scored on
protocol v3.3 like every batch, compared with SPY, its family and the current leaders. Test site only. UNTESTED engine
(Dec 5 2026): its numbers are labelled untested on the Lab until a research thread has checked one build by hand.

Called by the batch runner (or by hand):
  .venv/bin/python scripts/lab_build.py fingerprint <id>   prints the card's fingerprint
  .venv/bin/python scripts/lab_build.py run <id>           registers, runs, scores and records one trial
Registration comes first: the card, its fingerprint, the ledger count and the evidence bar go into a hash-chained log
(<data>/research_bot/lab_registrations.jsonl) before any return is computed. Window: bars from 2016-07 up to the holdout
(2025-07-01), scored from 2016-07, recent from 2020. Writes research/books/lab_<id>.json and lab_<id>_<name>.csv
(so the result shows on the Lab like any batch) and one ledger row (committed by a research thread). Research, not advice.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
from abg.research_bot import builder as BD  # noqa: E402

HOLDOUT = "2025-07-01"
SCORE_FROM = "2016-07-01"
BPS = {"etf": 3.0, "SPY": 0.75, "stock": 10.0}
BORROW_PA, LONG_FIN_PA = 0.05, 0.005
FILTERS = {"min_price": 5.0, "min_dollar_volume": 5e6, "dv_window": 63}
DSR_MIN, TRIAL_SD = 0.95, 0.219
ID_RE = re.compile(r"[0-9a-f]{6,16}")


def bar_at(n: int) -> float:
    return NormalDist().inv_cdf(1 - 0.05 / (2 * max(1, n)))


# --------------------------------------------------------------------------- engines: daily net returns, decided on a close, held from the next session
def _cost(w: pd.DataFrame, bps: float) -> pd.Series:
    """Turnover cost: a weight change into session i+1 is paid on session i's close."""
    return w.diff().abs().sum(axis=1).shift(-1).fillna(0.0) * bps / 1e4


def calendar(p: dict, etf: pd.DataFrame, rf: pd.Series) -> pd.Series:
    from etf_books_batch import month_pos
    px = etf[p["symbol"]].dropna()
    s_pos, e_pos = month_pos(px.index)
    on = ((e_pos < p["days_before_month_end"]) | (s_pos <= p["days_after_month_start"]) & (p["days_after_month_start"] > 0)).astype(float)
    side = 1.0 if p["side"] == "long" else -1.0
    w = pd.DataFrame({p["symbol"]: on * side}, index=px.index)       # weight held in session i (decided on i-1's close)
    r = px.pct_change(fill_method=None).fillna(0.0)
    rfa = rf.reindex(px.index).fillna(0.0)
    held = w[p["symbol"]]
    return rfa + held * (r - rfa) - _cost(w, BPS["SPY" if p["symbol"] == "SPY" else "etf"]) - (held < 0) * BORROW_PA / 252


def _rebal_days(idx: pd.DatetimeIndex, kind: str) -> np.ndarray:
    from etf_books_batch import period_end
    return period_end(idx, "month" if kind == "monthly" else "week")


def etf_rotation(p: dict, etf: pd.DataFrame, rf: pd.Series) -> pd.Series:
    names = [s for s in (BD.SECTORS if p["universe"] == "sectors" else BD.STYLES) if s in etf.columns]
    if len(names) < p["top_n"] + 1:
        raise SystemExit(f"not in data: only {len(names)} of the {p['universe']} ETFs have bars")
    C = etf[names].dropna(how="all")
    mom = C.shift(p["skip_days"]) / C.shift(p["skip_days"] + p["lookback_days"]) - 1
    reb = _rebal_days(C.index, p["rebalance"])
    safe = "TLT" if p["trend_filter_days"] and "TLT" in etf.columns else None
    cols = names + ([safe] if safe and safe not in names else [])
    W = pd.DataFrame(np.nan, index=C.index, columns=cols)
    spy = etf["SPY"].reindex(C.index) if "SPY" in etf.columns else None
    sma = spy.rolling(p["trend_filter_days"]).mean() if p["trend_filter_days"] and spy is not None else None
    for i in np.flatnonzero(reb):
        row = mom.iloc[i].dropna()
        if len(row) < p["top_n"]:
            continue
        w = pd.Series(0.0, index=cols)
        if sma is not None and spy.iloc[i] < sma.iloc[i]:
            if safe:
                w[safe] = 1.0                                        # risk off: Treasuries (cash when TLT has no bars)
        else:
            w[row.nlargest(p["top_n"]).index] = 1.0 / p["top_n"]
        W.iloc[i] = w.to_numpy()
    W = W.ffill().fillna(0.0).shift(1).fillna(0.0)                     # decided on the rebalance close, held from the next session
    R = etf[cols].reindex(C.index).pct_change(fill_method=None).fillna(0.0)
    rfa = rf.reindex(C.index).fillna(0.0)
    cash = 1 - W.sum(axis=1)
    return (W * R).sum(axis=1) + cash * rfa - _cost(W, BPS["etf"])


def _liquid(C: pd.DataFrame, V: pd.DataFrame) -> pd.DataFrame:
    dv = (C * V).rolling(FILTERS["dv_window"], min_periods=FILTERS["dv_window"]).median()
    import sec_events_batch22 as B22
    return (B22.quoted_frame(C) >= FILTERS["min_price"]) & (dv >= FILTERS["min_dollar_volume"])


def _stock_book(W: pd.DataFrame, C: pd.DataFrame, spy: pd.Series, rf: pd.Series, hedge: bool) -> pd.Series:
    """Stock weights W (held in session i) -> daily net return with costs, borrow on shorts and an optional SPY hedge."""
    R = C.pct_change(fill_method=None).fillna(0.0)
    W = W.where(C.notna(), 0.0)
    rfa = rf.reindex(C.index).fillna(0.0)
    rspy = spy.reindex(C.index).pct_change(fill_method=None).fillna(0.0)
    net = W.sum(axis=1)
    h = -net if hedge else pd.Series(0.0, index=C.index)
    gross_short = -W.clip(upper=0).sum(axis=1)
    cash = 1 - net - h
    ret = (W * R).sum(axis=1) + h * rspy + cash * rfa
    ret -= _cost(W, BPS["stock"]) + h.diff().abs().shift(-1).fillna(0.0) * BPS["SPY"] / 1e4
    return ret - gross_short * BORROW_PA / 252


def stock_momentum(p: dict, C: pd.DataFrame, V: pd.DataFrame, spy: pd.Series, rf: pd.Series) -> pd.Series:
    ok = _liquid(C, V)
    mom = (C.shift(p["skip_days"]) / C.shift(p["skip_days"] + p["lookback_days"]) - 1).where(ok)
    reb = _rebal_days(C.index, p["rebalance"])
    W = pd.DataFrame(np.nan, index=C.index, columns=C.columns)
    q = p["top_pct"] / 100
    for i in np.flatnonzero(reb):
        row = mom.iloc[i].dropna()
        if len(row) < 50:
            continue
        rk = row.rank(pct=True)
        w = pd.Series(0.0, index=C.columns)
        top = rk[rk > 1 - q].index
        w[top] = 1.0 / len(top)
        if p["side"] == "long_short":
            bot = rk[rk <= q].index
            w[bot] = -1.0 / len(bot)
        W.iloc[i] = w.to_numpy()
    W = W.ffill().fillna(0.0).shift(1).fillna(0.0)
    return _stock_book(W, C, spy, rf, hedge=p["hedge_spy"] and p["side"] == "long")


def stock_reversal(p: dict, C: pd.DataFrame, V: pd.DataFrame, spy: pd.Series, rf: pd.Series) -> pd.Series:
    ok = _liquid(C, V)
    past = (C / C.shift(p["lookback_days"]) - 1).where(ok)
    rk = past.rank(axis=1, pct=True)
    pick = (rk <= p["bottom_pct"] / 100).astype(float)
    n = pick.sum(axis=1).replace(0, np.nan)
    tranche = pick.div(n, axis=0).fillna(0.0) / p["hold_days"]            # each day's picks get 1/hold of the book
    W = tranche.rolling(p["hold_days"], min_periods=1).sum().shift(1).fillna(0.0)
    return _stock_book(W, C, spy, rf, hedge=p["hedge_spy"])


def event(p: dict, data: Path, C: pd.DataFrame, V: pd.DataFrame, spy: pd.Series, rf: pd.Series) -> tuple[pd.Series, dict]:
    import sec_events_batch22 as B22
    clean = data / "research" / "wide_clean"
    sic = json.loads((clean / "sic.json").read_text())
    if p["event"] == "late_filer":
        if not list((data / "research" / "sec_index").glob("form_*.csv")):
            raise SystemExit("not in data: the EDGAR index for late filers has not been fetched on this server")
        ev = B22.events(data, sic)[0]["late_filer"]
    else:
        if not list((data / "research" / "sec_index_supply").glob("form_*.csv")):
            raise SystemExit("not in data: the EDGAR index for share-supply filings has not been fetched (batch 30 fetch)")
        import sec_supply_batch30 as B30
        kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"])
        ev = B30.all_events(data, sic, kept)[0][p["event"]]
    rule = {"hold": p["hold_days"], "per_event": 0.02, "cap": 0.5, "side": -1 if p["side"] == "short" else 1}
    return B22.event_book(ev, C, V, spy, rf, rule, B22.SPEC["bps"], BORROW_PA if p["side"] == "short" else LONG_FIN_PA)


# --------------------------------------------------------------------------- one run
def load_build(data: Path, bid: str) -> dict:
    if not ID_RE.fullmatch(bid or ""):
        raise SystemExit("not a build id")
    f = BD.build_file(data, bid)
    if not f.exists():
        raise SystemExit(f"no approved build {bid}")
    b = json.loads(f.read_text())
    if BD.fingerprint(b["card"]) != b["fingerprint"]:
        raise SystemExit("the card changed after approval: approve it again")
    return b


def register(data: Path, b: dict, before: int) -> dict:
    """The registration line, written before any return is computed. Hash-chained: each line carries the previous hash."""
    f = data / "research_bot" / "lab_registrations.jsonl"
    rows = [json.loads(x) for x in f.read_text().splitlines() if x.strip()] if f.exists() else []
    if any(r["id"] == b["id"] for r in rows):
        raise SystemExit(f"build {b['id']} is already registered: a rerun would be a new trial")
    line = {"id": b["id"], "fingerprint": b["fingerprint"], "engine": BD.ENGINE_VERSION, "card": b["card"], "words": b["words"],
            "ledger_before": before, "trials": 1, "ledger_t_bar": round(bar_at(before + 1), 4), "window": [SCORE_FROM, HOLDOUT],
            "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "prev": rows[-1]["hash"] if rows else ""}
    line["hash"] = hashlib.sha256(json.dumps(line, sort_keys=True).encode()).hexdigest()[:16]
    with f.open("a") as fh:
        fh.write(json.dumps(line) + "\n")
    return line


def correlations(r: pd.Series, books: Path) -> dict:
    out = {}
    for name in BD.LEADERS + ("late_filer20_short", "unreg_sale20_short", "tlt_month_end", "rebal_flow_ls"):
        f = next(iter(sorted(books.glob(f"*_{name}.csv"))), None)
        if f is None:
            out[name] = None
            continue
        o = pd.read_csv(f, index_col=0, parse_dates=True)["ret"]
        j = pd.concat([r, o], axis=1, join="inner").dropna()
        out[name] = round(float(j.corr().iloc[0, 1]), 3) if len(j) > 250 else None
    return out


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 2 or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/lab_build.py fingerprint|run <build id>")
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    b = load_build(data, argv[1])
    if argv[0] == "fingerprint":
        print(json.dumps({"build": b["id"], "fingerprint": b["fingerprint"], "words": b["words"]}))
        return
    import cost_stress as CS  # noqa: F401
    import edge_stats as ES
    import laptop_batch19 as B19
    import run_guard as RG
    from overlay_test import tbill
    from abg.stocks.store import BarStore
    name = f"lab_{b['id']}"
    folder = data / "research" / "books"
    res_file = folder / f"{name}.json"
    if res_file.exists():
        sys.exit(f"{name} already ran; a rerun would be a new trial")
    RG.assert_not_run(name=name, spec_fingerprint=b["fingerprint"])
    before = RG.trials()
    reg = register(data, b, before)                                  # before any return is computed
    n_tr, bar = before + 1, bar_at(before + 1)
    cut = pd.Timestamp(HOLDOUT)
    store = BarStore.from_settings(s)
    kind, p = b["card"]["kind"], b["card"]["params"]
    syms = sorted(set(BD.SECTORS + BD.STYLES + BD.CAL_SYMBOLS))
    etf = pd.DataFrame({x: store.frame(x)["close"] for x in syms if store.last_day(x)}).sort_index()
    etf = etf[(etf.index < cut)]
    spy = etf["SPY"].dropna()
    inputs = [data / "research" / "dtb3.csv"]
    info = {}
    if kind in ("calendar", "etf_rotation"):
        idx = etf.index
        rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
        r = calendar(p, etf, rf) if kind == "calendar" else etf_rotation(p, etf, rf)
    else:
        import sec_events_batch22 as B22
        info["price_filter"] = B22.use_quoted(data)["price_filter"]
        clean = data / "research" / "wide_clean"
        C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
        C, V = C[C.index < cut], V[V.index < cut]
        inputs += [clean / "close.pkl", clean / "volume.pkl"]
        idx = C.index
        rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
        spy = spy.reindex(idx).ffill()
        if kind == "stock_momentum":
            r = stock_momentum(p, C, V, spy, rf)
        elif kind == "stock_reversal":
            r = stock_reversal(p, C, V, spy, rf)
        else:
            r, rep = event(p, data, C, V, spy, rf)
            info.update(rep)
    prov = RG.provenance(Path(__file__), [x for x in inputs if x.exists()], base=data)
    rf_all = tbill(data / "research" / "dtb3.csv").reindex(r.index).ffill().fillna(0.0) / 252
    spy_ret = spy.reindex(r.index).pct_change(fill_method=None)
    r = r[r.index >= pd.Timestamp(SCORE_FROM)].dropna()
    sc = B19.score(r, rf_all, spy_ret, None, bar)
    a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf_all), ES.sharpe_diff_t(r, spy_ret, rf_all), ES.deflated_sharpe(r, rf_all, n_tr, TRIAL_SD)
    eq = (1 + r).cumprod()
    yrs = len(r) / 252
    sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
               "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr"), "sharpe": sc.get("full_wf_sharpe"), "t": a.get("alpha_t"),
               "cagr": round(float(eq.iloc[-1] ** (1 / yrs) - 1), 4) if yrs > 0.5 else None, "max_dd": sc.get("full_max_dd"),
               "spy_recent_cagr": sc.get("spy_recent_cagr")})
    ch = sc["checks"]
    sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= DSR_MIN)
    base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
    rs = sc["recent_wf_sharpe"] or -9
    sc["v32_significant"] = sig
    sc["tier_v33"] = ("passes" if base and sig and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0
                      else "close to goal" if base and rs >= 0.8 else "below")
    res = {"batch": f"lab build {b['id']}", "lab_build": b["id"], "fingerprint": b["fingerprint"], "card": b["card"], "words": b["words"],
           "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(r.index[-1].date()), "registration": reg["hash"],
           "untested_engine": "The Lab's general engine is new (Dec 5 2026): read this result as untested until a research thread checks it by hand.",
           "results": {name: sc}, "info": info, "correlation": correlations(r, folder), "provenance": prov}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    r.rename("ret").to_csv(folder / f"{name}_{name}.csv", header=True)
    RG.record(name=name, script=Path(__file__), spec_fingerprint=b["fingerprint"], trials_added=1, where="server", provenance=prov,
              result_file=res_file, note=f"lab:{b['id']} Lab build: {b['words'][:120]}")
    bf = BD.build_file(data, b["id"])
    bf.write_text(json.dumps({**b, "status": "done", "result": name, "tier": sc["tier_v33"], "ran_at": reg["at"],
                              "summary": {k: sc.get(k) for k in ("recent_wf_sharpe", "full_wf_sharpe", "cagr", "max_dd", "alpha_t", "dsr", "pf_monthly_recent")}}, indent=1))
    print(json.dumps({"build": b["id"], "trials_after": n_tr, "ledger_t_bar": round(bar, 3), "tier": sc["tier_v33"],
                      "recent_wf_sharpe": sc.get("recent_wf_sharpe"), "full_wf_sharpe": sc.get("full_wf_sharpe"), "alpha_t": sc.get("alpha_t"),
                      "pf_monthly_recent": sc.get("pf_monthly_recent"), "max_dd": sc.get("full_max_dd")}))


def _mark_failed(err: str) -> None:
    """A build that stops after its registration line still used its trial: the build file says so."""
    try:
        if len(sys.argv) > 2 and sys.argv[1] == "run":
            from abg.config import Settings
            data = Path(Settings().data_dir).expanduser()
            bf = BD.build_file(data, sys.argv[2])
            if bf.exists():
                b = json.loads(bf.read_text())
                if b.get("status") != "done":
                    bf.write_text(json.dumps({**b, "status": "failed", "error": err[:400]}, indent=1))
    except Exception:  # noqa: BLE001
        pass


if __name__ == "__main__":
    try:
        main()
    except SystemExit as e:
        if e.code not in (0, None):
            _mark_failed(str(e.code))
        raise
    except Exception as e:  # noqa: BLE001
        _mark_failed(f"{type(e).__name__}: {e}")
        raise
