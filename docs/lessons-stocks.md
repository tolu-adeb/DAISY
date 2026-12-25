# What the stock search has learned (running list)

Toluwani, Dec 7 2026: "be thinking dynamically and learning from the previous batches ... not just throwing darts".
Every new stock batch is designed from this list plus real-world evidence, and every result adds one line under
"Latest" (what the batch taught, how the next adapts). Details and numbers live in docs/29-edge-search.md.

## What works (clean, pre-registered)
- **Fresh share supply by small, unpunished issuers gets sold.** Form D (private sale notices) is the core edge
  (formd20_short 1.51, holdout 2025-26 held 1.53). 8-K 3.02 and NT late filings carry a weaker version.
- **Hunger sharpens it.** Cash burners (net loss and negative operating cash flow in the latest 10-K/Q), fast burners
  (burn >= 25% of assets a year), and repeat raisers within a year are the stronger shorts (fast burn 1.75, hungry 1.67,
  union of hungry Form D + hungry late filers 1.79, all exams passed).
- **20 sessions is the right hold** (10 too short, 40 adds drop).
- **Size scales cleanly** (same trades, linear return and drop), but the short book's crash cushion grows with size:
  down-market beta passes -0.3 at about 2-3x.
- **The lean lives in falling MONTHS, not days.** Squeeze risk builds over weeks: a down-day beta hedge holds almost
  nothing (b106); a down-month beta hedge fixes it, and measured over ALL history it never goes dormant (b108: 1.96 and
  1.93 at 3x / 2x). Short windows (24-36 months) go dormant in rising markets (exam_dfit).

## What does not work (closed families)
- Other 8-K items (1.01-5.03 except 3.02), insider Form 4/144, 13D/13G, tender offers, S-1/S-4/424B/shelf takedowns on
  their own, comment letters, FTD spikes, XBRL accounting ranks, reverse splits, dividends, calendar/index flows on single
  stocks, short-volume bursts beyond the squeeze guard, news (no free history).
- Prior price fall as a filter: fallen names are WEAKER shorts (they carry the squeeze); fresh supply on an unpunished
  stock is the edge.
- Leverage inside the engine (financing and gross caps) and average-beta hedges on low-beta books.
- Burn state alone (without the raise notice): no signal; the notice carries the edge.

## Open limits
- 10% a month is out of reach on this edge family: best clean books make 3-3.5% a month; 10% would need ~7x with a
  -80% drop.
- Exams of the hedged size-ups fail narrowly on one hedge neighbour: the books sit near the -20% guard.
- Free server data for new event families is close to exhausted; new alpha needs a new data source (see the data-source
  plan) or deeper joins of what works.

## Ideas for the restart: indicator and level context (his ask, Dec 11 2026)
- Use indicator and level context as FEATURES for pattern discovery, not as stand-alone signals: Bollinger bands, a
  squeeze flag (band width in its own low percentile), prior-day high/low/close, overnight range, opening range, VWAP,
  round numbers. Same rules: pre-registered, counted as trials, labelled "published" where they are.
- Squeeze = a volatility state: try it first as a sizing or regime input on books that already pass (e.g. scale the
  event shorts down when the name is in a squeeze before a raise), not as an entry rule.
- Levels have the best published support (Osler: clustered orders at round numbers and prior extremes): test as a filter
  on existing entries (enter only when price is not pressed against a level) and as a stop or exit placement.
- Already closed: QQQ level-rejection day trade (batch 44, -4.0, real levels beat only 31.5% of shifted levels) and the
  20 daily close/volume patterns (batch 166, none |t| >= 3). So expect the value, if any, as context on known edges.
- Stocks: the 1-minute archive and the measured S&P quote spreads (Dec 11) make intraday levels testable at real cost.

## Restart aim (his yes to the forecaster plan, Dec 23 2026)
- The Jan 5 restart aims for TWO NEW families with low correlation to the hungry-union shorts, because stacking more
  supply shorts adds little (forecaster: at correlation 0.2 stacked books cap near Sharpe 2.1). Every new family's result
  reports its daily-excess correlation with hungry_union20_short (and the small-auditor book); target |corr| <= 0.3.
- Order: (1) borrow-fee jumps from the nightly IBKR/Alpaca archive (first, as planned; check it is not the same short
  names), (2) weekly reversal (batch 210, other thread, re-registered after 1), (3) a non-supply family from the idea list
  (indicator/level context, options archive once it has enough history). Same protocol; nothing here changes a rule.

## Dec 24 round (batches 212-220, graded at real per-stock spreads)
- All nine books below. Real spreads cost 0.4-1.6 Sharpe on rules that trade thousands of small names: next families must
  trade rarely or in liquid names (S&P quote spreads, median 3 bps, are cheap; pool small caps are 15-70 bps a side).
- Negative signs worth a fresh hindsight-labelled test, not a flip in place: auditor upgrade long (t -4.4), round-number
  touch long (t -8.2). Low correlation alone is easy (-0.3 to -0.44 for five books); it needs a positive edge.

## Dec 24 second round (batches 222-240: the 500 most traded names + ETFs, published signals)
- All 13 books below, at flat costs too. Best: cyclical-vs-defensive SPY timing 0.52 (SPY 0.63), residual momentum long 0.15.
- Price-only published signals (seasonality, smooth momentum, tug of war, lottery, 52-week high, industry laggards, residual
  momentum, quarter-end losers, US-leads-countries) show nothing since 2020 in liquid names. Do not retest these families.
- SPY-hedged long books of liquid names carry a hidden bet against the largest stocks (-5 to -10% a year since 2020): test
  long-short, or against the equal-weight universe.
- The Abdi-Ranaldo spread overstates the mean cost of heavily traded names (reversal thread, batch 210): read flat costs too.
- Next: non-price data only (borrow-fee jumps Jan 5; filing fields on liquid names).

## Non-price round, Dec 24 (batches 242-246 + hedge gap report)
- Filing events on the 1,000 most traded names: nothing (Form D 0.11 on 191 events). The filing edge exists only where
  names are small, slowly repriced and costly to borrow: the edge and the cost problem are the same thing.
- FINRA short volume as a weekly liquid book: dead on turnover (it also repeated batch 42's closed "short share" idea).
- Insider open-market purchases (Form 4 data sets, new): below against SPY, and still about -2% a year (t -1) after the
  size gap is removed. Closed.
- Since 2020 the equal-weight pool trails SPY by 6.4% a year (top 1,000: 2.6%; top 500: 1.4%). Hedge small-name longs with
  a small-cap or equal-weight proxy, or report the attribution beside the grade.
- Of 12 free non-price sources, 10 are tested: only SEC filings (small names) and the short-volume burst gave leads.
  Waiting on data: borrow fees (Jan 5), options archive, news history (about April 2027). Untested: FINRA short interest.
- Process: grep docs/29 before calling a source untested; memory notes on data status go stale.

## Mix ingredients (both desks)
Rule (Toluwani, Dec 7 9:38 PM ET): when designing a mix, first check this list for earlier books (stock or futures, kept
or closed) that have low correlation with the mix or earn in its bad months. Reused parts are hindsight; every mix is a
trial. Source: research/books/mix_ingredients.csv (scripts/mix_ingredients.py), refreshed when a new anchor arrives.
Futures parts and notes: docs/lessons-futures.md "Ingredients for mixes" (fut_morning_scale_in, corr with SPY 0.02;
fut_first60_follow; fut_trend_50d cuts drawdowns but tracks equities).

Top ingredients for the 2.0 anchor (mix_ingredients, Dec 8): anchor's bad months = sharp rising/squeeze months.
Low corr + positive there: fut_morning_scale_in, fut_first60_follow / first60_quiet / first60_strong_be, fut_first30_*,
fut_gap_go; NQ trend filters (trend_50d/100d) earn there but track equities; bond month-end and rebal_flow_ls are
uncorrelated but tiny. Long-equity books earn there but are SPY with -40% drops (skip).

## What paper taught us
Rule (Toluwani yes, Dec 8 2026): once a few weeks of forward paper exist, read a weekly paper summary and add a dated line
here. Learn (a) where live differs from the back-test (real costs, slippage, missed or late filings, data gaps) and fix the
test harness for every future batch; (b) which families hold up live and which fade, to steer which families get trials.
NEVER retune a book's rules or settings from its own paper results (that bends it to the recent past and spends the only
untouched test). Paper started Dec 7-8 2026; first entry due after about three weeks (late Dec 2026).
- Dec 14 2026 (10 sessions, model fills; paper-lessons thread, data in project files research/paper-lessons/): no stock
  family outside its back-test range (shorts median -0.4% vs +1.1% pace, mixes +2.3% vs +2.1%, blends -1.2% vs +0.7%).
  All stock books beat SPY (-4.8%) mostly through the short lean (mixes +1.1% on SPY down days, -0.7% on up days): judge
  on market-adjusted return, which is about flat. Futures: 09:45/10:00 entries -4.7% to -7.2% (3 outside range), 10:30
  follow and scale-in +1.5% to +3.1%: only the 10:30 follow-through holds. HARNESS FIX FOR THE RESTART: the nightly rebuild
  rewrote past days of the 8-K share-sale shorts, always worse (repeat -1.7 pts, burn -0.9, sale -0.4) = late 8-K items in
  the back-test store; grade 8-K families on each filing's acceptance time (first_seen.json snapshots live from Dec 14;
  acceptance times in research/filing_time/). Too few sessions to judge any book.

## Milestones
- Dec 8 2026: hungry_union20_short_x15_hfit = first pre-registered book at Sharpe 2.0 to pass its exam (b118 + exam_uhfit);
  on paper. Built step by step from lessons: event edge (Form D/late filers) -> hungry filter -> union -> size -> hedge where
  the lean lives -> never-dormant hedge.

## Latest
- b98: a mix with the union sleeve adds return, not Sharpe -> mixes stay hindsight; focus on clean books.
- b100: average-beta hedge does nothing on near-zero-beta books -> measure the lean where it lives (down markets).
- b102: down-month hedge fixes the lean and lifts Sharpe -> test whether it is robust (exam).
- exam_dfit: 24/36-month windows go dormant -> try always-on versions (days, all history).
- b106: down-day hedge too small -> the lean is monthly; use all-history months.
- b108: all-history down-month hedge = best clean books (1.96 / 1.93); exam fails narrowly at one neighbour -> owner
  veto put them on paper; next: same hedge on the widest book (b110), then let paper decide.
- b110: all-history hedge on the widest book = first clean 2.02 (46.6%/yr, drop -17.8%) -> exam it; pull mix parts that earn in its bad months (ingredients report, both desks).
- exam_uefit: union x15 efit misses on one neighbour (d16 drop -20.73%) like efit -> the drop guard, not the edge, is
  the binding limit; paper decides; ingredients report says the anchor loses in squeeze months.
- b112 (queued): add futures morning rules (corr ~0, earn in squeeze months) as a margin overlay on the 2.0 book.
- b112: futures morning overlay on the 2.0 book = 2.00-2.13 Sharpe, 5%/month, but drop -30% and regimes fail ->
  the two morning rules are one bet (corr 0.84); count correlated ingredients as one part and size the overlay by its own
  drop (<= ~0.3) next time.
- drop tier: soft -25% band adopted (paper only, brake at -15%); 8 books move; the exams' failing neighbours were dormant
  hedges, i.e. the unhedged book's drop -> an always-on hedge is what makes these books robust.
- b114: futures overlay at 0.25, one morning rule only (+ 0.25 NQ trend) = 2.16 / 2.26, drop -18.9%, robust -> sizing by
  each part's own drop works; best mix so far (hindsight). Next: fix the hedge's warm-up gap so exams stop failing on
  dormant neighbours (b116, +0.25 SPY prior).
- b116: +0.25 SPY warm-up prior = 1.97 / 1.99 but regimes fail (lost in covid) -> the hedge's direction matters by
  regime: long SPY helps in squeezes, hurts in crashes; a fixed prior is not the fix. Next idea: a prior that is the
  book's own early down-day beta (data-driven, 0 when unknown), or accept the soft band and let paper decide.
- b118: down-day-beta warm-up (data-driven) keeps every b110 number and robustness (x15 2.01 / -18.2%, x2 2.01 / -23.7%)
  -> exam_uhfit tests whether the d16 neighbour now stays inside the drop mark.
- exam_uhfit: x15_hfit PASSED (d16 -19.3%) -> the data-driven warm-up closed the dormant-hedge gap; first exam-passed book
  at 2.0, on paper (auto). x2 misses the soft mark by 0.02 -> size, not signal, is the limit at 2x.
- b120: mix rule on the exam-passed anchor = 2.25, same as v114b -> the mix gain is the futures overlay, not the anchor's hedge form.
- b122: the never-dormant hedge on the Form D x3/x2 books = 1.95 / 1.92, robust -> same fix generalises; exam_fhfit queued.
- exam_fhfit: both Form D hfit books PASSED (d16 drops -17.2% / -19.9%) -> the warm-up fix holds on every book tried;
  both on auto-paper. Size is now the open limit (x2 union -23.7%): b124 tests whether batch 57's squeeze stand-aside
  (hindsight marker) takes the 2x union inside -20%.
- b124: squeeze stand-aside lifts Sharpe 2.01 -> 2.10 but the drops do not move (x2 -23.65%) -> the worst drop is not the
  2020-21 squeeze; guard closed for this book. Next: drop_anatomy report (when and in what tape the drops happen) before
  any new drop rule.
- drop_anatomy: union's worst drops = sharp small-cap rallies (2020 crash rebound -18%, 2020-21 squeeze -16%, spring
  2021 -14% at 1.5x); Form D books' drops scattered. Three episodes are too few to fit a guard without hindsight ->
  stop drop-guard trials on these books; paper decides; next trials need new information, not new guards.
- si_probe: FINRA short-interest files (CDN) hold exchange-listed names back to 2019+ -> b126 tests short interest as a
  signal and as a crowding filter on the union book (squeeze fuel measured directly, not fitted to episodes).
- b126: short interest = nothing (crowded short -0.09, covering long -0.41; dropping crowded names from the union made
  its drop worse) -> the union's pain is not about crowded shorts; family closed. Next: name/ticker changes (b128).
- b128: name/ticker changes = NEW EDGE FAMILY: namechg20_short 1.58, drop -11%, corr 0.19 with the union (kept: alpha t
  3.53 < bar, feed only from Oct 2019); the raise join does NOT sharpen it (1.30) -> renames carry their own information.
  b130: rights/stock dividends too rare in the pool (not in data). Next: namechg as a mix part (b132, hindsight); an exam
  needs a longer event history (another source for pre-2019 renames, e.g. EDGAR former-name records).
- b132: union x15_hfit + 1.0 namechg = 2.31 (2.52 with the futures parts), 4.3-4.9%/month, but drop -22-23%: two shorts
  share the rally risk even at corr 0.19 -> size added short parts by the drop (about 0.5), not by correlation.
- b134 (EDGAR former names): the name-change short replicates on SEC records (1.47, corr 0.60 with b128) and is positive
  before 2020 (0.62) with robust regimes, but stays kept (t 3.59 < 3.89, return = SPY's). Next: a small, drop-sized mix part;
  new data next = auditor size (PCAOB Form AP) as a hunger join.
- b136 (PCAOB Form AP, new data): the auditor splits the supply edge. Hungry-union events at small audit firms (<= 100
  issuer clients) read 1.84 (passes, drop -8.6%); the same events at bigger firms 0.79. Next: exam; then auditor
  turnover / tiny firms as joins.
- b138: auditor change 1.41 on 190 events (not in data); small auditor on NOT-hungry filers 0.30. The small auditor sharpens
  hunger, it is not a signal alone. Next: size the small-auditor union (b140) and its exam.
- exam_smallaud PASSED (auto-paper); b140: the small-auditor union sizes cleanly with b118's hedge: x2 2.00, 42%/yr, drop
  -13.5%; x3 2.00, 66%/yr (4.5%/mo), drop -19.8%. A cleaner base book leaves room to size. Next: their exam (exam_shfit).
- exam_shfit: small-auditor union x2 hedged passed every step (auto-paper, 42%/yr, drop -13.5%); x3 passed (soft drop:
  d16 neighbour -22.9%). The drop limit, not the Sharpe, still sets the size ceiling at about 2.5-3x.
- b142: the small-auditor split holds on 8-K 3.02 (1.60 vs 0.59) and late filers (1.16 vs 0.47); auditor size marks the weak
  issuer in every supply family, but does not fix the 3.02 squeeze drop (-30%). Next: name changes (b144).
- b144: small auditor on name changes: Alpaca 2.06 on 160 events (not in data), EDGAR 1.58 (kept, 9.6%/yr < SPY);
  big-auditor halves 0.50/0.66. Fourth family where the split holds; auditor family mapped (audit lag = batch 25's closed
  filing lag). Next: a new data source, not another auditor cut.
- b146/b148: new EDGAR forms RW (withdrawn registration), S-8 and PRE 14A: all below (0.10-0.61), and hunger does NOT
  sharpen them. An intent or admin filing is not the raise; only filings that record money raised or needed now carry the
  edge. Next (b150): use them only as flags on the passing union, not as events.
- b150: PRE 14A / RW as flags on the union: proxy half 1.43, no-proxy half 1.34, whole union 1.79; the flag does not sort
  events. Intent filings closed for good. Next (b152): the unused raise records, Form D amendments (D/A) and Reg A.
- b152: Form D/A and Reg A: 409 and 115 pool filings but only 89 / 9 tradable events (liquidity filters): not in data.
  Free EDGAR raise records are exhausted on this pool. Next (b154): the NQ overlay on the small-auditor anchors (mix rule).
- b154: the NQ overlay lifts the small-auditor anchors by +0.2 Sharpe and +10 pts/yr at almost the same drop (v154a 2.23,
  52%/yr, -13.9%; v154b 2.18, 77%/yr, 5.1%/mo, -18.5%): uncorrelated parts are the cheapest lift left. Free EDGAR sources
  are exhausted; next stock alpha needs a new data source (asked Toluwani).
- b156: a second short sized at 0.5-0.75 lifts the mix without breaking the guard (v156a 2.41, 60%/yr, -16.1%; v156b 2.47,
  65%/yr, -17.2%), as b132's lesson said. Next (b158): the ~0-correlation ETF books as a last overlay.
- b158: the ETF books at 0.5 lift the mix to 2.56 (68%/yr, -16.3%); at 1.0 the drop reaches -20.1%. Mix family mapped:
  every low-correlation ingredient is in, and further weight changes would be fitting. New lifts need new data (open with
  Toluwani) or paper evidence.
- b160 (novelty-first): audit-partner contagion from late filings 0.50, small-firm contagion 0.23, both on plenty of
  events: trouble at one client does not spread to the partner's or firm's other clients in prices. The Form AP edge is the
  issuer's own auditor size, not links between clients. Next: ideas from the literature check's "no published match" list.
- Batch 162 (published side signals: third-Friday spike, rebalancing threshold): both fail their post-paper confirmation (2022+ opex t -0.3; rebalancing after 2023-03 Sharpe -0.24). Published flow/calendar signals decayed once printed; keep the main search on unpublished data.
- Batch 164 (published LPS overnight timing): the forecast sign holds on our minute data (2000-2023 t -3.1; 9 quarters after the paper t -3.2) but the timing book is levered SPY (beta 1.3, dd -41%), below. Of three published side signals, only the slow forecasting one survived; the calendar/flow ones decayed.
- Batch 166 (pre-registered 20-pattern close/volume scan, discovery half): nothing reached |t| 3 (best published -2.06, best unpublished -1.55); confirmation batch 168 not run. Daily price/volume patterns are exhausted for us; new edges come from non-price public data.
- Borrow cost report (report only): estimated spreads (median ~0.7% a side) cut the anchors' Sharpe by a third (union 1.79 -> 1.15); dropping hard-to-borrow events leaves 0.83-1.04; easy-to-borrow-today names show ~0 (not point in time, biased low). Price every new short book with per-name spreads; the fee archive and Alpaca paper fills are the forward answer.
- Batch 168 (early audit-partner switches): 0.24 on 1,402 events, closed. Partner identity changes are not news to prices.
- Batch 170 (Form AP dual-dated reports): 0.75 on 993 events, below; mild signal, closed. Form AP fields mapped: only the issuer's own small auditor (with a cash need) works.
- Batch 172 (filing shorts entered 5 minutes after EDGAR acceptance, or at 09:35 next session, as an early leg on the daily book): early legs LOSE after costs (union -1.1%/yr, t -1.9; Form D -1.7%/yr, t -3.8; in-session entries worst at -1.1% a leg, fewer than half win). The live books fall below their daily books (union 1.05 vs 1.15, Form D 0.66 vs 0.93, spread-graded). The drift after these filings is slow, not an announcement-minute move; the day's wait and the closing auction are the cheaper entry. Only 28% of filings land in session, and 42% of entries had no trade within 10 minutes: these names are too thin to act on intraday. Acting at the filing time is closed for the supply-filing shorts; keep them daily. Intraday work belongs where spreads are tight (index ETFs, futures).
- Batch 174 (indicator entry filters on the live day rule noise_lev_long; reference re-scored at measured spreads = 1.49 since 2020, 13.9%/yr): none beats the live rule. "Room under yesterday's high" 1.47 (blocked 223 entries, no gain); "only after a squeeze release" 0.50 (cuts trades by 56% and most of the edge: the band break IS the signal, waiting for a squeeze throws it away); "not stretched past 3 sd" 1.50 (blocked 13 entries, the same book). Bollinger, squeeze and prior-day levels add nothing as filters on this rule; keep them as display context only. Side finding: at the measured 3x-ETF spreads the day rule's since-2020 Sharpe is 1.49 against 0.92 at batch 29's assumed costs, so its cost worry was overstated (paper fills are the forward check).
- Batch 176 (Dec 11 2026): moving the two month-end ETF books' trades from the close to 10:00 changes nothing reliable (paired t -0.5 and -0.6), and a 2-sigma intraday stop loses 1.1% and 3.1% a year (t -1.3, -2.3) while deepening the worst drop (reading, not tested: losses inside the five-day hold tend to come back before the exit, so a stop sells the dip). With batches 172 and 174 this closes "make the daily books act intraday": calendar and filing books stay daily at the close, no stops; only a rule built on intraday information (the day leg) earns intraday decisions. Next search adapts by spending trials on new intraday information, not on re-timing daily books.
- Batch 178 (the live day rule on IWM, DIA, TLT, GLD, EEM, XLF, XLE, XLK): eight-ETF book -0.81 since 2020, before costs only 0.42; only XLK (tech, QQQ's names) has an edge (1.13 gross). Mixing it in halves the live leg (0.72 vs 1.49). The noise-band edge lives in SPY/QQQ only (reading, not tested: where index options and leveraged-ETF hedging flows concentrate). Do not widen the day rule to other ETFs; spend day-desk trials on SPY/QQQ execution (cheaper short side, measured costs) instead.
- Batch 180 (the day rule's mirror short side on SPY/QQQ): shorting UPRO/TQQQ intraday (flat at the close, no borrow) keeps the short side's gross: 1.53 since 2020, 23.2%/yr vs the live rule's 1.49 and 13.9%, full 1.29 vs 1.17, tier "passes (hindsight variant)"; buying SPXU/SQQQ instead loses it to spreads (1.31, zero at 3x costs). Lesson: on the day desk, the instrument's spread decides whether a side survives; always price the cheapest legal way to hold the exposure. It did not beat the live rule by the pre-set +0.20 margin: more return, same Sharpe.
- Batch 182 (long-and-short day rule on the eight largest Nasdaq stocks of 2015): before costs 0.72 (6 of 8 positive) but -0.27 after an assumed 1.2 bp a side, because 3x notional in a 1x stock pays ~3x the spread per unit of exposure that UPRO/TQQQ pay. Lesson: on the day desk, judge instruments by cost per unit of exposure (spread / leverage), not spread alone; the SPY/QQQ day rule is only viable through the 3x ETFs (or futures). Close single-stock day rules unless a 3x single-stock ETF with a tight spread exists.
- Batch 184 (registered): the desk mix with the long-and-short day leg (does the higher-return leg raise the whole-desk Sharpe).
- Batch 184 (blend_v29 with the long-and-short day leg): 2.12 since 2020 vs 2.06 with the long-only leg, 24.2%/yr vs 22.2%, beta 0.09 vs 0.15, every regime window positive. The day leg's value in the desk is its near-zero correlation; a better leg adds only a little once the blend scales it by volatility. Both mixes still carry the short books at flat costs (overstated): grade desk mixes with spread-priced short parts before trusting their level.
- Batch 186 (long-and-short day rule on tech via TECL/SOXL at an assumed 2 bp): 1.45 since 2020, 1.61 full, both halves ~1.6, alpha t 5.7: passes (hindsight). The edge follows the instrument family the lessons pointed to (index/tech trend days, traded through 3x ETFs). Its weak points are measurement, not signal: TECL had few full 5-minute sessions before 2020 and its spread was assumed, so measure before building on it (batch 188).
- Batch 188 (measured TECL/SOXL spreads): 2.13 / 2.29 bps a side at fill times, about the 2.0 assumed; batch 186 unchanged (1.43 since 2020). fetch_quotes.py adds 25 core ETFs unless given `--no-etfs`: the first try hit the 3-hour cap. Always pass it for short lists.
- Batch 190 (one day book, four 3x ETFs, measured costs): 1.59 since 2020, 22.2%/yr, worst drop -6.7%, regimes robust: passes (hindsight). More uncorrelated sleeves (index vs tech corr 0.68) halve the drawdown at the same return.
- Batch 192 (index day book at 2x / 3x size): Sharpe unchanged at 1.53; return 45.6% / 69.6%; worst drop -16.2% / -23.8% since 2020 (-21.7% / -31.3% since 2016). Size is the only lever on return at a fixed edge, and the drawdown guard sets the size. So size the lowest-drawdown book (batch 194: four-ETF book at 2x).
- Batch 194 (four-ETF day book at 2x): 1.59 Sharpe, 43.6%/yr, worst drop -13.5% in both windows, regimes robust: passes (hindsight). The lowest-drawdown book takes size best. First clean day book in the 40-55% band.
- Batch 196 (responsive day book): 15 / 10 / 5 minute checks lose (1.27 / 1.26 / 0.88 vs 1.53) and lose before costs too, so faster checks add false breakouts rather than catching real ones sooner. Fast exits (+0.08) and a 7-day band (+0.06) are noise. 30-minute checks with a 14-day band stay. Closed.
- Batch 198 (four-ETF day book at 3x): 66.7%/yr at Sharpe 1.59, worst drop -20.2%: kept (just past the guard). The guard caps size near 3x; 2x is the clean pass.
- exam_day4 (sealed window Jul 2025 to Nov 2026, one look): the four-ETF book FAILED (0.23 vs mark 0.80, below SPY 0.73); DAY-LS -0.03; the live DAY-NB rule -0.49. The 2016-2025 edge did not show in the next 17 months. Lesson: a long chain of hindsight variants with strong in-sample stats (alpha t 5.5, DSR 0.999) still failed its first unseen window. Ledger-wide DSR does not protect against family-level selection, so treat in-sample day-desk results as weak until paper confirms.
- Short limits report: SEC Rule 201 and locate misses do not hurt the short side (shorts after a 10% fall were losers, so skipping them helps: 1.59 to 1.70). Size, not shorting, is the real-money limit: TECL and UPRO fills pass 10% of a 5-minute bar from about $1M at 2-3x.
- Batch 199 (market scanner flags: breakouts, unusual volume, sector vs SPY, breadth shifts, 2016-25 on 504 S&P names): no flag predicts the next hour or the rest of the day, even before costs (all within ~2 bp of zero); after costs all lose. Whole-market intraday "trend forming" flags are context, not entries, matching batches 51 and 182; don't spend trials on scanner-style continuation entries again without a new ingredient.
- Batch 200 (order and exit ingredients on the four-ETF day book): a marketable limit (+2 bp) missed 7.5% of entries and cost 0.08 Sharpe; a 1.5x ATR trail cost 0.40 and doubled trips; a -1% daily loss limit cost 0.20 and made the 3x worst drop deeper (-21.1% vs -20.2%) because it also cuts afternoon recoveries. For a breakout day rule, market entries plus the band/VWAP trail are already the best execution we found; don't spend trials on stops, trails or take-profits for it again. Execution questions go to the dry-run order logs (free) first.
- Live entry report (Dec 23 2026, report only): the live day watcher replayed minute by minute matches the back-test engine; live differs through the IEX feed (about 1 entry in 10 on another check) and optimistic logged prices (~10-15 bps on 3x ETFs, small n). Day books keep 83-90% of their Sharpe with a 2-minute-late fill and all of it at 10-15 minutes. Filing shorts keep 84-95% one session late; the nightly run's filing list ends the business day before, so its decision log IS one session late. rebal_flow_ls (0.64 to 0.10) and the weekly reversal (0.22 at the next close, 0.43 at the next open, -0.18 a close later) live or die on the entry session. Score any new book at the fill it can really get before trusting it.
- Dec 23 follow-ups: filing-short decisions get the day's SEC list overnight and are revised before their close (scores unchanged); weekly reversal at the next open is trial rev_open in batch 210 (hindsight, open charged 2x own spread, assumed); a nightly replay check compares the live day loop with a replay of the day.
- Batch 210 (weekly stock reversal: no earnings names, neutral, two-week hold, next open): all below; best 0.23 since 2020 at a flat 5 bps, all negative at own spreads. A first-place paper month was one good week, not an edge. The next-open gain (0.43, old pool) did not repeat (0.10). Family closed. Costing lesson: the 21-day Abdi-Ranaldo half-spread averages 22-34 bps on simulated stocks whose true half-spread is 1 bp, so read liquid-name books at a flat cost too, and get measured quotes before trusting the own-spread grade there.
- Price filter (Dec 25 2026, rule change): a minimum-price rule must read the price quoted that day. Stored closes are restated for later reverse splits, which let sub-$2 stocks into every filing short (hungry 1.79 -> 1.37). New stock batches get this from `round212.load`; a batch that loads its own bars must call `B22.use_quoted(data)` and test `B22.quoted_frame(C)`.
