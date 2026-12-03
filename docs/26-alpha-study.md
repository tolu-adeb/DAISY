# 26. Alpha study: looking for a real edge (Dec 3 2026)

*Run on the test copy only (`scripts/alpha_study.py`, `scripts/long_history.py`, `scripts/ml_study.py`), Dec 2 to 3
2026. All results are after costs: 1 bp commission plus 5 bp slippage per side, and 50 bp a year to borrow. The
panel is today's 528 S&P core names, so survivorship flatters every result, and more so in the early years. "Top
fifth" means the top 20% of names by score, equal weight, rebalanced monthly. Research, not advice.*

## The answer in one paragraph

Nothing clears the bar. We have now tried 41 ideas, so a real edge needs an alpha t above 3.23 (Bonferroni, 5%).
The closest is a gradient-boosted (GBM) model that ranks stocks for the next month. Trained on data back to 1995
and tested from 2000, its top fifth beat SPY by 5.5% to 6.9% a year (alpha t 2.99 to 3.16). Every version fades
after 2021 (alpha t 0.75 or below), and all three have drawdowns near -55%. The sturdiest result is for the first
goal, beating SPY on risk rather than on return. Volatility-managed SPY had a higher Sharpe and a smaller drawdown
than SPY both in the untouched 2007 to 2016 holdout and after it. Its alpha is not significant.

## Rules and candidates on the untouched holdout (2007-01 to 2016-11)

Every rule decision was made on Dec 2016 to Dec 2026, so 2007 to 2016 is a clean holdout. It includes 2008.

| Strategy | Holdout CAGR / Sharpe / max DD | Dec 2016 on | 2008 | Alpha t (holdout) |
|---|---|---|---|---|
| SPY | 6.72% / 0.42 / -55.2% | 14.71% / 0.85 / -33.7% | -36.69% | n/a |
| System as configured | 4.05% / 0.44 / -12.4% | 2.88% / 0.32 / -21.0% | +7.21% | 0.98 |
| F3: drop the volatility test | 4.65% / 0.49 / -12.4% | 2.71% / 0.29 / -24.0% | +7.12% | 1.12 |
| M5: all engine changes | 7.13% / 0.63 / -14.7% | 4.78% / 0.41 / -23.0% | +10.54% | 1.46 |
| M5 with idle cash in SPY | 7.11% / 0.49 / -37.4% | 10.92% / 0.67 / -27.4% | -17.36% | 0.79 |
| T2: volatility-managed SPY (cap 1x) | 7.19% / 0.55 / -33.9% | 12.60% / 0.90 / -24.5% | -20.84% | 1.19 |
| C6: momentum with trend filter | 8.64% / 0.62 / -25.3% | 7.22% / 0.51 / -27.1% | -0.40% | 1.43 |
| Equal-weight universe (reference) | 10.51% / 0.56 / -53.2% | 14.62% / 0.84 / -38.5% | -32.08% | 2.53 |

Read: the rules protected capital in 2008 and through the holdout (drawdowns of 12 to 15% against SPY's 55%),
but they trail SPY by about 10 points a year since 2016. M5 beat SPY on all three measures in the holdout and lost
on return after it. F3 did not help in the holdout. Only T2 beat SPY on Sharpe and drawdown in both windows. The
equal-weight reference is the most survivorship-flattered row.

## Machine learning (stock models tested 2000 to 2026, 321 months; SPY timing 2011 to 2026, 189 months)

| Model (pre-registered settings) | IC (t) | IC 2021 on | Top fifth alpha / yr (t) | Top fifth 2021 on (t) | Max DD |
|---|---|---|---|---|---|
| GBM, yearly refit | 0.022 (2.81) | 0.010 | +5.49% (2.99) | +3.07% (0.75) | -57.7% |
| GBM + market-state inputs | 0.013 (1.31) | -0.017 | +6.71% (3.16) | +0.19% (0.04) | -58.9% |
| GBM + market state + 3-year half-life | 0.017 (1.56) | -0.028 | +6.85% (3.14) | -1.56% (-0.34) | -54.6% |
| GBM, monthly refit | 0.017 (2.26) | 0.007 | +4.34% (2.39) | +0.88% (0.22) | -60.2% |
| GBM, 3-year rolling window | 0.006 (0.85) | -0.007 | +3.52% (2.13) | -1.79% (-0.49) | -58.4% |
| Ridge, yearly refit | 0.015 (1.52) | 0.008 | +2.79% (1.23) | +0.34% (0.07) | -60.9% |
| Control: 12-1 momentum rank | -0.010 (-0.82) | -0.004 | +2.96% (1.47) | +0.27% (0.06) | -53.0% |
| SPY in/out timing (logit, GBM) | AUC 0.46 to 0.48 vs 0.66 for "always up" | | -2.6% to -2.7% | | -33.7% |
| Desk ML filter on swing trades | win rate 61% vs 51% (full period) | OOS avg R -0.0018 (t -0.16) | | | |

Read:
- Only plain GBM has both a usable IC t and an alpha t near the bar. The market-state versions raise alpha but
  lower IC, which is the pattern of fitting older regimes. Monthly refits and short windows made things worse.
- SPY timing loses to holding SPY in every version. We stop it.
- The desk ML filter raises the win rate but does not raise R out of sample. It stays off.

## Why it fades after 2021 (untested hypotheses, to test next)
1. Returns were concentrated in a handful of mega-caps in 2023 and 2024, so cross-sectional ranks mattered less.
2. Momentum and value behaved unusually after 2021: the 12-1 control also lost its IC.
3. Fewer recent years to learn from. Recency weighting did not fix it.

## Decisions taken (research only; no rule changes)
- **Shadow:** plain GBM, frozen as `gbm_rank_v1` (`scripts/ml_shadow.py`). It runs on the test site, logs every
  forecast with its model version, and is scored monthly: top fifth against SPY over 21 sessions, plus IC.
  It never changes a pitch.
- **Next round (R1/R2):** new inputs, not more tuning. That means earnings surprises, estimate revisions, quality
  and value (FMP), survivorship-free membership, and the 1,977-name live universe.
- **Goal 1 candidate:** volatility-managed SPY, for idle cash. It needs Toluwani's yes and a paired Sharpe test
  before it goes anywhere near a pitch.

Trial count after this study: 41. Bonferroni bar: t > 3.23.
