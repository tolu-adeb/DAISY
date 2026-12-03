"""Run the scaffold end to end on the test site: the day family on sample bars, the 12-1 momentum book from the
pitch table, a mix of the two, the tester, one layered report and the paper tracker.

  cd ~/abg-next && .venv/bin/python -m abg.research_bot.run sample      # refuses the live data directory

The day family runs on SYNTHETIC sample bars until intraday history is backfilled (docs/28, build order), and
its report says so on every layer. Nothing posts, trades or touches the live pitch book.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import report as RP
from . import tester as T
from .costs import CostModel
from .families.orb import ORB
from .families.rulebook import rulebook_signals
from .mix import combine
from .paper import fill_all
from .tracker import Tracker

SAMPLE_NOTE = ("synthetic sample bars, not market data: a scaffold check that the pipeline runs end to end. "
               "Real minute history comes next (docs/28).")
SWING_BOOK = "xs_momentum"


def synthetic_minute(n_days: int = 160, syms: int = 3, edge: bool = True, seed: int = 0, drift: float = 0.0006,
                     start: str = "2025-01-02") -> dict:
    """5-minute bars for `syms` made-up names. With `edge`, bars after an opening-range breakout drift up: a known,
    planted edge the tester must find. Without it the bars are a random walk the tester must reject."""
    rng = np.random.default_rng(seed)
    days = pd.bdate_range(start, periods=n_days)
    times = pd.timedelta_range("09:30:00", periods=78, freq="5min")
    out = {}
    for k in range(syms):
        rows, px = [], 50.0 + 25 * k
        for d in days:
            px *= float(np.exp(rng.normal(0, 0.01)))
            hi, broke = -1.0, False
            for j, t in enumerate(times):
                mu = drift if (edge and broke) else 0.0
                o = px
                c = o * float(np.exp(rng.normal(mu, 0.003)))
                h = max(o, c) * float(np.exp(abs(rng.normal(0, 0.0015))))
                lo = min(o, c) * float(np.exp(-abs(rng.normal(0, 0.0015))))
                rows.append((d + t, o, h, lo, c, float(rng.integers(20_000, 60_000))))
                px = c
                if j < 6:
                    hi = max(hi, h)
                elif c > hi:
                    broke = True
        out[f"SYN{k + 1}"] = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"]).set_index("ts")
    return out


def _store_fills(tr: Tracker, kind: str, oid: str, ver: int, sigs, fills) -> int:
    n = 0
    for s, f in zip(sigs, fills):
        sid = tr.add_signal(kind, oid, ver, s)
        if sid:
            tr.record_fill(sid, f)
            n += 1
    return n


def sample(data_dir: Path, store=None, desk_db=None, draws: int = 60, shuffles: int = 15) -> dict:
    t0 = time.time()
    out_dir = data_dir / "research_bot"
    (out_dir / "reports").mkdir(parents=True, exist_ok=True)
    tr = Tracker.for_data_dir(data_dir)
    cost = CostModel()

    # day family: tester, card, paper tracker
    bars = synthetic_minute()
    res = T.test(ORB, bars, cost, draws=draws, shuffles=shuffles)
    card = RP.card(ORB, res, sample=SAMPLE_NOTE)
    params = res["walk_forward"][-1]["params"] if res["walk_forward"] else {}
    v_orb = tr.define_strategy("orb_sample", ORB.name + " [synthetic sample]", "day", "long", "orb", params,
                                 ORB.rule_words)
    sigs = ORB.run(bars, params)
    orb_fills = fill_all(sigs, bars, cost)
    n_orb = _store_fills(tr, "strategy", "orb_sample", v_orb, sigs, orb_fills)
    (out_dir / "reports" / "orb_sample.json").write_text(json.dumps({**card, "strategy": "orb_sample", "version": v_orb},
                                                                  default=str))

    # swing: the 12-1 momentum book from the pitch table, priced on stored daily bars
    mom = {"available": False, "why": "not in data: no pitch table or bar store"}
    mom_fills: list[dict] = []
    v_mom = tr.define_strategy("xs_momentum", "12-1 momentum (rule book)", "swing", "long", "rulebook",
                               {"book": SWING_BOOK}, "DAISY's cross-sectional 12-1 momentum book, as written in "
                               "configs/stocks.yaml; signals come from the desk's pitch table.")
    if desk_db is not None and store is not None:
        rows = desk_db.q("SELECT id, symbol, book, as_of, data FROM pitch WHERE book=?", (SWING_BOOK,))
        msigs = rulebook_signals([dict(r) for r in rows], SWING_BOOK)
        daily = {s.symbol: store.frame(s.symbol) for s in msigs}
        mom_fills = fill_all(msigs, daily, CostModel(latency_bars=1))
        n_mom = _store_fills(tr, "strategy", "xs_momentum", v_mom, msigs, mom_fills)
        mom = {"available": True, "signals": len(msigs), "stored": n_mom,
               "closed": sum(1 for f in mom_fills if f["status"] == "closed")}

    # a mix: equal risk, at most three open, first signal wins a name
    rules = {"weights": {"orb": 1.0, "xs_momentum": 1.0}, "max_positions": 3, "conflict": "first"}
    v_mix = tr.define_mix("orb_plus_mom_sample", "Opening-range breakout + 12-1 momentum [synthetic day leg]",
                          [{"strategy": "orb_sample", "version": v_orb, "weight": 1.0},
                           {"strategy": "xs_momentum", "version": v_mom, "weight": 1.0}], rules)
    mx = combine({"orb": orb_fills, "xs_momentum": mom_fills}, rules["weights"], rules["max_positions"])
    from .paper import Signal
    n_mix = 0
    for f in mx["accepted"]:
        s = Signal(pd.Timestamp(f["ts"]), f["symbol"], f["side"], f["ideal"]["entry"] if f.get("ideal") else
                   f["realistic"]["entry"], reason=f"from {f['member']}", meta={"member": f["member"]})
        sid = tr.add_signal("mix", "orb_plus_mom_sample", v_mix, s)
        if sid:
            tr.record_fill(sid, f)
            n_mix += 1
    summary = {"orb": {"version": v_orb, "verdict": card["1_verdict"], "stored": n_orb, "passed": res["passed"],
                       "of": res["of"], "sample": True},
               "xs_momentum": {"version": v_mom, **mom},
               "mix": {"version": v_mix, "accepted": len(mx["accepted"]), "skipped": mx["skipped"],
                       "by_member": mx["by_member"], "stored": n_mix},
               "seconds": round(time.time() - t0, 1)}
    (out_dir / "last_run.json").write_text(json.dumps(summary, default=str, indent=1))
    tr.close()
    return summary


def spy_regime(store) -> pd.Series | None:
    """A simple, written regime for splitting results: SPY above or below its 200-day average (daily store)."""
    try:
        spy = store.frame("SPY")["close"]
    except Exception:
        return None
    if spy is None or len(spy) < 250:
        return None
    above = spy > spy.rolling(200).mean()
    return above.map({True: "SPY above 200-day", False: "SPY below 200-day"}).iloc[199:]


def backtest(data_dir: Path, minute, store=None, since: str = "2020-01-01", symbols=None, draws: int = 40,
             shuffles: int = 10) -> dict:
    """The day family on real 5-minute history (intraday.MinuteStore), with the full tester and the layered card.
    Its signals go to the paper tracker under the strategy's own version."""
    from .intraday import LIQUID
    t0 = time.time()
    syms = tuple(symbols or LIQUID)
    bars = {s: minute.frame(s, start=since) for s in syms}
    bars = {s: b for s, b in bars.items() if len(b) > 1000}
    if not bars:
        return {"available": False, "why": "not in data: no 5-minute history yet (run the intraday backfill)"}
    cost = CostModel()
    res = T.test(ORB, bars, cost, draws=draws, shuffles=shuffles, regime=spy_regime(store) if store else None)
    span = f"{min(b.index[0] for b in bars.values()).date()} to {max(b.index[-1] for b in bars.values()).date()}"
    card = RP.card(ORB, res, sample=None)
    card["data_window"] = {"names": sorted(bars), "span": span, "bars": int(sum(len(b) for b in bars.values())),
                           "feed": "Alpaca SIP 5-minute, split-adjusted, regular session"}
    out_dir = data_dir / "research_bot"
    (out_dir / "reports").mkdir(parents=True, exist_ok=True)
    tr = Tracker.for_data_dir(data_dir)
    params = res["walk_forward"][-1]["params"] if res["walk_forward"] else {}
    v = tr.define_strategy("orb", ORB.name, "day", "long", "orb", params, ORB.rule_words)
    oos = [s for s in res["walk_forward_signals"]] if "walk_forward_signals" in res else []
    n = _store_fills(tr, "strategy", "orb", v, oos, res["fills"]) if oos else 0
    tr.close()
    (out_dir / "reports" / "orb.json").write_text(json.dumps({**card, "strategy": "orb", "version": v}, default=str))
    return {"verdict": card["1_verdict"], "passed": res["passed"], "of": res["of"], "version": v, "stored": n,
            "span": span, "names": len(bars), "rail": [(g["bar"], g["pass"], g["value"]) for g in res["gate_rail"]],
            "realistic": res["realistic"], "ideal_mean_r": res["ideal"]["mean_r"], "funnel": res["funnel"],
            "seconds": round(time.time() - t0, 1)}


def montecarlo(data_dir: Path, sid: str) -> dict:
    """Monte Carlo goal odds from a strategy's stored paper fills (latest version), written into its report."""
    tr = Tracker.for_data_dir(data_dir)
    vers = tr.q("SELECT MAX(version) v FROM strategy WHERE id=?", (sid,))
    v = vers[0]["v"] if vers and vers[0]["v"] else None
    if v is None:
        tr.close()
        return {"available": False, "why": f"not in data: no strategy {sid}"}
    rows = [r for r in tr.signals("strategy", sid, v) if r.get("fill_status") == "closed" and r.get("real_r") is not None]
    tr.close()
    trades = pd.DataFrame({"ts": pd.to_datetime([r["ts"] for r in rows]), "r": [r["real_r"] for r in rows]})
    mc = T.monte_carlo(trades)
    p = data_dir / "research_bot" / "reports" / f"{Path(sid).name}.json"
    if p.exists():
        card = json.loads(p.read_text())
        card["4b_monte_carlo"] = mc
        p.write_text(json.dumps(card, default=str))
    return {"strategy": sid, "version": v, "trades": len(rows), **{k: mc.get(k) for k in ("trades_per_year", "sims")},
            **{c: {k: (mc.get(c) or {}).get(k) for k in ("p_positive_year", "p_plus_10r", "year_r", "worst_dd_r",
                                                         "longest_losing_streak")} for c in ("upside", "base", "stress")}}


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("sample", "backtest", "montecarlo"):
        sys.exit("usage: python -m abg.research_bot.run sample | backtest [--since YYYY-MM-DD] | montecarlo <strategy>")
    from abg.config import Settings
    from abg.stocks.deskdb import DeskDB
    from abg.stocks.store import BarStore
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    store = BarStore.from_settings(s)
    db_path = data / "stocks" / "desk.sqlite3"
    desk_db = DeskDB(db_path) if db_path.exists() else None
    if argv[0] == "montecarlo":
        print(json.dumps(montecarlo(data, argv[1] if len(argv) > 1 else "orb"), default=str))
        return
    if argv[0] == "backtest":
        from .intraday import MinuteStore
        since = argv[argv.index("--since") + 1] if "--since" in argv else "2020-01-01"
        ms = MinuteStore.for_data_dir(data)
        print(json.dumps(backtest(data, ms, store, since), default=str))
        ms.close()
        return
    print(json.dumps(sample(data, store, desk_db), default=str, indent=1))


if __name__ == "__main__":
    main()
