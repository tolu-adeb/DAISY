"""Nightly reconciliation of the Alpaca PAPER accounts against DAISY's own books. Read-only: it sends nothing.

  ETF account (ABG_ALPACA_KEY_ID): Alpaca's positions must equal the sum of the three books' slices (alpaca_slices.json).
  blend_v25a account (ABG_ALPACA_V25A_KEY_ID, when set): Alpaca's positions against the last sent plan's targets; a gap
      there is an unfilled or part-filled order (planned again at the next close), so it is listed, not called a break.
Writes <data>/research/paper/reconcile.json, which the paper tracker and the daily digest's "alpaca" light read.
Before anything is sent to Alpaca, an account reads "dry run: nothing to reconcile".

  cd ~/abg-next && .venv/bin/python scripts/paper_reconcile.py
Research, not advice.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
import paper_alpaca as PA  # noqa: E402
from abg.research_bot import guard as GD  # noqa: E402


def etf_expected(folder: Path) -> dict | None:
    sl = PA._json(folder / "alpaca_slices.json", None)
    if not sl:
        return None
    out: dict = {}
    for book in sl.values():
        for s, q in (book or {}).items():
            out[s] = out.get(s, 0) + int(q)
    return out


def v25a_expected(folder: Path) -> dict | None:
    p = PA._json(folder / "alpaca_v25a_plan.json", None)
    if not p or p.get("mode") != "sent to Alpaca paper":
        return None
    return {r["symbol"]: int(r["target_shares"]) for r in p.get("rows") or [] if r.get("target_shares")}


def account(api, expected: dict | None, strict: bool) -> dict:
    if expected is None:
        return {"status": "dry run: nothing to reconcile", "rows": []}
    try:
        rows = GD.reconcile_positions(api.positions(), expected)
    except Exception as e:
        return {"status": f"could not read positions: {type(e).__name__}", "rows": []}
    bad = [r for r in rows if not r["ok"]]
    if strict:
        return {"status": "matches" if not bad else f"{len(bad)} positions do not match the books", "rows": rows}
    for r in rows:
        r["ok"] = None if not r["ok"] else True                 # a gap to target is an unfilled order, not a break
    return {"status": "at target" if not bad else f"{len(bad)} names short of target (unfilled or part filled; planned again at the next close)", "rows": rows}


def main() -> None:
    import httpx
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    folder = data / "research" / "paper"
    out = {"at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "paper_only": True, "kill": GD.kill_state(folder), "accounts": {}}
    with httpx.Client(timeout=30.0) as cl:
        if s.alpaca_key_id:
            out["accounts"]["etf"] = account(PA.Paper(s.alpaca_key_id, s.alpaca_secret_key, cl), etf_expected(folder), strict=True)
        if getattr(s, "alpaca_v25a_key_id", None):
            out["accounts"]["blend_v25a"] = account(PA.Paper(s.alpaca_v25a_key_id, s.alpaca_v25a_secret_key, cl), v25a_expected(folder), strict=False)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "reconcile.json").write_text(json.dumps(out, indent=1))
    print(json.dumps({k: v["status"] for k, v in out["accounts"].items()} | {"kill": out["kill"]["on"]}))


if __name__ == "__main__":
    main()
