"""Forward paper track of the kept books (docs/29; Toluwani's yes, Dec 4 2026). Paper only: no orders, no desk change.

Tracked, each frozen exactly as its batch tested it:
  tlt_month_end    batch 3: TLT held the last five trading days of each month, 2 bps a side, T-bills otherwise
  rebal_flow_ls    batch 5: SPY vs TLT month to date on the close 7 days before the end decides long TLT / short SPY
                   (SPY ahead) or the reverse over the last five days, 1x each leg
  blend_flow_long  batch 5: SPY + the two books above, inverse trailing-12-month volatility, scaled to 10% expected
                   volatility, gross capped at 2x, set at each month end, traded on the next close
                   (Toluwani: "keep this strategy", Sharpe 1.0 as the soft lower bound)
  resid_rev_weekly_x, resid_mom_monthly_x, blend_v6
                   batch 6: the two sector-residual stock books on the moving pool of all US common stocks (top 500
                   by dollar volume each month end) and the five-book blend (SPY + tlt_month_end + rebal_flow_ls +
                   the two stock books), rules frozen as batch 6 ran them. Skipped with --light.

The record scores only sessions from TRACK_FROM (2026-12-01). The blends' weights need the books' last 12 months of
returns and the stock books need 13 months of history before their first signal, so bars from June 2024 are read
to SIZE and SIGNAL only; none of those days is scored or printed, and
the holdout's result stays sealed. Every run rebuilds the record from Alpaca bars, so it can run on any day.

  cd ~/abg-next && .venv/bin/python scripts/paper_track.py            # all books (first run downloads the stock pool)
  cd ~/abg-next && .venv/bin/python scripts/paper_track.py --light    # the three ETF books only
  cd ~/abg-next && .venv/bin/python scripts/paper_track.py --futures  # Databento books + mixes + snapshot only (cron 19:30 ET;
                                                                      # at 17:15 Databento had not published the day: 422)
  with --skip-futures the main run leaves those steps to the --futures pass

If the stock bars cannot be fetched, the three ETF books still write and the three stock-pool records read
"data fetch failed" (failed batches are counted by HTTP status). blend_v6 and its two stock books did not hold up on
the holdout (Dec 4 2026); they stay on the paper track, labelled so, with no money and no desk change.

Writes <data>/research/paper/<book>.json for each book (tlt_month_end, rebal_flow_ls, blend_flow_long, and without
--light resid_rev_weekly_x, resid_mom_monthly_x, blend_v6)
and <data>/research/paper/<book>.csv (daily returns from TRACK_FROM). Research, not advice.

Kill bands (set before any record exists), checked after 12 months unless stated:
  each book: flagged if its Sharpe is below its 10-year back-test value minus 2 one-year standard errors
             (tlt_month_end 0.64, rebal_flow_ls 0.69, blend_flow_long 1.14; one-year standard error about 1.0)
  any time:  a single month-end window losing more than 8% (books), or the blend falling 15% from its peak
"""
from __future__ import annotations

import datetime as dt
import json
import math
import time
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from etf_books_batch import SPEC as B3, blend, calendar_book, month_pos  # noqa: E402
from flow_batch5 import SPEC as B5, flow_weights, held_book  # noqa: E402

TRACK_FROM = "2026-12-01"
SIZE_FROM = "2024-06-01"          # sizing and signal history only (blend weights, stock-book look-backs); never scored
BACKTEST_10Y = {"tlt_month_end": 0.64, "rebal_flow_ls": 0.69, "blend_flow_long": 1.14,
                # no 10-year history for these: their full search-window values (batch 6, 2017/2018 to mid-2025)
                "resid_rev_weekly_x": 0.45, "resid_mom_monthly_x": 0.47, "blend_v6": 1.29,
                # batch 21 (clean pool, 2018-03 to 2025-06); kept by Toluwani Dec 4 2026 11:20 AM ET as a watch book
                "bond_me_ief_lqd": 0.83,                                   # batch 5, Alpaca bars (0.78 on Yahoo)
                "cyc_def_spy": 0.52,                                       # batch 238, 2020-on at 5 bps a side (SPY 0.63): a watch book
                "late_filer20_short": 0.70,                                # batch 22, 2016-07 to 2025-06 (2020-on 0.99)
                "blend_v23": 1.39,                                         # batch 23, 2017-01 to 2025-06 (2020-on 1.40)
                "unreg_sale20_short": 1.10, "dilution20_short": 0.56, "blend_v24": 1.44,   # batch 24 (2020-on 1.10 / 0.74 / 1.49)
                "blend_v25a": 1.69,                                        # batch 25, 2017-01 to 2025-06 (2020-on 1.66 +/- 0.66)
                "formd20_short": 1.39,                                     # batch 30, 2016-07 to 2025-06 (2020-on 1.51 +/- 0.63)
                "blend_v32": 1.96, "noise_lev_long": 1.26, "blend_v29": 1.98,   # batch 29 (2020-on), day leg cost-fragile; blend hindsight
                "noise_lev_both_short3x": 1.53,                            # batch 180 (2020-on, measured spreads + 0.5 bp locate), hindsight
                "noise_lev_both_short3x_x2": 1.53, "noise_lev_both_short3x_x3": 1.53,   # batch 192 (2020-on), owner veto
                "noise_day4_both": 1.59, "noise_day4_both_x2": 1.59, "noise_day4_both_x3": 1.59,   # batches 190 / 194 / 198 (2020-on), hindsight
                                                        # batch 32, 2017-01 to 2025-06 (2020-on 1.94 +/- 0.73), hindsight
                "crowd_guard63_short": 1.49, "blend_v58": 2.03,           # batch 57 / 58 (2020-on), variant / hindsight, Lab approve
                "formd_burn20_short": 1.45, "unreg_burn20_short": 1.15,    # batch 62, 2016-07 to 2026-11 (2020-on 1.60 +/- 0.57 / 1.23 +/- 0.50), variants
                "formd_fastburn20_short": 1.52,                            # batch 65, 2016-07 to 2026-11 (2020-on 1.75 +/- 0.61), variant, exam passed
                "formd_hungry20_short": 1.50,                              # batch 81, 2016-07 to 2026-11 (2020-on 1.67 +/- 0.59), variant, exam passed
                "hungry_union20_short": 1.54,
                "hungry_union20_short_smallaud": 1.514,                    # batch 136 full sample (2020-on 1.84 +/- 0.63), passes, exam passed
                "formd_fastburn20_short_x2": 1.52,                         # batch 94, 2016-07 to 2026-11 (2020-on 1.75 +/- 0.61), 2x size of batch 65
                "hungry_union20_short_x15_bfit": 1.63,                     # batch 100, 2016-07 to 2026-11 (2020-on 1.89 +/- 0.64), kept, owner veto
                "formd_fastburn20_short_x3_efit": 1.68, "formd_hungry20_short_x2_efit": 1.70,   # batch 108 full sample (2020-on 1.96 / 1.93), passes, exams not passed, owner veto
                "hungry_union20_short_x15_efit": 1.72, "hungry_union20_short_x2_efit": 1.72,   # batch 110 full sample (2020-on 2.02 / 2.02)
                "formd_fastburn20_short_x3_hfit": 1.677, "formd_hungry20_short_x2_hfit": 1.695,   # batch 122 full sample (2020-on 1.95 / 1.92), passes (variant), exam passed
                "hungry_union20_short_x15_hfit": 1.724,                    # batch 118 full sample (2020-on 2.01 +/- 0.66), passes (variant), exam passed
                "hungry_union20_short_x15_pfit": 1.746, "hungry_union20_short_x2_pfit": 1.746,   # batch 116 full sample (2020-on 1.97 / 1.99), regimes fail, owner veto
                "mood_overlay": 1.656,                                     # batch 31, 2020-on (v25a as-is 1.663; no gain by the rule), Lab approve
                "unreg_repeat20_short": 1.23,                              # batch 71, 2016-07 to 2026-11 (2020-on 1.59 +/- 0.57), kept (variant), Lab approve
                "hungry_union20_short_x15_ddfit": 1.63,                    # batch 106, 2016-07 to 2026-11 (2020-on 1.89 +/- 0.64), passes, exam not passed, owner veto
                "resid_rev_weekly_x_clean": 0.45, "resid_mom_monthly_x_clean": 0.51, "blend_v6_clean": 1.34}
V23_NOTE = ("batch 23: back-test 2017-01 to 2025-06 Sharpe 1.39 (2020-on 1.40, 17.3% a year vs SPY 14.4%), alpha t 3.37 under the "
            "3.67 bar; the late-filer part was picked after batch 22 showed it; 2025-07 on not read: this paper record is its exam")
V24_NOTE = ("batch 24 (Dec 5 2026): back-test 2016-07/2017-01 to 2025-06; unreg_sale20_short 2020-on Sharpe 1.10 (18.1%/yr, worst drop -33%), "
            "blend_v24 2020-on 1.49 (17.4%/yr vs SPY 14.4%, worst drop -16%); alpha t 3.38 / 3.54 under the 3.67 bar; 2025-07 on not read")
V25_NOTE = ("batch 25 (Dec 5 2026): back-test 2017-01 to 2025-06 Sharpe 1.69 (2020-on 1.66 +/- 0.66, 20.0% a year vs SPY 14.4%, worst drop -15%); "
            "alpha t 4.26 over the 3.695 bar, DSR 0.999, regime robust: the first series to pass every registered bar, but labelled hindsight "
            "(the share-sale leg was picked after batch 24); cost and ticker-half exam pending; 2025-07 on not read: this paper record is its exam")
V6_NOTE = "back-test value is batch 6's full search window (2018-03 to 2025-06), not 10 years"
V30_NOTE = ("batch 30 (Dec 6 2026): back-test 2016-07 to 2025-06 Sharpe 1.39 (2020-on 1.51 +/- 0.63, 17.2% a year vs SPY 14.4%, monthly profit "
            "factor 3.45 vs 1.80, worst drop -13.5%); alpha t 3.84 over the 3.714 bar, DSR 0.989, regime robust: the first book to pass every "
            "registered bar with no hindsight label; exam (ticker halves, overlap with the 8-K 3.02 book) pending; 2025-07 on not read: "
            "this paper record is its exam")
V32_NOTE = ("batch 32 (Dec 6 2026): back-test 2017-01 to 2025-06 Sharpe 1.96 (2020-on 1.94 +/- 0.73, 22.4% a year vs SPY 14.4%, monthly profit "
            "factor 5.12 vs 1.80, worst drop -14.9%); alpha t 4.96 over the 3.722 bar, DSR 0.9999, regime robust; passes every registered bar but "
            "labelled HINDSIGHT (the Form D leg was added after batch 30 showed it); 2025-07 on not read: this paper record is its exam")
V62_NOTE = ("batch 62 (Dec 7 2026): the parent's events kept only when the issuer's latest 10-K/10-Q (filed on or before the event, within "
            "400 days; SEC companyfacts, first-reported values) showed a net loss and negative operating cash flow. Back-test 2016-07 to 2026-11: "
            "formd_burn20_short 2020-on Sharpe 1.60 +/- 0.57 (15.8% a year vs SPY 14.3%, monthly profit factor 6.1, worst drop -9%), alpha t "
            "4.63 over the 3.816 bar, DSR 0.995, regime robust, passes as a pre-registered VARIANT of formd20_short (corr 0.87, half its events); "
            "unreg_burn20_short 1.23 +/- 0.50 (25.3% a year, worst drop -31%), kept (variant). Exam of both pending (Toluwani, Dec 7 1:48 PM ET); "
            "on paper at his ask (Dec 7 2:00 PM ET) while the research continues; the parents stay the tracked books; no sealed window: "
            "this paper record is the exam")
V65_NOTE = ("batch 65 (Dec 7 2026): the Form D cash-burn short kept only for FAST burners: annualised operating cash burn at least a quarter of "
            "total assets (rate = operating cash flow x 365.25 / period days / assets <= -0.25) in the latest 10-K/10-Q within 400 days. Back-test "
            "2016-07 to 2026-11: 2020-on Sharpe 1.75 +/- 0.61 (14.5% a year vs SPY 14.3%, monthly profit factor 6.2, worst drop -6%), alpha t 4.70 "
            "over the 3.829 bar, DSR 0.997, regime robust; a pre-registered VARIANT of formd_burn20_short (corr 0.89, 1,502 of its 1,991 events). "
            "Exam passed Dec 7 2026 (halves 1.39 / 1.33, 3x costs 1.45, thresholds -0.20 / -0.30 and windows 300 / 500 days all above 1.0, slow "
            "burners 0.36). No sealed window: this paper record is the exam; the parent books stay tracked")
V81_NOTE = ("batch 81 (Dec 7 2026): the Form D short kept for HUNGRY issuers: cash burners (batch 62's state, latest 10-K/10-Q within 400 days) OR "
            "repeat raisers (another Form D by the same issuer in the prior 365 days). Back-test 2016-07 to 2026-11: 2020-on Sharpe 1.67 +/- 0.59 "
            "(17.9% a year vs SPY 14.3%, monthly profit factor 5.2, worst drop -11%), alpha t 4.71 over the 3.853 bar, DSR 0.996, regime robust; "
            "a pre-registered VARIANT of formd20_short (corr 0.93, 846 of its events used, about twice the fast-burn sleeve). Exam passed Dec 7 2026 "
            "(halves 1.49 / 1.16, 3x costs 1.40, filing windows 300 / 500 days and repeat windows 180 / 730 days all 1.66-1.71, remainder 0.12). "
            "No sealed window: this paper record is the exam; the parent books stay tracked")
V92_NOTE = ("batch 92 (Dec 8 2026): one short sleeve for every HUNGRY issuer: a Form D by a cash burner or a repeat raiser (batch 81's rule) OR "
            "an NT 10-K/10-Q by a cash burner or an issuer that raised (Form D, 8-K 3.02, 424B5) in the prior 365 days (batch 90's rule). Back-test "
            "2016-07 to 2026-11: 2020-on Sharpe 1.79 +/- 0.61 (27.3% a year vs SPY 14.3%, 2.1% a month, monthly profit factor 4.8, worst drop -14%), "
            "alpha t 5.05 over the 3.867 bar, DSR 0.998, regime robust; pre-registered, no hindsight. Exam passed Dec 8 2026 (halves 1.68 / 1.14, "
            "3x costs 1.41, windows 300 / 500 / 180 / 730 days 1.79-1.88, not-hungry remainder 0.22). No sealed window: this paper record is the exam")
KILL = {"after_months": 12, "se_1y": 1.0, "max_window_loss": -0.08, "blend_max_dd": -0.15}


def calendar(cl, ah: dict, start: str, end: str) -> pd.DatetimeIndex:
    r = cl.get("https://paper-api.alpaca.markets/v2/calendar", params={"start": start, "end": end}, headers=ah)
    r.raise_for_status()
    return pd.DatetimeIndex(pd.to_datetime([d["date"] for d in r.json()]))


def bars(cl, ah: dict, syms: list[str], start: str) -> pd.DataFrame:
    out, token = {}, None
    while True:
        p = {"symbols": ",".join(syms), "timeframe": "1Day", "start": start, "adjustment": "all", "feed": "sip", "limit": 10000}
        r = cl.get("https://data.alpaca.markets/v2/stocks/bars", params={**p, **({"page_token": token} if token else {})}, headers=ah)
        r.raise_for_status()
        j = r.json()
        for sym, rows in (j.get("bars") or {}).items():
            for b in rows:
                out.setdefault(sym, {})[b["t"][:10]] = b["c"]
        token = j.get("next_page_token")
        if not token:
            break
    df = pd.DataFrame(out).sort_index()
    df.index = pd.to_datetime(df.index)
    return df


def books(close: pd.DataFrame, rf_daily: pd.Series) -> pd.DataFrame:
    """Daily returns of the three kept books on ``close`` (index = exchange calendar; future days NaN)."""
    ret = close.pct_change(fill_method=None)
    _, e_pos = month_pos(close.index)
    tme = calendar_book(ret["TLT"], e_pos < B3["books"]["tlt_month_end"]["last_days"], rf_daily, B3["bps"]["TLT"])
    tme = tme.where(ret["TLT"].notna())
    W = flow_weights(close[["SPY", "TLT"]], B5["books"]["rebal_flow_ls"])
    flow = held_book(ret[["SPY", "TLT"]], W, rf_daily, B5["bps"], B5["borrow_pa"])
    bk = pd.DataFrame({"SPY": ret["SPY"], "tlt_month_end": tme, "rebal_flow_ls": flow})
    last = close.dropna(how="all").index[-1]
    bl = blend(bk.loc[:last], rf_daily.loc[:last], B3["blend"])
    bk = bk.loc[:last].assign(blend_flow_long=bl["ret"])
    return bk, bl, W


CLEAN_NOTE = ("batch 21: batch 6's rules on the clean pool (companies only; no funds, ETFs, preferreds or notes); "
              "back-test 2018-03 to 2025-06 Sharpe 1.34, t 3.61 under the 3.65 bar, alpha t vs SPY 2.94; forward delistings get no -30% bar")
WORDS = {   # tier and one plain sentence per tracked book (Toluwani Dec 4 11:23 AM ET: live paper track of the best so far)
    "tlt_month_end": {"tier": "part of a kept mix", "words": "Holds long-term Treasuries for the last five trading days of each month, when bond funds rebalance."},
    "rebal_flow_ls": {"tier": "part of a kept mix", "words": "Bets on pension funds rebalancing between stocks and bonds in the last days of each month."},
    "blend_flow_long": {"tier": "kept", "words": "SPY plus the two month-end bond-flow trades, sized by recent risk; Sharpe 1.02 since 2003."},
    "cyc_def_spy": {"tier": "watch (below the goal; not a pass): paper only", "words": "Holds SPY while cyclical sectors (XLY, XLK, XLI) have beaten defensive ones (XLU, XLP) over 20 days, else cash. Batch 238: back-test Sharpe 0.52 since 2020 against SPY's 0.63, 8.4% a year, worst drop -18.8%. Below the goal. Tracked on Toluwani's Dec 26 2026 direction to keep watch books for forward evidence. Added Dec 26: the Dec 1-24 days of its record were computed after the fact from the frozen rule, not watched live."},
    "bond_me_ief_lqd": {"tier": "close to goal", "words": "Holds medium-term Treasury and corporate bond funds for the last five trading days of each month."},
    "resid_rev_weekly_x": {"tier": "failed its exam", "words": "Buys last week's sector laggards and shorts the leaders; old pool."},
    "resid_mom_monthly_x": {"tier": "failed its exam", "words": "Buys stocks beating their sector over the past year and shorts the laggards; old pool."},
    "blend_v6": {"tier": "failed its exam", "words": "The five-part mix on the old stock pool; lost on its one exam."},
    "resid_rev_weekly_x_clean": {"tier": "part of a kept mix", "words": "Buys last week's sector laggards and shorts the leaders, real companies only. Picks are set on the week's last close and traded at the next close."},
    "resid_mom_monthly_x_clean": {"tier": "part of a kept mix", "words": "Buys stocks beating their sector over the past year and shorts the laggards, real companies only."},
    "late_filer20_short": {"tier": "close to goal (watch)", "words": "Bets against companies that tell the SEC their yearly or quarterly report will be late, for 20 days, hedged with SPY."},
    "blend_v23": {"tier": "kept (watch)", "words": "SPY, the two month-end bond-flow trades and the late-filer short, sized by recent risk; not a pass."},
    "unreg_sale20_short": {"tier": "kept (watch)", "words": "Bets against companies for 20 days after they report selling new shares privately (8-K item 3.02), hedged with SPY."},
    "dilution20_short": {"tier": "part of a kept mix", "words": "The share-sale short plus shelf takedowns (424B5), 20 days, hedged with SPY; the noisier of the two."},
    "blend_v24": {"tier": "kept (watch)", "words": "SPY, the two month-end bond-flow trades, the late-filer short and the dilution short, sized by recent risk; not a pass."},
    "blend_v25a": {"tier": "passes back-test (hindsight, unverified)", "words": "SPY, the two month-end bond-flow trades, the late-filer short and the share-sale short, sized by recent risk; passed every back-test bar after 227 trials, but its last leg was picked with hindsight and its cost and half checks are pending. Paper trading is its exam."},
    "blend_v6_clean": {"tier": "kept (watch)", "words": "SPY, the two bond-flow trades and the two stock trades on real companies; kept by choice, not a pass."},
    "crowd_guard63_short": {"tier": "kept (variant; exam not passed)", "words": "Batch 57's crowding short: names with fresh supply filings and FINRA short-selling bursts over six months, weighted by that count, long SPY, standing aside for a month when the small-cap pool has beaten SPY by 15% over three months; back-test 2020-on 1.49. Tracked as the new leg of blend_v58."},
    "blend_v58": {"tier": "passes back-test (hindsight)", "words": "blend_v32's parts plus the crowding short: back-test 2020-on Sharpe 2.03, 23.8% a year, worst drop -15.5%, but every part was picked after its own result. On paper from a Lab Approve for paper press (Dec 7 2026)."},
    "blend_v32": {"tier": "passes back-test (hindsight, unverified)", "words": "SPY, the two month-end bond-flow trades and the late-filer, private-share-sale and Form D shorts, sized by recent risk; the strongest mix on paper (Sharpe 1.94), but its last leg was picked with hindsight. Paper trading is its exam."},
    "formd_burn20_short": {"tier": "passes back-test (variant, exam passed)", "words": "The Form D short kept only for companies whose latest 10-K or 10-Q showed a net loss and negative operating cash flow; a pre-registered variant of the Form D short, passed every bar after 369 trials and every exam step (Dec 7 2026). On paper at Toluwani's ask; the parent stays the tracked book."},
    "hungry_union20_short_x15_hfit": {"tier": "passes (variant), exam passed; auto-paper", "words": "The all-hungry Form D and late-filer short at 1.5x with a SPY hedge sized to its beta in falling months over all history, using its own down-day beta until that can be measured: batch 118, back-test 2020-on Sharpe 2.01, 46.5% a year, worst drop -18.2%; passed every exam step (Dec 8 2026), the first book at the 2.0 line to pass its exam. On paper by the auto-paper rule."},
    "formd_fastburn20_short_x3_hfit": {"tier": "passes (variant), exam passed; auto-paper", "words": "The fast-burner Form D short at 3x size with a SPY hedge sized to its beta in falling months over all history, using its own down-day beta until that can be measured: batch 122, back-test 2020-on Sharpe 1.95, 47.6% a year, worst drop -15.5%; passed every exam step (Dec 8 2026). On paper by the auto-paper rule."},
    "formd_hungry20_short_x2_hfit": {"tier": "passes (variant), exam passed; auto-paper", "words": "The hungry-issuer Form D short at 2x size with the same all-history falling-month SPY hedge and down-day-beta warm-up: batch 122, back-test 2020-on Sharpe 1.92, 41.6% a year, worst drop -18.8%; passed every exam step (Dec 8 2026). On paper by the auto-paper rule."},
    "hungry_union20_short_x15_pfit": {"tier": "kept (variant; regimes fail); on paper by owner veto", "words": "The all-hungry short at 1.5x with the all-history down-month SPY hedge, holding +0.25 SPY until the hedge can be measured: batch 116, back-test 2020-on Sharpe 1.97, 45.6% a year, worst drop -17.7%, but it lost in the covid crash window (regime rule failed). Toluwani put every batch 116 book on paper to watch its returns (Dec 8 2026)."},
    "hungry_union20_short_x2_pfit": {"tier": "kept (variant; soft drop -22.9%, regimes fail); on paper by owner veto", "words": "The same book at 2x size: batch 116, back-test 2020-on Sharpe 1.99, 62.6% a year, worst drop -22.9%, regime rule failed. On paper by owner veto (Dec 8 2026)."},
    "mood_overlay": {"tier": "kept (no gain over blend_v25a by the rule); on paper by Lab approval", "words": "blend_v25a held at half size (rest in T-bills) when the market mood score is low, full size otherwise: batch 31, back-test 2020-on Sharpe 1.66 against 1.66 for blend_v25a as it is. Toluwani approved it for paper in the Lab (Dec 7 2026). Holdings are blend_v25a's times the weight in force."},
    "namechg20_short": {"tier": "kept (new family, under the evidence bar); on paper as a part of mixes v132a/b", "words": "Bets against companies for 20 days after they change their name or ticker (Alpaca corporate actions), hedged with SPY: batch 128, back-test 2020-on Sharpe 1.58, 14.6% a year, worst drop -11%; batch 134 repeated it on SEC records (1.47). Tracked so mixes v132a/b can use it (Toluwani yes, Dec 8 2026)."},
    "unreg_repeat20_short": {"tier": "kept (variant; drop -25% fails the guard); on paper by Lab approval", "words": "Bets against companies for 20 days after an 8-K share sale (item 3.02) when the same company sold shares that way in the previous year, hedged with SPY: batch 71, back-test 2020-on Sharpe 1.59, 31% a year, worst drop -25%; a variant of unreg_sale20_short. Toluwani approved it for paper in the Lab (Dec 7 2026)."},
    "unreg_burn20_short": {"tier": "kept (variant, exam not passed)", "words": "The 8-K share-sale short kept only for cash-burning companies (net loss and negative operating cash flow in the latest filing); a variant of unreg_sale20_short, kept, not a pass (drop -31%); its exam failed on deflated Sharpe, regimes and the drop (Dec 7 2026). On paper at Toluwani's ask."},
    "formd_fastburn20_short": {"tier": "passes back-test (variant, exam passed)", "words": "The Form D cash-burn short kept only for fast burners, companies burning at least a quarter of their assets a year; a pre-registered variant, passed every bar after 388 trials and every exam step (Dec 7 2026). Smallest of the Form D books (about 7% gross); the parents stay the tracked books."},
    "formd_fastburn20_short_x2": {"tier": "passes back-test (size-up, exam passed)", "words": "The fast-burner Form D short at twice the size (4% a position, gross cap 100%): same trades and Sharpe as the 1x book, twice the return and drop (back-test 26.9% a year, worst drop -12%); pre-registered in batch 94, passed every bar after 456 trials; the 1x book's exam covers the rest (Dec 8 2026)."},
    "hungry_union20_short_x15_bfit": {"tier": "kept (owner veto)", "words": "The all-hungry Form D and late-filer short at 1.5x size with a rolling-beta SPY hedge: back-test 2020-on Sharpe 1.89, 42.9% a year, worst drop -20.1%, 0.09 points past the -20% guard, so kept, not a pass; on paper by Toluwani's owner veto (Dec 7 2026). Pre-registered in batch 100, no exam."},
    "hungry_union20_short_x15_ddfit": {"tier": "passes back-test (exam not passed, owner veto)", "words": "The all-hungry Form D and late-filer short at 1.5x size with a SPY hedge sized to its beta on falling days: back-test 2020-on Sharpe 1.89, 43.4% a year, worst drop -19.3%; pre-registered in batch 106 and passed every bar, but its exam failed narrowly (one hedge setting dropped -20.7%); on paper by Toluwani's owner veto (Dec 7 2026)."},
    "noise_lev_long": {"tier": "kept (cost-sensitive)", "words": "The day leg of blend_v29: buys UPRO/TQQQ when SPY or QQQ breaks out of its usual intraday range, checks every 30 minutes, out by the close; back-test 2020-on Sharpe 1.26, but half of it goes at 1.9x costs. Scored from 5-minute bars after each close."},
    "noise_day4_both": {"tier": "passes back-test (hindsight variant)", "words": "The long-and-short day rule on four sleeves: SPY, QQQ, XLK and SOXX signals traded through UPRO, TQQQ, TECL and SOXL, each a quarter of the book, flat every close: batch 190, back-test 2020-on Sharpe 1.59, 22.2% a year, worst drop -6.7%, regimes robust, at measured spreads. On paper by his card (Dec 12 2026); orders are a dry run. Scored from 5-minute bars after each close."},
    "noise_day4_both_x2": {"tier": "passes back-test (hindsight variant)", "words": "The four-ETF day book at 2x size (up to 200% of the account during the day, flat every close): batch 194, back-test 2020-on Sharpe 1.59, 43.6% a year, worst drop -13.5%, regimes robust. Same trades as noise_day4_both, twice the size. On paper by his card (Dec 12 2026)."},
    "noise_day4_both_x3": {"tier": "kept (worst drop -20.2%, just past the -20% guard; hindsight variant)", "words": "The four-ETF day book at 3x size (up to 300% of the account during the day, flat every close): batch 198, back-test 2020-on Sharpe 1.59, 66.7% a year, worst drop -20.2%. Same trades as noise_day4_both, three times the size. On paper by his card (Dec 12 2026)."},
    "noise_lev_both_short3x_x2": {"tier": "passes back-test (hindsight variant; regimes not robust); on paper by owner veto", "words": "The long-and-short day rule at 2x size (up to 200% of the account in UPRO/TQQQ during the day, flat every close): batch 192, back-test 2020-on Sharpe 1.53, 45.6% a year, worst drop -16.2% (-21.7% since 2016). Same trades as noise_lev_both_short3x, twice the size. Toluwani put it on paper (Dec 12 2026). Scored from 5-minute bars after each close."},
    "noise_lev_both_short3x_x3": {"tier": "below the rules (worst drop past -20%); on paper by owner veto", "words": "The long-and-short day rule at 3x size (up to 300% of the account in UPRO/TQQQ during the day, flat every close): batch 192, back-test 2020-on Sharpe 1.53, 69.6% a year, worst drop -23.8% (-31.3% since 2016); fails the crash and drawdown checks. Same trades as noise_lev_both_short3x, three times the size. Toluwani put it on paper (Dec 12 2026). Scored from 5-minute bars after each close."},
    "noise_lev_both_short3x": {"tier": "passes back-test (hindsight variant)", "words": "The day rule on both sides: buys UPRO/TQQQ when SPY or QQQ breaks above its usual intraday range and short-sells them when it breaks below, checks every 30 minutes, flat by the close; back-test 2020-on Sharpe 1.53, 23.2% a year, worst drop -11.1% at measured spreads plus an assumed 0.5 bp locate. On paper by his card (Dec 12 2026); orders are a dry run until it has its own paper account and his yes. Scored from 5-minute bars after each close."},
    "blend_v29": {"tier": "passes back-test (hindsight, cost-sensitive, unverified)", "words": "blend_v25a's parts plus the noise-band day leg, sized by recent risk: back-test 2020-on Sharpe 1.98, 21.3% a year, worst drop -12.2%; the day leg was added with hindsight; exam_v29 passed; on paper from the Lab's Approve for paper (Dec 5 2026). Paper trading is its exam."},
    "formd_fastburn20_short_x3": {"tier": "fitted variant (counted trial; Lab Approve for paper)", "words": "batch 94's 3x size of the fast-burner Form D short, no hedge (down beta -0.40, regimes fail); one of several hedge and size fits of the same short, each counted in the ledger. On paper from a Lab Approve for paper press (Dec 8 2026)."},
    "formd_fastburn20_short_x3_bfit": {"tier": "fitted variant (counted trial; Lab Approve for paper)", "words": "batch 100: the 3x fast-burner short with a rolling-beta SPY hedge; one of several hedge and size fits of the same short, each counted in the ledger. On paper from a Lab Approve for paper press (Dec 8 2026)."},
    "formd_fastburn20_short_x3_dfit": {"tier": "fitted variant (counted trial; Lab Approve for paper)", "words": "batch 102: the 3x fast-burner short with a SPY hedge sized to its beta in falling months over 36 months; one of several hedge and size fits of the same short, each counted in the ledger. On paper from a Lab Approve for paper press (Dec 8 2026)."},
    "hungry_union20_short_x15_dfit": {"tier": "fitted variant (counted trial; Lab Approve for paper)", "words": "batch 104: the all-hungry short at 1.5x with the 36-month falling-month hedge; one of several hedge and size fits of the same short, each counted in the ledger. On paper from a Lab Approve for paper press (Dec 8 2026)."},
    "hungry_union20_short_x2_dfit": {"tier": "fitted variant (counted trial; Lab Approve for paper)", "words": "batch 104: the all-hungry short at 2x with the 36-month falling-month hedge; one of several hedge and size fits of the same short, each counted in the ledger. On paper from a Lab Approve for paper press (Dec 8 2026)."},
    "formd_fastburn20_short_x3_efit": {"tier": "passes back-test (exam not passed, owner veto)", "words": "The fast-burner Form D short at 3x size with a SPY hedge sized to its beta in falling months, measured over all history: back-test 2020-on Sharpe 1.96, 47.8% a year, worst drop -15.5%; pre-registered in batch 108, passed every bar; its exam failed on one of three hedge settings; on paper by Toluwani's owner veto (Dec 7 2026)."},
    "formd_hungry20_short_x2_efit": {"tier": "passes back-test (exam not passed, owner veto)", "words": "The hungry-issuer Form D short at 2x size with a SPY hedge sized to its beta in falling months, measured over all history: back-test 2020-on Sharpe 1.93, 41.7% a year, worst drop -18.8%; pre-registered in batch 108, passed every bar; its exam failed on one of three hedge settings (drop -20.85%); on paper by Toluwani's owner veto (Dec 7 2026)."},
    "hungry_union20_short_x15_efit": {"tier": "passes back-test (exam not passed: one neighbour drop -20.7%); on paper by owner veto", "words": "The all-hungry Form D and late-filer short at 1.5x size with a SPY hedge sized to its beta in falling months over all history: back-test 2020-on Sharpe 2.02, 46.6% a year, worst drop -17.8%; pre-registered in batch 110, the first clean book at the 2.0 stretch line; on paper at Toluwani's word; its exam missed on one step (16-month start neighbour drop -20.7% vs -20%) (Dec 8 2026)."},
    "hungry_union20_short_x2_efit": {"tier": "kept (owner veto)", "words": "The same all-hungry short at 2x size with the all-history falling-month hedge: back-test 2020-on Sharpe 2.02, 63.8% a year, worst drop -23.1% (past the -20% guard, so kept, not a pass); on paper by Toluwani's owner veto (Dec 7 2026)."},
    "hungry_union20_short_smallaud_x2_hfit": {"tier": "passes (variant), exam passed; auto-paper", "words": "The small-auditor hungry short at 2x size with the all-history falling-month SPY hedge and down-day-beta warm-up: batch 140, back-test 2020-on Sharpe 2.00, 42.4% a year, worst drop -13.5%; passed every exam step (Dec 8 2026). On paper by the auto-paper rule."},
    "hungry_union20_short_smallaud_x3_hfit": {"tier": "passes (variant), exam passed (soft drop); paper only, size halves at -15% from peak", "words": "The small-auditor hungry short at 3x size with the same hedge: batch 140, back-test 2020-on Sharpe 2.00, 65.8% a year, worst drop -19.8%; in its exam one hedge neighbour fell -22.9%, inside the -25% soft band (Dec 8 2026). Paper only; no real money until paper confirms."},
    "hungry_union20_short_smallaud": {"tier": "passes back-test (exam passed); auto-paper", "words": "The hungry-issuer short (Form D or late filing by a cash burner or recent raiser) only where the company's auditor is a small firm (100 or fewer listed clients, PCAOB Form AP), hedged with SPY: batch 136, back-test 2020-on Sharpe 1.84, 19.7% a year, worst drop -8.6%; passed every exam step (Dec 8 2026). The same events at bigger audit firms read 0.79."},
    "hungry_union20_short": {"tier": "passes back-test (exam passed)", "words": "Bets against hungry small companies, cash burners or companies raising again within a year, for 20 days after they file a Form D (private share sale) or say their report will be late, hedged with SPY; pre-registered, passed every bar after 453 trials and every exam step (Dec 8 2026). The widest of the Form D books (about 21% gross)."},
    "formd_hungry20_short": {"tier": "passes back-test (variant, exam passed)", "words": "The Form D short kept for hungry issuers: cash burners or companies raising for the second time within a year; a pre-registered variant, passed every bar after 428 trials and every exam step (Dec 7 2026). The widest of the Form D cuts (about 12% gross); the parents stay the tracked books."},
    "formd20_short": {"tier": "passes back-test (unverified)", "words": "Bets against companies for 20 days after they file a Form D, the SEC notice of a private share sale, hedged with SPY; passed every bar set before it ran, after 245 trials. Paper trading is its exam."},
}


def cyc_def_watch(px: pd.DataFrame, rf_daily: pd.Series) -> pd.Series:
    """Batch 238's cyc_def_spy, rules frozen: weight set on close t, traded on close t+1, earning from t+2, 5 bps a side."""
    import liquid_round222 as L222
    last = px.dropna(how="all").index[-1]
    E = px.loc[:last]
    rf = rf_daily.reindex(E.index).fillna(0.0)
    return L222.timing(L222.cyc_def_weight(E), E["SPY"].pct_change(fill_method=None) - rf, rf, L222.ROUND["etf_cost_side"]["real"]["SPY"])


def bond_me(px: pd.DataFrame, rf_daily: pd.Series) -> pd.Series:
    """batch 5's bond_me_ief_lqd: IEF and LQD half each over the last five sessions of each month, rules frozen."""
    import numpy as np_
    from flow_batch5 import SPEC as B5_
    b = B5_["books"]["bond_me_ief_lqd"]
    _, e_pos = month_pos(px.index)
    Wb = pd.DataFrame({c: np_.where(e_pos < b["hold_last"], b["assets"][c], 0.0) for c in b["assets"]}, index=px.index)
    r = held_book(px.pct_change(fill_method=None), Wb, rf_daily, B5_["bps"], B5_["borrow_pa"])
    last = px.dropna(how="all").index[-1]
    return r.loc[:last]


HOLDOUT_NOTE = "did not hold up on the holdout (Dec 4 2026): Sharpe -0.13 vs SPY 0.73, 2025-07 to 2026-11; paper only"
RETRY_WAIT = [5, 15, 30, 60, 120]


def fetch_pool(s, start: str, end: str, adjustment: str = "all") -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Daily bars for all US common stocks (the wide pool's filter) from start to end (a finished session).
    Retries with backoff on 429 and 5xx; counts failed batches by HTTP status (never prints headers)."""
    import time
    import httpx
    from composite_wide_test import add_bars, common_stock
    ah = {"APCA-API-KEY-ID": s.alpaca_key_id or "", "APCA-API-SECRET-KEY": s.alpaca_secret_key or ""}
    import clean_pool as CP
    close, volume, rep, failed, not_clean = {}, {}, {"calls": 0}, {}, set()
    with httpx.Client(timeout=120.0, follow_redirects=True) as cl:
        syms = set()
        for status in ("active", "inactive"):
            r = cl.get("https://paper-api.alpaca.markets/v2/assets", params={"status": status, "asset_class": "us_equity"}, headers=ah)
            if r.status_code != 200:
                raise RuntimeError(f"alpaca assets HTTP {r.status_code}")
            rows = [a for a in r.json() if common_stock(a)]
            syms |= {a["symbol"] for a in rows}
            not_clean |= {a["symbol"] for a in rows if CP.fund_name(a.get("name")) or CP.not_common(a.get("name"))}
        syms = sorted(syms)
        rep["not_clean"] = sorted(not_clean)
        rep["symbols_asked"] = len(syms)
        import datetime as _dt                               # SIP on our plan refuses the last 15 min (403), so never ask past now - 16 min
        end_utc = min(_dt.datetime.fromisoformat(end + "T23:59:59+00:00"),
                      _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(minutes=16)).strftime("%Y-%m-%dT%H:%M:%SZ")
        t0 = time.time()
        for i in range(0, len(syms), 100):
            token, tries = None, 0
            while True:
                time.sleep(0.35)
                p = {"symbols": ",".join(syms[i:i + 100]), "timeframe": "1Day", "start": start, "end": end_utc,
                     "adjustment": adjustment, "feed": "sip", "limit": 10000, **({"page_token": token} if token else {})}
                try:
                    r = cl.get("https://data.alpaca.markets/v2/stocks/bars", params=p, headers=ah)
                    code = r.status_code
                except httpx.HTTPError as e:
                    code = type(e).__name__
                rep["calls"] += 1
                if (code == 429 or isinstance(code, str) or (isinstance(code, int) and code >= 500)) and tries < len(RETRY_WAIT):
                    time.sleep(RETRY_WAIT[tries])
                    tries += 1
                    continue
                if code != 200:
                    failed[str(code)] = failed.get(str(code), 0) + 1
                    if sum(failed.values()) == 1:                    # the API's error message, never the request headers
                        body = r.text[:200] if isinstance(code, int) else ""
                        print(json.dumps({"first_failed_batch_http": code, "message": body}), flush=True)
                    break
                j = r.json()
                add_bars(j, close, volume)
                token, tries = j.get("next_page_token"), 0
                if not token:
                    break
            if (i // 100 + 1) % 10 == 0:
                print(json.dumps({"pool_symbols": min(i + 100, len(syms)), "of": len(syms), "calls": rep["calls"],
                                  "failed_batches_by_http": failed, "seconds": round(time.time() - t0)}), flush=True)
    C, V = pd.DataFrame(close).sort_index(), pd.DataFrame(volume).sort_index()
    if len(C):
        C.index, V.index = pd.to_datetime(C.index), pd.to_datetime(V.index)
    rep.update({"failed_batches_by_http": failed, "symbols_with_bars": int(C.shape[1])})
    return C, V.reindex_like(C), rep


def pool_closes(C: pd.DataFrame | None, folder: Path, sessions: int = 260) -> int | str:
    """research/paper/pool_closes.json = {symbol: {day: close}} over the last ``sessions`` of the pool for every name in a
    decided_*.json, so the order log prices names the terminal's bar store lacks (small caps). Returns the name count."""
    if C is None or not len(C):
        return "not in data (no pool bars this run)"
    syms = set()
    for f in folder.glob("decided_*_*.json"):
        try:
            syms |= set((json.loads(f.read_text()).get("weights") or {}))
        except (OSError, ValueError, AttributeError):
            continue
    cols = sorted(syms & set(C.columns))
    t = C[cols].iloc[-sessions:]
    out = {c: {str(d.date()): round(float(v), 4) for d, v in t[c].dropna().items()} for c in cols}
    (folder / "pool_closes.json").write_text(json.dumps(out, separators=(",", ":")))
    return len(out)


def rescale_cache(C: pd.DataFrame, V: pd.DataFrame, Cn: pd.DataFrame, Vn: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Put the cached history on the new bars' scale. Bars come adjusted as of the day they are asked for, so a split or
    dividend inside the top-up week rescales the new rows only, and the join would read as a price jump (Dec 2026: a
    reverse split showed as a -24% day). Each name is scaled by new / cached on its first day in both; the third value
    names every move above 20%, so the log says which stock split."""
    days, cols = C.index.intersection(Cn.index), C.columns.intersection(Cn.columns)
    ratio = (Cn.loc[days, cols] / C.loc[days, cols]).replace([np.inf, 0.0], np.nan).bfill()
    if not len(ratio):
        return C, V, {}
    rp = ratio.iloc[0].fillna(1.0)
    big = (rp - 1).abs() > 0.02                            # split-sized: volume is restated too (a cash dividend leaves it alone)
    rv = (Vn.loc[days, cols] / V.loc[days, cols]).replace([np.inf, 0.0], np.nan).bfill().iloc[0].where(big).fillna(1.0)
    return (C.mul(rp.reindex(C.columns).fillna(1.0)), V.mul(rv.reindex(V.columns).fillna(1.0)),
            {c: round(float(x), 4) for c, x in rp.items() if abs(x - 1) > 0.2})


def stock_bars(s, cache: Path, last_session: pd.Timestamp) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """The pool from SIZE_FROM, cached and topped up on each run up to the last finished session (asking for today's
    bars on SIP is refused on the free data plan). A failed top-up keeps the cache; no cache and no bars raises.
    The v2 files (Dec 23 2026) replace a cache joined without rescaling, so the first run reloads the whole history."""
    cf, vf = cache / "stock_close_v2.pkl", cache / "stock_volume_v2.pkl"
    C = pd.read_pickle(cf) if cf.exists() and vf.exists() else None
    if C is not None and len(C) and C.shape[1]:            # an empty cache (left by an earlier failed run) counts as none
        V = pd.read_pickle(vf)
        start = (C.index[-1] - pd.Timedelta(days=7)).date().isoformat()
    else:
        C, V, start = None, None, SIZE_FROM
    Cn, Vn, rep = fetch_pool(s, start, last_session.date().isoformat())
    if C is None and rep.get("failed_batches_by_http"):      # never cache a history with names missing: the next run tries again
        raise RuntimeError(f"full reload incomplete, not cached: {json.dumps(rep['failed_batches_by_http'])}")
    if C is not None and len(Cn):
        C, V, rep["rescaled"] = rescale_cache(C, V, Cn, Vn)
        C = pd.concat([C[C.index < Cn.index[0]], Cn]).sort_index()
        V = pd.concat([V[V.index < Vn.index[0]], Vn]).sort_index()
    elif C is None:
        C, V = Cn, Vn
    if C is None or len(C) == 0 or C.shape[1] == 0:
        raise RuntimeError(f"no stock bars: {json.dumps(rep)}")
    rep["stale_cache"] = bool(len(Cn) == 0)
    V = V.reindex_like(C)
    C.to_pickle(cf)
    V.to_pickle(vf)
    return C, V, rep


def raw_closes(s, cache: Path, last_session: pd.Timestamp) -> pd.DataFrame | None:
    """The pool's closes as quoted each day (never restated for a later split), for the minimum-price filter; cached and
    topped up like stock_bars. A failed top-up keeps the cache; no complete history yet gives None (the filter then reads
    the stored prices, and the log says so)."""
    f = cache / "stock_close_raw.pkl"
    Q = pd.read_pickle(f) if f.exists() else None
    start = SIZE_FROM if Q is None else (Q.index[-1] - pd.Timedelta(days=7)).date().isoformat()
    try:
        Qn, _, rep = fetch_pool(s, start, last_session.date().isoformat(), "raw")
        failed = rep.get("failed_batches_by_http")
    except Exception as e:                                   # noqa: BLE001  the cached prices still serve the filter
        Qn, failed = pd.DataFrame(), f"{type(e).__name__}: {str(e)[:120]}"
    if len(Qn) and not (Q is None and failed):               # a failed batch leaves gaps: the cached rows win there
        Q = Qn if Q is None else Qn.combine_first(Q).sort_index()
        Q.to_pickle(f)
    print(json.dumps({"quoted_prices": "not in data: the price filter reads stored prices" if Q is None else
                      {"names": int(Q.shape[1]), "last": str(Q.index[-1].date()), "failed_batches_by_http": failed}}), flush=True)
    return Q


def v6_books(bk: pd.DataFrame, etf: pd.DataFrame, C: pd.DataFrame, V: pd.DataFrame, rf_daily: pd.Series,
             keep: dict | None = None, next_session: pd.Timestamp | None = None) -> pd.DataFrame:
    """batch 6's two stock books and blend_v6, rules frozen, up to the last bar. ``keep`` (optional) receives the stock
    books' daily targets and the blend's parts, for the holdings files. ``next_session`` (the exchange calendar's) lets the
    last bar count as the end of its week or month tonight; without it the picks came out one session after the trade."""
    import copy
    import stock_ls_batch as S4
    import stock_ls_batch6 as S6
    from etf_books_batch import SECTORS, drift_book
    last = bk.index[-1]
    C = C[(C.index <= last)]
    if next_session is not None and len(C) and C.index[-1] == last:
        C = C.reindex(C.index.append(pd.DatetimeIndex([next_session])))    # an empty bar: read only for its date
    V = V.reindex_like(C)
    E, spy = etf[SECTORS].reindex(C.index), etf["SPY"].reindex(C.index)
    s4 = copy.deepcopy(S4.SPEC)
    s4["books"] = copy.deepcopy(S6.SPEC["batch4_books"])
    tg, _ = S4.build_books(C, V, E, spy, s4)
    R = C[next(iter(tg.values())).columns].pct_change(fill_method=None)
    rf = rf_daily.reindex(C.index).fillna(0.0)
    out = {}
    for new, old in S6.SPEC["books_from_batch4"].items():
        out[new] = drift_book(R, tg[old], rf, {c: s4["bps"] for c in R.columns}, {"default": s4["borrow_pa"]}, s4["spread_pa"],
                              s4["books"][old]["lag"])["ret"]
    P = bk[["SPY", "tlt_month_end", "rebal_flow_ls"]].join(pd.DataFrame(out).reindex(bk.index))[S6.SPEC["blend_books"]]
    P = P[P.notna().all(axis=1).cumsum() > 0]
    bl = blend(P, rf_daily.reindex(P.index).fillna(0.0), S6.SPEC["blend"])
    if keep is not None:
        keep.update({"targets": {new: tg[old] for new, old in S6.SPEC["books_from_batch4"].items()},
                     "lags": {new: s4["books"][old]["lag"] for new, old in S6.SPEC["books_from_batch4"].items()}, "parts": P})
    return pd.DataFrame(out).reindex(bk.index).assign(blend_v6=bl["ret"].reindex(bk.index)), bl


def edgar_headers(s) -> dict:
    from abg.stocks.feeds import EDGAR_UA
    return {"User-Agent": getattr(s, "stocks_edgar_user_agent", None) or EDGAR_UA, "Accept-Encoding": "gzip, deflate"}


PAPER_FORMS = {"NT 10-K", "NT 10-Q", "424B5", "8-K", "D"}      # one index read serves every event book (8-K rows name who filed)


def edgar_index(s, data: Path, last: pd.Timestamp) -> tuple[pd.DataFrame, dict]:
    """EDGAR full-index rows for PAPER_FORMS from SIZE_FROM's quarter to ``last``'s, and the SEC's current CIK -> ticker
    map. Finished quarters are cached under paper/sec_index (form_YYYYQq_v2.csv); the running quarter is read live."""
    import httpx
    import sec_events_batch22 as B22
    cache = data / "research" / "paper" / "sec_index"
    cache.mkdir(parents=True, exist_ok=True)
    q = pd.Timestamp(last).to_period("Q")
    frames = []
    with httpx.Client(timeout=120.0, follow_redirects=True) as cl:
        for p in pd.period_range(pd.Timestamp(SIZE_FROM).to_period("Q"), q, freq="Q"):
            f = cache / f"form_{p.year}Q{p.quarter}_v2.csv"
            if f.exists() and p < q:
                frames.append(pd.read_csv(f))
                continue
            r = cl.get(f"https://www.sec.gov/Archives/edgar/full-index/{p.year}/QTR{p.quarter}/form.idx", headers=edgar_headers(s))
            if r.status_code == 200:
                df = B22.parse_index(r.text, PAPER_FORMS)
                frames.append(df)
                if p < q:
                    df.to_csv(f, index=False)
        # the full index runs "through the previous business day"; the SEC posts each day's own list from about 10 PM ET.
        # Without it a filing is first seen after the close the tested rule trades it on (live entry report, Dec 23 2026).
        have = max((pd.to_datetime(f["date"]).max() for f in frames if len(f)), default=pd.Timestamp(last) - pd.offsets.BDay(1))
        topped = []
        for d in pd.bdate_range(have + pd.offsets.BDay(1), pd.Timestamp(last)):
            r = cl.get(f"https://www.sec.gov/Archives/edgar/daily-index/{d.year}/QTR{d.quarter}/form.{d:%Y%m%d}.idx", headers=edgar_headers(s))
            if r.status_code == 200:
                frames.append(B22.parse_index(r.text, PAPER_FORMS))
                topped.append(str(d.date()))
        print(json.dumps({"edgar_index": {"full_index_through": str(have.date()), "daily_lists_added": topped, "wanted_through": str(pd.Timestamp(last).date())}}), flush=True)
        tick = cl.get("https://www.sec.gov/files/company_tickers.json", headers=edgar_headers(s)).json()
    sym_of = {}
    for v in tick.values():
        sym_of.setdefault(int(v["cik_str"]), str(v["ticker"]).upper())
    ix = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=["form", "company", "cik", "date"])
    ix["date"] = pd.to_datetime(ix["date"])
    ix["symbol"] = ix["cik"].map(sym_of)
    return ix, sym_of


def late_filer_book(s, C: pd.DataFrame, V: pd.DataFrame, spy_close: pd.Series, rf_daily: pd.Series, last: pd.Timestamp,
                    ix: pd.DataFrame) -> tuple[pd.Series, pd.DataFrame]:
    """batch 22's late_filer20_short on the paper pool: NT 10-K / NT 10-Q rows of the EDGAR index from SIZE_FROM's
    quarter (the history sizes the mixes' weights; only TRACK_FROM on is scored)."""
    import sec_events_batch22 as B22
    forms = set(B22.SPEC["events"]["late_filer"])
    ev = ix[ix["form"].isin(forms) & ix["symbol"].notna()].drop_duplicates(["symbol", "date"]).sort_values("date")
    C = C[C.index <= last]
    out, _ = B22.event_book(ev[["symbol", "date", "form"]], C, V.reindex_like(C), spy_close.reindex(C.index).ffill(), rf_daily,
                            B22.SPEC["books"]["late_filer20_short"], B22.SPEC["bps"], B22.SPEC["borrow_pa"]["late_filer"])
    return out, ev[["symbol", "date", "form"]]


def formd_book(C: pd.DataFrame, V: pd.DataFrame, spy_close: pd.Series, rf_daily: pd.Series, last: pd.Timestamp,
               ix: pd.DataFrame) -> tuple[pd.Series, pd.DataFrame]:
    """batch 30's formd20_short on the paper pool: Form D rows of the EDGAR index (rules frozen: 2% an event, 20 sessions,
    short gross capped 50%, SPY hedge, borrow 5%)."""
    import sec_events_batch22 as B22
    import sec_supply_batch30 as B30
    forms = set(B30.SPEC["index_forms"]["form_d"])
    ev = ix[ix["form"].astype(str).isin(forms) & ix["symbol"].notna()].drop_duplicates(["symbol", "date"]).sort_values("date")
    C = C[C.index <= last]
    out, _ = B22.event_book(ev[["symbol", "date", "form"]], C, V.reindex_like(C), spy_close.reindex(C.index).ffill(), rf_daily,
                            B30.SPEC["books"]["formd20_short"]["rule"], B22.SPEC["bps"], B30.SPEC["borrow_pa"])
    return out, ev[["symbol", "date", "form"]]


def burn_events(s, data: Path, ev: pd.DataFrame, sym_of: dict, last: pd.Timestamp, max_age_days: int = 7) -> tuple[pd.DataFrame, dict, pd.DataFrame]:
    """batch 62's cash-burn filter on an event table (symbol, date): keep events whose issuer's latest 10-K/10-Q filed on
    or before the event (within 400 days) showed a net loss and negative operating cash flow; also returns the fast burners
    (batch 65: annualised operating cash burn at least a quarter of total assets). Facts come from SEC
    companyfacts (batch 43's parser), cached per CIK under paper/xbrl and refreshed when older than ``max_age_days`` for
    the issuers with an event in the last 90 calendar days (the only ones that can hold a position). Rules frozen."""
    import httpx
    import burn_state_batch62 as B62
    import xbrl_fundamentals_batch43 as B43
    cache = data / "research" / "paper" / "xbrl"
    cache.mkdir(parents=True, exist_ok=True)
    cik_of = {sym: cik for cik, sym in sym_of.items()}
    ev = ev[ev["symbol"].isin(cik_of)].copy()
    ev["date"] = pd.to_datetime(ev["date"])
    recent = set(ev.loc[ev["date"] >= pd.Timestamp(last) - pd.Timedelta(days=90), "symbol"].map(cik_of).astype(int))
    rep = {"events": int(len(ev)), "issuers": int(ev["symbol"].nunique()), "recent_issuers": len(recent), "fetched": 0, "cached": 0, "failed": 0, "missing": 0}
    now = time.time()
    with httpx.Client(timeout=60.0, follow_redirects=True) as cl:
        for cik in sorted(recent):
            f, miss = cache / f"{cik}.csv", cache / f"{cik}.missing"
            fresh = f.exists() and (now - f.stat().st_mtime) < max_age_days * 86400
            if fresh or (miss.exists() and (now - miss.stat().st_mtime) < max_age_days * 86400):
                rep["cached"] += 1
                continue
            time.sleep(0.12)
            try:
                r = cl.get(B43.SPEC["source"]["url"].format(cik=cik), headers=edgar_headers(s))
            except Exception:
                rep["failed"] += 1
                continue
            if r.status_code == 404:
                miss.write_text("404")
                rep["missing"] += 1
                continue
            if r.status_code != 200:
                rep["failed"] += 1
                continue
            try:
                rows = B43.facts_rows(r.json(), cik)
            except Exception:
                rep["failed"] += 1
                continue
            pd.DataFrame(rows, columns=["cik", "field", "tag", "start", "end", "val", "accn", "form", "filed"]).to_csv(f, index=False)
            rep["fetched"] += 1
    files = [cache / f"{cik}.csv" for cik in sorted(set(ev["symbol"].map(cik_of).astype(int))) if (cache / f"{cik}.csv").exists()]
    base = data / "research" / "sec_xbrl" / "filings_batch43.csv"     # the search's point-in-time table for issuers without a fresh cache
    F = pd.read_csv(base, low_memory=False) if base.exists() else pd.DataFrame(columns=["cik", "filed", "net_income", "ocf"])
    if files:
        cols = ["cik", "field", "tag", "start", "end", "val", "accn", "form", "filed"]
        parts = [pd.read_csv(x, dtype={"start": str, "end": str, "accn": str, "form": str, "filed": str}) for x in files]
        parts = [x for x in parts if len(x)]
        if parts:
            df = pd.concat(parts, ignore_index=True)[cols]
            df["end"] = pd.to_datetime(df["end"], errors="coerce")
            df["filed"] = pd.to_datetime(df["filed"], errors="coerce")
            df["start"] = pd.to_datetime(df["start"].replace("", np.nan), errors="coerce")
            df = df.dropna(subset=["end", "filed", "accn"])
            fresh_F = B43.filings(df[df["accn"].str.len() > 0].copy())
            F = pd.concat([F[~F["cik"].isin(set(fresh_F["cik"]))], fresh_F], ignore_index=True)
    import burn_filters_batch65 as B65
    j, srep = B65.state_join(ev[["symbol", "date"]], F, cik_of)     # batch 62's state plus batch 65's burn rate and speed
    rep.update(srep)
    keep = j[j["state"] == "burn"][["symbol", "date"]].sort_values("date")
    fast = j[j["speed"] == "fast"][["symbol", "date"]].sort_values("date")
    return keep, rep, fast


def items_8k_live(s, data: Path, ix: pd.DataFrame, last: pd.Timestamp, lookback_sessions: int = 21, symbols: set | None = None,
                  budget_s: float = 900.0, workers: int = 4) -> list[dict]:
    """8-K rows with their items for companies that filed an 8-K in the last ``lookback_sessions`` sessions (the hold
    is 20), from data.sec.gov submissions (the index itself names no items). Only tickers in ``symbols`` (the paper
    pool) when given. Cached per CIK under paper/sec_8k_live, refreshed only when a company has an 8-K newer than its
    cache, so an interrupted run resumes. ``workers`` threads, each sleeping 0.5 s between requests (at most 8 a second,
    under the SEC's 10). Stops after ``budget_s`` seconds and reports partial; the next run carries on."""
    import httpx
    from concurrent.futures import ThreadPoolExecutor
    import sec_distress_batch23 as B23
    cache = data / "research" / "paper" / "sec_8k_live"
    cache.mkdir(parents=True, exist_ok=True)
    since = pd.Timestamp(last) - pd.tseries.offsets.BDay(lookback_sessions)
    recent = ix[(ix["form"] == "8-K") & (ix["date"] >= since) & ix["symbol"].notna()]
    if symbols is not None:
        recent = recent[recent["symbol"].isin(symbols)]
    newest = recent.groupby("cik")["date"].max()
    rows, todo = [], []
    for cik, d in newest.items():
        f = cache / f"{int(cik)}.json"
        have = json.loads(f.read_text()) if f.exists() else None
        if have is not None and pd.Timestamp(have.get("as_of", "1900-01-01")) >= d:
            rows += [{"cik": int(cik), **r} for r in have["rows"]]
        else:
            todo.append((int(cik), d, have))
    t0, done, failed, partial = time.time(), 0, 0, False
    hdr = edgar_headers(s)
    print(json.dumps({"sec_8k_live": {"companies": int(len(newest)), "cached": int(len(newest) - len(todo)), "to_fetch": len(todo)}}), flush=True)

    def one(job):
        cik, d, have = job
        if time.time() - t0 > budget_s:
            return cik, have, "skipped"
        try:
            time.sleep(0.5)
            with httpx.Client(timeout=60.0, follow_redirects=True) as cl:
                j = cl.get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", headers=hdr).json()
            got = {"as_of": str(d.date()), "rows": B23.rows_8k(j.get("filings", {}).get("recent", {}), str(since.date()))}
            (cache / f"{cik}.json").write_text(json.dumps(got))
            return cik, got, "ok"
        except Exception:
            return cik, have, "failed"

    with ThreadPoolExecutor(max_workers=workers) as ex:
        for i, (cik, got, status) in enumerate(ex.map(one, todo)):
            done += status == "ok"
            failed += status == "failed"
            partial |= status == "skipped"
            if got is not None:
                rows += [{"cik": cik, **r} for r in got["rows"]]
            if (i + 1) % 200 == 0:
                print(json.dumps({"sec_8k_live": {"fetched": done, "failed": failed, "of": len(todo), "seconds": round(time.time() - t0)}}), flush=True)
    print(json.dumps({"sec_8k_live": {"fetched": done, "failed": failed, "of": len(todo), "partial": partial, "rows": len(rows),
                                      "seconds": round(time.time() - t0)}}), flush=True)
    return rows


def dilution_events(s, data: Path, ix: pd.DataFrame, sym_of: dict, last: pd.Timestamp, symbols: set | None = None) -> dict[str, pd.DataFrame]:
    """batch 24's event tables on the paper pool: unregistered sales (8-K item 3.02: batch 23's 8-K store for history,
    live top-up for recent filers) and shelf takedowns (424B5 rows of the index)."""
    rows = []
    store = data / "research" / "sec_8k" / "cik"
    if store.exists():
        for f in store.glob("*.json"):
            for r in json.loads(f.read_text()):
                if r["date"] >= SIZE_FROM:
                    rows.append({"cik": int(f.stem), **r})
    rows += items_8k_live(s, data, ix, last, symbols=symbols)
    k = pd.DataFrame(rows, columns=["cik", "form", "date", "items"])
    k["date"] = pd.to_datetime(k["date"])
    k["symbol"] = k["cik"].map(sym_of)
    k = k[k["symbol"].notna()]
    has302 = k["items"].astype(str).str.split(",").apply(lambda xs: "3.02" in {x.strip() for x in xs})
    unreg = k[has302][["symbol", "date", "form"]].drop_duplicates(["symbol", "date"]).sort_values("date")
    take = ix[(ix["form"] == "424B5") & ix["symbol"].notna()][["symbol", "date", "form"]].drop_duplicates(["symbol", "date"]).sort_values("date")
    return {"unregistered_sale": unreg, "shelf_takedown": take}


def v24_books(bk: pd.DataFrame, ev: dict, C: pd.DataFrame, V: pd.DataFrame, spy_close: pd.Series, rf_daily: pd.Series,
              last: pd.Timestamp) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict]:
    """batch 24's unreg_sale20_short, dilution20_short and blend_v24 (rules frozen) on the paper pool."""
    import sec_dilution_batch24 as B24
    import sec_events_batch22 as B22
    C = C[C.index <= last]
    spy = spy_close.reindex(C.index).ffill()
    out, legs = {}, {}
    for k in ("unreg_sale20_short", "dilution20_short"):
        e = pd.concat([ev[x] for x in B24.SPEC["books"][k]], ignore_index=True).drop_duplicates(["symbol", "date"]).sort_values("date")
        out[k], _ = B22.event_book(e, C, V.reindex_like(C), spy, rf_daily, B24.BOOK, B22.SPEC["bps"], B24.SPEC["borrow_pa"])
        legs[k] = e
    extra = pd.DataFrame(out).reindex(bk.index)
    P = bk[["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short"]].join(extra[["dilution20_short"]])[B24.SPEC["blends"]["blend_v24"]]
    P = P[P.notna().all(axis=1).cumsum() > 0]
    bl = blend(P, rf_daily.reindex(P.index).fillna(0.0), B3["blend"])
    return extra.assign(blend_v24=bl["ret"].reindex(bk.index)), bl, P, legs


def late_filer_targets(ev: pd.DataFrame, C: pd.DataFrame, V: pd.DataFrame, offset: int, rule: dict | None = None) -> pd.Series:
    """Stock weights (negative = short) of late_filer20_short held in the session ``offset`` sessions after C's last
    bar (1 = the next session, 2 = the one after), by batch 22's rule: an event enters on the close of the first
    session after its filing date (k) and is held sessions k+1 to k+hold, 2% each, short gross capped at 50%. A filing
    dated on the last bar has k = the next session, whose price filter is not known yet: the last bar's is used."""
    import sec_events_batch22 as B22
    b, f = rule or B22.SPEC["books"]["late_filer20_short"], B22.SPEC["filters"]
    idx = C.index
    n = len(idx)
    dv = (C * V).rolling(f["dv_window"], min_periods=f["dv_window"]).median()
    w = {}
    for sym, d in zip(ev["symbol"], ev["date"]):
        if sym not in C.columns:
            continue
        k = idx.searchsorted(d, side="right")
        kk = min(k, n - 1)
        px, liq = B22.filter_price(sym, idx[kk], C[sym].iloc[kk]), dv[sym].iloc[kk]
        if not (px >= f["min_price"]) or not (liq >= f["min_dollar_volume"]) or pd.isna(C[sym].iloc[-1]):
            continue
        s_i = n - 1 + offset                                  # index of the session the weight is held in
        if k + 1 <= s_i < k + 1 + b["hold"]:
            w[sym] = w.get(sym, 0.0) + b["per_event"]
    out = pd.Series(w, dtype=float)
    tot = float(out.sum())
    if tot > b["cap"]:
        out = out * b["cap"] / tot
    return -out                                                # side -1


def holdings_events(P: pd.DataFrame, legs_ev: dict, mix_name: str, C: pd.DataFrame, V: pd.DataFrame, close: pd.DataFrame,
                    W: pd.DataFrame, rf_daily: pd.Series, rules: dict | None = None) -> tuple[dict, dict]:
    """Instrument weights of SPY-hedged event books (``legs_ev``: book -> its event table; each book's stock shorts
    plus a SPY hedge of the same gross) and of the mix ``mix_name`` whose parts are P's columns, for the next session
    (live marks) and the one after (decision log), in the shape of holdings()."""
    import paper_orders as PO
    P = P.loc[:P.dropna(how="any").index[-1]]
    d = P.index[-1]
    nxt = close.index[close.index > d]
    if len(nxt) < 2:
        return {}, {}
    s1, s2 = nxt[0], nxt[1]
    Cd = C[C.index <= d]
    Vd = V.reindex_like(Cd)
    legs = {k: {o: late_filer_targets(ev, Cd, Vd, o, (rules or {}).get(k)) for o in (1, 2)} for k, ev in legs_ev.items()}
    _, e_pos = month_pos(close.index)
    tlt_on = pd.Series((e_pos < B3["books"]["tlt_month_end"]["last_days"]).astype(float), index=close.index)
    _, _, carry, _ = PO.mix_weights(P, rf_daily.reindex(P.index).fillna(0.0), B3["blend"])
    book2 = carry
    if e_pos[close.index.get_loc(d)] == 0:
        ex = P.sub(rf_daily.reindex(P.index).fillna(0.0), axis=0)
        row = PO.mix_target(ex, len(P) - 1, B3["blend"], list(P.columns))
        if row is not None:
            book2 = pd.Series(row, index=P.columns)

    def lf(leg: pd.Series) -> dict:
        w = {sym: float(x) for sym, x in leg.items()}
        w["SPY"] = w.get("SPY", 0.0) + float(-leg.sum())      # the hedge
        return {k: round(v, 6) for k, v in w.items() if abs(v) > 1e-9}

    def mix(bw: pd.Series, s: pd.Timestamp, o: int) -> dict:
        w = {"SPY": float(bw.get("SPY", 0.0) + bw.get("rebal_flow_ls", 0.0) * W.at[s, "SPY"]),
             "TLT": float(bw.get("tlt_month_end", 0.0) * tlt_on[s] + bw.get("rebal_flow_ls", 0.0) * W.at[s, "TLT"])}
        for k, lg in legs.items():
            if k not in bw.index:
                continue
            leg = lg[o]
            w["SPY"] += float(bw[k] * -leg.sum())
            for sym, x in leg.items():
                w[sym] = w.get(sym, 0.0) + float(bw[k] * x)
        return {k: round(v, 6) for k, v in w.items() if abs(v) > 1e-9}

    out1 = {**{k: lf(lg[1]) for k, lg in legs.items()}, mix_name: mix(carry, s1, 1)}
    out2 = {**{k: lf(lg[2]) for k, lg in legs.items()}, mix_name: mix(book2, s2, 2)}
    meta = {"as_of": str(d.date()), "for_session": str(s1.date()), "next_for_session": str(s2.date())}
    return {k: {**meta, "weights": v} for k, v in out1.items()}, {"decided_on_close": str(d.date()), "trade_close": str(s1.date()),
                                                                     "for_session": str(s2.date()), "weights": out2}


def holdings_single(ev: pd.DataFrame, rule: dict, name: str, C: pd.DataFrame, V: pd.DataFrame, close: pd.DataFrame,
                    last: pd.Timestamp) -> tuple[dict, dict]:
    """Instrument weights of one SPY-hedged event book that is in no mix (stock shorts plus a SPY hedge of the same
    gross) for the next session and the one after, in the shape of holdings_events()."""
    Cd = C[C.index <= last]
    d = Cd.index[-1]
    nxt = close.index[close.index > d]
    if len(nxt) < 2:
        return {}, {}
    s1, s2 = nxt[0], nxt[1]
    Vd = V.reindex_like(Cd)
    legs = {o: late_filer_targets(ev, Cd, Vd, o, rule) for o in (1, 2)}

    def lf(leg: pd.Series) -> dict:
        w = {sym: float(x) for sym, x in leg.items()}
        w["SPY"] = w.get("SPY", 0.0) + float(-leg.sum())      # the hedge
        return {k: round(v, 6) for k, v in w.items() if abs(v) > 1e-9}

    meta = {"as_of": str(d.date()), "for_session": str(s1.date()), "next_for_session": str(s2.date())}
    return {name: {**meta, "weights": lf(legs[1])}}, {"decided_on_close": str(d.date()), "trade_close": str(s1.date()),
                                                       "for_session": str(s2.date()), "weights": {name: lf(legs[2])}}


def holdings_v23(P: pd.DataFrame, ev: pd.DataFrame, C: pd.DataFrame, V: pd.DataFrame, close: pd.DataFrame, W: pd.DataFrame,
                 rf_daily: pd.Series) -> tuple[dict, dict]:
    return holdings_events(P, {"late_filer20_short": ev}, "blend_v23", C, V, close, W, rf_daily)


def holdings(keep: dict, close: pd.DataFrame, W: pd.DataFrame, rf_daily: pd.Series, suffix: str) -> tuple[dict, dict]:
    """Instrument weights (fraction of the account) held in the next session (for live marks) and, fixed on the last
    close, those for the session after it (for the decision log). Stock legs are the books' targets as traded (drift
    since the last rebalance ignored); the mix's book weights carry their drift (paper_orders.mix_weights)."""
    import paper_orders as PO
    import stock_ls_batch6 as S6
    P = keep["parts"]
    P = P.loc[:P.dropna(how="any").index[-1]]           # the last session every part has a finished bar for
    d = P.index[-1]
    nxt = close.index[close.index > d]
    if len(nxt) < 2:
        return {}, {}
    s1, s2 = nxt[0], nxt[1]
    _, e_pos = month_pos(close.index)
    tlt_on = pd.Series((e_pos < B3["books"]["tlt_month_end"]["last_days"]).astype(float), index=close.index)
    legs1, legs2 = {}, {}
    for k, tg in keep["targets"].items():
        t = tg.reindex(P.index)
        legs1[k] = t.shift(keep["lags"][k]).ffill().loc[d].fillna(0.0)        # traded by the close of d, held in s1
        legs2[k] = t.ffill().loc[d].fillna(0.0) if keep["lags"][k] == 1 else legs1[k]
        legs1[k], legs2[k] = legs1[k][legs1[k] != 0], legs2[k][legs2[k] != 0]
    _, _, carry, _ = PO.mix_weights(P, rf_daily.reindex(P.index).fillna(0.0), S6.SPEC["blend"])
    book2 = carry
    if e_pos[close.index.get_loc(d)] == 0:                                     # a month end: new book targets trade at s1
        ex = P.sub(rf_daily.reindex(P.index).fillna(0.0), axis=0)
        row = PO.mix_target(ex, len(P) - 1, S6.SPEC["blend"], list(P.columns))
        if row is not None:
            book2 = pd.Series(row, index=P.columns)

    def mix(bw: pd.Series, s: pd.Timestamp, legs: dict) -> dict:
        w = {"SPY": float(bw["SPY"] + bw["rebal_flow_ls"] * W.at[s, "SPY"]),
             "TLT": float(bw["tlt_month_end"] * tlt_on[s] + bw["rebal_flow_ls"] * W.at[s, "TLT"])}
        for k, lg in legs.items():
            for sym, x in lg.items():
                w[sym] = w.get(sym, 0.0) + float(bw[k] * x)
        return {k: round(v, 6) for k, v in w.items() if abs(v) > 1e-9}

    out1, out2 = {}, {}
    for k in keep["targets"]:
        out1[k + suffix] = {s_: round(float(x), 6) for s_, x in legs1[k].items()}
        out2[k + suffix] = {s_: round(float(x), 6) for s_, x in legs2[k].items()}
    out1["blend_v6" + suffix], out2["blend_v6" + suffix] = mix(carry, s1, legs1), mix(book2, s2, legs2)
    meta = {"as_of": str(d.date()), "for_session": str(s1.date()), "next_for_session": str(s2.date())}
    return {k: {**meta, "weights": v} for k, v in out1.items()}, {"decided_on_close": str(d.date()), "trade_close": str(s1.date()),
                                                                     "for_session": str(s2.date()), "weights": out2}


def write_holdings(folder: Path, held: dict, dec: dict, close: pd.DataFrame) -> int:
    """holdings_<book>.json for live marks, and one hash-chained decision-log line per book (paper_orders.append_log)."""
    import datetime as dt_
    import hashlib
    from zoneinfo import ZoneInfo
    import paper_orders as PO
    for k, v in held.items():
        (folder / f"holdings_{k}.json").write_text(json.dumps({**v, "gross": round(sum(abs(x) for x in v["weights"].values()), 4),
                                                               "names": len(v["weights"]),
                                                               "note": "stock legs are targets as traded (drift since the last rebalance ignored)"}, indent=1))
    if not dec:
        return 0
    d = pd.Timestamp(dec["decided_on_close"])
    books_ = {}
    for k, w in dec["weights"].items():
        blob = json.dumps(w, sort_keys=True).encode()
        books_[k] = {"holdings_sha256": hashlib.sha256(blob).hexdigest(), "names": len(w), "gross": round(sum(abs(x) for x in w.values()), 4)}
        (folder / f"decided_{k}_{dec['for_session']}.json").write_text(json.dumps({**{x: dec[x] for x in ("decided_on_close", "trade_close", "for_session")},
                                                                                     "weights": w}, indent=1))
    closes = {c: round(float(close.at[d, c]), 4) for c in ("SPY", "TLT") if d in close.index and pd.notna(close.at[d, c])}
    return PO.append_log(folder / PO.LOG_NAME, {**{x: dec[x] for x in ("decided_on_close", "trade_close", "for_session")}, "closes": closes,
                                               "books": books_}, dt_.datetime.now(ZoneInfo("America/New_York")), PO.commit_now())


def noise_lev_long(s, data: Path, idx: pd.DatetimeIndex, rf: pd.Series) -> pd.Series:
    """Batch 29's day leg (noise band on SPY/QQQ traded through UPRO/TQQQ), rules frozen, on the 5-minute store topped up
    from Alpaca SIP. Raises when the store has no finished session for the last day, so a stale leg never scores."""
    import intraday_batch27 as B27
    import intraday_batch29 as B29
    from abg.research_bot.intraday import MinuteStore, backfill
    st = MinuteStore(data / "research_bot" / "minute.sqlite3")
    try:
        if s.alpaca_key_id and s.alpaca_secret_key:
            backfill(st, s.alpaca_key_id, s.alpaca_secret_key, tuple(B29.SYMBOLS), B29.SPEC["since"])
        mats = {x: B27.day_matrices(st.frame(x, B29.SPEC["since"])) for x in B29.SYMBOLS}
    finally:
        st.close()
    b, bps, G, Cs = B29.SPEC["books"]["noise_lev_long"], B29.SPEC["bps_side"], [], []
    for sg in B29.SPEC["signals"]:
        lo, sh = B29.LEV[sg]["long"], B29.LEV[sg]["short"]
        g, c, _ = B29.noise_book(mats[sg], mats[lo], mats[sh], B29.SPEC["lev_factor"], b, bps[lo], bps[sh])
        G.append(g), Cs.append(c)
    g, c = (pd.concat(x, axis=1).fillna(0.0).sum(axis=1) / len(x) for x in (G, Cs))
    last = min(pd.Timestamp(m["days"].max()) for m in mats.values())
    if last < idx[-1]:
        raise RuntimeError(f"5-minute bars end {last.date()}, before the last session {idx[-1].date()}")
    g.index, c.index = pd.to_datetime(g.index), pd.to_datetime(c.index)
    return rf.reindex(idx).fillna(0.0) + g.reindex(idx).fillna(0.0) - c.reindex(idx).fillna(0.0)


def noise_lev_both_short3x(s, data: Path, idx: pd.DatetimeIndex, rf: pd.Series) -> pd.Series:
    """Batch 180's long+short day rule (short UPRO/TQQQ below the band), rules frozen, on the 5-minute store that
    noise_lev_long just topped up. Hindsight variant; on paper by his card (Dec 12 2026), dry run for orders."""
    import noise_short_batch180 as B180
    from abg.research_bot.intraday import MinuteStore
    st = MinuteStore(data / "research_bot" / "minute.sqlite3")
    try:
        syms = B180.SPEC["signals"] + [B180.SPEC["long"][x] for x in B180.SPEC["signals"]]
        mats = {x: B180.B27.day_matrices(st.frame(x, B180.SPEC["since"])) for x in syms}
    finally:
        st.close()
    fee, G, Cs = B180.SPEC["fees_bps"], [], []
    for sg in B180.SPEC["signals"]:
        lx = B180.SPEC["long"][sg]
        g, c, _, _ = B180.noise_both(mats[sg], mats[lx], None, B180.SPEC["bps_side"][lx] + fee, 0.0, "short3x")
        G.append(g), Cs.append(c)
    g, c = (pd.concat(x, axis=1).fillna(0.0).sum(axis=1) / len(x) for x in (G, Cs))
    last = min(pd.Timestamp(m["days"].max()) for m in mats.values())
    if last < idx[-1]:
        raise RuntimeError(f"5-minute bars end {last.date()}, before the last session {idx[-1].date()}")
    g.index, c.index = pd.to_datetime(g.index), pd.to_datetime(c.index)
    return rf.reindex(idx).fillna(0.0) + g.reindex(idx).fillna(0.0) - c.reindex(idx).fillna(0.0)


def noise_day4_both(s, data: Path, idx: pd.DatetimeIndex, rf: pd.Series) -> pd.Series:
    """Batch 190's four-sleeve long+short day book (UPRO, TQQQ, TECL, SOXL), rules frozen, costs from batch 188's file,
    on the 5-minute store topped up from Alpaca SIP. On paper by his card (Dec 12 2026), hindsight."""
    import noise_day4_batch190 as B190
    from abg.research_bot.intraday import MinuteStore, backfill
    bps = B190.bps_table(json.loads((data / "research" / "books" / "batch188.json").read_text()))
    syms = list(B190.SPEC["sleeves"]) + list(B190.SPEC["sleeves"].values())
    st = MinuteStore(data / "research_bot" / "minute.sqlite3")
    try:
        if s.alpaca_key_id and s.alpaca_secret_key:
            backfill(st, s.alpaca_key_id, s.alpaca_secret_key, tuple(syms), B190.SPEC["since"])
        mats = {x: B190.B27.day_matrices(st.frame(x, B190.SPEC["since"])) for x in syms}
    finally:
        st.close()
    last = min(pd.Timestamp(m["days"].max()) for m in mats.values())
    if last < idx[-1]:
        raise RuntimeError(f"5-minute bars end {last.date()}, before the last session {idx[-1].date()}")
    days = pd.DatetimeIndex(sorted(set().union(*(set(pd.to_datetime(m["days"])) for m in mats.values()))))
    g, c, _ = B190.build(mats, days, bps)
    g.index, c.index = pd.to_datetime(g.index), pd.to_datetime(c.index)
    return rf.reindex(idx).fillna(0.0) + g.reindex(idx).fillna(0.0) - c.reindex(idx).fillna(0.0)


def smallaud_events(s, data: Path, ev: pd.DataFrame, sym_of: dict, max_age_days: int = 7) -> pd.DataFrame:
    """Batch 136's rule on paper: keep events whose issuer's latest Form AP filed before the event names an audit firm with
    <= 100 issuer clients over the 365 days before. PCAOB file refreshed when older than max_age_days."""
    import time as _t
    import auditor_batch136 as A136
    store = data / A136.SPEC["source"]["store"]
    if not store.exists() or _t.time() - store.stat().st_mtime > max_age_days * 86400:
        try:
            A136.fetch(s, data)
        except SystemExit as x:                                 # keep the cached file when the download fails
            if not store.exists():
                raise RuntimeError(f"no Form AP file: {x}")
    fa = pd.read_csv(store, parse_dates=["filing_date"])
    cik_of = {sym: cik for cik, sym in sym_of.items()}
    st = A136.auditor_state(ev[["symbol", "date"]].assign(date=lambda d: pd.to_datetime(d["date"])).reset_index(drop=True), fa, cik_of)
    return st[st["small"]][["symbol", "date"]].sort_values("date")


def namechg_paper(s, data: Path, kept: set, end: pd.Timestamp) -> pd.DataFrame:
    """Batch 128's name-change events up to today: Alpaca name_change rows for the last 400 days merged into the batch's
    cache (research/alpaca_ca/name_changes.csv), then batch 128's own event rule (one per company per 365 days)."""
    import httpx
    import namechg_batch128 as B128
    f = data / "research" / "alpaca_ca" / "name_changes.csv"
    old = pd.read_csv(f) if f.exists() else pd.DataFrame(columns=["old_symbol", "new_symbol", "process_date"])
    ah = {"APCA-API-KEY-ID": s.alpaca_key_id or "", "APCA-API-SECRET-KEY": s.alpaca_secret_key or ""}
    rows, token = [], None
    with httpx.Client(timeout=60.0) as cl:
        while True:
            p = {"types": "name_change", "start": str((end - pd.Timedelta(days=400)).date()), "end": str(end.date()), "limit": 1000}
            r = cl.get(B128.SPEC["source"]["url"], params={**p, **({"page_token": token} if token else {})}, headers=ah)
            r.raise_for_status()
            js = r.json()
            rows += [{"old_symbol": x.get("old_symbol"), "new_symbol": x.get("new_symbol"), "process_date": x.get("process_date")}
                     for x in (js.get("corporate_actions") or {}).get("name_changes") or []]
            token = js.get("next_page_token")
            if not token:
                break
    nc = pd.concat([old, pd.DataFrame(rows, columns=old.columns)], ignore_index=True).dropna(subset=["process_date"]).drop_duplicates()
    ev, _ = B128.namechg_events(nc, kept, end, pd.DataFrame(columns=["symbol", "date"]))
    return ev["all"]


def cross_mixes(data: Path) -> dict:
    """Batch 112's two mixes on paper (Lab "Approve for paper", Dec 8 2026): the 2.0 short book's paper return plus 0.5 x
    each futures paper book's return (those are already over cash: 0 on a flat day). Reads the files written earlier in
    this run; a missing part raises, so the mix is skipped, never half-built. Futures land later than stocks, so a mix ends
    on the last day every part has: a day a part has not reported is not in data, never a 0% day."""
    import cross_mix_batch112 as B112
    import cross_mix_batch114 as B114                    # mix_v114b: owner's card Dec 8 2026 ("Yes, on paper (veto)"), same overlay rule
    folder = data / "research" / "paper"
    rd = lambda b: pd.read_csv(folder / f"{b}.csv", index_col=0, parse_dates=True).iloc[:, 0].astype(float)  # noqa: E731
    import cross_mix_batch120 as B120                    # mix_v120b: owner's card Dec 8 2026, on the exam-passed x15_hfit anchor
    import cross_mix_batch132 as B132                    # mix_v132a/b: Toluwani "yes" Dec 8 2026 (hindsight, soft-drop band -22.4%/-23.2%)
    import cross_mix_batch154 as B154                    # mix_v154a/b: Toluwani's card Dec 8 2026 ("Both on paper, labelled hindsight")
    import cross_mix_batch156 as B156                    # mix_v156a/b: Toluwani's card Dec 8 2026 ("Both on paper, labelled hindsight")
    import cross_mix_batch158 as B158                    # mix_v158b only: Toluwani's card Dec 8 2026 ("Yes, on paper, labelled hindsight")
    out = {}
    mixes = {**{k: (B112.ANCHOR, w) for k, w in {**B112.SPEC["mixes"], **B114.SPEC["mixes"]}.items()},   # mix_v114a: Lab "Approve for paper", Dec 8 2026
             **{k: (B120.ANCHOR, w) for k, w in B120.SPEC["mixes"].items()},
             **{k: (B132.ANCHOR, {("namechg20_short_xs" if p == "namechg20_short" else p): v for p, v in w.items()}) for k, w in B132.SPEC["mixes"].items()},
             **{k: (m["anchor"], m["w"]) for k, m in B154.SPEC["mixes"].items()},
             **{k: (m["anchor"], {("namechg20_short_xs" if p == "namechg20_short" else p): v for p, v in m["w"].items()}) for k, m in B156.SPEC["mixes"].items()},
             **{k: (m["anchor"], {("namechg20_short_xs" if p == "namechg20_short" else p): v for p, v in m["w"].items()}) for k, m in B158.SPEC["mixes"].items() if k == "mix_v158b"}}
    for name, (an, w) in mixes.items():
        anchor = rd(an).dropna()
        r = anchor.copy()
        for k, wk in w.items():
            p = rd(k).dropna()
            r = (r + wk * p.reindex(anchor.index).fillna(0.0)).loc[:p.index[-1]]     # 0 only before a part's first day or on a day it sat out
        rec = {"book": name, "paper_only": True, "sent_to_broker": False, "track_from": str(r.index[0].date()) if len(r) else TRACK_FROM,
               "as_of": str(r.index[-1].date()) if len(r) else None, "sessions": len(r),
               "total_return": round(float((1 + r).prod() - 1), 6) if len(r) else None, "parts": {an: 1.0, **w},
               "tier": "hindsight mix, owner's pick (not a pass)" + ("; back-test drop in the soft band (-20% to -25%): paper only, size halves at -15% from peak" if name in B132.SPEC["mixes"] else ""),
               "words": f"{an} plus " + ", ".join(f"{v} x {k}" for k, v in w.items()) + f" as a margin overlay on the same capital (batch {name[5:8]}, parts picked from results)."}
        (folder / f"{name}.json").write_text(json.dumps(rec, indent=1, default=str))
        r.rename("ret").rename_axis("day").to_csv(folder / f"{name}.csv", header=True)
        out[name] = rec["total_return"]
    return out


def score(r: pd.Series, rf: pd.Series, name: str) -> dict:
    r = r.dropna()
    if r.empty:
        return {"sessions": 0, "note": "no sessions yet"}
    ex = r - rf.reindex(r.index).fillna(0.0)
    eq = (1 + r).cumprod()
    sh = float(ex.mean() / ex.std() * math.sqrt(252)) if len(r) > 20 and ex.std() > 0 else None
    yrs = len(r) / 252
    months = r.index.to_period("M").nunique()
    flags = []
    if name in ("blend_flow_long", "blend_v6", "blend_v6_clean") and float((eq / eq.cummax() - 1).min()) < KILL["blend_max_dd"]:
        flags.append("blend fell more than 15% from its peak")
    if months >= KILL["after_months"] and sh is not None and BACKTEST_10Y.get(name) is not None and sh < BACKTEST_10Y[name] - 2 * KILL["se_1y"]:
        flags.append("12-month Sharpe under the kill band")
    return {"sessions": int(len(r)), "from": str(r.index[0].date()), "to": str(r.index[-1].date()),
            "total_return": round(float(eq.iloc[-1] - 1), 5), "sharpe_so_far": None if sh is None else round(sh, 2),
            "sharpe_std_error": round(math.sqrt((1 + (sh or 0) ** 2 / 2) / yrs), 2),
            "max_drawdown": round(float((eq / eq.cummax() - 1).min()), 4), "backtest_10y_sharpe": BACKTEST_10Y.get(name),   # not in data for books added after Dec 4
            "flags": flags, "status": "kill band hit" if flags else "ok",
            "note": "a Sharpe over a few months says almost nothing; the kill band is the check that matters"}


def snapshot(folder: Path, day: str) -> dict:
    """Keeps every book's daily record as first written, so a later rewrite of a past day shows (his yes, Dec 11 2026).
    Each run rebuilds the records from bars, and late filings can change days already scored. This copies tonight's
    day,ret files to research/paper/snapshots/<day>/ and adds only days not seen before to snapshots/first_seen.json
    ({book: {day: ret}}, never overwritten). Display reads it (paper_desk.paper_lessons); nothing is retuned from it."""
    import csv
    import shutil
    snaps = folder / "snapshots"
    dest = snaps / day
    dest.mkdir(parents=True, exist_ok=True)
    fs = snaps / "first_seen.json"
    first = json.loads(fs.read_text()) if fs.exists() else {}
    n = 0
    for f in sorted(folder.glob("*.csv")):
        with f.open() as fh:
            rows = list(csv.reader(fh))
        if not rows or rows[0][1:2] != ["ret"]:              # book records only (day,ret[,...]); headers may lack "day"
            continue
        shutil.copy2(f, dest / f.name)
        seen = first.setdefault(f.stem, {})
        for r in rows[1:]:
            try:
                seen.setdefault(r[0][:10], float(r[1]))
            except (IndexError, ValueError):
                continue
        n += 1
    tmp = fs.with_suffix(".tmp")
    tmp.write_text(json.dumps(first, separators=(",", ":")))
    tmp.replace(fs)                                          # never a half-written file
    return {"books": n, "copied_to": str(dest)}


def windows(close: pd.DataFrame, W: pd.DataFrame, today: pd.Timestamp) -> dict:
    """Month-end windows from TRACK_FROM: entry close, held days, and each book's return per window once done."""
    out = []
    _, e_pos = month_pos(close.index)
    per = close.index.to_period("M")
    for p in sorted(set(per)):
        days = close.index[per == p]
        if days[-1] < pd.Timestamp(TRACK_FROM) or len(days) < 7:
            continue
        held = days[-5:]
        entry = days[-6]
        w = W.loc[held[0]]
        side = "not set yet" if (w == 0).all() else ("long TLT / short SPY" if w["TLT"] > 0 else "long SPY / short TLT")
        row = {"month": str(p), "signal_close": str(days[-7].date()), "entry_close": str(entry.date()),
               "exit_close": str(days[-1].date()), "rebal_flow_side": side}
        if held[-1] <= today and close.loc[[entry, held[-1]]].notna().all().all():
            row["tlt_window_return"] = round(float(close.at[held[-1], "TLT"] / close.at[entry, "TLT"] - 1), 5)
            row["status"] = "done"
        else:
            row["status"] = "upcoming" if entry > today else "in progress"
        out.append(row)
    return out


def hold_paper_lock(root: Path = ROOT):
    """Hold .git/abg-paper.lock for the whole run, so the ops tick and the batch runner skip their pull of this checkout
    until the run ends (Dec 7 2026: a pull mid-run swapped the modules the run imports later). Freed on exit, even a crash."""
    import fcntl
    fh = (root / ".git" / "abg-paper.lock").open("w")
    fcntl.flock(fh, fcntl.LOCK_EX)                         # waits only while a pull is in progress
    return fh



def futures_pass(data: Path, today: pd.Timestamp) -> None:
    """The Databento steps, then the mixes and the snapshot that read their files. Run alone with --futures later in the
    evening (Databento answered 422 for the day at 17:15 ET, so NQ books landed a day late); never blocks the run."""
    try:                                   # TB-ICT validated signals: forward paper exam (his card, Dec 7 2026); never blocks the run
        import paper_tb_validated
        paper_tb_validated.main()
    except Exception as e:                 # noqa: BLE001
        print(json.dumps({"tb_validated": f"not updated ({type(e).__name__}: {str(e)[:160]})"}))
    try:                                   # NQ first-hour follow (batch 84): forward paper, his yes Dec 7 2026; never blocks the run
        import paper_fut_first60
        paper_fut_first60.main()
    except Exception as e:                 # noqa: BLE001
        print(json.dumps({"fut_first60_follow": f"not updated ({type(e).__name__}: {str(e)[:160]})"}))
    try:                                   # fast sleeve test (his yes, Dec 23 2026): reads the two files above; never blocks the run
        import paper_fast_sleeve
        paper_fast_sleeve.main()
    except Exception as e:                 # noqa: BLE001
        print(json.dumps({"fast_sleeve_r05": f"not updated ({type(e).__name__}: {str(e)[:160]})"}))
    try:                                   # pitch watch books (his card, Dec 29 2026): the desk's own pitches, forward; never blocks the run
        import paper_pitch_books
        paper_pitch_books.main()
    except Exception as e:                 # noqa: BLE001
        print(json.dumps({"pitch_books": f"not updated ({type(e).__name__}: {str(e)[:160]})"}))
    try:                                   # AI forward test, part B (his card, Dec 29 2026): empty until votes are registered; never blocks the run
        import paper_ai_book
        paper_ai_book.main()
    except Exception as e:                 # noqa: BLE001
        print(json.dumps({"ai_books": f"not updated ({type(e).__name__}: {str(e)[:160]})"}))
    try:                                   # batch 112's stock + futures mixes, after both sides wrote their files; never blocks the run
        print(json.dumps({"cross_mixes": cross_mixes(data)}))
    except Exception as e:                 # noqa: BLE001
        print(json.dumps({"cross_mixes": f"not updated ({type(e).__name__}: {str(e)[:160]})"}))
    try:                                   # tonight's records as first written, after every writer above; never blocks the run
        print(json.dumps({"snapshot": snapshot(data / "research" / "paper", str(today.date()))}))
    except Exception as e:                 # noqa: BLE001
        print(json.dumps({"snapshot": f"not written ({type(e).__name__}: {str(e)[:160]})"}))


def main() -> None:
    _lock = hold_paper_lock()                              # noqa: F841  kept open until the process ends
    sys.path.insert(0, str(ROOT))
    import httpx
    from overlay_test import tbill
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    late_pass = "--futures" in sys.argv
    if late_pass:                                          # overnight: futures first, then the stock books once more, now that the
        futures_pass(data, pd.Timestamp(dt.datetime.now(ZoneInfo("America/New_York")).date()))   # SEC's list for the day is out
        print(json.dumps({"late_pass": "stock books again with the day's SEC list; a decision whose names changed is revised before its close"}), flush=True)
    ah = {"APCA-API-KEY-ID": s.alpaca_key_id or "", "APCA-API-SECRET-KEY": s.alpaca_secret_key or ""}
    today = pd.Timestamp(dt.date.today())
    with httpx.Client(timeout=60.0) as cl:
        cal = calendar(cl, ah, SIZE_FROM, (today + pd.Timedelta(days=62)).date().isoformat())
        from etf_books_batch import SECTORS
        px = bars(cl, ah, ["SPY", "TLT", "IEF", "LQD"] + SECTORS, SIZE_FROM)
    now_ny = dt.datetime.now(ZoneInfo("America/New_York"))
    today = pd.Timestamp(now_ny.date())
    if now_ny.time() < dt.time(16, 20):                    # before the close today's bar is unfinished: leave it out
        px = px[px.index < today]
    month_end = cal[cal.to_period("M") <= (today + pd.offsets.MonthEnd(1)).to_period("M")]
    close = px.reindex(month_end)                          # future sessions NaN, so month positions are right
    rf = (tbill(data / "research" / "dtb3.csv").reindex(close.index).ffill().fillna(0.0) / 252)
    bk, bl, W = books(close[["SPY", "TLT"]], rf)
    names = ["tlt_month_end", "rebal_flow_ls", "blend_flow_long"]
    if {"IEF", "LQD"} <= set(close.columns) and close[["IEF", "LQD"]].notna().any().all():
        bk = bk.join(bond_me(close[["IEF", "LQD"]], rf).rename("bond_me_ief_lqd"))
        names.append("bond_me_ief_lqd")
    cyc = ["SPY", "XLY", "XLK", "XLI", "XLU", "XLP"]
    if set(cyc) <= set(close.columns) and close[cyc].notna().any().all():      # watch book (his Dec 26 2026 direction); never blocks the run
        try:
            bk = bk.join(cyc_def_watch(close[cyc], rf).rename("cyc_def_spy"))
            names.append("cyc_def_spy")
        except Exception as e:
            print(json.dumps({"cyc_def_spy": "skipped", "error": f"{type(e).__name__}: {str(e)[:200]}"}), flush=True)
    bl6, bl6c, bl23, bl24, bl25, bl32, legs24, stock_error, pool_rep = None, None, None, None, None, None, None, None, {}
    mood_now = pool_C = None
    fd_ev = fb_ev = ub_ev = ur_ev = ff_ev = hg_ev = hu_ev = sa_ev = hu15_w = hu15d_w = None
    efit_w: dict = {}
    mix_parts: dict = {}                                  # blend -> last month-end part weights (live marks)
    v6_names = ("resid_rev_weekly_x", "resid_mom_monthly_x", "blend_v6")
    if "--light" not in sys.argv:
        cache = data / "research" / "paper"
        cache.mkdir(parents=True, exist_ok=True)
        names += ["resid_rev_weekly_x", "resid_mom_monthly_x", "blend_v6"] + [f"{x}_clean" for x in v6_names]
        try:
            last_done = px.index[-1]                       # px already ends at the last finished session (today's bar only after 16:20 ET)
            C, V, pool_rep = stock_bars(s, cache, last_done)
            import sec_events_batch22 as B22
            B22.QUOTED = raw_closes(s, cache, last_done)      # the $2 and $5 filters test the price quoted that day (his yes, Dec 25 2026)
            pool_C = C
            print(json.dumps({"pool": {k: (len(v) if k == "not_clean" else v) for k, v in pool_rep.items()}}), flush=True)
            keep_old, keep_new = {}, {}
            nxt = next(iter(close.index[close.index > bk.index[-1]]), None)
            extra, bl6 = v6_books(bk, px, C, V, rf, keep_old, nxt)
            bk = bk.join(extra)
            excl = set(pool_rep.get("not_clean") or [])                     # batch 21's clean pool: companies only
            rf_ = data / "research" / "wide_clean" / "removed.csv"
            if rf_.exists():
                excl |= set(pd.read_csv(rf_)["symbol"].astype(str))
            pool_rep["not_clean_count"] = len(excl)
            extra_c, bl6c = v6_books(bk[["SPY", "tlt_month_end", "rebal_flow_ls"]], px, C[[c for c in C.columns if c not in excl]], V, rf, keep_new, nxt)
            bk = bk.join(extra_c.add_suffix("_clean"))
            try:                                                   # batch 22's late-filer short, rules frozen
                Cc = C[[c for c in C.columns if c not in excl]]
                ix, sym_of = edgar_index(s, data, bk.index[-1])
                lf, lf_ev = late_filer_book(s, Cc, V, px["SPY"], rf, bk.index[-1], ix)
                bk = bk.join(lf.rename("late_filer20_short"))
                names.append("late_filer20_short")
                try:                                               # batch 30's Form D short, rules frozen (in no mix yet)
                    fd, fd_ev = formd_book(Cc, V, px["SPY"], rf, bk.index[-1], ix)
                    bk = bk.join(fd.rename("formd20_short"))
                    names.append("formd20_short")
                except Exception as e:
                    fd_ev = None
                    print(json.dumps({"formd20_short": "failed", "error": f"{type(e).__name__}: {str(e)[:200]}"}), flush=True)
                P23 = bk[["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short"]]          # batch 23's mix, rules frozen
                P23 = P23[P23.notna().all(axis=1).cumsum() > 0]
                bl23 = blend(P23, rf.reindex(P23.index).fillna(0.0), B3["blend"])
                bk = bk.join(bl23["ret"].rename("blend_v23"))
                names.append("blend_v23")
                try:                                               # batch 24's share-sale short and blend_v24, rules frozen
                    ev24 = dilution_events(s, data, ix, sym_of, bk.index[-1], symbols=set(Cc.columns))
                    x24, bl24, P24, legs24 = v24_books(bk, ev24, Cc, V, px["SPY"], rf, bk.index[-1])
                    bk = bk.join(x24)
                    names += ["unreg_sale20_short", "dilution20_short", "blend_v24"]
                    P25 = bk[["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short", "unreg_sale20_short"]]   # batch 25's mix, rules frozen
                    P25 = P25[P25.notna().all(axis=1).cumsum() > 0]
                    bl25 = blend(P25, rf.reindex(P25.index).fillna(0.0), B3["blend"])
                    bk = bk.join(bl25["ret"].rename("blend_v25a"))
                    names.append("blend_v25a")
                    try:                                              # batch 31's mood_overlay on blend_v25a (Lab "Approve for paper", Dec 7 2026), rules frozen, untested
                        import mood_batch31 as M31
                        mo = M31.daily_overlay(data, bk.index[-1])
                        a = mo["applied"].reindex(bk.index).ffill().fillna(1.0)
                        mr = a * bk["blend_v25a"] + (1 - a) * rf.reindex(bk.index).fillna(0.0) - mo.attrs.get("bps_per_unit", 12.0) / 1e4 * a.diff().abs().fillna(0.0)
                        bk = bk.join(mr.where(bk["blend_v25a"].notna()).rename("mood_overlay"))
                        names.append("mood_overlay")
                        mood_now = {"applied": float(a.iloc[-1]), "decided": float(mo["decided"].iloc[-1]), "stale": bool(mo.attrs.get("stale", False)),
                                    "last_mood_day": str(mo.attrs.get("last_mood_day")), "warning": mo.attrs.get("warning")}
                        print(json.dumps({"mood_overlay": mood_now}, default=str), flush=True)
                    except Exception as e:                            # noqa: BLE001  never blocks the other books
                        print(json.dumps({"mood_overlay": f"not updated ({type(e).__name__}: {str(e)[:160]})"}), flush=True)
                    try:                                              # batch 29's day leg and blend_v29 (Lab "Approve for paper", Dec 5 2026), rules frozen, hindsight
                        bk = bk.join(noise_lev_long(s, data, bk.index, rf).rename("noise_lev_long"))
                        P29 = bk[["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short", "unreg_sale20_short", "noise_lev_long"]]
                        P29 = P29[P29.notna().all(axis=1).cumsum() > 0]
                        bl29 = blend(P29, rf.reindex(P29.index).fillna(0.0), B3["blend"])
                        bk = bk.join(bl29["ret"].rename("blend_v29"))
                        mix_parts["blend_v29"] = bl29.attrs.get("last_target")
                        names += ["noise_lev_long", "blend_v29"]
                    except Exception as e:                            # noqa: BLE001  never blocks the other books
                        print(json.dumps({"blend_v29": f"not updated ({type(e).__name__}: {str(e)[:160]})"}), flush=True)
                    try:                                              # batch 180's long+short day book (his card Dec 12 2026, hindsight), rules frozen
                        bk = bk.join(noise_lev_both_short3x(s, data, bk.index, rf).rename("noise_lev_both_short3x"))
                        names.append("noise_lev_both_short3x")
                        r0 = rf.reindex(bk.index).fillna(0.0)          # batch 192 sizes (owner veto, Dec 12 2026): weights and costs scale exactly
                        for k in (2, 3):
                            bk = bk.join((r0 + k * (bk["noise_lev_both_short3x"] - r0)).rename(f"noise_lev_both_short3x_x{k}"))
                            names.append(f"noise_lev_both_short3x_x{k}")
                    except Exception as e:                            # noqa: BLE001  never blocks the other books
                        print(json.dumps({"noise_lev_both_short3x": f"not updated ({type(e).__name__}: {str(e)[:160]})"}), flush=True)
                    try:                                              # batch 190's four-ETF day book + 2x / 3x (his card Dec 12 2026, hindsight)
                        bk = bk.join(noise_day4_both(s, data, bk.index, rf).rename("noise_day4_both"))
                        names.append("noise_day4_both")
                        r0 = rf.reindex(bk.index).fillna(0.0)
                        for k in (2, 3):
                            bk = bk.join((r0 + k * (bk["noise_day4_both"] - r0)).rename(f"noise_day4_both_x{k}"))
                            names.append(f"noise_day4_both_x{k}")
                    except Exception as e:                            # noqa: BLE001  never blocks the other books
                        print(json.dumps({"noise_day4_both": f"not updated ({type(e).__name__}: {str(e)[:160]})"}), flush=True)
                    if fd_ev is not None:                             # batch 32's mix (v25a parts + Form D short), rules frozen, hindsight
                        P32 = bk[["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short", "unreg_sale20_short", "formd20_short"]]
                        P32 = P32[P32.notna().all(axis=1).cumsum() > 0]
                        bl32 = blend(P32, rf.reindex(P32.index).fillna(0.0), B3["blend"])
                        bk = bk.join(bl32["ret"].rename("blend_v32"))
                        names.append("blend_v32")
                        try:                                          # batch 58's mix = v32 parts + batch 57's crowding book (Lab "Approve for paper", Dec 7 2026), rules frozen, hindsight, untested
                            import crowd_paper as CP
                            Cw, Vw = Cc.iloc[-CP.SESSIONS:], V.reindex(columns=Cc.columns).iloc[-CP.SESSIONS:]
                            cp_rep = CP.fetch_recent(s, data, set(Cc.columns), Cw.index[-1])
                            Sv, Tv = CP.load_recent(data, Cw)
                            sup = pd.concat([fd_ev[["symbol", "date"]], lf_ev[["symbol", "date"]]]
                                            + ([legs24["unreg_sale20_short"][["symbol", "date"]]] if legs24 is not None and "unreg_sale20_short" in legs24 else []), ignore_index=True)
                            cg, cg_inf = CP.book(Cw, Vw, px["SPY"], rf, sup, Sv, Tv)
                            st = data / "research" / "books" / "batch57_crowd_guard63_short.csv"
                            if st.exists():                           # rebuild check against the stored back-test where both exist (after warm-up)
                                a_, b_ = cg.iloc[300:].align(pd.read_csv(st, index_col=0, parse_dates=True)["ret"], join="inner")
                                ok_ = a_.notna() & b_.notna()
                                cg_inf["corr_with_stored"] = round(float(a_[ok_].corr(b_[ok_])), 3) if ok_.sum() > 60 else None
                            print(json.dumps({"crowd_guard63_short": {**cg_inf, "finra": cp_rep}}, default=str), flush=True)
                            bk = bk.join(cg.rename("crowd_guard63_short"))
                            P58 = bk[["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short", "unreg_sale20_short", "formd20_short", "crowd_guard63_short"]]
                            P58 = P58[P58.notna().all(axis=1).cumsum() > 0]
                            bl58 = blend(P58, rf.reindex(P58.index).fillna(0.0), B3["blend"])
                            bk = bk.join(bl58["ret"].rename("blend_v58"))
                            mix_parts["blend_v58"] = bl58.attrs.get("last_target")
                            names += ["crowd_guard63_short", "blend_v58"]
                        except Exception as e:                        # noqa: BLE001  never blocks the other books
                            print(json.dumps({"blend_v58": f"not updated ({type(e).__name__}: {str(e)[:160]})"}), flush=True)
                except Exception as e:
                    print(json.dumps({"blend_v24": "failed", "error": f"{type(e).__name__}: {str(e)[:200]}"}), flush=True)
                try:                                               # batch 62's cash-burn variants (Toluwani Dec 7 2026: on paper while the exam runs)
                    import burn_state_batch62 as B62
                    import sec_events_batch22 as B22
                    Cd = Cc[Cc.index <= bk.index[-1]]
                    spy_d = px["SPY"].reindex(Cd.index).ffill()
                    if fd_ev is not None:
                        fb_ev, fb_rep, ff_ev = burn_events(s, data, fd_ev, sym_of, bk.index[-1])
                        fb, _ = B22.event_book(fb_ev, Cd, V.reindex_like(Cd), spy_d, rf, B62.SPEC["rule"], B22.SPEC["bps"], B62.SPEC["borrow_pa"])
                        bk = bk.join(fb.rename("formd_burn20_short"))
                        names.append("formd_burn20_short")
                        print(json.dumps({"formd_burn20_short": fb_rep}), flush=True)
                        ff, _ = B22.event_book(ff_ev, Cd, V.reindex_like(Cd), spy_d, rf, B62.SPEC["rule"], B22.SPEC["bps"], B62.SPEC["borrow_pa"])
                        bk = bk.join(ff.rename("formd_fastburn20_short"))       # batch 65's fast-burner variant, exam passed Dec 7 2026
                        names.append("formd_fastburn20_short")
                        ff2, _ = B22.event_book(ff_ev, Cd, V.reindex_like(Cd), spy_d, rf, {**B62.SPEC["rule"], "per_event": 0.04, "cap": 1.0}, B22.SPEC["bps"], B62.SPEC["borrow_pa"])
                        bk = bk.join(ff2.rename("formd_fastburn20_short_x2"))   # batch 94's 2x size (Toluwani's yes, Dec 7 8:36 PM ET)
                        names.append("formd_fastburn20_short_x2")
                        print(json.dumps({"formd_fastburn20_short": {"events": int(len(ff_ev)), "issuers": int(ff_ev["symbol"].nunique())}}), flush=True)
                        import serial_raise_batch71 as B71
                        fd_s = fd_ev[["symbol", "date"]].copy().reset_index(drop=True)
                        fd_s["date"] = pd.to_datetime(fd_s["date"])
                        hg_ev = pd.concat([fb_ev[["symbol", "date"]], fd_s[B71.repeat_flag(fd_s, 365).astype(bool)]]).drop_duplicates(["symbol", "date"]).sort_values("date")
                        hg, _ = B22.event_book(hg_ev, Cd, V.reindex_like(Cd), spy_d, rf, B62.SPEC["rule"], B22.SPEC["bps"], B62.SPEC["borrow_pa"])
                        bk = bk.join(hg.rename("formd_hungry20_short"))         # batch 81's hungry-issuer variant (burn OR repeat raise), exam passed Dec 7 2026
                        names.append("formd_hungry20_short")
                        print(json.dumps({"formd_hungry20_short": {"events": int(len(hg_ev)), "issuers": int(hg_ev["symbol"].nunique())}}), flush=True)
                        import hedge_fit_batch100 as B100
                        import downside_fit_batch102 as B102                # Lab "Approve for paper" presses on the test site, Dec 8 2026 (rules frozen)
                        ff3, _ = B22.event_book(ff_ev, Cd, V.reindex_like(Cd), spy_d, rf, B102.SHORT20_X3, B22.SPEC["bps"], B62.SPEC["borrow_pa"])
                        for en, ov in (("formd_fastburn20_short_x3", None), ("formd_fastburn20_short_x3_bfit", B100.overlay), ("formd_fastburn20_short_x3_dfit", B102.overlay)):
                            if ov is None:
                                bk = bk.join(ff3.rename(en))
                            else:
                                ro, efit_w[en] = ov(ff3, spy_d.pct_change(fill_method=None), rf)
                                bk = bk.join(ro.rename(en))
                            names.append(en)
                        import expanding_fit_batch108 as B108               # batch 108's all-history down-month hedge (owner veto, Dec 7 9:33 PM ET)
                        for en, ev_e, pe, cp in (("formd_fastburn20_short_x3_efit", ff_ev, 0.06, 1.5), ("formd_hungry20_short_x2_efit", hg_ev, 0.04, 1.0)):
                            be, _ = B22.event_book(ev_e, Cd, V.reindex_like(Cd), spy_d, rf, {**B62.SPEC["rule"], "per_event": pe, "cap": cp}, B22.SPEC["bps"], B62.SPEC["borrow_pa"])
                            be, efit_w[en] = B108.overlay(be, spy_d.pct_change(fill_method=None), rf)
                            bk = bk.join(be.rename(en))
                            names.append(en)
                        import hybrid_union_batch118 as B118                # batch 122: same books, down-day-beta warm-up; exam_fhfit PASSED -> auto-paper (Dec 8 2026)
                        for en, ev_e, pe, cp in (("formd_fastburn20_short_x3_hfit", ff_ev, 0.06, 1.5), ("formd_hungry20_short_x2_hfit", hg_ev, 0.04, 1.0)):
                            be, _ = B22.event_book(ev_e, Cd, V.reindex_like(Cd), spy_d, rf, {**B62.SPEC["rule"], "per_event": pe, "cap": cp}, B22.SPEC["bps"], B62.SPEC["borrow_pa"])
                            be, efit_w[en] = B118.overlay(be, spy_d.pct_change(fill_method=None), rf)
                            bk = bk.join(be.rename(en))
                            names.append(en)
                    if legs24 is not None and "unreg_sale20_short" in legs24:
                        ub_ev, ub_rep, _ = burn_events(s, data, legs24["unreg_sale20_short"], sym_of, bk.index[-1])
                        ub, _ = B22.event_book(ub_ev, Cd, V.reindex_like(Cd), spy_d, rf, B62.SPEC["rule"], B22.SPEC["bps"], B62.SPEC["borrow_pa"])
                        bk = bk.join(ub.rename("unreg_burn20_short"))
                        names.append("unreg_burn20_short")
                        print(json.dumps({"unreg_burn20_short": ub_rep}), flush=True)
                        import serial_raise_batch71 as B71                  # batch 71's repeat 3.02 short, rules frozen (Lab "Approve for paper", Dec 7 2026)
                        u = legs24["unreg_sale20_short"][["symbol", "date"]].assign(date=lambda d: pd.to_datetime(d["date"])).drop_duplicates().sort_values("date").reset_index(drop=True)
                        ur_ev = u[B71.repeat_flag(u, B71.SPEC["repeat_days"]).astype(bool)]
                        ur, _ = B22.event_book(ur_ev, Cd, V.reindex_like(Cd), spy_d, rf, B71.SPEC["books"]["unreg_repeat20_short"]["rule"], B22.SPEC["bps"], B71.SPEC["borrow_pa"])
                        bk = bk.join(ur.rename("unreg_repeat20_short"))
                        names.append("unreg_repeat20_short")
                        print(json.dumps({"unreg_repeat20_short": {"events": int(len(ur_ev)), "issuers": int(ur_ev["symbol"].nunique())}}), flush=True)
                    if hg_ev is not None and legs24 is not None:           # batch 92's union: hungry Form D + late filers by burners or recent raisers
                        lb_ev, _, _ = burn_events(s, data, lf_ev, sym_of, bk.index[-1])
                        lfs = lf_ev[["symbol", "date"]].drop_duplicates().assign(date=lambda d: pd.to_datetime(d["date"])).reset_index(drop=True)
                        rz = pd.concat([fd_ev[["symbol", "date"]], ev24["unregistered_sale"][["symbol", "date"]], ev24["shelf_takedown"][["symbol", "date"]]])
                        rz = rz.drop_duplicates().assign(date=lambda d: pd.to_datetime(d["date"])).rename(columns={"date": "raised_on"})
                        m = pd.merge_asof(lfs.sort_values("date"), rz.sort_values("raised_on"), left_on="date", right_on="raised_on", by="symbol",
                                          direction="backward", allow_exact_matches=False, tolerance=pd.Timedelta(days=365))
                        hu_ev = pd.concat([hg_ev[["symbol", "date"]], lb_ev[["symbol", "date"]], m[m["raised_on"].notna()][["symbol", "date"]]])
                        hu_ev = hu_ev.assign(date=lambda d: pd.to_datetime(d["date"])).drop_duplicates(["symbol", "date"]).sort_values("date")
                        hu, _ = B22.event_book(hu_ev, Cd, V.reindex_like(Cd), spy_d, rf, B62.SPEC["rule"], B22.SPEC["bps"], B62.SPEC["borrow_pa"])
                        bk = bk.join(hu.rename("hungry_union20_short"))         # batch 92's union sleeve, exam passed Dec 8 2026
                        names.append("hungry_union20_short")
                        import hedge_fit_batch100 as B100                   # batch 100's 1.5x book + rolling-beta SPY overlay (owner veto, Dec 7 8:51 PM ET)
                        hu15, _ = B22.event_book(hu_ev, Cd, V.reindex_like(Cd), spy_d, rf, B100.SHORT20_X15, B22.SPEC["bps"], B62.SPEC["borrow_pa"])
                        hu15, hu15_w = B100.overlay(hu15, spy_d.pct_change(fill_method=None), rf)
                        bk = bk.join(hu15.rename("hungry_union20_short_x15_bfit"))
                        names.append("hungry_union20_short_x15_bfit")
                        import downday_fit_batch106 as B106                 # batch 106's down-day hedge on the same 1.5x book (owner veto, Dec 7 9:31 PM ET)
                        hu15d, _ = B22.event_book(hu_ev, Cd, V.reindex_like(Cd), spy_d, rf, B100.SHORT20_X15, B22.SPEC["bps"], B62.SPEC["borrow_pa"])
                        hu15d, hu15d_w = B106.overlay(hu15d, spy_d.pct_change(fill_method=None), rf)
                        bk = bk.join(hu15d.rename("hungry_union20_short_x15_ddfit"))
                        names.append("hungry_union20_short_x15_ddfit")
                        import downside_union_batch104 as B104              # batch 104's down-month hedge on the union (Lab "Approve for paper", Dec 8 2026)
                        for en, rule in (("hungry_union20_short_x15_dfit", B104.SHORT20_X15), ("hungry_union20_short_x2_dfit", B104.SHORT20_X2)):
                            be, _ = B22.event_book(hu_ev, Cd, V.reindex_like(Cd), spy_d, rf, rule, B22.SPEC["bps"], B62.SPEC["borrow_pa"])
                            ro, efit_w[en] = B104.overlay(be, spy_d.pct_change(fill_method=None), rf)
                            bk = bk.join(ro.rename(en))
                            names.append(en)
                        import expanding_fit_batch108 as B108               # batch 110: union + all-history down-month hedge (Toluwani "pass both", Dec 7 9:43 PM ET)
                        for en, pe, cp in (("hungry_union20_short_x15_efit", 0.03, 0.75), ("hungry_union20_short_x2_efit", 0.04, 1.0)):
                            be, _ = B22.event_book(hu_ev, Cd, V.reindex_like(Cd), spy_d, rf, {**B62.SPEC["rule"], "per_event": pe, "cap": cp}, B22.SPEC["bps"], B62.SPEC["borrow_pa"])
                            be, efit_w[en] = B108.overlay(be, spy_d.pct_change(fill_method=None), rf)
                            bk = bk.join(be.rename(en))
                            names.append(en)
                        import hybrid_union_batch118 as B118                # batch 118: down-day-beta warm-up; exam_uhfit PASSED -> auto-paper (Dec 8 2026)
                        be, _ = B22.event_book(hu_ev, Cd, V.reindex_like(Cd), spy_d, rf, {**B62.SPEC["rule"], "per_event": 0.03, "cap": 0.75}, B22.SPEC["bps"], B62.SPEC["borrow_pa"])
                        be, efit_w["hungry_union20_short_x15_hfit"] = B118.overlay(be, spy_d.pct_change(fill_method=None), rf)
                        bk = bk.join(be.rename("hungry_union20_short_x15_hfit"))
                        names.append("hungry_union20_short_x15_hfit")
                        import prior_union_batch116 as B116                 # batch 116: same hedge with a +0.25 SPY warm-up prior (owner veto, Dec 8 2026)
                        for en, pe, cp in (("hungry_union20_short_x15_pfit", 0.03, 0.75), ("hungry_union20_short_x2_pfit", 0.04, 1.0)):
                            be, _ = B22.event_book(hu_ev, Cd, V.reindex_like(Cd), spy_d, rf, {**B62.SPEC["rule"], "per_event": pe, "cap": cp}, B22.SPEC["bps"], B62.SPEC["borrow_pa"])
                            be, efit_w[en] = B116.overlay(be, spy_d.pct_change(fill_method=None), rf)
                            bk = bk.join(be.rename(en))
                            names.append(en)
                        print(json.dumps({"hungry_union20_short": {"events": int(len(hu_ev)), "issuers": int(hu_ev["symbol"].nunique())}}), flush=True)
                        try:                                           # batch 136's small-auditor union: exam passed Dec 8 2026 -> auto-paper
                            sa_ev = smallaud_events(s, data, hu_ev, sym_of)
                            sa, _ = B22.event_book(sa_ev, Cd, V.reindex_like(Cd), spy_d, rf, B62.SPEC["rule"], B22.SPEC["bps"], B62.SPEC["borrow_pa"])
                            bk = bk.join(sa.rename("hungry_union20_short_smallaud"))
                            names.append("hungry_union20_short_smallaud")
                            print(json.dumps({"hungry_union20_short_smallaud": {"events": int(len(sa_ev)), "of_union": int(len(hu_ev))}}), flush=True)
                            import hybrid_union_batch118 as B118            # batch 140's sizes with batch 118's hedge; exam_shfit: x2 passed, x3 passed (soft drop) -> paper
                            for en, pe, cp in (("hungry_union20_short_smallaud_x2_hfit", 0.04, 1.0), ("hungry_union20_short_smallaud_x3_hfit", 0.06, 1.5)):
                                be, _ = B22.event_book(sa_ev, Cd, V.reindex_like(Cd), spy_d, rf, {**B62.SPEC["rule"], "per_event": pe, "cap": cp}, B22.SPEC["bps"], B62.SPEC["borrow_pa"])
                                be, efit_w[en] = B118.overlay(be, spy_d.pct_change(fill_method=None), rf)
                                bk = bk.join(be.rename(en))
                                names.append(en)
                        except Exception as e:                        # noqa: BLE001  never blocks the other books
                            sa_ev = None
                            print(json.dumps({"hungry_union20_short_smallaud": f"not updated ({type(e).__name__}: {str(e)[:160]})"}), flush=True)
                except Exception as e:
                    fb_ev = ub_ev = ur_ev = ff_ev = hu_ev = None
                    print(json.dumps({"burn_books": "failed", "error": f"{type(e).__name__}: {str(e)[:200]}"}), flush=True)
                try:                                               # batch 128's name-change short, a part of mixes v132a/b (Toluwani "yes", Dec 8 2026)
                    import namechg_batch128 as B128
                    import sec_events_batch22 as B22
                    Cn = Cc[Cc.index <= bk.index[-1]]
                    spy_n = px["SPY"].reindex(Cn.index).ffill()
                    nc_ev = namechg_paper(s, data, set(Cn.columns), bk.index[-1])
                    nb, _ = B22.event_book(nc_ev, Cn, V.reindex_like(Cn), spy_n, rf, B128.SPEC["books"]["namechg20_short"]["rule"], B22.SPEC["bps"], B128.SPEC["borrow_pa"])
                    bk = bk.join(nb.rename("namechg20_short"))
                    names.append("namechg20_short")
                    xs = (nb - rf.reindex(nb.index).fillna(0.0))[nb.index >= pd.Timestamp(TRACK_FROM)]   # over cash, the mixes' overlay part
                    (data / "research" / "paper").mkdir(parents=True, exist_ok=True)
                    xs.rename("ret").rename_axis("day").to_csv(data / "research" / "paper" / "namechg20_short_xs.csv", header=True)
                    print(json.dumps({"namechg20_short": {"events": int(len(nc_ev)), "last_event": str(nc_ev["date"].max().date()) if len(nc_ev) else None}}), flush=True)
                except Exception as e:                            # noqa: BLE001  never blocks the other books
                    print(json.dumps({"namechg20_short": f"not updated ({type(e).__name__}: {str(e)[:160]})"}), flush=True)
            except Exception as e:
                print(json.dumps({"late_filer20_short": "failed", "error": f"{type(e).__name__}: {str(e)[:200]}"}), flush=True)
            try:                                                   # holdings for live marks + the decision log; never blocks the record
                hf = data / "research" / "paper"
                logged = 0
                for keep, suf in ((keep_new, "_clean"), (keep_old, "")):
                    h1, h2 = holdings(keep, close, W, rf, suf)
                    logged += write_holdings(hf, h1, h2, close)
                if bl23 is not None:
                    h1, h2 = holdings_v23(P23, lf_ev, Cc, V, close, W, rf)
                    logged += write_holdings(hf, h1, h2, close)
                if bl24 is not None:
                    import sec_dilution_batch24 as B24
                    h1, h2 = holdings_events(P24, {"late_filer20_short": lf_ev, **legs24}, "blend_v24", Cc, V, close, W, rf,
                                             rules={k: B24.BOOK for k in legs24})
                    for k in ("late_filer20_short",):                  # already written above
                        h1.pop(k, None); h2["weights"].pop(k, None)
                    logged += write_holdings(hf, h1, h2, close)
                if bl25 is not None:
                    import sec_dilution_batch24 as B24
                    h1, h2 = holdings_events(P25, {"late_filer20_short": lf_ev, "unreg_sale20_short": legs24["unreg_sale20_short"]}, "blend_v25a",
                                             Cc, V, close, W, rf, rules={"unreg_sale20_short": B24.BOOK})
                    for k in ("late_filer20_short", "unreg_sale20_short"):   # already written above
                        h1.pop(k, None); h2["weights"].pop(k, None)
                    logged += write_holdings(hf, h1, h2, close)
                    from abg.research_bot import live_signals as LS   # the stocks signal channel (own switch, off by default)
                    if LS.channel_state(s, "stocks")["ready"] and dt.datetime.now(LS.NY).time() >= dt.time(16, 20):
                        print(json.dumps({"live_signals": LS.post_weight_changes(s, data, "blend_v25a", hf)}), flush=True)
                if bl32 is not None:
                    import sec_dilution_batch24 as B24
                    import sec_supply_batch30 as B30
                    h1, h2 = holdings_events(P32, {"late_filer20_short": lf_ev, "unreg_sale20_short": legs24["unreg_sale20_short"], "formd20_short": fd_ev},
                                             "blend_v32", Cc, V, close, W, rf,
                                             rules={"unreg_sale20_short": B24.BOOK, "formd20_short": B30.SPEC["books"]["formd20_short"]["rule"]})
                    for k in ("late_filer20_short", "unreg_sale20_short", "formd20_short"):   # written on their own
                        h1.pop(k, None); h2["weights"].pop(k, None)
                    logged += write_holdings(hf, h1, h2, close)
                if fd_ev is not None:
                    import sec_supply_batch30 as B30
                    h1, h2 = holdings_single(fd_ev, B30.SPEC["books"]["formd20_short"]["rule"], "formd20_short", Cc, V, close, bk.index[-1])
                    logged += write_holdings(hf, h1, h2, close)
                import burn_state_batch62 as B62
                for bname, bev in (("formd_burn20_short", fb_ev), ("unreg_burn20_short", ub_ev), ("unreg_repeat20_short", ur_ev), ("formd_fastburn20_short", ff_ev), ("formd_hungry20_short", hg_ev), ("hungry_union20_short", hu_ev),
                                   ("formd_fastburn20_short_x2", ff_ev), ("hungry_union20_short_x15_bfit", hu_ev), ("hungry_union20_short_x15_ddfit", hu_ev),
                                   ("formd_fastburn20_short_x3", ff_ev), ("formd_fastburn20_short_x3_bfit", ff_ev), ("formd_fastburn20_short_x3_dfit", ff_ev),   # live marks (Dec 9)
                                   ("hungry_union20_short_x15_dfit", hu_ev), ("hungry_union20_short_x2_dfit", hu_ev),
                                   ("formd_fastburn20_short_x3_efit", ff_ev), ("formd_hungry20_short_x2_efit", hg_ev),
                                   ("formd_fastburn20_short_x3_hfit", ff_ev), ("formd_hungry20_short_x2_hfit", hg_ev),
                                   ("hungry_union20_short_x15_efit", hu_ev), ("hungry_union20_short_x2_efit", hu_ev),
                                   ("hungry_union20_short_x15_hfit", hu_ev), ("hungry_union20_short_x15_pfit", hu_ev), ("hungry_union20_short_x2_pfit", hu_ev),
                                   ("hungry_union20_short_smallaud", sa_ev), ("hungry_union20_short_smallaud_x2_hfit", sa_ev), ("hungry_union20_short_smallaud_x3_hfit", sa_ev)):
                    if bev is not None:
                        rule_b = ({**B62.SPEC["rule"], "per_event": 0.06, "cap": 1.5} if "_x3_" in bname or bname.endswith("_x3")
                                  else {**B62.SPEC["rule"], "per_event": 0.04, "cap": 1.0} if bname.endswith("_x2") or "_x2_" in bname
                                  else {**B62.SPEC["rule"], "per_event": 0.03, "cap": 0.75} if "_x15_" in bname else B62.SPEC["rule"])
                        h1, h2 = holdings_single(bev, rule_b, bname, Cc, V, close, bk.index[-1])
                        logged += write_holdings(hf, h1, h2, close)
                print(json.dumps({"holdings": "written", "decision_log_lines": logged}), flush=True)
            except Exception as e:
                print(json.dumps({"holdings": "failed", "error": f"{type(e).__name__}: {str(e)[:200]}"}), flush=True)
        except Exception as e:                                   # the ETF books still write
            stock_error = f"{type(e).__name__}: {str(e)[:300]}"
            print(json.dumps({"stock_books": "data fetch failed", "error": stock_error}), flush=True)
    track = bk[bk.index >= pd.Timestamp(TRACK_FROM)]
    folder = data / "research" / "paper"
    folder.mkdir(parents=True, exist_ok=True)
    win = windows(close, W, today)
    summary = {}
    for name in names:
        if (name in v6_names or name.removesuffix("_clean") in v6_names) and stock_error:
            rec = {"book": name, "paper_only": True, "track_from": TRACK_FROM, "as_of": str(today.date()),
                   "status": "data fetch failed", "error": stock_error, "holdout": HOLDOUT_NOTE}
            (folder / f"{name}.json").write_text(json.dumps(rec, indent=1, default=str))
            summary[name] = {"status": "data fetch failed"}
            continue
        rec = {"book": name, "paper_only": True, "track_from": TRACK_FROM, "as_of": str(today.date()), **WORDS.get(name, {}),
               "last_bar": str(px.index[-1].date()) if len(px) else None, **score(track[name], rf, name),
               "windows": win if name in ("tlt_month_end", "rebal_flow_ls") else None}
        if name == "blend_flow_long":
            rec["parts"] = ["SPY", "tlt_month_end", "rebal_flow_ls"]
            rec["gross_now"] = round(float(bl["gross"].iloc[-1]), 3) if len(bl) else None
        if name.endswith("_clean"):
            rec["backtest_note"] = CLEAN_NOTE
            rec["holdout"] = HOLDOUT_NOTE
            rec["tier"] = "kept (watch): paper only, not a pass"
        if name == "blend_v6_clean":
            rec["parts"] = ["SPY", "tlt_month_end", "rebal_flow_ls", "resid_rev_weekly_x_clean", "resid_mom_monthly_x_clean"]
            rec["gross_now"] = round(float(bl6c["gross"].iloc[-1]), 3) if bl6c is not None and len(bl6c) else None
        if name in v6_names:
            rec["backtest_note"] = V6_NOTE
            rec["holdout"] = HOLDOUT_NOTE
            if pool_rep.get("stale_cache"):
                rec["data_note"] = "stock bar top-up failed this run; the record stops at the cached bars"
        if name == "blend_v25a":
            rec["parts"] = ["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short", "unreg_sale20_short"]
            rec["gross_now"] = round(float(bl25["gross"].iloc[-1]), 3) if bl25 is not None and len(bl25) else None
            rec["backtest_note"] = V25_NOTE
        if name == "blend_v24":
            rec["parts"] = ["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short", "dilution20_short"]
            rec["gross_now"] = round(float(bl24["gross"].iloc[-1]), 3) if bl24 is not None and len(bl24) else None
            rec["backtest_note"] = V24_NOTE
        if name in ("unreg_sale20_short", "dilution20_short"):
            rec["backtest_note"] = V24_NOTE
        if name == "formd20_short":
            rec["backtest_note"] = V30_NOTE
        if name.startswith("hungry_union20_short_smallaud_x"):
            w_ = efit_w.get(name)
            rec["spy_overlay_weight_now"] = round(float(w_.dropna().iloc[-1]), 3) if w_ is not None and w_.notna().any() else None
            rec["holdings_note"] = "logged holdings are the stock shorts and their SPY hedge; the beta overlay (spy_overlay_weight_now) is not in the decision log"
        if name in ("formd_burn20_short", "unreg_burn20_short"):
            rec["backtest_note"] = V62_NOTE
            rec["variant_of"] = "formd20_short" if name == "formd_burn20_short" else "unreg_sale20_short"
            rec["exam"] = ("passed every step (scripts/exam_burn.py, Dec 7 2026)" if name == "formd_burn20_short"
                           else "not passed: deflated Sharpe 0.94, regimes, drop -31% (scripts/exam_burn.py, Dec 7 2026)")
        if name == "hungry_union20_short_x15_hfit":
            rec["backtest_note"] = V92_NOTE + "; batch 118: 1.5x size plus batch 110's all-history down-month hedge, holding the book's down-day beta during the warm-up"
            rec["variant_of"] = "hungry_union20_short_x15_efit"
            rec["exam"] = "passed every step (scripts/exam_uhfit.py, Dec 8 2026): halves 1.76/1.36, 3x costs 1.59, DSR 0.9997, regimes, neighbours d8/d16/delay12, drop -18.2%"
            w_ = efit_w.get(name)
            rec["spy_overlay_weight_now"] = round(float(w_.dropna().iloc[-1]), 3) if w_ is not None and w_.notna().any() else None
            rec["holdings_note"] = "logged holdings are the stock shorts and their SPY hedge; the beta overlay (spy_overlay_weight_now) is not in the decision log"
        if name in ("formd_fastburn20_short_x3_hfit", "formd_hungry20_short_x2_hfit"):
            fast = name.startswith("formd_fastburn")
            rec["backtest_note"] = (V65_NOTE if fast else V81_NOTE) + ("; run here at " + ("3x size (6% a position, gross cap 150%)" if fast else "2x size (4% a position, gross cap 100%)")
                                   + " plus batch 108's all-history down-month SPY overlay, holding the book's down-day beta during the warm-up (batch 122: 2020-on "
                                   + ("1.95, 47.6% a year, drop -15.5%)" if fast else "1.92, 41.6% a year, drop -18.8%)"))
            rec["variant_of"] = "formd_fastburn20_short_x3_efit" if fast else "formd_hungry20_short_x2_efit"
            rec["exam"] = ("passed every step (scripts/exam_fhfit.py, Dec 8 2026): " + ("halves 1.49/1.54, 3x costs 1.61, d16 drop -17.2%" if fast else "halves 1.55/1.43, 3x costs 1.60, d16 drop -19.9%")
                           + ", DSR 0.999 at 495, regimes robust")
            w_ = efit_w.get(name)
            rec["spy_overlay_weight_now"] = round(float(w_.dropna().iloc[-1]), 3) if w_ is not None and w_.notna().any() else None
            rec["holdings_note"] = "logged holdings are the stock shorts and their SPY hedge; the beta overlay (spy_overlay_weight_now) is not in the decision log"
        if name in ("hungry_union20_short_x15_pfit", "hungry_union20_short_x2_pfit"):
            rec["backtest_note"] = V92_NOTE + "; batch 116: batch 110's hedge with a +0.25 SPY prior until 12 down months exist"
            rec["variant_of"] = "hungry_union20_short_x15_efit" if "_x15_" in name else "hungry_union20_short_x2_efit"
            rec["exam"] = "none earned (regime rule failed: lost in the covid window); on paper by owner veto (Toluwani, Dec 8 2026)"
            w_ = efit_w.get(name)
            rec["spy_overlay_weight_now"] = round(float(w_.dropna().iloc[-1]), 3) if w_ is not None and w_.notna().any() else None
            rec["holdings_note"] = "logged holdings are the stock shorts and their SPY hedge; the beta overlay (spy_overlay_weight_now) is not in the decision log"
        if name in efit_w and "spy_overlay_weight_now" not in rec:          # every overlay book, for its live mark
            w_ = efit_w[name]
            rec["spy_overlay_weight_now"] = round(float(w_.dropna().iloc[-1]), 3) if w_ is not None and w_.notna().any() else None
        if mix_parts.get(name):
            rec["parts"] = {k: round(float(v), 4) for k, v in mix_parts[name].items() if abs(float(v)) > 1e-9}
            rec["parts_note"] = "weights as set at the last month end (they drift inside the month); the rest in T-bills"
        if name == "mood_overlay":
            rec["variant_of"] = "blend_v25a"
            rec["mood_now"] = mood_now
            rec["holdings_note"] = "blend_v25a's holdings times mood_now.applied; the rest in T-bills"
        if name == "unreg_repeat20_short":
            rec["variant_of"] = "unreg_sale20_short"
            rec["exam"] = "none earned (kept variant, drop -25.1% fails the -20% guard); on paper by Lab approval (Dec 7 2026)"
        if name == "formd_fastburn20_short":
            rec["backtest_note"] = V65_NOTE
            rec["variant_of"] = "formd_burn20_short"
            rec["exam"] = "passed every step (scripts/exam_fastburn.py, Dec 7 2026)"
        if name == "formd_fastburn20_short_x2":
            rec["backtest_note"] = V65_NOTE + "; run here at 2x size (4% a position, gross cap 100%, batch 94: 26.9% a year, drop -12.2%)"
            rec["variant_of"] = "formd_fastburn20_short"
            rec["exam"] = "1x book passed every step (scripts/exam_fastburn.py); at 2x drop and regimes pass (batch 94)"
        if name == "hungry_union20_short":
            rec["backtest_note"] = V92_NOTE
            rec["exam"] = "passed every step (scripts/exam_union.py, Dec 8 2026)"
        if name == "hungry_union20_short_x15_bfit":
            rec["backtest_note"] = V92_NOTE + ("; run here at 1.5x size (3% a position, gross cap 75%) plus a SPY overlay of minus the book's own "
                                               "252-session beta, measured to the day before (batch 100: 2020-on 1.89, 42.9% a year, drop -20.1%)")
            rec["variant_of"] = "hungry_union20_short"
            rec["exam"] = "none: kept, drop 0.09 points past the -20% guard; on paper by owner veto (Toluwani, Dec 7 2026 8:51 PM ET)"
            rec["spy_overlay_weight_now"] = round(float(hu15_w.dropna().iloc[-1]), 3) if hu15_w is not None and hu15_w.notna().any() else None
            rec["holdings_note"] = "logged holdings are the stock shorts and their SPY hedge; the beta overlay (spy_overlay_weight_now) is not in the decision log"
        if name == "hungry_union20_short_x15_ddfit":
            rec["backtest_note"] = V92_NOTE + ("; run here at 1.5x size (3% a position, gross cap 75%) plus a SPY overlay of minus the book's beta on "
                                               "SPY-down days over 252 sessions, measured to the day before (batch 106: 2020-on 1.89, 43.4% a year, drop -19.3%)")
            rec["variant_of"] = "hungry_union20_short"
            rec["exam"] = "not passed: the 126-session overlay neighbour drops -20.7% (scripts/exam_ddfit.py); on paper by owner veto (Toluwani, Dec 7 2026 9:31 PM ET)"
            rec["spy_overlay_weight_now"] = round(float(hu15d_w.dropna().iloc[-1]), 3) if hu15d_w is not None and hu15d_w.notna().any() else None
            rec["holdings_note"] = "logged holdings are the stock shorts and their SPY hedge; the beta overlay (spy_overlay_weight_now) is not in the decision log"
        if name in ("hungry_union20_short_x15_efit", "hungry_union20_short_x2_efit"):
            x15 = name.endswith("_x15_efit")
            rec["backtest_note"] = V92_NOTE + ("; run here at " + ("1.5x size (3% a position, gross cap 75%)" if x15 else "2x size (4% a position, gross cap 100%)")
                                               + " plus a SPY overlay of minus the book's beta in SPY-down months over all completed months so far (batch 110: 2020-on 2.02, "
                                               + ("46.6% a year, drop -17.8%)" if x15 else "63.8% a year, drop -23.1%)"))
            rec["variant_of"] = "hungry_union20_short"
            rec["exam"] = ("not passed (scripts/exam_uefit.py, Dec 8: d16 neighbour drop -20.73%; halves, 3x costs, DSR, regimes pass); on paper at Toluwani's word (Dec 7 2026 9:43 PM ET)" if x15
                           else "none: kept, drop -23.1% past the -20% guard; on paper by owner veto (Toluwani, Dec 7 2026 9:43 PM ET)")
            w_ = efit_w.get(name)
            rec["spy_overlay_weight_now"] = round(float(w_.dropna().iloc[-1]), 3) if w_ is not None and w_.notna().any() else None
            rec["holdings_note"] = "logged holdings are the stock shorts and their SPY hedge; the beta overlay (spy_overlay_weight_now) is not in the decision log"
        if name in ("formd_fastburn20_short_x3_efit", "formd_hungry20_short_x2_efit"):
            fast = name.startswith("formd_fastburn")
            rec["backtest_note"] = (V65_NOTE if fast else V81_NOTE) + ("; run here at " + ("3x size (6% a position, gross cap 150%)" if fast else "2x size (4% a position, gross cap 100%)")
                                   + " plus a SPY overlay of minus the book's beta in SPY-down months over all completed months so far (batch 108: 2020-on "
                                   + ("1.96, 47.8% a year, drop -15.5%)" if fast else "1.93, 41.7% a year, drop -18.8%)"))
            rec["variant_of"] = "formd_fastburn20_short" if fast else "formd_hungry20_short"
            rec["exam"] = ("not passed: " + ("the 8-down-month overlay neighbour misses the regime rule" if fast else "the 16-down-month overlay neighbour drops -20.85%")
                           + " (scripts/exam_efit.py); on paper by owner veto (Toluwani, Dec 7 2026 9:33 PM ET)")
            w_ = efit_w.get(name)
            rec["spy_overlay_weight_now"] = round(float(w_.dropna().iloc[-1]), 3) if w_ is not None and w_.notna().any() else None
            rec["holdings_note"] = "logged holdings are the stock shorts and their SPY hedge; the beta overlay (spy_overlay_weight_now) is not in the decision log"
        if name == "formd_hungry20_short":
            rec["backtest_note"] = V81_NOTE
            rec["variant_of"] = "formd20_short"
            rec["exam"] = "passed every step (scripts/exam_hungry.py, Dec 7 2026)"
        if name == "blend_v32":
            rec["parts"] = ["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short", "unreg_sale20_short", "formd20_short"]
            rec["gross_now"] = round(float(bl32["gross"].iloc[-1]), 3) if bl32 is not None and len(bl32) else None
            rec["backtest_note"] = V32_NOTE
        if name == "blend_v23":
            rec["parts"] = ["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short"]
            rec["gross_now"] = round(float(bl23["gross"].iloc[-1]), 3) if bl23 is not None and len(bl23) else None
            rec["backtest_note"] = V23_NOTE
        if name == "blend_v6":
            rec["parts"] = ["SPY", "tlt_month_end", "rebal_flow_ls", "resid_rev_weekly_x", "resid_mom_monthly_x"]
            rec["gross_now"] = round(float(bl6["gross"].iloc[-1]), 3) if bl6 is not None and len(bl6) else None
        (folder / f"{name}.json").write_text(json.dumps(rec, indent=1, default=str))
        track[name].dropna().rename("ret").to_csv(folder / f"{name}.csv", header=True)
        summary[name] = {k: rec.get(k) for k in ("sessions", "total_return", "sharpe_so_far", "max_drawdown", "status")}
    print(json.dumps({"as_of": str(today.date()), "last_bar": str(px.index[-1].date()) if len(px) else None,
                      "books": summary, "next_windows": [w for w in win if w["status"] != "done"][:2]}, default=str))
    try:                                   # TB-ICT: on internal paper by the owner's choice (Dec 7 2026), untested; never blocks the run
        import paper_tb_ict
        paper_tb_ict.main()
    except Exception as e:                 # noqa: BLE001
        print(json.dumps({"tb_ict": f"not updated ({type(e).__name__}: {str(e)[:160]})"}))
    if not late_pass and "--light" not in sys.argv and len(px) and px.index[-1] == today:
        try:                               # today's minutes through the live day watcher, beside the live log (his yes, Dec 23 2026); never blocks the run
            import replay_check
            print(json.dumps({"replay_check": replay_check.check(s, data, str(today.date()))}), flush=True)
        except Exception as e:             # noqa: BLE001
            print(json.dumps({"replay_check": f"not updated ({type(e).__name__}: {str(e)[:160]})"}), flush=True)
    if "--skip-futures" not in sys.argv and not late_pass:
        futures_pass(data, today)
    try:                                   # closes of every name a decided_* book holds, so the Lab order log can price them; never blocks the run
        print(json.dumps({"pool_closes": pool_closes(pool_C, data / "research" / "paper")}))
    except Exception as e:                 # noqa: BLE001
        print(json.dumps({"pool_closes": f"not updated ({type(e).__name__}: {str(e)[:160]})"}))
    try:                                   # free borrow-fee + shortable archive (his yes, Dec 8 2026); report only; never blocks the run
        import borrow_archive
        print(json.dumps({"borrow_archive": borrow_archive.archive(s, data)}, default=str))
    except Exception as e:                 # noqa: BLE001
        print(json.dumps({"borrow_archive": f"not updated ({type(e).__name__}: {str(e)[:160]})"}))
    try:                                   # the filing shorts at real costs + borrowable-only copies (his yes, Dec 23 2026); after the archive; never blocks the run
        import short_real_costs
        print(json.dumps({"short_real_costs": short_real_costs.update(s, data, pool_C, px["SPY"])}, default=str))
    except Exception as e:                 # noqa: BLE001
        print(json.dumps({"short_real_costs": f"not updated ({type(e).__name__}: {str(e)[:160]})"}))


if __name__ == "__main__":
    main()
