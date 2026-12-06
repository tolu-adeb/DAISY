"""Market mood engine, step 2: a daily history of how fearful or greedy each crowd is (plan doc, Dec 5 2026).

    cd ~/abg-next && .venv/bin/python scripts/market_mood.py fetch     # Cboe index files + CFTC positioning
    cd ~/abg-next && .venv/bin/python scripts/market_mood.py build     # writes <data>/research/mood/, prints a summary

DISPLAY ONLY AND UNTESTED. Nothing here changes a trade, a book or the ledger. No forward returns are computed:
whether the score predicts anything is a separate, registered test that needs Toluwani's yes.

Layers (each input is a z-score against its own past 252 sessions, data up to that close only, clipped to +/-3,
signed so that higher always means greedier; a layer is the mean of its inputs):
  fear      option traders: -VIX, -(VIX / VIX3M), -VVIX, -SKEW                     (Cboe files; VIX3M from the store)
  credit    bond buyers: log(HYG / IEF), log(LQD / IEF)                             (store)
  breadth   all stocks: share above the 200-day and 50-day average, (new 52-week highs - lows) / names
            (store; index members on the day where membership is known, else every stock with bars)
  appetite  risk taking across markets: log(IWM / SPY), log(XLY / XLP), log(SPY / GLD)   (store)
  crowd     futures speculators: E-mini S&P 500 non-commercial net long as a share of open interest (CFTC,
            weekly; a Tuesday report counts from the 6th calendar day after, the Monday after Friday's release.
            Delayed releases, e.g. during government shutdowns, are not modelled: possible look-ahead in those weeks)
  news      headline tone: the archive starts Apr 2026 (Alpaca backfill not run), so it is NOT in the history score

score = 100 * Phi(mean of the available layers), needing 3 or more layers: 0 = extreme fear, 50 = normal, 100 = extreme greed.
spread = standard deviation across layers (how much the crowds disagree); odd_one = the layer furthest from the mean.

Raw files and outputs go to <data>/research/mood/ (never the repo). Refuses the live data folder.
"""
from __future__ import annotations

import csv
import io
import json
import math
import sqlite3
import sys
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
UA = {"User-Agent": "Mozilla/5.0 (research)"}
CBOE = "https://cdn.cboe.com/api/global/us_indices/daily_prices/{}_History.csv"
CFTC = ("https://publicreporting.cftc.gov/resource/6dca-aqww.json?$select=report_date_as_yyyy_mm_dd,"
        "noncomm_positions_long_all,noncomm_positions_short_all,open_interest_all"
        "&$where=cftc_contract_market_code='13874A'&$order=report_date_as_yyyy_mm_dd&$limit=5000")
WIN, CLIP, START = 252, 3.0, "2004-01-01"
LAYERS = ["fear", "credit", "breadth", "appetite", "crowd"]
NOT_STOCKS = {"SPY", "QQQ", "IWM", "DIA", "EFA", "EEM", "XLB", "XLC", "XLE", "XLF", "XLI", "XLK", "XLP", "XLRE",
              "XLU", "XLV", "XLY", "IEF", "TLT", "SHY", "GLD", "BIL", "HYG", "LQD", "SH", "VIX", "VIX3M", "RSP"}


def data_dir() -> Path:
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    d = Path(Settings().data_dir).expanduser().resolve()
    if d.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({d}); run from ~/abg-next")
    return d


def get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return r.read()


def fetch(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for name in ("VIX", "VVIX", "SKEW"):
        b = get(CBOE.format(name))
        (out / f"{name}.csv").write_bytes(b)
        print(json.dumps({"fetched": name, "bytes": len(b)}))
    rows = json.loads(get(CFTC))
    with open(out / "cftc_es.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["report_date", "long", "short", "oi"])
        for r in rows:
            w.writerow([r["report_date_as_yyyy_mm_dd"][:10], r.get("noncomm_positions_long_all"),
                        r.get("noncomm_positions_short_all"), r.get("open_interest_all")])
    print(json.dumps({"fetched": "cftc_es", "rows": len(rows), "first": rows[0]["report_date_as_yyyy_mm_dd"][:10],
                      "last": rows[-1]["report_date_as_yyyy_mm_dd"][:10]}))


def cboe(raw: Path, name: str) -> pd.Series:
    df = pd.read_csv(raw / f"{name}.csv")
    df.columns = [c.strip().upper() for c in df.columns]
    col = "CLOSE" if "CLOSE" in df.columns else df.columns[-1]
    s = pd.Series(pd.to_numeric(df[col], errors="coerce").values, index=pd.to_datetime(df["DATE"], format="mixed"))
    return s.dropna().sort_index()


def z(s: pd.Series) -> pd.Series:
    m = s.rolling(WIN, min_periods=WIN // 2).mean()
    sd = s.rolling(WIN, min_periods=WIN // 2).std()
    return ((s - m) / sd.replace(0, np.nan)).clip(-CLIP, CLIP)


def breadth(store_path: Path, days: pd.DatetimeIndex) -> pd.DataFrame:
    db = sqlite3.connect(f"file:{store_path}?mode=ro", uri=True)
    q = ("SELECT symbol, day, close FROM bars WHERE day >= ? AND symbol NOT LIKE '%=%' AND symbol NOT LIKE '^%'")
    bars = pd.read_sql_query(q, db, params=(str((days[0] - pd.Timedelta(days=400)).date()),))
    bars = bars[~bars["symbol"].isin(NOT_STOCKS)]
    wide = bars.pivot(index="day", columns="symbol", values="close")
    wide.index = pd.to_datetime(wide.index)
    wide = wide.sort_index()
    memb = pd.read_sql_query("SELECT symbol, start, end FROM membership", db)
    elig = pd.DataFrame(True, index=wide.index, columns=wide.columns)
    if len(memb):
        elig[:] = False
        for r in memb.itertuples():
            if r.symbol in elig.columns:
                end = pd.Timestamp(r.end) if r.end else wide.index[-1]
                elig.loc[pd.Timestamp(r.start):end, r.symbol] = True
    ma200 = wide.rolling(200, min_periods=200).mean()
    ma50 = wide.rolling(50, min_periods=50).mean()
    hi = wide.rolling(252, min_periods=200).max()
    lo = wide.rolling(252, min_periods=200).min()
    ok = elig & ma200.notna()
    n = ok.sum(axis=1).replace(0, np.nan)
    out = pd.DataFrame({
        "above_200": ((wide > ma200) & ok).sum(axis=1) / n,
        "above_50": ((wide > ma50) & ok).sum(axis=1) / n,
        "hi_lo": (((wide >= hi) & ok).sum(axis=1) - ((wide <= lo) & ok).sum(axis=1)) / n,
        "names": n,
    })
    return out.reindex(days)


def build(data: Path) -> None:
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    from abg.stocks.store import BarStore
    raw = data / "research" / "mood" / "raw"
    store = BarStore.from_settings(Settings())
    px = {s: store.frame(s)["close"] for s in ["SPY", "VIX", "VIX3M", "HYG", "LQD", "IEF", "IWM", "XLY", "XLP", "GLD"]}
    days = px["SPY"].loc[START:].index
    a = lambda s: s.reindex(days).ffill(limit=3)                                      # noqa: E731
    vix = a(cboe(raw, "VIX")) if (raw / "VIX.csv").exists() else a(px["VIX"])
    inp = pd.DataFrame(index=days)
    inp["fear_vix"] = -z(vix)
    inp["fear_term"] = -z(vix / a(px["VIX3M"]))
    inp["fear_vvix"] = -z(a(cboe(raw, "VVIX")))
    inp["fear_skew"] = -z(a(cboe(raw, "SKEW")))
    inp["credit_hyg"] = z(np.log(a(px["HYG"]) / a(px["IEF"])))
    inp["credit_lqd"] = z(np.log(a(px["LQD"]) / a(px["IEF"])))
    br = breadth(store.path, days)
    inp["breadth_200"] = z(br["above_200"])
    inp["breadth_50"] = z(br["above_50"])
    inp["breadth_hilo"] = z(br["hi_lo"])
    inp["appetite_small"] = z(np.log(a(px["IWM"]) / a(px["SPY"])))
    inp["appetite_cyc"] = z(np.log(a(px["XLY"]) / a(px["XLP"])))
    inp["appetite_gold"] = z(np.log(a(px["SPY"]) / a(px["GLD"])))
    cf = pd.read_csv(raw / "cftc_es.csv", parse_dates=["report_date"]).dropna()
    cf["known"] = cf["report_date"] + pd.Timedelta(days=6)
    net = pd.Series(((cf["long"] - cf["short"]) / cf["oi"]).values, index=cf["known"]).sort_index()
    net = net[~net.index.duplicated(keep="last")]
    weekly_z = ((net - net.rolling(52, min_periods=26).mean()) / net.rolling(52, min_periods=26).std()).clip(-CLIP, CLIP)
    inp["crowd_cftc"] = weekly_z.reindex(days.union(weekly_z.index)).ffill(limit=10).reindex(days)
    lay = pd.DataFrame({L: inp[[c for c in inp.columns if c.startswith(L)]].mean(axis=1) for L in LAYERS})
    have = lay.notna().sum(axis=1)
    mean = lay.mean(axis=1).where(have >= 3)
    phi = mean.apply(lambda v: np.nan if pd.isna(v) else 100 * 0.5 * (1 + math.erf(v / math.sqrt(2))))
    spread = lay.std(axis=1).where(have >= 3)
    odd = lay.sub(mean, axis=0).abs().fillna(-1.0).idxmax(axis=1).where(have >= 3)
    res = lay.round(3)
    res.insert(0, "score", phi.round(1))
    res["spread"], res["odd_one"], res["layers"] = spread.round(3), odd, have
    res["breadth_names"] = br["names"]
    res["spy"] = px["SPY"].reindex(days).round(2)
    res = res[res["score"].notna()]
    out = data / "research" / "mood"
    res.to_csv(out / "mood.csv", index_label="day")
    inp.loc[res.index].round(3).to_csv(out / "mood_inputs.csv", index_label="day")
    last = res.iloc[-1]
    latest = {"as_of": str(res.index[-1].date()), "score": float(last["score"]), "spread": float(last["spread"]),
              "odd_one": last["odd_one"], "layers": {L: (None if pd.isna(last[L]) else float(last[L])) for L in LAYERS},
              "breadth_names": None if pd.isna(last["breadth_names"]) else int(last["breadth_names"]),
              "status": "untested: display only", "news": "not in the score (archive starts Apr 2026)"}
    mh = res.groupby(res.index.to_period("M")).tail(1)
    latest["history"] = [[str(d.date()), float(r["score"]), None if pd.isna(r["spy"]) else float(r["spy"])]
                         for d, r in mh.iterrows()]
    (out / "mood.json").write_text(json.dumps(latest))
    latest = {k: v for k, v in latest.items() if k != "history"}
    print(json.dumps({"rows": len(res), "first": str(res.index[0].date()), "last": latest["as_of"],
                      "membership_used": bool(len(pd.read_sql_query("SELECT 1 FROM membership LIMIT 1",
                                                                     sqlite3.connect(f"file:{store.path}?mode=ro", uri=True))))}))
    print(json.dumps({"latest": latest}))
    print(json.dumps({"layer_corr": lay.corr().round(2).to_dict()}))
    print(json.dumps({"inputs_first_day": {c: (str(inp[c].first_valid_index().date()) if inp[c].notna().any() else None)
                                           for c in inp.columns}}))
    m = res.groupby(res.index.to_period("M")).tail(1)
    print("MONTHLY day,score," + ",".join(LAYERS) + ",spread,spy")
    for d, r in m.iterrows():
        vals = [f"{r[L]:.2f}" if pd.notna(r[L]) else "" for L in LAYERS]
        print(f"{d.date()},{r['score']:.1f}," + ",".join(vals) + f",{r['spread']:.2f},{r['spy']:.2f}")


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] not in ("fetch", "build"):
        sys.exit("usage: python scripts/market_mood.py fetch | build")
    data = data_dir()
    if sys.argv[1] == "fetch":
        fetch(data / "research" / "mood" / "raw")
    else:
        build(data)


if __name__ == "__main__":
    main()
