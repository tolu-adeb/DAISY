# 25. Strategy audit: do DAISY's rules have an edge?

*Back-tests run once, Dec 2–3 2026, on the test copy (`scripts/strategy_audit.py`). Window Dec 1 2016 to Dec 1 2026,
528 S&P core names. In-sample (IS) is before 2021 and out-of-sample (OOS) is 2021 on. Walk-forward (WF) is anchored,
with test years 2021–2025. All the numbers are in `docs/handoff/phase-3-backtests.md`. Research, not advice.*

## The answer in one paragraph

In this test the rules don't beat holding the S&P 500: 2.55% a year against SPY's 14.76% (Sharpe 0.31 vs 0.85),
though with about half of SPY's worst drawdown (-18.3% vs -33.7%). Walk-forward, the system made 0.91% a year, and
2 of 5 test years were positive. The two swing books (trend pullback and mean reversion) had a small edge before 2021
(+0.0265R per trade, t 2.31). After 2021 they had none (-0.0072R). Trend pullback never had a reliable edge, and mean
reversion has decayed. The two monthly momentum books are positive but weak. The market filter keeps the desk out
of the market 28% of days. Trading at half size in those periods doesn't help out of sample. Dropping the
volatility leg of the filter is the one change that helped out of sample, and only modestly.

## Audit by book

| Book | CAGR | OOS CAGR | Last 2 y | Trades | Avg R [90% CI] | Verdict |
|---|---|---|---|---|---|---|
| Dual momentum (ETF rotation) | 2.57% | 2.55% | 0.62% | 364 fills | n/a | Weak, fading |
| 12-1 momentum | 3.00% | 4.34% | 4.46% | 2,119 fills | n/a | Best book, still below SPY |
| Trend pullback | -2.28% | -2.77% | -7.75% | 3,288 | -0.0031 [-0.024, +0.018] | No edge |
| Mean reversion | 0.44% | -2.19% | -6.41% | 3,970 | +0.0118 [-0.001, +0.025] | Edge before 2025, gone since |
| Crisis alpha | not run alone | | | | | It hedges the others, so it can't be tested alone |

## The audit checks

| Check | Finding |
|---|---|
| Look-ahead | None found in a code read (not a separate test). Signals use the close and fill at the next open. The only forward-looking code (`stress.forward_drawdown`, `flag_study`) scores the flags in the study and is not in the trading path. |
| Survivorship | **Present.** The panel holds today's 528 core names. Past index members that left are missing, so results are flattered. |
| Costs | 1 bp commission + 5 bp slippage + 50 bp/yr borrow. At 4x slippage, CAGR drops by 0.25% and the swing books lose 0.057R a trade (t -7.9). The swing edge is smaller than its costs. |
| Regime dependence | Swing trades happen only in bull_chop and bull_trend. 2022 was 92% risk-off or crisis, with 48 trend and 59 MR trades. |
| Sample size, CIs | Thousands of swing trades, so the CIs are tight. Every CI on avg R includes zero. |
| Stops | Gap-aware. 32 of 237 trend stops and 44 of 417 MR stops filled at a gapped open below the stop. |
| Overlap | 9.6% of swing entries were on a name 12-1 momentum already held. 4.0% of name-days sit in 2+ books. |
| Decay | Trend R +0.0112 in the first 8 years, -0.0292 in the last 2. MR +0.0243 (t 2.5), then -0.0178. |
| Universe | **Untested gap.** Live ranks about 1,977 names, but the test covers 528 large caps. The small-cap side is untested. |

## The market filter since 2016

The desk was risk-off on 13.3% of days and in crisis on 14.6% (27.9% together), across 31 spells. The median spell
lasted 12 sessions and the longest 87. By year: 2018 46%, 2020 32%, 2022 92%, 2024 24%, 2025 26%, 2026 28%.
SPY's next-day return averaged -1.8 bp in risk-off and +14.9 bp in crisis (sd 217 bp). The crisis days include the
sharp rebounds, so standing aside in crisis misses some of the best days.

## Proposed fixes (with and without, same data)

| Fix | Full CAGR / Sharpe / DD | Swing OOS R | WF OOS CAGR / Sharpe / DD | Recommendation |
|---|---|---|---|---|
| Baseline | 2.55% / 0.31 / -18.3% | -0.0072 | 0.91% / 0.15 / -15.2% | n/a |
| F1 half size in risk-off | 2.93% / 0.33 / -17.8% | -0.0063 | 0.82% / 0.14 / -16.6% | **Reject.** Worse out of sample; its 2,364 risk-off trades lose 0.0104R each |
| F2 half size in risk-off and crisis | 3.15% / 0.35 / -17.7% | -0.0056 | 0.64% / 0.12 / -16.4% | **Reject.** Worse out of sample |
| F3 drop the volatility leg (SPY under its 200-day only) | 2.93% / 0.33 / -19.0% | +0.0066 | 1.97% / 0.27 / -15.5% | **Cautious yes, test site only.** Better out of sample, mostly from 2024 (11.4% vs 5.3%). The CI still includes zero |
| F4 crisis mode off, or a shorter stay | 3.97% / 0.45 / -14.4% (crisis off, full period only) | not run | not run | **Untested.** Needs a walk-forward (about 20 min) before any decision |

F3 on the live desk today: SPY is above its 200-day average, so without the volatility leg the regime would read
bull_chop, and trend pullback and mean reversion would be allowed to trigger again. Given the decay above,
that is not by itself a reason to expect good pitches. No fix is applied. Each needs Toluwani's yes, and
nothing changes on live before Sunday, Dec 6.

**Approved Dec 3 2026, 3:48 PM ET (Toluwani): F3 is applied on the `next` branch and the test site.** The rule file
now has `regime.vol_high_pct: 1.01`, the same setting the back-test above used, so risk-off is the 200-day test
alone (`tests/test_month_end.py` holds a before-and-after check). The volatility warning flag and crisis mode are
unchanged. The live desk keeps the old rule until the Phase 7 ship, after Sunday. The evidence is still modest: the
out-of-sample gain came mostly from 2024 and the confidence interval on the swing trades includes zero, so the
books are watched on the test site before anything is said about results. Approved in the same message: carried-over
SELL and TRIM rows leave the scorecard (they stay in the pitch book; payload key `dropped`), near-trigger ideas stay
in Present mode with their "untested as a call" label, INFO logging on the live desk and the live deploy of the bug
fixes, both after Sunday.

## Bugs fixed in Phase 3 (each with a test)

1. **Month end on every day** (`abg/tradebook/stocks/data.py`, e22a492). The last panel row is now a month end only
   if the next exchange session falls in a new month. Test: `tests/test_month_end.py`.
2. **Stale benchmark** (`abg/stocks/desk.py`, e22a492). Before the daily pass, SPY, the ETFs and the gauges are
   re-fetched if they are behind the latest bar day. The pass reports anything still behind (`last_daily.calendar`,
   a new key). Test: `tests/test_fresh_calendar.py`.
3. **A REBALANCE was rated by its target, not its change** (`abg/stocks/live.py`, `thesis.py`, c37d19d). A trim of
   a held ETF was pitched as a BUY. This is the likely cause of the Nov 30 XLE and XLV BUYs. Increases are now entries,
   a target of zero is an exit, a trim is a HOLD, and short sides are never pitched. Test: `tests/test_rebalance_rating.py`.

These fixes are on `next` and the test site only. Live gets them after Sunday (Phase 7).

**Approved Dec 4 2026, 12:15 AM ET (Toluwani): F4, crisis mode off, is applied on the `next` branch and the test site.**
`configs/stocks.yaml` sets `stress.enabled: false`. Before and after, out of sample: walk-forward Sharpe 0.286 to
0.409 on 10 years and 0.328 to 0.425 on 20 years (2008 inside the full run), worst drop smaller both times (docs/29,
rules batches 1 and 2). The live site keeps crisis mode on until after the presentation and a separate yes. To switch
back: set `stress.enabled: true`.

### Crisis mode per site (Dec 4)

`configs/stocks.yaml` keeps `stress.enabled: true`, so the live site keeps crisis mode. A site can override it in its
own `.env` with `ABG_STOCKS_CRISIS_MODE=false` (the test site does, by Toluwani's yes for the test desk). Turning it off
on live needs his separate yes.
