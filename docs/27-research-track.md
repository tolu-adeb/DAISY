# 27. Research track: finding a real edge (runs alongside Phases 4 to 7)

*Added Dec 3 2026 at Toluwani's request: "keep reworking things till we get there, better, not sacrificing
integrity." Every session reads this file with the handoff notes. Research, not advice.*

## Goal
1. First: beat SPY on a risk-adjusted basis (higher Sharpe, smaller drawdown) out of sample, after costs.
2. Stretch: about 2x SPY's return (about 29% a year). Almost no one sustains that without leverage, and leverage
   scales drawdowns too. We chase it only through rounds that pass the rules below.

## Integrity rules (fixed; no round may relax them)
- Settings are written down before a run (pre-registered) and never tuned on the test years.
- Every result is walk-forward or out of sample, after costs (1 bp commission + 5 bp slippage per side, borrow 50 bp/yr).
- Holdout: 2007 to Nov 2016 is untouched by any decision, and is used only to confirm one.
- Multiple testing: keep a running count of every idea tried, and a real edge needs alpha t above the Bonferroni
  bar for that count (41 trials so far, so t > 3.23).
- Survivorship bias is labelled wherever results use today's index members.
- Anything untested is labelled untested. Missing data reads "not in data". Every number is computed in Python.
- New models run in shadow mode on the test site for weeks before they touch a pitch. Nothing goes live without
  Toluwani's yes, and nothing changes on live before Sunday Dec 6.
- Stop rule: if a round finds nothing, the report says so plainly; we never present noise as an edge.

## Where we are (Dec 3, after the full-history round; details in docs/26-alpha-study.md)
| Tested | Result (after costs) | Verdict |
|---|---|---|
| Current system | 2016-26 WF 0.91%/yr vs SPY 14.7%; 2007-16 holdout 4.05% (DD -12%) vs SPY 6.72% (DD -55%) | Protects capital, no edge |
| All engine changes (M5) | Holdout 7.13%, Sharpe 0.63 vs 0.42; after 2016 4.78% vs 14.71% | Fails after 2016 |
| 10 published ideas (momentum, low vol, 52-week high, reversal, SPY timing...) | No alpha t above 2.6 in either window | Not significant |
| Volatility-managed SPY (T2) | Higher Sharpe, smaller DD than SPY in both windows; alpha t 1.19 / 0.57 | Best for goal 1, not significant |
| ML stock ranker, GBM (from 1995, tested 2000-26) | IC 0.022 (t 2.81); top fifth +5.5%/yr (t 2.99); after 2021 t 0.75 | Under the bar; in shadow |
| GBM + market state / half-life | +6.7 to 6.9%/yr (t 3.16, 3.14); IC lower; negative after 2021 | Under the bar, overfit |
| Monthly refit, 3-year window | Weaker than yearly anchored | Rejected |
| ML SPY timing | AUC 0.42-0.48, loses to holding SPY | Stopped |
| Desk ML filter (trend pullback) | Win rate 60% vs 49% OOS, but avg R -0.002 | Fails OOS |

Trial count: 41, so the bar is t > 3.23. The 2007-16 holdout has now been used once, to confirm the decisions above.

## Workstreams
**R1. Data foundations** (first, because everything rests on it)
- Full store history (bars from 1993): fixed in 71f87e9; studies now pass their own panel start.
- Survivorship-free membership: historical S&P 500 constituents, so failed and removed names count.
- Fundamentals and earnings: surprises, estimate revisions, quality and value (source and cost to confirm; an FMP
  connector exists in this workspace, and the server needs its own key in `.env`).
- News sentiment history: the desk logs sentiment per pitch from now on; a historical source is not in data.
- Test the live universe (about 1,977 names), not only the 528 large caps.

**R2. Signals, round 3** (pre-registered from the literature): post-earnings drift, estimate revisions,
quality, value, residual momentum, industry momentum, short interest; concentrated top-10 versions.

**R3. ML layer**
- Richer inputs from R1; ensembles; recency-weighted full-history training plus market-state inputs.
- Retraining: yearly vs monthly vs a rolling 3-year window (queued). Champion/challenger: in crisis mode a
  challenger retrains weekly on a 1-week target in shadow, and is promoted only on a margin fixed in advance.
- Every forecast is logged with its model version; each pitch shows the model's number and top reasons.

**R4. Portfolio and risk**: volatility-managed exposure, idle cash in SPY, leverage capped at 1.5x and only on
a sleeve with a proven edge; daily loss limit, position caps, kill switch.

**R5. Into DAISY** (after a pass in R2 or R3): conviction term or ranking blend, shadow on the test site first,
then live after Toluwani's yes (Phase 7 or later).

**R6. Intraday desk** (separate automated desk; starts after Sunday, alongside Phase 6 "trading bots")
- Stages: paper, then automatic with hard limits, then fully automatic. No fund vote per trade.
- Broker: Alpaca. Paper keys go in the server `.env` by Toluwani, never in chat. Alpaca's CLI
  (alpacahq/cli, "Alpha Preview") is built for agents: paper is the default, live needs `--live` or
  `ALPACA_LIVE_TRADE=true` (never set while in paper), and `--dry-run` exists for orders. Note:
  `order cancel-all` and `position close-all` run without a prompt.
- Data: start on Alpaca's free real-time IEX feed (30 symbols); move to Algo Trader Plus ($99/month, all US
  exchanges) when paper results justify it; Massive Stocks Advanced ($199/month, 20+ years) for deep history.
- Research: minute bars (Polygon/Massive connector already supports 1m-1h), strict spread and slippage model, known
  intraday effects first (first 30 minutes vs last 30, opening range, VWAP reversion, overnight vs intraday), then ML
  forecasts 1-60 minutes ahead; ML sets size, stop and target from forecast ranges; bracket orders.
- Plumbing test first (data in, signal, paper order, log), no edge claimed; 1-3 months of paper before real money.
- Server capacity (checked Dec 3): 4 cores, 7.6 GB RAM, 54 GB free disk; enough to start.

**R7. Options sleeve** (added Dec 3 at Toluwani's request: options plays are a strategy to integrate and test)
- Today the Thesis Station describes an options play in plain words, labelled untested. Nothing is back-tested yet.
- Data first: the store has no option prices ("not in data"). A test needs historical chains with bid, ask, implied
  volatility and open interest (for example Polygon/Massive options, ThetaData, ORATS or Cboe DataShop; cost to confirm).
- Pre-registered candidates: (a) a defined-risk call spread on each rule BUY, sized so the premium is at most the
  stock trade's risk; (b) short-dated out-of-the-money calls on breakout or momentum signals, with premium capped
  per trade; (c) volatility-aware versions that buy only when implied volatility is low against its own history.
- Fills at the ask on entry and the bid on exit. Cheap out-of-the-money options have wide spreads that eat most of the
  edge. Every trade counts, including the many that expire worthless, so a single large winner proves nothing.
- Same gates as everything else: walk-forward, the 2007-16 holdout where the data reaches, and the Bonferroni count.
  Then paper (Alpaca paper options, to confirm), then shadow, then Toluwani's yes.

**R8. Range calibration** (added Dec 3 at Toluwani's request: the station's bull/base/bear chart is untested)
- Question: does the station's range (20th/50th/80th percentile of the stock's own overlapping 21-session moves over
  the prior 504 sessions) hold the price as often as it claims? A calibration check, not an alpha trial, so it does
  not add to the Bonferroni count.
- Method: rebuild the range at past dates with data up to that date only; record where the price was 21 sessions
  later; non-overlapping dates (every 21st session); S&P single-stock panel, bars from 1995.
- Pass bars (fixed before the first run): inside 55-65%, above bull 15-25%, below bear 15-25%, all years; and inside
  55-65% for 2021 onward alone. 2008, 2020 and 2022 are reported beside it, not scored. 5- and 63-session ranges are
  context only.
- If it passes: the station label becomes "tested: ended inside the range X% of the time (target 60%)". If it fails:
  the label stays untested and the report says by how much and in which years. Either way, no rule changes.
- Script: `scripts/range_calibration.py` (tests in `tests/test_range_calibration.py`); writes `~/range_calibration.json`.
- **Result (Dec 3 2026, test site): passed 4 of 4.** 503 names, 184,536 non-overlapping cases, 1972 to Nov 2026:
  inside 58.7%, above bull 20.4%, below bear 20.9%; out-of-sample (2021 on) inside 57.9%, below bear 22.1%. Every-day
  check 58.6% inside (3.9M cases). Context: 5 sessions 60.0%, 63 sessions 55.3%. Crisis years fail: 2008 inside 39.8%
  with 37.8% below bear; 2020 49.2%; 2022 49.1% with 31.7% below bear. The station label now reads "tested" with the
  crisis caveat. Open idea (needs its own before-and-after test and Toluwani's yes): widen the range in crisis regimes.
- **R8b, widen in stress** (Toluwani chose "test it now, decide on results", Dec 3): one variant, fixed before the run.
  Stressed = SPY 21-day vol above the 80th percentile of its prior 252 days (DAISY's own vol flag); then the bull and
  bear distances from the median are scaled by clip(stock 21-day vol / 504-day vol, 1, 3). Bars: stressed inside
  +5 points or more with below-bear 25% or less; stressed inside 70% or less; all dates still pass R8's four bars;
  stressed 2021-on inside +3 points or more. Script `scripts/range_widen_test.py`. Adopted only on 4 of 4 and a yes.
  **Result: passed 4 of 4** (stressed ~17% of days): stressed inside 51.5% -> 61.1% (2021-on 53.4% -> 60.2%); 2008
  39.8% -> 49.6%, 2020 49.2% -> 54.8%, 2022 49.1% -> 52.4%; calm days unchanged; all dates 60.4% inside, 19.5% above,
  20.2% below. Crisis years still not fully fixed (2008 below bear 37.8% -> 32.3%). **Approved by Toluwani Dec 3**;
  live in the station on the test site (`station.spy_stressed`, `scenarios(stressed=...)`).

## How each round runs
1. Write the hypothesis and its fixed settings here, with the trial count.
2. Smoke-test locally on synthetic data, including a check that pure noise shows no skill.
3. Commit to `next`, run on the test site outside the live pass (never 16:20-17:05 ET or 06:30).
4. Report one table: walk-forward, holdout, SPY, alpha t vs the Bonferroni bar; keep or reject.
5. Update the "Where we are" table and the trial count.

## Scripts
`scripts/strategy_audit.py`, `scripts/alpha_study.py`, `scripts/ml_study.py` (`--retrain monthly`, `--window N`,
`--market-state`, `--halflife N`, `--panel-start`), `scripts/long_history.py`, `scripts/ml_shadow.py` (the shadow model; writes `<data>/stocks/ml_shadow/`), `scripts/range_calibration.py` (R8). Each writes JSON to `~` on the server
and has `--print`.
