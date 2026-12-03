# Phase 3 back-test numbers (run once, Dec 2-3 2026, test copy, 79 min)

Source: `scripts/strategy_audit.py` on `~/abg-next-data`; full JSON at `~/phase3_audit.json` on the server
(`.venv/bin/python scripts/strategy_audit.py --print` reprints it). Window 2016-12-01 to 2026-12-01, 528 S&P core
names, membership rows 1,245, costs 1 bp commission + 5 bp slippage + 50 bp/yr borrow. In-sample (IS) = before 2021,
out-of-sample (OOS) = 2021 on. Walk-forward (WF): anchored, DEFAULT_GRID, test years 2021-2025.

## System
| | CAGR | Sharpe | Max DD |
|---|---|---|---|
| Baseline, 10 y | 2.55% | 0.31 | -18.3% |
| SPY, 10 y | 14.76% | 0.85 | -33.7% |
| Baseline IS / OOS | 3.34% / 2.23% | 0.42 / 0.26 | -18.3% / -15.4% |
| WF OOS (stitched 2021-25) | 0.91% | 0.15 | -15.2% (2 of 5 years positive) |
Years: 2016 -0.3%, 2017 13.0%, 2018 -4.3%, 2019 3.0%, 2020 2.9%, 2021 6.8%, 2022 -7.6%, 2023 2.7%, 2024 9.3%, 2025 3.4%, 2026 -1.9%.
Swing trades (trend + MR): 7,318, win 50.7% [49.8, 51.7], avg +0.0066R [-0.0056, +0.0187]; IS +0.0265R (t 2.31), OOS -0.0072R (t -0.75).

## Books (each alone, crisis book on)
| Book | CAGR | Sharpe | IS CAGR | OOS CAGR | first 8 y | last 2 y | Trades / fills | Avg R [90% CI] | Win [90% CI] |
|---|---|---|---|---|---|---|---|---|---|
| Dual momentum | 2.57% | 0.27 | 2.91% | 2.55% | 3.04% | 0.62% | 364 fills | n/a | n/a |
| 12-1 momentum | 3.00% | 0.29 | 1.43% | 4.34% | 2.77% | 4.46% | 2,119 fills | n/a | n/a |
| Trend pullback | -2.28% | -0.34 | -1.37% | -2.77% | -0.85% | -7.75% | 3,288 trades | -0.0031 [-0.024, +0.018] | 38.0% [36.6, 39.4] |
| Mean reversion | 0.44% | 0.10 | 4.68% | -2.19% | 2.22% | -6.41% | 3,970 trades | +0.0118 [-0.001, +0.025] | 61.4% [60.2, 62.7] |
Trend R: first 8 y +0.0112, last 2 y -0.0292. MR R: first 8 y +0.0243 (t 2.5), last 2 y -0.0178.
Stops: trend 237 stop exits (7.2% of trades), 32 filled at a gapped open; MR 417 (10.5%), 44 at a gapped open.
By regime (trend / MR avg R): bull_chop +0.0003 / +0.0117; bull_trend -0.0096 / +0.0118. No trades in risk-off or crisis.
Trades per year (trend / MR): 2022 only 48 / 59 (risk-off or crisis on 91.6% of 2022 days).

## Market filter since 2016
Risk-off 13.3% of days, crisis 14.6% (27.9% together); 31 spells, median 12 sessions, longest 87.
By year (risk-off or crisis share): 2018 46%, 2020 32%, 2022 92%, 2024 24%, 2025 26%, 2026 28%.
SPY next-day mean: bull_chop +6.5 bp, bull_trend +4.7 bp, risk-off -1.8 bp, crisis +14.9 bp (sd 217 bp).

## Overlap, costs, ablations
Swing entries on a name 12-1 momentum already held: 699 of 7,318 (9.6%). Name-days in 2+ books: 2,632 of 65,995 (4.0%).
Slippage x4 (20 bp): CAGR -0.25%, Sharpe 0.03; swing -0.057R (t -7.9).
Ablations (CAGR / Sharpe / max DD): baseline 2.55% / 0.31 / -18.3%; fixed weights 2.11% / 0.29 / -17.1%;
no crisis mode 3.97% / 0.45 / -14.4% (full period only, no OOS split yet).
Crisis alpha recent fills: 2026-11-20 buy SHY 190, short SPY 37.

## Fixes (with vs without)
| | Full CAGR / Sharpe / DD | OOS full-run CAGR | Swing OOS avg R | Trades taken in risk-off/crisis | WF OOS CAGR / Sharpe / DD | WF positive years |
|---|---|---|---|---|---|---|
| Baseline | 2.55% / 0.31 / -18.3% | 2.23% | -0.0072 | 0 | 0.91% / 0.15 / -15.2% | 2 of 5 |
| F1 risk-off half size | 2.93% / 0.33 / -17.8% | 2.77% | -0.0063 | 2,364 at -0.0104R | 0.82% / 0.14 / -16.6% | 3 of 5 |
| F2 risk-off + crisis half | 3.15% / 0.35 / -17.7% | 3.17% | -0.0056 | 3,737 at -0.0093R | 0.64% / 0.12 / -16.4% | 3 of 5 |
| F3 no volatility leg | 2.93% / 0.33 / -19.0% | 2.88% | +0.0066 | 0 | 1.97% / 0.27 / -15.5% | 2 of 5 |
WF per year (return): baseline 2021 7.1%, 2022 -6.9%, 2023 0.0%, 2024 5.3%, 2025 -0.4%;
F3 2021 7.6%, 2022 -7.7%, 2023 0.0%, 2024 11.4%, 2025 -0.4%.
