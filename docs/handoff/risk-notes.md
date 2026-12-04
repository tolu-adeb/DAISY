# Risk notes from "Learning from Johnny" (Dec 4 2026, side task, not a phase)

Toluwani said yes (Dec 4) to: (1) a risk checklist on the options and pitch cards, untested; (2) checking which
notes could become testable rule changes.

Built on `next` only:
- `abg/stocks/riskcheck.py`: nine checks (both outcomes written down, IV cheap, spread, earnings before expiry, size
  in tranches, roll 30 days before expiry, re-hedge after a run, partial-sale levels, close-regardless date).
  Shown as "Risk checklist" on the thesis page (`/api/stocks/station/{id}` gains `risk_check`) and on Test pitch.
  Not on Present mode or the station grid, so the Sunday demo path is unchanged. IV percentile switches on after
  60 archived chain days; until then IV is compared with one-month realised volatility.
- Engine switches (off by default, the configured books are unchanged): `SwingBook.risk_overlays`, `avoid_earnings`,
  `Engine.earnings_soon`.
- `scripts/risk_rules_batch.py` registered in docs/29 (fingerprint 723bfb29507665b6, trials 79 -> 84). Not run yet.

Server: `fingerprint` then `run` (log ~/risk_rules.log), after the queue already sent. skip_earnings needs the 8-K
backfill first, or it is skipped and not counted. Pre-existing test failures unchanged (research_day catchup, swing mnq).
