"""Fold-in data step (Dec 7 2026; 0 trials; Toluwani's yes 2:24 AM ET "if it does then go ahead"): after the holdout look,
the stock sample's end moves from 2025-06-30 to 2026-11-30.

    cd ~/abg-next && .venv/bin/python scripts/fold_in_2026.py fingerprint | fetch | run

fetch  the batch 3 ETF set (SPY, TLT, GLD, SSO, SDS, nine sectors, country funds) from Alpaca, 2016-01-01 to
       SAMPLE_END, into research/etf26/alp_close.pkl and alp_open.pkl; requires the holdout stock bars already cached by
       scripts/holdout_stock2025.py (research/holdout_v6/close_new.pkl, volume_new.pkl, 2025-07-01 to 2026-11-30).
run    builds research/wide_clean26/: the batch 21 clean pool (same names: pool membership is frozen at the clean pool's
       "ever eligible" list; names that first listed after June 2025 enter only at a future pool rebuild, said plainly),
       bars rebuilt from the raw wide + 2016-18 stores exactly as scripts/clean_pool.py does, then the cached new bars
       joined for 2025-07-01 on, then the delisting bar rule applied once at the new end. Writes close.pkl, volume.pkl,
       _pool.json (rule end 2026-11-30, note), sic.json and _groups.json (copies), delist.csv, summary.json. Checks and
       prints: the new close matches the old research/wide_clean/close.pkl on every session to 2025-06-30 (cells that
       differ are the old delisting bars of names that kept trading, listed), bar coverage, names with bars in the new
       window, and the Form D / 8-K 3.02 / late-filing event counts the extended stores hold in the new window.
Nothing is scored; nothing counts as a trial. The old folder research/wide_clean is not touched. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import clean_pool as CP  # noqa: E402
import run_guard as RG  # noqa: E402
import sample26 as S26  # noqa: E402
from etf_books_batch import SPEC as B3, fetch_alpaca  # noqa: E402

SPEC = {"step": "fold_in_2026", "kind": "data", "trials_added": 0, "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "etf": S26.ETF,
        "pool_rule": CP.RULE, "membership": "frozen at research/wide_clean _pool.json ever_eligible", "new_bars": "research/holdout_v6/close_new.pkl"}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def fetch(s, data: Path) -> dict:
    out = data / "research" / S26.ETF
    out.mkdir(parents=True, exist_ok=True)
    rep = {}
    if (out / "alp_close.pkl").exists():
        rep["etf"] = "cached"
    else:
        C, O = fetch_alpaca(s, B3["symbols"], B3, "2016-01-01", S26.SAMPLE_END + "T23:59:59Z")
        C.to_pickle(out / "alp_close.pkl")
        O.to_pickle(out / "alp_open.pkl")
        rep["etf"] = {"symbols": int(C.shape[1]), "first": str(C.index[0].date()), "last": str(C.index[-1].date())}
    cache = data / "research" / "holdout_v6"
    rep["stock_bars"] = "cached" if (cache / "close_new.pkl").exists() else "MISSING: run scripts/holdout_stock2025.py fetch first"
    return rep


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "fetch", "run"):
        sys.exit("usage: python scripts/fold_in_2026.py fingerprint | fetch | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"step": SPEC["step"], "fingerprint": fingerprint(), "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if argv[0] == "fetch":
        print(json.dumps(fetch(s, data)))
        return
    RG.require_clean()
    old, wide, extra, cache = data / "research" / "wide_clean", data / "research" / "wide", data / "research" / "stock6", data / "research" / "holdout_v6"
    out = data / "research" / S26.POOL
    need = [old / "close.pkl", old / "_pool.json", old / "sic.json", wide / "close.pkl", wide / "volume.pkl", cache / "close_new.pkl", cache / "volume_new.pkl"]
    missing = [str(p) for p in need if not p.exists()]
    if missing:
        sys.exit("missing: " + ", ".join(missing))
    if (out / "close.pkl").exists():
        sys.exit(f"{out} exists; the fold-in ran already. Delete the folder by hand to rebuild")
    out.mkdir(parents=True, exist_ok=True)
    end = pd.Timestamp(S26.SAMPLE_END)
    meta = json.loads((old / "_pool.json").read_text())
    kept = list(meta["ever_eligible"])
    Cw, Vw = pd.read_pickle(wide / "close.pkl"), pd.read_pickle(wide / "volume.pkl")
    if (extra / "close_extra.pkl").exists():
        Cx, Vx = pd.read_pickle(extra / "close_extra.pkl"), pd.read_pickle(extra / "volume_extra.pkl")
        join = Cw.index[0]
        C = pd.concat([Cx[Cx.index < join], Cw]).sort_index()
        V = pd.concat([Vx[Vx.index < join], Vw]).sort_index().reindex_like(C)
    else:
        C, V = Cw, Vw.reindex_like(Cw)
    old_end = pd.Timestamp(CP.RULE["end"])
    C, V = C[C.index <= old_end], V[V.index <= old_end]
    cols = [c for c in kept if c in C.columns]
    C, V = C[cols], V[cols]
    Cn, Vn = pd.read_pickle(cache / "close_new.pkl"), pd.read_pickle(cache / "volume_new.pkl")
    Cn, Vn = Cn[(Cn.index > old_end) & (Cn.index <= end)], Vn[(Vn.index > old_end) & (Vn.index <= end)]
    new_names = sorted(set(Cn.columns) - set(cols))
    Cn, Vn = Cn.reindex(columns=cols), Vn.reindex(columns=cols)
    C2 = pd.concat([C, Cn]).sort_index()
    V2 = pd.concat([V, Vn]).sort_index().reindex_like(C2)
    C2, drows = CP.delist_bars(C2)
    C2.to_pickle(out / "close.pkl")
    V2.reindex_like(C2).to_pickle(out / "volume.pkl")
    for f in ("sic.json", "_groups.json"):
        if (old / f).exists():
            (out / f).write_text((old / f).read_text())
    rule = {**CP.RULE, "end": S26.SAMPLE_END}
    (out / "_pool.json").write_text(json.dumps({**meta, "rule": rule, "fold_in": {"from": str(old_end.date()), "to": S26.SAMPLE_END,
                                                "membership": SPEC["membership"], "names_with_new_bars_not_in_pool": len(new_names)}}))
    pd.DataFrame(drows).to_csv(out / "delist.csv", index=False)
    # checks against the old clean pool on the old window
    Co = pd.read_pickle(old / "close.pkl")
    A = C2[C2.index <= old_end].reindex(columns=Co.columns)
    diff = (A - Co).abs()
    cells = diff.stack(future_stack=True)
    changed = cells[cells > 1e-9]
    changed_names = sorted(set(changed.index.get_level_values(1))) if len(changed) else []
    active_new = int(Cn.notna().any().sum())
    cov = {"bars_from": str(C2.index[0].date()), "bars_to": str(C2.index[-1].date()), "sessions": int(len(C2)), "sessions_added": int(len(Cn)),
           "pool_names": len(cols), "names_with_bars_in_new_window": active_new, "names_with_new_bars_not_in_pool": len(new_names),
           "delist_bars_total": len(drows), "delist_bars_in_new_window": int(sum(pd.Timestamp(r["last_bar"]) > old_end for r in drows)),
           "old_window_cells_changed": int(len(changed)), "old_window_names_changed": changed_names[:50]}
    ev = {}
    try:
        import sec_events_batch22 as B22
        import sec_dilution_batch24 as B24
        import sec_supply_batch30 as B30
        sic = json.loads((out / "sic.json").read_text())
        e22, _ = B22.events(data, {k: v for k, v in sic.items() if k in set(cols)})
        e24, _ = B24.all_events(data, sic, set(cols))
        e30, _ = B30.all_events(data, sic, set(cols))
        for name, df in (("late_filer", e22["late_filer"]), ("unregistered_sale", e24["unregistered_sale"]), ("form_d", e30["form_d"])):
            d = pd.to_datetime(df["date"])
            ev[name] = {"total": int(len(df)), "in_new_window": int(((d > old_end) & (d <= end)).sum()), "last": str(d.max().date())}
    except Exception as ex:  # the stores are the batch scripts' business; say what failed, do not stop
        ev["error"] = str(ex)[:200]
    summary = {"spec": SPEC, "fingerprint": fingerprint(), "coverage": cov, "events": ev}
    (out / "summary.json").write_text(json.dumps(summary, indent=1, default=str))
    print("COVERAGE " + json.dumps(cov, default=str))
    print("EVENTS " + json.dumps(ev, default=str))
    etf = data / "research" / S26.ETF / "alp_close.pkl"
    if etf.exists():
        E = pd.read_pickle(etf)
        print("ETF " + json.dumps({"symbols": int(E.shape[1]), "first": str(E.index[0].date()), "last": str(E.dropna(how='all').index[-1].date())}))
    else:
        print("ETF not fetched yet: run `fetch`")


if __name__ == "__main__":
    main()
