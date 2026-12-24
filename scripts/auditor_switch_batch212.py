"""Batch 212: auditor switches by direction, small firm <-> big firm (server, Dec 24 2026 round, scripts/round212.py rules:
graded at per-event real spreads, drop limit -35%, correlation with the hungry-union short reported). Registered first;
two trials, ledger 603 -> 605; steps fetch (raw OHLC for spreads, shared by the round) + run.

Idea: batch 136 found the auditor's size splits the hungry-issuer short (small firms <= 100 issuer clients: 1.84 vs 0.79).
The direction of a switch may carry its own news, for any pool company, not only hungry ones: moving UP to a big firm is
a costly quality signal (bigger fees, stricter review); moving DOWN to a small firm often follows a resignation or a fee
squeeze. The Form AP filing that first names the new firm is public weeks after the audit report.
  auditor_upgrade20_long      an issuer's Form AP names a firm with > 100 issuer clients (365 days before) right after one
                              naming a firm with <= 100 (batch 136's size rule). Event = that Form AP's filing date; one per
                              name per 365 days. Long 20 sessions, SPY hedged, 2% an event, gross cap 50%.
  auditor_downgrade20_short   the reverse (big -> small). Short 20 sessions, same sizing.
Literature: auditor changes are studied (8-K 4.01 announcements, e.g. Fried and Schiff 1981, Knechel et al. 2007 on
upgrades; batch 23 tested all 8-K 4.01 changes as one book, below). Trading the Form AP size direction: no paper found.
Label: "published channel, new trigger".
Expectations, written first: upgrades 300-900 events, Sharpe 0.0-0.6 (low correlation with the union, about 0 to -0.2);
downgrades 300-900, Sharpe 0.2-0.8 and correlation 0.2-0.4 (it overlaps weak issuers). Most likely neither passes.

  cd ~/abg-next && .venv/bin/python scripts/auditor_switch_batch212.py fingerprint | fetch | run | selftest
Writes research/books/batch212.json and batch212_<book>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import round212 as R  # noqa: E402
import run_guard as RG  # noqa: E402
import auditor_batch136 as A136  # noqa: E402
import sec_resale_batch33 as B33  # noqa: E402

NAME = "batch212"
DOC = ROOT / "docs" / "29-edge-search.md"
LONG20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": 1}
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
SPEC = {"batch": NAME, "source": "research/pcaob/form_ap.csv (batch 136)", "small": A136.SMALL, "dedupe_days": 365,
        "books": {"auditor_upgrade20_long": {"direction": "small->big", "rule": LONG20},
                  "auditor_downgrade20_short": {"direction": "big->small", "rule": SHORT20}},
        "ledger": {"before": 603, "this_batch": 2}}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "round": R.fingerprint(), "a136": A136.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 212 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def switches(fa: pd.DataFrame, cik_of: dict) -> tuple[dict, dict]:
    """(symbol, date) events by direction: the first Form AP naming a new firm, each firm's size = issuer clients in the
    365 days before that filing (investment-company audits left out, as batch 136)."""
    g = SPEC["small"]
    fa = fa[~fa["report_type"].astype(str).str.startswith(g["skip_report_type"])].sort_values("filing_date")
    sym_of = {}
    for sym, c in cik_of.items():
        sym_of.setdefault(c, sym)
    by_firm = {f: d[["filing_date", "issuer_cik"]] for f, d in fa.groupby("firm_id")}

    def size(firm: int, d: pd.Timestamp) -> int:
        h = by_firm[firm]
        return int(h[(h["filing_date"] < d) & (h["filing_date"] >= d - pd.Timedelta(days=g["window_days"]))]["issuer_cik"].nunique())
    rows = {"small->big": [], "big->small": []}
    seen = 0
    for c, d in fa[fa["issuer_cik"].isin(sym_of)].groupby("issuer_cik"):
        prev = None
        for f, day in zip(d["firm_id"], d["filing_date"]):
            if prev is not None and f != prev:
                seen += 1
                a, b = size(prev, day) <= g["max_issuers"], size(f, day) <= g["max_issuers"]
                if a and not b:
                    rows["small->big"].append((sym_of[c], day))
                elif b and not a:
                    rows["big->small"].append((sym_of[c], day))
            prev = f
    out = {}
    for k, v in rows.items():
        e = pd.DataFrame(v, columns=["symbol", "date"]).sort_values(["symbol", "date"])
        e = B33._dedupe(e, SPEC["dedupe_days"]) if len(e) else e
        out[k] = e.sort_values("date").reset_index(drop=True)
    return out, {"switches_seen": seen, **{k: int(len(v)) for k, v in out.items()}}


def selftest() -> None:
    assert SPEC["ledger"]["this_batch"] == len(SPEC["books"]) == 2
    IT = "Issuer"
    rows = []
    for i in range(150):                                      # firm 9 is big: 150 issuers in 2018
        rows.append((9, 1000 + i, "2018-06-01", IT))
    rows += [(1, 10, "2018-03-01", IT), (9, 10, "2019-03-01", IT),   # 10: small 1 -> big 9 = upgrade
             (9, 11, "2018-03-01", IT), (2, 11, "2019-03-05", IT),   # 11: big 9 -> small 2 = downgrade
             (1, 12, "2018-03-01", IT), (2, 12, "2019-03-01", IT)]   # 12: small -> small = neither
    fa = pd.DataFrame(rows, columns=["firm_id", "issuer_cik", "filing_date", "report_type"]).assign(filing_date=lambda d: pd.to_datetime(d["filing_date"]))
    ev, rep = switches(fa, {"A": 10, "B": 11, "C": 12})
    assert list(ev["small->big"]["symbol"]) == ["A"] and list(ev["big->small"]["symbol"]) == ["B"] and rep["switches_seen"] == 3, (ev, rep)
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "fetch", "run", "selftest"):
        sys.exit("usage: python scripts/auditor_switch_batch212.py fingerprint | fetch | run | selftest")
    if argv[0] == "selftest":
        R.selftest()
        selftest()
        return
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": NAME, "fingerprint": fingerprint(), "registered": registered(), "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if argv[0] == "fetch":
        print(json.dumps({"fetch": R.fetch_ohlc(s, data)}, default=str))
        return
    folder = R.guard(NAME, fingerprint(), registered(), SPEC["ledger"]["before"], data)
    ctx = R.load(s, data)
    fa = pd.read_csv(data / A136.SPEC["source"]["store"], parse_dates=["filing_date"])
    ev, state = switches(fa, ctx["cik_of"])
    end = pd.Timestamp(R.S26.SAMPLE_END)
    sets = {k: ev[b["direction"]][ev[b["direction"]]["date"] <= end] for k, b in SPEC["books"].items()}
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    res = R.grade_all(NAME, sets, {k: b["rule"] for k, b in SPEC["books"].items()}, ctx, n_tr)
    res["folder"] = folder
    prov = RG.provenance(Path(__file__), [data / A136.SPEC["source"]["store"], data / R.COMMON["ohlc"]["store"]], base=data)
    R.finish(NAME, Path(__file__), fingerprint(), SPEC["ledger"]["this_batch"], SPEC, res, state, prov,
             "docs/29 batch 212: auditor switches by direction (Form AP small<->big; Dec 24 round, real costs)")


if __name__ == "__main__":
    main()
