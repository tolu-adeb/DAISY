"""Rules batch 2 (docs/29): crisis mode off, checked on a history that includes the 2008 crash.

Batch 1 passed `crisis_off` on the last 10 years, which hold the 2020 and 2022 drops but nothing like 2008. Crisis
mode exists for that kind of year, so before Toluwani decides, the same change is run on the longest history the test
store holds. Registered before any run; 1 trial. Nothing here changes a rule.

  window        up to 20 years to the latest bar (the store's start plus a year of warm-up if it holds less)
  halves        before 2016 and from 2016
  walk-forward  anchored, first test year as early as five training years allow
  pass (all four, against the baseline measured in the same run)
                walk-forward Sharpe higher by 0.05 or more; walk-forward worst drawdown no more than 2 points deeper;
                full-run Sharpe higher in both halves; full-run worst drawdown no more than 2 points deeper
  known limit   today's index members with bars that far back, so survivors flatter both rows alike

  cd ~/abg-next && .venv/bin/python scripts/rules_batch_2.py fingerprint
  cd ~/abg-next && nohup nice -n 15 .venv/bin/python scripts/rules_batch_2.py run > ~/rules_batch_2.log 2>&1 &

Writes <data>/research/books/rules_batch_2.json. Research, not advice.
"""
import sys

import rules_batch as RB

RB.SPEC = {"batch": "rules_batch_2", "split_year": 2016, "years": 20, "panel_start": "2005-01-01", "wf_first_year": None,
           "variants": {"crisis_off": {"stress.enabled": False}},
           "pass": {"wf_sharpe_gain": 0.05, "wf_dd_slack": 0.02, "full_dd_slack": 0.02}, "trials": 1}

if __name__ == "__main__":
    RB.main(sys.argv[1:])
