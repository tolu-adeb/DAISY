# Performance outlook page

`update.py <repo_dir> <out_html> [previous_page.html]` renders the outlook page
(estimates, not forecasts). It reads `docs/ledger.csv` for the trial count and bar.
Best-candidate numbers come from the progress dashboard data when that is mounted;
otherwise they, and the history, are carried over from the previously published page.
A scheduled task runs it hourly and republishes the page.
