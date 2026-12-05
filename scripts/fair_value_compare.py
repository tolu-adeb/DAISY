"""Before and after for the Dec 5 2026 valuation change: report only, writes nothing.

Before: conviction and the pitch verdict read the blended fair value (base DCF + comps), reliable or not.
After:  they read the upside to the probability-weighted bear / base / bull value, and only when the valuation is
        flagged reliable; otherwise the valuation is "not in data" and moves nothing.

It rescores every stored pitch pack under both readings from the numbers already in the pack. This is not a
performance back-test: there are no point-in-time fundamentals in the data, so "which reading made money" is
not in data.

    python scripts/fair_value_compare.py [data_dir] [scenarios|cautious]
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from abg.pitch.memo import verdict  # noqa: E402
from abg.pitch.valuation import cautious_upside, scenario_upside  # noqa: E402
from abg.stocks import pitch_plan as P  # noqa: E402
from abg.stocks.rank import daisy_rank  # noqa: E402

MODE = "cautious"

VAL_PARTS = ("valuation agrees", "valuation disagrees", "trade view and 12-month view disagree")


def _cfg() -> dict:
    try:
        import yaml
        return P.pitch_cfg(yaml.safe_load((Path(__file__).resolve().parents[1] / "configs" / "stocks.yaml").read_text()))
    except Exception:
        return P.pitch_cfg({})


def rescore(pack: dict, pc: dict, source: str) -> dict | None:
    rec, plan = pack.get("rec") or {}, pack.get("plan") or {}
    conv, inv, rating = rec.get("conviction") or {}, plan.get("investment") or {}, rec.get("rating")
    if not conv.get("breakdown"):
        return None
    w, agree = pc["conviction"], pc["valuation_agree_upside"]
    score = sum(float(b["points"]) for b in conv["breakdown"] if not str(b["input"]).startswith(VAL_PARTS))
    cfg = {**pc, "valuation_source": source}
    up = P.judged_upside(inv, cfg)
    pw = up if source != "fair_value" else inv.get("prob_upside")
    buyish = rating in ("BUY", "ADD")
    if buyish and up is not None:
        score += w["valuation_agrees"] if up >= agree else w["valuation_disagrees"] if up < 0 else 0
    if (buyish and pw is not None and pw < 0) or (rating in ("SELL", "TRIM") and pw is not None and pw >= agree):
        score += w["horizons_disagree"]
    s = int(round(min(100.0, max(0.0, score))))
    b = pc["buckets"]
    bucket = "High" if s >= b["High"] else "Medium" if s >= b["Medium"] else "Low"
    return {"score": s, "bucket": bucket, "rank": daisy_rank(rating, bucket), "upside": up}


def main() -> None:
    global MODE
    if len(sys.argv) > 2:
        MODE = sys.argv[2]
    if len(sys.argv) > 1:
        data = Path(sys.argv[1]).expanduser()
    else:
        from abg.config import Settings
        data = Path(Settings().data_dir).expanduser()
    pc = _cfg()
    rows = []
    for f in sorted((data / "stocks" / "memos").glob("*.json")):
        try:
            pack = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        old, new = rescore(pack, pc, "fair_value"), rescore(pack, pc, MODE)
        if not old:
            continue
        inv = (pack.get("plan") or {}).get("investment") or {}
        rows.append({"id": f.stem, "rating": (pack.get("rec") or {}).get("rating"), "old": old, "new": new,
                     "stored": ((pack.get("rec") or {}).get("conviction") or {}).get("score"),
                     "reliable": inv.get("reliable"), "fair_up": inv.get("upside"), "scen_up": inv.get("prob_upside")})
    buy = [r for r in rows if r["rating"] in ("BUY", "ADD")]
    d = [r["new"]["score"] - r["old"]["score"] for r in rows]
    print(json.dumps({
        "stock_desk_packs": len(rows), "buy_or_add": len(buy),
        "old_reading_matches_stored_score": sum(1 for r in rows if r["stored"] == r["old"]["score"]),
        "valuation_unreliable": sum(1 for r in rows if r["reliable"] is False),
        "unreliable_that_scored_points_before": sum(1 for r in buy if r["reliable"] is False and r["fair_up"] is not None
                                                    and (r["fair_up"] >= pc["valuation_agree_upside"] or r["fair_up"] < 0)),
        "score_changed": sum(1 for x in d if x), "score_up": sum(1 for x in d if x > 0),
        "score_down": sum(1 for x in d if x < 0), "mean_change": round(sum(d) / len(d), 2) if d else None,
        "bucket_changed": sum(1 for r in rows if r["new"]["bucket"] != r["old"]["bucket"]),
        "rank_changed": sum(1 for r in rows if r["new"]["rank"] != r["old"]["rank"]),
        "buckets_before": dict(Counter(r["old"]["bucket"] for r in rows)),
        "buckets_after": dict(Counter(r["new"]["bucket"] for r in rows)),
        "moves": dict(Counter(f"{r['old']['bucket']}>{r['new']['bucket']}" for r in rows
                              if r["new"]["bucket"] != r["old"]["bucket"])),
    }))

    def pct(x):
        return "not in data" if x is None else f"{x:+.0%}"
    changed = sorted((r for r in rows if r["new"]["score"] != r["old"]["score"]), key=lambda r: r["id"], reverse=True)
    for r in changed[:15]:
        print(f"{r['id']} {r['rating']} score {r['old']['score']}>{r['new']['score']} "
              f"{r['old']['bucket']}>{r['new']['bucket']} fair {pct(r['fair_up'])} scenarios {pct(r['scen_up'])} "
              f"reliable {r['reliable']}")

    try:
        items = json.loads((data / "pitch" / "pitches.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        items = []
    out, flips = [], []
    for p in items:
        pack = p.get("pack") or {}
        val, scr = pack.get("valuation") or {}, pack.get("screen") or {}
        if not val:
            continue
        o = verdict(val.get("upside"), scr.get("rank"), scr.get("of") or 0)
        n = verdict((cautious_upside if MODE == "cautious" else scenario_upside)(val, p.get("price")),
                    scr.get("rank"), scr.get("of") or 0)
        out.append((o, n))
        if o != n:
            flips.append(f"{p.get('id')} {o}>{n} fair {pct(val.get('upside'))} "
                         f"scenarios {pct(scenario_upside({**val, 'reliable': True}, p.get('price')))} "
                         f"reliable {val.get('reliable', True)}")
    print(json.dumps({"pitch_desk_memos": len(out), "verdict_before": dict(Counter(o for o, _ in out)),
                      "verdict_after": dict(Counter(n for _, n in out)),
                      "verdict_changed": len(flips), "moves": dict(Counter(f"{o}>{n}" for o, n in out if o != n))}))
    for line in flips[-15:]:
        print(line)


if __name__ == "__main__":
    main()
