"""A mix of strategies is itself a strategy, with its own rules for combining, sizing and conflicts.

Rules (stored with the mix's version):
  weights        each member's risk per trade, in units of R (equal risk = 1.0 each)
  max_positions  the most trades open at once; later signals are skipped while the book is full
  conflict       "first": a name already held by any member is skipped for the others until it closes
Signals are taken in time order; ties go to the member with the larger weight, then by name.
The mix's record is one combined set of signals and fills, kept under the mix's own id and version.
"""
from __future__ import annotations

import pandas as pd


def combine(members: dict[str, list[dict]], weights: dict[str, float] | None = None, max_positions: int = 3,
            conflict: str = "first") -> dict:
    """`members` maps a member name to its paper fills (paper.fill output). Returns the accepted fills (tagged with
    their member and weight), what was skipped and why, and the combined trades in weighted R."""
    w = {m: float((weights or {}).get(m, 1.0)) for m in members}
    ev = []
    for m, fills in members.items():
        for f in fills:
            leg = f.get("realistic") or {}
            if f.get("status") not in ("closed", "open") or not leg:
                continue
            ev.append((pd.Timestamp(f["ts"]), -w[m], m, f, pd.Timestamp(leg["exit_ts"]) if f["status"] == "closed"
                       else pd.Timestamp.max))
    ev.sort(key=lambda e: (e[0], e[1], e[2]))
    open_: list[tuple[pd.Timestamp, str]] = []
    accepted, skipped = [], {"book full": 0, "name already held": 0}
    for ts, _, m, f, exit_ts in ev:
        open_ = [(x, s) for x, s in open_ if x > ts]
        if conflict == "first" and any(s == f["symbol"] for _, s in open_):
            skipped["name already held"] += 1
            continue
        if len(open_) >= max_positions:
            skipped["book full"] += 1
            continue
        open_.append((exit_ts, f["symbol"]))
        accepted.append({**f, "member": m, "weight": w[m]})
    rows = [{"ts": pd.Timestamp(f["ts"]), "symbol": f["symbol"], "member": f["member"],
             "r": f["realistic"]["r"] * f["weight"] if f["realistic"].get("r") is not None else None,
             "ret": f["realistic"]["ret"], "exit_ts": pd.Timestamp(f["realistic"]["exit_ts"]),
             "exit_reason": f["realistic"]["exit_reason"], "bars": f["realistic"]["bars"]}
            for f in accepted if f["status"] == "closed"]
    trades = pd.DataFrame(rows, columns=["ts", "symbol", "member", "r", "ret", "exit_ts", "exit_reason", "bars"])
    return {"accepted": accepted, "skipped": skipped, "trades": trades,
            "rules": {"weights": w, "max_positions": max_positions, "conflict": conflict},
            "by_member": {m: sum(1 for a in accepted if a["member"] == m) for m in members}}
