# Futures search: what we've learned (NQ/ES)

A running list, updated after every futures batch. Each new batch is designed from this list plus published evidence,
and each result in docs/29 ends with one line: what it taught us and how the next batch adapts.
(Toluwani, Dec 8 2026: "be thinking dynamically and learning from the previous batches so that we're not just throwing
darts".) Window 2020-01-02 to 2026-03-31; costs NQ 1 point / ES 0.5 point a side; forward paper is the only clean exam.

## What holds
1. The morning move carries on to the close on NQ. It holds at every decision time from 09:45 to 10:45 (best at 10:30,
   Sharpe 0.89; batches 82-91), and out of sample in the walk-forward scan (check-year t 2.96 at 10:30, 2.4 at 11:30,
   2.1 at 12:00). Fading it loses (lunch reversal -0.31, batch 105).
2. A slow trend filter (long NQ above its 50-day average) mostly cuts drawdowns rather than adding return (0.79, dd -22%
   vs -35%; batches 68-70). Mixing it with the morning rule gives the best results so far (1.12-1.18, hindsight;
   batches 89, 99): the two make money in different years.
3. Big holds fix the cost problem (scalps lost all their gross edge to a 2-point round trip; batches 52-64).

## What doesn't
4. The clock alone: 483 time-of-day / weekday / release-day / after-big-move cells, 0 survivors of rolling checks
   (null 0.35). Europe open, Asia break, overnight, last half hour, 13:00, expiry week, turn of month, skip Monday:
   all below.
5. Stacking filters on the morning rule (strong days, busy days, confirmation, breakeven, wide ranges) made it worse
   every time (batches 85, 87, 95, 101). Each filter halves the trades and keeps the noise.
6. The NQ morning lean does not carry to ES (-0.10, batch 89). It looks NQ-specific (tech-heavy, more trend days).
7. Learned models on price features (1-second logistic, batch 80) and fades at the day's extreme (batches 46, 49)
   found nothing after costs.
8. Rates and dollar "calm" filters behave like the trend filter (0.81 / 0.53), not a new edge (batch 75).

9. The VIX regime (calm, normal, stressed, backwardation, spike) does not change the morning follow-through: 0 of 290
   cells survived (VIX scan). After a VIX spike it slightly reverses; on stressed days it is a little broader, both weak.

10. A band break around the 09:30 open (the six-indicator handoff's rule P, batch 202) is a relative of item 1, not a
   new edge: 0.75 on NQ with the CPR filter (0.62 without), correlation 0.5 with the 10:30 rule, negative on ES. A
   fill two seconds late costs about 2 of its 7.65 net points. On high-impact release days it made nothing
   (PF 0.98 vs 1.34; chi-squared p 0.06, uncorrected). The other five indicators' rules (fades, dip in a trend, 10:00
   side call, squeeze, z-score) failed on 16 years in the handoff itself.

## How the next batches adapt
- Build on item 1 by changing how much is held and when (scale in, scale out), not by filtering days (item 5).
- Test new inputs only through the walk-forward scan first (item 4's method), then make a rule of what survives.
- Candidate inputs with published evidence: dealer options positioning (gamma) from the nightly options archive,
  VIX term structure, intraday bond and dollar moves.
- Mixes count as hindsight; anything kept goes to Toluwani for paper; forward paper is the exam.

## Ingredients for mixes (daily return series on the server, research/books/<file>)
Weak-alone but low-correlated books are kept here so mixes can pull them back in. Any mix that reuses them is
labelled hindsight and counts as a new trial.

| book | file | Sharpe 2020-on | corr NQ / SPY | note |
|---|---|---|---|---|
| fut_morning_scale_in | batch109_fut_morning_scale_in.csv | 0.92 | 0.01 / 0.02 | best single futures rule; worst drop -17% |
| fut_first60_follow (10:30) | batch84_fut_first60_follow.csv | 0.89 | ~0 / ~0 | owner veto, on paper |
| fut_first_hour_spread | batch97_fut_first_hour_spread.csv | 0.80 | ~0 / ~0 | five decision times |
| fut_trend_50d | batch68_fut_trend_50d.csv | 0.79 | high / high | cuts drawdowns; best partner so far |
| fut_rates_calm_long | batch75_fut_rates_calm_long.csv | 0.81 | high / high | like the trend filter |
| fut_vwap_trend | batch50_fut_vwap_trend.csv | 0.59 | low | 1.20 before costs |
| fut_gap_go | batch66_fut_gap_go.csv | 0.52 | low | big points per trade |
| fut_morning_scale_both | batch111_fut_morning_scale_both.csv | 0.86 | ~0 / ~0 | smallest drop (-13%) |
| fut_afternoon_follow | batch103_fut_afternoon_follow.csv | 0.38 | 0.01 / 0.02 | same years as the morning rule |
| fut_dip_buy_3d | batch67_fut_dip_buy_3d.csv | 0.32 | 0.40 / - | +35.6 pts a trade |
| fut_trend_50d_es | batch70_fut_trend_50d_es.csv | 0.71 | high | ES version |

## What paper taught us
Rule (Toluwani's yes, Dec 8 2026): once a few weeks of forward paper exist, read a weekly summary of the 11 futures
paper books and add a dated line here. Learn (a) where live differs from the back-test (real costs, slippage, fills,
data gaps) and fix the harness, and (b) which families hold up live and which fade, to steer which families get
trials. Never retune a book's rules from its own paper results.
- 2026-12-28 (first read, 8-13 sessions to Dec 23; scripts/paper_fut_read.py, runner paper_fut_read_1228b): **the 10:30 rule leads, the earlier decision times lose, and no harness gap showed up.** 10:30 follow-through +7.9% (13 trades, +81.5 pts net a trade, 54% won; back-test pace z +1.2), scale-in +4.3%, scale-both +2.1%, 10:30 + trend mix +3.9%, vs NQ held +1.5% on the same days. 09:45 rule -4.0% and 10:00 break-even -2.6% (z -0.8 and -0.7): same order as the back-test (10:30 best), within noise. Three sessions (Dec 10, 17, 18; 300-500 pt days) made most of the gains, so points a trade are far above the back-test's and say more about December's ranges than the rule. Trend books (50d, 100d, ES 50d) were flat all 13 sessions; rates-calm long rode the Dec contract down to its roll (-853 pts, a real loss, the roll close worked) and is +1.9% on the new contract. Six-indicator band books +2.6% on 3 trades; the 07:00 scan rule -1.3% on 3 trades (z -2.0 on n=3: too few to read). Harness: entries at the stated times, stops and 15:59 exits and the roll close all logged as written; the Dec 24 half day is skipped by design (whole sessions only); costs are still the assumed 1 pt a side, since nothing is filled at a broker (unmeasured). No rule changed.

## Batch log (one line each)
- 103: no clock outside the morning matters -> stop guessing windows; scan instead.
- 105: lunch fade loses, Mondays were strong -> the morning move persists; skip calendar ideas.
- timing scan (walk-forward): 0 survivors; only the morning follow-through holds -> build on it (109, 111).
- 109: scale in on continuation = 0.92, drop -17% (vs -26%), every year 2021-25 up -> sizing beats filtering; test exits next (111).
- 111: scale out 0.88 (drop -22%), in+out 0.86 (drop -13%) -> exits trade return for a smaller drop; the entry side matters more. Stop exit variants; scale-in goes to paper (his call) and to cross-desk mixes.
- VIX scan: 0 survivors (null 0.05) -> no VIX filter; NQ price + daily macro inputs have run dry; wait for new data (options positioning) and let paper judge.
- cross-desk (stock thread's batch 112): morning_scale_in and the 10:30 rule correlate 0.84, so in a mix they are one bet; at 0.5 each on the 2.0 short book the mix reached 2.0-2.1 Sharpe but a -30% drop and failed regimes (down beta -0.53) -> size futures legs small (0.25) in cross-desk mixes and use only one morning-follow version.
- 202 (handoff rule P): NQ 0.75 / 0.62, ES negative, corr 0.5 with the 10:30 rule, entry flattered ~2 pts, no edge on release days -> no more six-indicator rules; paper judges the two NQ books; test it only as a mix part and the release-day split once (204).
- 204 (combos + published sizing): rule P skip-release-days 0.95 (missed its own mark by 0.001), P + 10:30 mix 0.93, P + 10:30 + trend 1.20 (vs 1.18 without P), volatility-managed hold 0.74 / with trend 0.78 -> combining added nothing new; volatility sizing only trims the drop; stop the handoff line, let paper judge.
- states scan (13 day states from the six indicators + NR7 / inside day / narrow pivot range, 754 cells): 1 survivor (07:00-07:29 up the morning after an upside band break; null 0.25, max 1), 0 in the follow-through map -> day states do not change the morning follow-through; test the one cell as a single rule (206), nothing else.
- 206 (scan survivor as a rule): 07:00-07:29 long after an upside band break = 1.88, +5.0 pts net a trade, every year up, 1.14 at 2x cost; in-sample by construction -> paper from Dec 14 is its exam; no variants until paper has months; measure the 07:00 spread.
- Live entry report (Dec 23 2026, report only): entry late by 0/2/5 minutes: 10:30 follow 0.87/0.71/0.63, 09:45 follow 0.65/0.74/0.55, band break 0.79/0.65/0.52, 07:00 scan book 1.80/1.29/0.61. The scan book's edge sits in the first minutes after 07:00, so its paper record (filled at the 07:00 bar's open) overstates anything slower than a resting order. The first second costs about 0.9 points on the follows and 2.2 on the band break.
- 250 (three rules from a signal group's stated method, fixed stop and a runner to the close): level fade -0.66, failed-break reversal 0.17 (0.69 before costs, beats 98.5% of random entries), model of their entry timing -0.12 (worse than random) -> the method's mechanical parts do not survive costs at ~600 trades a year; line closed with 46 and 49. Only the failed break has anything before costs.
- 252 (failed break + stated context; + walk-forward forecast; both hindsight, scored 2021-on): context 0.35 (ungated same days 0.38; half the trades, drop -27%, 0.05 at 2x cost), forecast -0.39 (its picks did not hold out of sample) -> filters and a learned gate add nothing on price, VIX and calendar inputs; next step needs inputs not yet used: semiconductor stocks minute by minute (the 1-minute stock archive may hold them; untested), order book and gamma (no history here). Both failed-break versions on paper from Dec 28 2026 for information only (his direction).
- 254 (failed break only when NVDA/AMD/AVGO sit on the trade's side of their VWAP; hindsight): 0.28 after costs (ungated same window 0.42), but per trade +7.1 points before costs when the chips agree against +0.65 when they disagree, win 30% against 20% -> chip confirmation is the first context input with real per-trade information on this rule; as an on/off gate it cuts too many trades. Against the goal benchmark (+9 points a call after costs, PF 1.8): +5.1 and PF 1.09. Next: use it for side or size, not as a gate (new trial).
- 256 (same failed break, every trade taken, 3x when the chips agree and 1x otherwise; hindsight): 0.47 after costs against 0.42 flat, 0.21 at 2x cost, beats 98.5% of random, drop -28% -> sizing by the chip reading helps a little and not enough (written line 0.72); the failed-break rule is closed to further variants after four hindsight tries (252 x2, 254, 256). Best the method's mechanical parts reach is about 0.4 to 0.5.
