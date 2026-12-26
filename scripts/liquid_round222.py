"""Shared parts of the Dec 24 2026 second round, batches 222-240 (Toluwani, Dec 23 10:12 PM ET: "try 10 more batches
searching for new insights, trends that not many notice that still hold up, and this large cheap to trade stocks as well as
stocks and etfs across the market"). Each batch has its own thin script (scripts/<family>_batch2NN.py) that calls main();
this module holds every rule, fixed before any result.

Round rules (round212.py's, plus):
- LIQUID UNIVERSE: at each month end, the 500 pool names with the largest 20-session median dollar volume and a close of at
  least $5. Batch 214 (top 1,000) had a median real half-spread of 2 bps a side, against 14-72 bps for the small-name books.
  Graded at real per-event spreads (round212.with_costs), 5% borrow on shorts, drop limit -35%, correlation with the hungry
  union reported, SPY hedged, decided on the close of the session after the signal date (the live-entry rule).
- ETF books (236, 238) use only the batch 3 ETF set (SPY, TLT, GLD, 9 sectors, 18 country funds; LQD and IEF are not in
  data): weight decided on close t, traded on close t+1, earning from t+2. Real cost a side: SPY 5 bps, country funds
  13 bps (the Dec 23 day-ETF quote check found fills ~9 bps worse than logged on smaller ETFs; these err high); flat:
  batch 3's rates (SPY 0.75, country 8).
- Long-short books are GRADED at the 5% borrow rule like every short. Large names mostly borrow far cheaper (IBKR median
  0.42% a year on Dec 23), so each one also reports, as a reference and not the grade: its break-even borrow fee, today's
  mean and median fee of its short-leg names, and its 2020-on Sharpe with the short leg charged today's median fee.
- 13 trials, ledger 616 -> 629, counted in queue order. Labels: "published" where a paper found it; none is our discovery.
Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import round212 as R  # noqa: E402
import run_guard as RG  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
ROUND = {"round": "dec24b-2026", "top_dv": 500, "dv_window": 20, "min_price": 5.0, "n_side": 50, "ledger_start": 616,
         "etf_cost_side": {"real": {"SPY": 0.0005, "country": 0.0013}, "flat": {"SPY": 0.000075, "country": 0.0008}}}
LONG = {"hold": 21, "per_event": 0.02, "cap": 1.0, "side": 1}
SHORT = {"hold": 21, "per_event": 0.02, "cap": 1.0, "side": -1}
LEG_L = {"hold": 21, "per_event": 0.01, "cap": 0.5, "side": 1}
LEG_S = {"hold": 21, "per_event": 0.01, "cap": 0.5, "side": -1}

# batch -> family, label, books (book -> "long" | "short" | "ls" | "etf"), and the expectation written first
BATCHES = {
    "batch222": {"family": "same-calendar-month seasonality", "label": "published (Heston and Sadka 2008)",
                 "books": {"season_long": "long", "season_ls": "ls"},
                 "rule": "rank by the stock's mean return in the coming calendar month over up to 10 past years (3 needed)",
                 "expect": "Sharpe 0.2-0.7; corr with union near 0"},
    "batch224": {"family": "frog-in-the-pan momentum", "label": "published (Da, Gurun and Warachka 2014)",
                 "books": {"frog_long": "long"},
                 "rule": "of the top fifth by 12-1 month return, the 50 whose gains came most smoothly (information discreteness)",
                 "expect": "Sharpe 0.2-0.6; corr with union -0.2 to 0"},
    "batch226": {"family": "overnight-vs-daytime tug of war", "label": "published (Akbas, Boehmer, Jiang and Koch 2022)",
                 "books": {"tugwar_long": "long"},
                 "rule": "share of the past 21 sessions with an up overnight gap then a down day, minus its own prior-year share: the 50 highest",
                 "expect": "Sharpe 0-0.5; the least-known signal of the round, so the widest guess"},
    "batch228": {"family": "lottery (MAX) stocks among large caps", "label": "published (Bali, Cakici and Whitelaw 2011)",
                 "books": {"max_ls": "ls", "max_high_short": "short"},
                 "rule": "rank by the largest one-day return of the past 21 sessions: long the 50 lowest, short the 50 highest",
                 "expect": "Sharpe 0-0.5; short leg corr with union +0.1 to +0.3"},
    "batch230": {"family": "52-week-high closeness", "label": "published (George and Hwang 2004)",
                 "books": {"near_high_long": "long"},
                 "rule": "the 50 names whose close is nearest their 252-session high",
                 "expect": "Sharpe 0.1-0.5"},
    "batch232": {"family": "within-industry laggards", "label": "published (Hameed and Mian 2015, industry-relative reversal)",
                 "books": {"ind_laggard_long": "long"},
                 "rule": "in SIC-2 industries with 6+ universe names whose peers rose over 21 sessions, the 50 furthest behind their peers",
                 "expect": "Sharpe 0.2-0.6"},
    "batch234": {"family": "residual momentum", "label": "published (Blitz, Huij and Martens 2011)",
                 "books": {"resid_mom_long": "long", "resid_mom_ls": "ls"},
                 "rule": "12-1 month sum of returns net of SPY beta (252-session beta), divided by their volatility",
                 "expect": "Sharpe 0.2-0.7 (ls), lower long"},
    "batch236": {"family": "the US market leads other countries (ETF)", "label": "published (Rapach, Strauss and Zhou 2013), our rule",
                 "books": {"us_lead_countries": "etf"},
                 "rule": "when SPY beat the equal-weight basket of 18 country funds over the past 21 sessions, long the basket and short SPY; else T-bills",
                 "expect": "Sharpe -0.2 to 0.4; corr with union near 0"},
    "batch238": {"family": "cyclical vs defensive sectors lead the market (ETF)", "label": "published idea (industries lead the market, Hong, Torous and Valkanov 2007), our rule",
                 "books": {"cyc_def_spy": "etf"},
                 "rule": "hold SPY when XLY, XLK, XLI (mean) beat XLU, XLP (mean) over the past 20 sessions, else T-bills",
                 "expect": "Sharpe 0.4-0.8"},
    "batch240": {"family": "quarter-end losers rebound (window dressing)", "label": "published (Lakonishok et al. 1991; Ng and Wang 2004)",
                 "books": {"qend_loser_long": "long"},
                 "rule": "on the third-last session of each quarter, the 50 worst 63-session performers; held 8 sessions",
                 "expect": "Sharpe 0-0.5 (4 entries a year)"},
}


def ledger_before(name: str) -> int:
    n = ROUND["ledger_start"]
    for k, b in BATCHES.items():
        if k == name:
            return n
        n += len(b["books"])
    raise KeyError(name)


def spec(name: str) -> dict:
    b = BATCHES[name]
    return {"batch": name, **b, "round2": ROUND, "rules": {"long": LONG, "short": SHORT, "leg_l": LEG_L, "leg_s": LEG_S},
            "ledger": {"before": ledger_before(name), "this_batch": len(b["books"])}}


def fingerprint(name: str) -> str:
    return hashlib.sha256(json.dumps({**spec(name), "round": R.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered(name: str) -> str | None:
    m = re.search(rf"Batch {name[5:]} fingerprint: `([0-9a-f]{{16}})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


# ---------- universe and pickers ----------
def month_ends(idx: pd.DatetimeIndex) -> pd.DatetimeIndex:
    s = idx.to_series()
    return idx[s.dt.to_period("M").ne(s.shift(-1).dt.to_period("M")).to_numpy()]


def universe(C: pd.DataFrame, V: pd.DataFrame, dates, top: int | None = None) -> dict:
    """date -> the top (default top_dv) names by 20-session median dollar volume with close >= min_price."""
    dv = (C * V).rolling(ROUND["dv_window"], min_periods=ROUND["dv_window"]).median()
    Q, out = R.B22.quoted_frame(C), {}
    for d in dates:
        v = dv.loc[d].where(Q.loc[d] >= ROUND["min_price"]).dropna()
        out[d] = v.nlargest(top or ROUND["top_dv"]).index
    return out


def pick(score: pd.DataFrame, uni: dict, top: bool, need: int | None = None) -> pd.DataFrame:
    """Events (symbol, date): each date's n_side highest (top) or lowest scores among that date's universe; a date with
    fewer than ``need`` scored names (default 2 x n_side) is skipped."""
    n = ROUND["n_side"]
    need = 2 * n if need is None else need
    rows = []
    for d, names in uni.items():
        if d not in score.index:
            continue
        s = score.loc[d].reindex(names).dropna()
        if len(s) < need:
            continue
        rows += [(x, d) for x in (s.nlargest(n) if top else s.nsmallest(n)).index]
    return pd.DataFrame(rows, columns=["symbol", "date"]).sort_values("date").reset_index(drop=True)


# ---------- signals: each returns a (date x symbol) score, higher = long ----------
def sig_season(C: pd.DataFrame, me: pd.DatetimeIndex) -> pd.DataFrame:
    M = C.reindex(me).pct_change(fill_method=None)
    out = {}
    for i, d in enumerate(me):
        tgt = d.month % 12 + 1
        past = M.iloc[:i + 1]
        past = past[past.index.month == tgt].tail(10)
        out[d] = past.mean().where(past.notna().sum() >= 3)
    return pd.DataFrame(out).T


def mom_12_1(C: pd.DataFrame) -> pd.DataFrame:
    return C.shift(21) / C.shift(252) - 1


def sig_frog(C: pd.DataFrame, me: pd.DatetimeIndex, uni: dict) -> pd.DataFrame:
    r = C.pct_change(fill_method=None)
    up = (r > 0).astype(float).where(r.notna()).rolling(231, min_periods=200).mean().shift(21)
    dn = (r < 0).astype(float).where(r.notna()).rolling(231, min_periods=200).mean().shift(21)
    mom = mom_12_1(C)
    out = {}
    for d in me:
        if d not in uni:
            continue
        m = mom.loc[d].reindex(uni[d]).dropna()
        win = m[m >= m.quantile(0.8)].index if len(m) else []
        idisc = np.sign(m.reindex(win)) * (dn.loc[d].reindex(win) - up.loc[d].reindex(win))
        out[d] = (-idisc).reindex(C.columns)                       # smooth (low discreteness) = high score
    return pd.DataFrame(out).T


def sig_max(C: pd.DataFrame) -> pd.DataFrame:
    return -C.pct_change(fill_method=None).rolling(21, min_periods=15).max()   # low MAX = high score


def sig_near_high(C: pd.DataFrame) -> pd.DataFrame:
    return C / C.rolling(252, min_periods=200).max()


def sig_ind_laggard(C: pd.DataFrame, me: pd.DatetimeIndex, uni: dict, sic: dict) -> pd.DataFrame:
    r21 = C / C.shift(21) - 1
    g = {s: str((sic.get(s) or {}).get("sic") or "")[:2] for s in C.columns}
    out = {}
    for d in me:
        if d not in uni:
            continue
        x = pd.DataFrame({"r": r21.loc[d].reindex(uni[d])}).dropna()
        x["g"] = [g.get(s, "") for s in x.index]
        x = x.loc[np.array([len(v) == 2 for v in x["g"]], dtype=bool)]
        if x.empty:                                                 # no 21-session history yet, or no SIC codes: no scores
            out[d] = pd.Series(np.nan, index=C.columns)
            continue
        gs, gn = x.groupby("g")["r"].transform("sum"), x.groupby("g")["r"].transform("count")
        peer = (gs - x["r"]) / (gn - 1).where(gn >= 6)
        out[d] = (peer - x["r"]).where(peer > 0).reindex(C.columns)
    return pd.DataFrame(out).T


def sig_resid_mom(C: pd.DataFrame, spy: pd.Series) -> pd.DataFrame:
    r = C.pct_change(fill_method=None)
    s = spy.reindex(C.index).pct_change(fill_method=None)
    w = 252
    ms, mr = s.rolling(w, min_periods=200).mean(), r.rolling(w, min_periods=200).mean()
    cov = r.mul(s, axis=0).rolling(w, min_periods=200).mean().sub(mr.mul(ms, axis=0))
    beta = cov.div(s.rolling(w, min_periods=200).var(ddof=0), axis=0)
    e = r.sub(beta.shift(1).mul(s, axis=0))
    tot = e.rolling(231, min_periods=200).sum().shift(21)
    sd = e.rolling(231, min_periods=200).std().shift(21)
    return tot / sd


def sig_tugwar(O: dict, idx: pd.DatetimeIndex) -> pd.DataFrame:
    """Abnormal frequency of negative daytime reversals: sessions that open above the prior close and then close below
    the open (raw prices; a gap over 40% is a split or data fault and is not counted)."""
    op, cl = O["open"].reindex(idx), O["close"].reindex(idx)
    on, day = op / cl.shift(1) - 1, cl / op - 1
    ok = on.notna() & day.notna() & (on.abs() <= 0.4)
    nr = ((on > 0) & (day < 0)).astype(float).where(ok)
    return nr.rolling(21, min_periods=15).mean() - nr.rolling(252, min_periods=200).mean().shift(21)


def qend_dates(idx: pd.DatetimeIndex) -> list:
    s = idx.to_series()
    q = s.dt.to_period("Q")
    out = []
    for _, g in s.groupby(q):
        if len(g) >= 40 and g.index[-1] != idx[-1]:
            out.append(g.index[-3])
    return out


# ---------- ETF timing books ----------
COUNTRIES = ["EWJ", "EWG", "EWU", "EWC", "EWA", "EWZ", "EWH", "EWS", "EWT", "EWY", "EWW", "EWP", "EWI", "EWQ", "EWL", "EWN", "EWD", "EZA"]


def timing(w: pd.Series, excess: pd.Series, rf: pd.Series, cost_turn: float) -> pd.Series:
    """w decided on close t, traded on close t+1, earns ``excess`` from t+2; cost_turn on every unit of weight change."""
    held = w.shift(2).fillna(0.0)
    turn = held.diff().abs().fillna(held.abs())
    return rf + held * excess.fillna(0.0) - turn * cost_turn


def cyc_def_weight(E: pd.DataFrame) -> pd.Series:
    """Batch 238's rule: 1 when XLY, XLK, XLI (mean 20-session return) beat XLU, XLP, else 0. Also used by the paper tracker."""
    m = lambda cols: (E[cols] / E[cols].shift(20) - 1).mean(axis=1)
    x = m(["XLY", "XLK", "XLI"]) - m(["XLU", "XLP"])
    return (x > 0).astype(float).where(x.notna(), 0.0)


def etf_book(book: str, E: pd.DataFrame, rf: pd.Series) -> tuple[pd.Series, pd.Series, list] | None:
    """(weight, excess return while on, cost keys of the legs traded); None when an ETF of the rule is not in data."""
    need = {"us_lead_countries": ["SPY"] + COUNTRIES, "cyc_def_spy": ["SPY", "XLY", "XLK", "XLI", "XLU", "XLP"]}[book]
    if any(c not in E.columns or E[c].notna().sum() < 1000 for c in need):
        return None
    rs = E["SPY"].pct_change(fill_method=None)
    if book == "us_lead_countries":
        rb = E[COUNTRIES].pct_change(fill_method=None).mean(axis=1)
        x = (E["SPY"] / E["SPY"].shift(21) - 1) - (E[COUNTRIES] / E[COUNTRIES].shift(21) - 1).mean(axis=1)
        return (x > 0).astype(float).where(x.notna(), 0.0), rb - rs, ["country", "SPY"]
    return cyc_def_weight(E), rs - rf, ["SPY"]


# ---------- build per batch ----------
def build(name: str, ctx: dict):
    C, V, idx = ctx["C"], ctx["V"], ctx["idx"]
    end = pd.Timestamp(R.S26.SAMPLE_END)
    me = month_ends(idx)
    me = me[me <= end]
    qd = [d for d in qend_dates(idx) if d <= end] if name == "batch240" else []
    uni = universe(C, V, list(me) + qd)
    n = ROUND["n_side"]
    state = {"universe_names_ever": len(set().union(*[set(v) for v in uni.values()])), "month_ends": len(me)}
    um = {d: uni[d] for d in me}
    top = bot = None                                       # top: highest score (long side); bot: lowest (short side)
    if name == "batch222":
        sc = sig_season(C, me)
        top, bot = pick(sc, um, True), pick(sc, um, False)
    elif name == "batch224":
        top = pick(sig_frog(C, me, um), um, True, need=n)  # scored only among the winner fifth (~100 names)
    elif name == "batch226":
        top = pick(sig_tugwar(ctx["O"], idx), um, True)
    elif name == "batch228":
        sc = sig_max(C)
        top, bot = pick(sc, um, True), pick(sc, um, False)
    elif name == "batch230":
        top = pick(sig_near_high(C), um, True)
    elif name == "batch232":
        top = pick(sig_ind_laggard(C, me, um, ctx["sic"]), um, True, need=n)
    elif name == "batch234":
        sc = sig_resid_mom(C, ctx["spy"])
        top, bot = pick(sc, um, True), pick(sc, um, False)
    elif name == "batch240":
        r63 = C / C.shift(63) - 1
        top = pick(-r63.loc[qd], {d: uni[d] for d in qd}, True)     # the 50 worst 63-session performers, bought
    sets, rules, extra = {}, {}, {}
    LEGS.clear()
    for book, kind in BATCHES[name]["books"].items():
        if kind == "long":
            sets[book], rules[book] = top, ({**LONG, "hold": 8} if name == "batch240" else LONG)
        elif kind == "short":
            sets[book], rules[book] = bot, SHORT
        elif kind == "ls":
            extra[book] = _ls(top, bot, ctx, book)
    state["long_side_events"] = int(len(top))
    if bot is not None:
        state["short_side_events"] = int(len(bot))
    return sets, rules, extra, state


LEGS: dict = {}                                            # long-short book -> (long leg books, short leg books, short events)


def _ls(top: pd.DataFrame, bot: pd.DataFrame, ctx: dict, book: str, leg_l: dict = LEG_L, leg_s: dict = LEG_S):
    def f(built):
        bl, bs = R.books(top, leg_l, ctx), R.books(bot, leg_s, ctx)
        LEGS[book] = (bl, bs, bot)
        rf = ctx["rf"]
        return (R.combine([bl["real"][0], bs["real"][0]], rf), R.combine([bl["flat"][0], bs["flat"][0]], rf),
                R.combine([bl["zero"][0], bs["zero"][0]], rf), min(len(top), len(bot)) < R.COMMON["min_events"])
    return f


def ls_fee_reference(ctx: dict) -> dict:
    """For each long-short book built: break-even borrow fee, today's fees of the short leg's names, and the 2020-on Sharpe
    with the short leg at today's median fee (a book's return is linear in the fee, so it is read off the 0% and 100% books)."""
    import laptop_batch19 as B19
    rf, out = ctx["rf"], {}
    for book, (bl, bs, bot) in LEGS.items():
        r0, r100 = R.combine([bl["real"][0], bs["fee0"][0]], rf), R.combine([bl["real"][0], bs["fee100"][0]], rf)
        rc = {"break_even_fee": R.break_even_fee(r0, r100, rf), **R.fee_today(bot, ctx["data"])}
        fm, fmed = rc.get("fee_mean_pct"), rc.get("fee_median_pct")
        rc["holds_at_todays_fees"] = None if fm is None or rc["break_even_fee"] is None else bool(rc["break_even_fee"] * 100 > fm)
        if fmed is not None:
            r = r0 + (fmed / 100) * (r100 - r0)
            x = (r - rf.reindex(r.index))[r.index >= pd.Timestamp(B19.SPEC["recent_from"])].dropna()
            rc["sharpe_recent_at_median_fee_reference"] = round(float(x.mean() / x.std() * np.sqrt(252)), 3) if x.std() > 0 else None
        out[book] = rc
    return out


def grade_etf(name: str, ctx: dict, n_tr: int) -> tuple[dict, dict]:
    E = pd.read_pickle(ctx["data"] / "research" / R.S26.ETF / "alp_close.pkl").sort_index().reindex(ctx["idx"]).ffill()
    union = R.union_book(ctx)
    res = {"results": {}, "info": {}, "flat_cost": {}, "real_cost": {}}
    state, series = {}, {}
    rf = ctx["rf"]
    for book in BATCHES[name]["books"]:
        got = etf_book(book, E, rf)
        if got is None:
            res["results"][book] = {"tier_v33": "not in data", "why": "an ETF of the rule is missing", "recent_wf_sharpe": None}
            continue
        w, ex, legs = got
        cost = {k: sum(ROUND["etf_cost_side"][k][x] for x in legs) for k in ("real", "flat")}
        real, flat, zero = timing(w, ex, rf, cost["real"]), timing(w, ex, rf, cost["flat"]), timing(w, ex, rf, 0.0)
        thin = int((w > 0).sum()) < R.COMMON["min_events"]
        res["results"][book] = R.score(real, ctx, n_tr, True, thin, zero, union)
        fl = R.score(flat, ctx, n_tr, True, thin, None, None)
        res["flat_cost"][book] = {x: fl.get(x) for x in ("recent_wf_sharpe", "recent_cagr", "tier_v33")}
        res["real_cost"][book] = {"cost_bps_per_unit_turn": round(cost["real"] * 1e4, 2)}
        res["info"][book] = {"sessions_on": int((w > 0).sum()), "switches": int(w.diff().abs().sum()), "share_on": round(float(w.mean()), 3)}
        series[book] = real
    res["reference_union"] = R.score(union, ctx, n_tr, False, False, None, None).get("recent_wf_sharpe")
    res["series"] = series
    return res, state


def main(name: str, argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "fetch", "run", "selftest"):
        sys.exit("usage: fingerprint | fetch | run | selftest")
    if argv[0] == "selftest":
        R.selftest()
        selftest()
        return
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": name, "fingerprint": fingerprint(name), "registered": registered(name), "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if argv[0] == "fetch":
        print(json.dumps({"fetch": R.fetch_ohlc(s, data)}, default=str))
        return
    sp = spec(name)
    folder = R.guard(name, fingerprint(name), registered(name), sp["ledger"]["before"], data)
    ctx = R.load(s, data)
    n_tr = sp["ledger"]["before"] + sp["ledger"]["this_batch"]
    if set(BATCHES[name]["books"].values()) == {"etf"}:
        res, state = grade_etf(name, ctx, n_tr)
        src = [data / "research" / R.S26.ETF / "alp_close.pkl"]
    else:
        sets, rules, extra, state = build(name, ctx)
        res = R.grade_all(name, sets, rules, ctx, n_tr, extra)
        res["real_cost"].update(ls_fee_reference(ctx))
        src = [data / R.COMMON["ohlc"]["store"]]
    res["folder"] = folder
    prov = RG.provenance(Path(sys.argv[0]).resolve(), src, base=data)
    note = f"docs/29 {name}: {BATCHES[name]['family']} ({BATCHES[name]['label']}; Dec 24 second round, liquid names, real costs)"
    R.finish(name, Path(sys.argv[0]).resolve(), fingerprint(name), sp["ledger"]["this_batch"], sp, res, state, prov, note)


def selftest() -> None:
    idx = pd.bdate_range("2016-01-01", periods=1400)
    n = 700
    rng = np.random.default_rng(5)
    cols = [f"S{i}" for i in range(n)]
    C = pd.DataFrame(np.exp(rng.normal(0.0003, 0.015, (1400, n)).cumsum(0)) * 50, idx, cols)
    V = pd.DataFrame(rng.lognormal(13, 0.3, (1400, n)), idx, cols)
    V.iloc[:, :100] *= 50                                            # S0-S99 are the most traded
    me = month_ends(idx)
    uni = universe(C, V, me[12:])
    d = me[20]
    assert len(uni[d]) == 500 and set(cols[:100]) <= set(uni[d])
    # seasonality: S5 rises every March, so it ranks top at each February end once 3 Marches exist
    C2 = C.copy()
    mar = C2.index.month == 3
    C2.loc[mar, "S5"] = C2.loc[mar, "S5"] * np.linspace(1.0, 1.2, mar.sum())   # crude March drift
    ss = sig_season(C2, me)
    febs = [x for x in me if x.month == 2 and x.year >= 2020]
    assert febs and all(ss.loc[f].rank(ascending=False)["S5"] <= 25 for f in febs), ss.loc[febs, "S5"]
    # MAX: a 30% one-day jump makes the lowest score
    C3 = C.copy()
    k = C3.index.get_loc(me[30])
    C3.iloc[k - 3:, 7] *= 1.3
    mx = sig_max(C3)
    assert mx.loc[me[30]].idxmin() == "S7"
    # near-high: a name making a new high scores 1
    assert abs(sig_near_high(C).max().max() - 1.0) < 1e-9
    # industry laggard: 10 peers up, one down -> it is picked
    sic = {c: {"sic": "3711" if i < 11 else "9999"} for i, c in enumerate(cols)}
    C4 = C.copy()
    k = C4.index.get_loc(me[30])
    C4.iloc[k - 20:k + 1, :10] = C4.iloc[k - 21, :10].to_numpy() * np.linspace(1.0, 1.2, 21)[:, None]
    C4.iloc[k - 20:k + 1, 10] = C4.iloc[k - 21, 10] * np.linspace(1.0, 0.9, 21)
    il = sig_ind_laggard(C4, me[[0, 30]], {me[0]: pd.Index(cols[:500]), me[30]: pd.Index(cols[:500])}, sic)
    assert il.loc[me[30]].idxmax() == "S10" and il.loc[me[0]].isna().all()     # the first month end has no history: no scores, no crash
    # residual momentum: finite and ranks a name with steady idiosyncratic drift high
    spy = pd.Series(np.exp(rng.normal(0.0003, 0.01, 1400).cumsum()) * 300, idx)
    C5 = C.copy()
    C5["S3"] = 50 * np.exp(np.cumsum(np.full(1400, 0.002) + rng.normal(0, 0.005, 1400)))
    rm = sig_resid_mom(C5, spy)
    assert rm.loc[me[40]].rank(ascending=False)["S3"] <= 5
    # tug of war: S2 gaps up and closes down every session of the last month only -> the highest abnormal share
    op = C.shift(1) * (1 + rng.normal(0, 0.003, C.shape))
    k = C.index.get_loc(me[40])
    C7 = C.copy()
    for j in range(k - 20, k + 1):                                   # each session: open 1% above the prior close, close below the open
        op.iloc[j, 2] = C7.iloc[j - 1, 2] * 1.01
        C7.iloc[j, 2] = op.iloc[j, 2] * 0.995
    tw = sig_tugwar({"open": op, "close": C7}, idx)
    assert tw.loc[me[40]].idxmax() == "S2", tw.loc[me[40]].nlargest(3)
    # quarter-end dates: the third-last session of each full quarter
    q = qend_dates(idx)
    assert q[0] == idx[idx.to_series().dt.to_period("Q") == idx[0].to_period("Q")][-3]
    # timing: decided on t, earns from t+2, pays the cost on the change
    w = pd.Series(0.0, idx[:6])
    w.iloc[1] = 1.0
    a = pd.Series([100, 100, 100, 110, 110, 110], idx[:6], dtype=float).pct_change()
    t = timing(w, a, pd.Series(0.0, idx[:6]), 0.001)
    assert abs(t.iloc[3] - (0.10 - 0.001)) < 1e-12 and t.iloc[2] == 0.0
    # ETF rules: US ahead of the country basket switches the pair on; a missing ETF reads None
    E = pd.DataFrame(100.0, idx[:60], ["SPY"] + COUNTRIES + ["XLY", "XLK", "XLI", "XLU", "XLP"])
    E.loc[idx[30]:, "SPY"] = 110.0
    assert etf_book("us_lead_countries", E, pd.Series(0.0, idx[:60])) is None           # under 1,000 sessions = not in data
    Eb = E.reindex(idx, method="ffill")
    w, ex, legs = etf_book("us_lead_countries", Eb, pd.Series(0.0, idx))
    assert w.loc[idx[30]] == 1.0 and w.loc[idx[29]] == 0.0 and w.loc[idx[52]] == 0.0 and legs == ["country", "SPY"]
    assert abs(float(ex.loc[idx[30]]) + 0.10) < 1e-9                                    # short SPY on its +10% day
    # every batch has a unique ledger slot, in order
    assert [ledger_before(k) for k in BATCHES] == sorted({ledger_before(k) for k in BATCHES})
    assert ledger_before("batch240") + len(BATCHES["batch240"]["books"]) == 629
    print("selftest ok")
