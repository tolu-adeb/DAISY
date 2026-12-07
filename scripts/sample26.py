"""Stock sample after the Dec 7 2026 fold-in (docs/30 addendum "protocol v3.4: the sample end moves to the present").

Toluwani's yes (Dec 7 2026 2:24 AM ET): after the one holdout look at July 2025 to Nov 2026 (docs/29, result recorded,
window spent), the stock search's sample runs to the last complete month. Batches registered from then on read the
clean pool folder named here and cut at SAMPLE_END; the old folder (research/wide_clean, to 2025-06-30) stays untouched
so every stored series can still be rebuilt. There is no sealed holdout any more: the forward paper record is the exam.
"""
SAMPLE_END = "2026-11-30"          # last complete month at the fold-in; moves forward only by a new fold-in data step
POOL = "wide_clean26"              # <data>/research/wide_clean26: the batch 21 clean pool with bars to SAMPLE_END
ETF = "etf26"                      # <data>/research/etf26/alp_close.pkl: batch 3 ETF set, 2016-01-01 to SAMPLE_END
SPENT = ["formd20_short", "late_filer20_short", "unreg_sale20_short", "blend_v25a", "blend_v32", "tlt_month_end", "rebal_flow_ls"]
RECENT_FROM = "2020-01-01"         # the recency rule's window start is unchanged
