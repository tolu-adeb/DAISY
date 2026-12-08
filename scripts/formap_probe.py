"""Form AP field probe (report only, 0 trials): which fields beyond auditor size does the PCAOB Form AP file hold, and how
complete are they for our pool issuers? Aim (Toluwani, Dec 8 2026): a strategy new to the world, not a remix. The small-
auditor split (batch 136) found no published match in a first literature check; the file's other fields (engagement
partner id, other accounting firms that did part of the audit and their share of hours, divided responsibility, audit
report and fiscal period dates) are almost never joined to returns in published work, so they are the next candidates.

    cd ~/abg-next && .venv/bin/python scripts/formap_probe.py fingerprint | run | selftest

Reads <data>/research/pcaob/FirmFilings.zip (saved by batch 136's fetch; no download). Prints ONLY column names, row
counts, the share of non-empty values per column (all rows and pool-issuer rows), distinct counts for id-like columns, and
min/max for date columns. Never prints a person's name or any row. Writes <data>/research/pcaob/probe_fields.json.
Research, not advice.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {"probe": "formap_probe", "zip": "research/pcaob/FirmFilings.zip", "pool": "wide_clean26", "report_only": True, "trials_added": 0,
        "never_print": "person names or row values; only column names, counts, shares, distinct counts, date ranges"}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Form AP probe fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def profile(df, pool_ciks: set[int], cik_col: str | None) -> dict:
    """Column name -> non-empty share (all, pool), distinct count, and date range if the column parses as dates."""
    import pandas as pd
    pool = df[pd.to_numeric(df[cik_col], errors="coerce").isin(pool_ciks)] if cik_col else df.iloc[0:0]
    out = {}
    for c in df.columns:
        s = df[c]
        nonempty = s.notna() & (s.astype(str).str.strip() != "")
        row = {"nonempty": round(float(nonempty.mean()), 4) if len(s) else None,
               "nonempty_pool": round(float((pool[c].notna() & (pool[c].astype(str).str.strip() != "")).mean()), 4) if len(pool) else None,
               "distinct": int(s.nunique(dropna=True))}
        if re.search(r"date|period", c, re.I):
            d = pd.to_datetime(s, errors="coerce", format="mixed")
            if d.notna().any():
                row["min"], row["max"] = str(d.min().date()), str(d.max().date())
        out[c] = row
    return out


def selftest() -> None:
    import pandas as pd
    df = pd.DataFrame({"Issuer CIK": [1, 2, 3], "Engagement Partner ID": ["a", "", None], "Audit Report Date": ["2021-01-05", "2022-02-01", ""]})
    p = profile(df, {1, 2}, "Issuer CIK")
    assert p["Engagement Partner ID"]["nonempty"] == round(1 / 3, 4) and p["Engagement Partner ID"]["nonempty_pool"] == 0.5
    assert p["Audit Report Date"]["min"] == "2021-01-05" and p["Issuer CIK"]["distinct"] == 3
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/formap_probe.py fingerprint | run | selftest")
    if argv[0] == "selftest":
        selftest()
        return
    if argv[0] == "fingerprint":
        print(json.dumps({"probe": SPEC["probe"], "fingerprint": fingerprint(), "registered": registered()}))
        return
    sys.path.insert(0, str(ROOT))
    import pandas as pd
    from abg.config import Settings
    data = Path(Settings().data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Form AP probe fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    z = data / SPEC["zip"]
    if not z.exists():
        sys.exit(f"missing: {z}")
    zf = zipfile.ZipFile(io.BytesIO(z.read_bytes()))
    name = next((n for n in zf.namelist() if n.lower().endswith(".csv")), None)
    if not name:
        sys.exit(f"no csv in the zip: {zf.namelist()}")
    raw = pd.read_csv(zf.open(name), low_memory=False, encoding="utf-8-sig", encoding_errors="replace", dtype=str)
    clean = data / "research" / SPEC["pool"]
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"])
    ciks = {int(v["cik"]) for k, v in sic.items() if k in kept and v and v.get("cik")}
    cik_col = next((c for c in raw.columns if re.sub(r"[^a-z]", "", c.lower()) == "issuercik"), None)
    res = {"probe": SPEC["probe"], "fingerprint": fingerprint(), "csv": name, "rows": int(len(raw)), "columns": list(raw.columns),
           "cik_column": cik_col, "pool_issuers": len(ciks),
           "pool_rows": int(pd.to_numeric(raw[cik_col], errors="coerce").isin(ciks).sum()) if cik_col else None,
           "profile": profile(raw, ciks, cik_col)}
    (data / "research" / "pcaob" / "probe_fields.json").write_text(json.dumps(res, indent=1, default=str))
    print("HEAD " + json.dumps({k: res[k] for k in ("csv", "rows", "cik_column", "pool_issuers", "pool_rows")}))
    print("COLUMNS " + json.dumps(res["columns"]))
    for c, v in res["profile"].items():
        print("FIELD " + json.dumps({"col": c, **v}))


if __name__ == "__main__":
    main()
