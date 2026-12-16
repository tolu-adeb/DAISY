"""Nightly forward options log (Toluwani, Dec 15 2026: "continue running testing everyday"). Test site only. Research,
not advice: no orders, no money, untested.

Runs right after the 3:50 PM ET chain archive (scripts/options_chains.py). Uses only that day's real quotes, so it has
no hindsight: the RSI(2) signal (the one batch 208 signal whose stock trade made money, PF 1.30) from the last close
in the bar store is entered at today's 3:50 PM quote as a monthly bull call / bear put debit spread (ATM long, ~5%
out short, >= 25 days), and as a single ATM option. Entry pays the quoted ask of what is bought and the bid of what is
sold; each later night marks at the quoted exit price (and at mid, for comparison). Exit after 5 snapshots or when the
spread's quoted exit value is +50% / -50% of its quoted cost (batch 208's rule). The stock trade is logged beside it.
This is what batch 208 could not measure: real bid-ask cost on these names, in session.

  cd ~/abg-next && ABG_DATA_DIR=$HOME/abg-next-data .venv/bin/python scripts/options_forward.py [--day YYYY-MM-DD]
Writes <data>/research/options_forward/{open.json,closed.csv,summary.json}.
"""
from __future__ import annotations

import argparse
import gzip
import json
import sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
import options_chains as OC  # noqa: E402
import options_wide_batch208 as B208  # noqa: E402

NY = ZoneInfo("America/New_York")
HOLD, TP, SL = 5, 0.50, -0.50


def load_snap(folder: Path) -> dict[str, dict]:
    out = {}
    for f in folder.glob("*.json.gz"):
        j = json.loads(gzip.decompress(f.read_bytes()))
        if j.get("symbol") in OC.WIDE and B208.in_session(j.get("at")):
            out[j["symbol"]] = j
    return out


def quote_map(j: dict) -> dict[str, dict]:
    return {c["occ"]: c for c in j.get("contracts") or [] if c.get("bid") is not None and c.get("ask")}


def choose(j: dict, side: int, day: date) -> dict | None:
    """Monthly expiry >= 25 days; ATM long and ~5% out short with two-sided quotes."""
    kind, ref = ("call" if side > 0 else "put"), j.get("price_ref")
    exp = str(B208.monthly_expiry(day, B208.SPEC["spread"]["min_days"]))
    cs = [c for c in j.get("contracts") or [] if c["type"] == kind and c["expiry"] == exp and c.get("bid") and c.get("ask")]
    if not (ref and cs):
        return None
    lo = min(cs, key=lambda c: abs(c["strike"] - ref))
    sh = min(cs, key=lambda c: abs(c["strike"] - ref * (1 + side * B208.SPEC["spread"]["otm"])))
    if lo["occ"] == sh["occ"]:
        return None
    return {"long": lo["occ"], "short": sh["occ"], "expiry": exp,
            "cost_quoted": lo["ask"] - sh["bid"], "cost_mid": (lo["bid"] + lo["ask"]) / 2 - (sh["bid"] + sh["ask"]) / 2,
            "single_cost_quoted": lo["ask"], "single_cost_mid": (lo["bid"] + lo["ask"]) / 2, "s_in": ref}


def mark(p: dict, q: dict) -> dict | None:
    lo, sh = q.get(p["long"]), q.get(p["short"])
    if not (lo and sh):
        return None
    return {"val_quoted": max(lo["bid"] - sh["ask"], 0.0), "val_mid": (lo["bid"] + lo["ask"]) / 2 - (sh["bid"] + sh["ask"]) / 2,
            "single_quoted": lo["bid"], "single_mid": (lo["bid"] + lo["ask"]) / 2}


def step(open_: list[dict], snaps: dict, sig_today: dict[str, int], day: date) -> tuple[list[dict], list[dict]]:
    """Mark and close open positions on today's snapshot, then open today's new signals. Pure: testable."""
    still, closed = [], []
    for p in open_:
        j = snaps.get(p["sym"])
        m = mark(p, quote_map(j)) if j else None
        if m is None:
            p["missed_marks"] = p.get("missed_marks", 0) + 1
            still.append(p)
            continue
        p["held"] += 1
        p.update(m, s_now=j.get("price_ref"), last_day=str(day))
        why = ("target" if m["val_quoted"] >= p["cost_quoted"] * (1 + TP) else "stop" if m["val_quoted"] <= p["cost_quoted"] * (1 + SL)
               else "time" if p["held"] >= HOLD else None)
        if why:
            closed.append({**p, "exit_why": why, "ret_quoted": m["val_quoted"] / p["cost_quoted"] - 1,
                           "ret_mid": m["val_mid"] / p["cost_mid"] - 1 if p["cost_mid"] > 0 else None,
                           "single_ret_quoted": m["single_quoted"] / p["single_cost_quoted"] - 1,
                           "stock_ret": p["side"] * (p["s_now"] / p["s_in"] - 1)})
        else:
            still.append(p)
    busy = {p["sym"] for p in still}
    for sym, side in sig_today.items():
        if sym in busy or sym not in snaps:
            continue
        c = choose(snaps[sym], side, day)
        if c and c["cost_quoted"] > 0:
            still.append({"sym": sym, "side": side, "entry_day": str(day), "held": 0, "signal": "opt_rsi2_spread", **c})
    return still, closed


def main() -> None:
    from abg.config import Settings
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", default=None)
    a = ap.parse_args()
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit("refusing to run against the live data directory; run from ~/abg-next")
    day = date.fromisoformat(a.day) if a.day else datetime.now(NY).date()
    snaps = load_snap(data / "stocks" / "options" / "history" / str(day))
    if not snaps:
        print(json.dumps({"day": str(day), "note": "no in-session snapshot today; nothing logged"}))
        return
    closes, spy, _ = B208.load_daily(s)
    closes = closes[closes.index < pd.Timestamp(day)]                      # yesterday's close decides; today's quote fills
    sig = B208.signals(closes, spy[spy.index < pd.Timestamp(day)])["opt_rsi2_spread"]
    last = sig.iloc[-1]
    today = {k: int(v) for k, v in last.items() if v}
    out = data / "research" / "options_forward"
    out.mkdir(parents=True, exist_ok=True)
    of = out / "open.json"
    state = json.loads(of.read_text()) if of.exists() else {"open": [], "days": []}
    if str(day) in state["days"]:
        print(json.dumps({"day": str(day), "note": "already logged today"}))
        return
    still, closed = step(state["open"], snaps, today, day)
    state = {"open": still, "days": state["days"] + [str(day)]}
    of.write_text(json.dumps(state, default=str))
    cf = out / "closed.csv"
    if closed:
        pd.DataFrame(closed).to_csv(cf, mode="a", header=not cf.exists(), index=False)
    allc = pd.read_csv(cf) if cf.exists() else pd.DataFrame()
    summ = {"label": "forward log, real 3:50 PM quotes, untested, no money", "day": str(day), "signal_day": str(closes.index[-1].date()),
            "new_signals": today, "open": len(still), "closed_total": int(len(allc)), "days_logged": len(state["days"])}
    if len(allc):
        summ.update({"spread_quoted": B208.stats(allc["ret_quoted"]), "spread_mid": B208.stats(allc["ret_mid"]),
                     "single_quoted": B208.stats(allc["single_ret_quoted"]), "stock": B208.stats(allc["stock_ret"])})
    if still:
        cq = pd.Series([p["cost_quoted"] for p in still]), pd.Series([p["cost_mid"] for p in still])
        summ["entry_cost_over_mid_pct"] = round(float(((cq[0] / cq[1].replace(0, np.nan)) - 1).median() * 100), 1)
    (out / "summary.json").write_text(json.dumps(summ, default=str, indent=1))
    print("FORWARD " + json.dumps(summ, default=str))


def selftest() -> None:
    def snap(px, lb, la, sb, sa):
        return {"symbol": "AAA", "at": "2026-12-16T15:50:00-05:00", "price_ref": px, "contracts": [
            {"occ": "L", "type": "call", "expiry": "2027-01-15", "strike": 100.0, "bid": lb, "ask": la},
            {"occ": "S", "type": "call", "expiry": "2027-01-15", "strike": 105.0, "bid": sb, "ask": sa}]}
    d0 = date(2026, 12, 16)
    assert str(B208.monthly_expiry(d0, 25)) == "2027-01-15"
    o, c = step([], {"AAA": snap(100, 3.0, 3.2, 1.0, 1.1)}, {"AAA": 1}, d0)
    assert len(o) == 1 and abs(o[0]["cost_quoted"] - 2.2) < 1e-9 and not c
    o, c = step(o, {"AAA": snap(106, 6.0, 6.2, 2.4, 2.5)}, {}, date(2026, 12, 17))   # value 3.5 >= 3.3: target
    assert not o and c[0]["exit_why"] == "target" and abs(c[0]["ret_quoted"] - (3.5 / 2.2 - 1)) < 1e-9
    print(json.dumps({"selftest": "ok"}))


if __name__ == "__main__":
    selftest() if sys.argv[1:2] == ["selftest"] else main()
