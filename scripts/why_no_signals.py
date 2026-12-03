"""Phase 2 probe: why nothing has reached DAISY Rank 1 or 2 (docs/24-why-no-signals.md).

Run it on the TEST copy only, from ~/abg-next, while the live daily pass is not running:

    cd ~/abg-next && .venv/bin/python scripts/why_no_signals.py

It replays the rule books exactly as the daily pass does (same panel, same engine) and prints, for the last
30 sessions: the regime, stress, crisis mode and flags; how many names had a bar; whether the whole-market
bar was in; the conviction of every recent trigger; how many names fail each eligibility floor; and the
replay's signals next to what the pitch book recorded. It writes nothing and posts nothing. It refuses to
run against the live data directory. Every number it prints is computed here, from the stored data.
"""
from __future__ import annotations

import asyncio
import collections
import json
import sys
import warnings
from pathlib import Path

import pandas as pd

DAYS = 30           # sessions of regime history to print
COMPARE = 20        # sessions of replay-versus-pitch-book comparison


def _f(x, d=3):
    try:
        return round(float(x), d)
    except (TypeError, ValueError):
        return None


async def main() -> None:
    from abg.config import Settings
    from abg.engine import AnalysisEngine
    from abg.stocks import pitch_plan as P
    from abg.stocks.desk import StockDesk
    from abg.stocks.rank import daisy_rank

    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    print(f"data dir: {data.name}")

    async with AnalysisEngine(s) as eng:
        d = StockDesk(s, eng)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                ls = d._signals()
            r, E = ls.result, ls.engine
            eq = r["equity"]
            fl = r["flags"]
            raw = E.reg["regime"]
            close = E.panel.close
            dates = list(eq.index)
            last = dates[-1]
            print(f"replay last day: {last.date()}  panel names: {close.shape[1]}  benchmark: {E.bench}")

            # 1 + 3: regime, stress, crisis, flags, names with a bar, whole-market bar, per session
            print("\n== 1/3 regime by session: day | regime (before crisis) | label | stress | crisis | flags on | names with a bar | market bar")
            for day in dates[-DAYS:]:
                on = [k for k, v in fl.loc[day].items() if v == 1]
                print(f"{day.date()} | {raw.loc[day]} | {eq.loc[day, 'regime']} | {_f(eq.loc[day, 'stress'])} | "
                      f"{bool(eq.loc[day, 'crisis'])} | {','.join(on) or '-'} | {int(close.loc[day].notna().sum())} | "
                      f"{d._market_bar(str(day.date()))}")
            run = 0
            for v in reversed(list(eq["crisis"])):
                if not v:
                    break
                run += 1
            sp = d.cfg.get("stress", {})
            print(f"crisis sessions on (incl. entry day): {run}; exit needs stress < {sp.get('exit')} "
                  f"and {sp.get('min_days')} sessions after entry")

            # 5: month-end flag on the last replayed day
            me = E.month_end
            true_me = (pd.Timestamp(last) + pd.offsets.BMonthEnd(0)).normalize() == pd.Timestamp(last).normalize()
            print(f"\n== 5 month_end flag on {last.date()}: {bool(me[-1])} (calendar month end: {bool(true_me)}); "
                  f"sessions flagged month_end in the last {DAYS}: "
                  f"{[str(x.date()) for x, m in zip(E.panel.dates[-DAYS:], me[-DAYS:]) if m]}")
            print("weights:", {k: _f(v) for k, v in r["weights"].items()})

            # 6: replay signals (fills on the next open) vs the pitch book, last COMPARE sessions
            idx = {x: i for i, x in enumerate(E.panel.dates)}
            fills = r["fills"]
            rep = collections.defaultdict(set)
            if len(fills):
                for f in fills.itertuples():
                    fd = pd.Timestamp(f.date)
                    i = idx.get(fd)
                    if i is None or i == 0:
                        continue
                    sig = E.panel.dates[i - 1]
                    if sig >= dates[-COMPARE]:
                        rep[str(sig.date())].add((f.book, f.ticker, "BUY" if f.delta > 0 else "SELL"))
            for o in r.get("signals") or []:        # last day: no next open yet
                side = "SELL" if o.kind == "sell" or (o.kind == "target" and o.shares == 0) else "BUY"
                rep[str(last.date())].add((o.book, o.ticker, side))
            since = str(dates[-COMPARE].date())
            book = collections.defaultdict(set)
            for row in d.db.q("SELECT as_of, book, symbol, rating, data FROM pitch WHERE as_of >= ?", (since,)):
                book[row["as_of"]].add((row["book"], row["symbol"], "BUY"))
            for row in d.db.q("SELECT data FROM pitch"):
                ex = (json.loads(row["data"] or "{}") or {}).get("exit_signal") or {}
                if ex.get("as_of", "") >= since:
                    dd = json.loads(row["data"])
                    book[ex["as_of"]].add((dd.get("book"), dd.get("symbol"), "SELL"))
            print(f"\n== 6 replay signals vs pitch book since {since}: day | replay buy/sell | book buy/sell | only replay | only book")
            for day in sorted(set(rep) | set(book)):
                a, b = rep.get(day, set()), book.get(day, set())
                cnt = lambda z, k: sum(1 for x in z if x[2] == k)  # noqa: E731
                ex_a = sorted(f"{x[0][:4]}:{x[1]}:{x[2][0]}" for x in a - b)[:6]
                ex_b = sorted(f"{x[0][:4]}:{x[1]}:{x[2][0]}" for x in b - a)[:6]
                print(f"{day} | {cnt(a, 'BUY')}/{cnt(a, 'SELL')} | {cnt(b, 'BUY')}/{cnt(b, 'SELL')} | "
                      f"{len(a - b)} {ex_a} | {len(b - a)} {ex_b}")

            # 2: conviction of every recent trigger (the ledger keeps every candidate)
            pc = P.pitch_cfg(d.cfg)
            hi, med = pc["buckets"]["High"], pc["buckets"]["Medium"]
            print(f"\n== 2 triggers since {since}: day | symbol | book | rating | conviction | bucket | DAISY rank  (High>={hi}, Medium>={med})")
            lg = d._p("ledger.jsonl")
            n_buy = collections.Counter()
            if lg.exists():
                for line in lg.open(encoding="utf-8"):
                    try:
                        x = json.loads(line)
                    except ValueError:
                        continue
                    if x.get("as_of", "") < since or x.get("rating") not in ("BUY", "ADD"):
                        continue
                    c = x.get("conviction")
                    b = None if c is None else ("High" if c >= hi else "Medium" if c >= med else "Low")
                    n_buy[b] += 1
                    print(f"{x['as_of']} | {x['symbol']} | {x['book']} | {x['rating']} | {c} | {b} | "
                          f"{daisy_rank(x['rating'], b)}")
            print("buy triggers by bucket:", dict(n_buy))

            # 4: eligibility floors, from the whole-market screen
            ec = pc.get("eligibility") or {}
            rows = [{**json.loads(x["data"]), "day": x["day"]} for x in d.db.q("SELECT day, data FROM screen")]
            n = len(rows)

            def fails(k, test):
                return sum(1 for x in rows if x.get(k) is not None and test(x[k]))
            print(f"\n== 4 eligibility over {n} screened names (floors: {ec})")
            print("  not a single stock:", sum(1 for x in rows if not x.get("is_stock")))
            print("  price under floor:", fails("close", lambda v: v < ec.get("min_price", 5)))
            print("  20-day $ volume under floor:", fails("adv20_usd", lambda v: v < ec.get("min_adv_usd", 20e6)))
            print("  fewer sessions than min:", fails("sessions", lambda v: v < ec.get("min_sessions", 60)))
            print("  too new for the tested rules:", sum(1 for x in rows if x.get("too_new")))
            print("  eligible:", sum(1 for x in rows if x.get("eligible")),
                  " eligible and not too new:", sum(1 for x in rows if x.get("eligible") and not x.get("too_new")))
            days = collections.Counter(x.get("day") for x in rows if x.get("day"))
            print("  screen rows by bar day:", dict(sorted(days.items())[-3:]))
        finally:
            d.store.close()


if __name__ == "__main__":
    asyncio.run(main())
