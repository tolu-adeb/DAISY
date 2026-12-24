import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import short_real_costs as S  # noqa: E402

D = pd.bdate_range("2026-12-08", "2026-12-14")


def book():
    W = pd.DataFrame({"EASY": [-0.02, -0.02, -0.02], "HARD": [0.0, -0.02, -0.02]}, index=D[2:])
    tc = {s: D[D.get_loc(s) - 1] for s in W.index}
    C = pd.DataFrame({"EASY": 10.0, "HARD": 10.0}, index=D)
    C.loc[D[-1], "HARD"] = 9.0                               # the hard one falls 10% on the last day
    arch = {D[0]: {"EASY": (1.0, True), "HARD": (252.0, False)}}
    return W, tc, C, pd.Series(100.0, index=D), arch


def test_real_costs_and_the_borrowable_copy():
    W, tc, C, spy, arch = book()
    r = S.table({"b": (W, tc)}, C, spy, {f"HARD|{tc[D[3]].date()}": 50.0}, arch)[0]
    fund = 0.015
    hard = 0.02 * 50 / 1e4 + 0.02 * 0.75 / 1e4 + 2 * 0.02 * (2.52 + fund) / 252
    easy = 3 * 0.02 * (0.01 + fund) / 252
    assert np.isclose(r["spread_cost"] + r["borrow_cost"], hard + easy, atol=2e-5)
    assert np.isclose(r["real"], 0.002 - hard - easy, atol=2e-5) and r["assumed"] > r["real"]
    assert np.isclose(r["borrowable"], -easy, atol=2e-5) and r["borrowable_share"] == 0.6 and r["quotes_missing"] == 0


def test_a_flag_from_the_evening_of_the_trade_is_not_used():
    W, tc, C, spy, arch = book()
    arch[tc[D[3]]] = {"HARD": (1.0, True), "EASY": (1.0, True)}     # archived after that close: too late to act on
    assert S.borrowable(W, tc, arch)["HARD"].abs().sum() == 0


def test_the_desk_shows_the_table(tmp_path):
    from abg.research_bot import paper_desk as PD
    assert PD.real_costs(tmp_path) is None
    f = tmp_path / "research" / "paper"
    f.mkdir(parents=True)
    (f / "short_real_costs.json").write_text(json.dumps({"forward_from": "2026-12-24", "rows": [{"id": "zz_short", "daily": [1]}]}))
    assert PD.real_costs(tmp_path)["rows"] == [{"id": "zz_short", "name": "zz short"}]
