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
  bar for that count (41 trials so far, so t > 3.2).
- Survivorship bias is labelled wherever results use today's index members.
- Anything untested is labelled untested. Missing data reads "not in data". Every number is computed in Python.
- New models run in shadow mode on the test site for weeks before they touch a pitch. Nothing goes live without
  Toluwani's yes, and nothing changes on live before Sunday Dec 6.
- Stop rule: if a round finds nothing, the report says so plainly; we never present noise as an edge.

## Where we are (Dec 3; details in docs/26-alpha-study.md once written)
| Tested | Result (2016-26, out of sample) | Verdict |
|---|---|---|
| Current system | WF 0.91%/yr vs SPY 14.7% | No edge |
| All engine changes (M5) | WF 5.2%; with idle cash in SPY 11.7% | Below SPY |
| 10 published ideas (momentum, low vol, 52-week high, reversal, SPY timing...) | No alpha t above 0.9 | Not significant |
| Volatility-managed SPY | Sharpe 0.90 vs 0.85, max DD -24.5% vs -33.7% | Promising, not significant |
| ML stock forecasts (ridge, trees, ensemble) | IC about 0 | No skill |
| ML SPY forecast | AUC about 0.4 | Worse than "always up" |
| Desk ML filter (trend pullback) | Helped before 2021, not after | Fails OOS |
| Market-state inputs on 2015+ data | IC slightly negative | Worse |
| Full history from 1995 (2007-16 holdout, 2008) | Queued on the test site | Pending |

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

## How each round runs
1. Write the hypothesis and its fixed settings here, with the trial count.
2. Smoke-test locally on synthetic data, including a check that pure noise shows no skill.
3. Commit to `next`, run on the test site outside the live pass (never 16:20-17:05 ET or 06:30).
4. Report one table: walk-forward, holdout, SPY, alpha t vs the Bonferroni bar; keep or reject.
5. Update the "Where we are" table and the trial count.

## Scripts
`scripts/strategy_audit.py`, `scripts/alpha_study.py`, `scripts/ml_study.py` (`--retrain monthly`, `--window N`,
`--market-state`, `--halflife N`, `--panel-start`), `scripts/long_history.py`. Each writes JSON to `~` on the server
and has `--print`.
