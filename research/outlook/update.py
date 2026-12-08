"""DAISY outlook updater. Usage: python3 update.py <repo_dir> <out_html> [previous_page.html]
If the project-files dashboard data is not mounted (fresh cloud session), the best-candidate numbers
and the history are carried over from the previously published page passed as the third argument.
Reads docs/ledger.csv (repo, branch next) and the dashboard's recent_wf.json + scoreboard.json,
simulates the best kept candidate's live Sharpe, appends history on change, writes the page.
Every number is an estimate from stated assumptions, not a forecast."""
import sys, csv, json, hashlib, datetime as dt, os
import numpy as np
from statistics import NormalDist
HERE = os.path.dirname(os.path.abspath(__file__))
repo, out = sys.argv[1], sys.argv[2]
os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
DASH = os.environ.get("OUTLOOK_DASH", "/mnt/project-files/research/dashboard/data/")
led = list(csv.DictReader(open(os.path.join(repo, "docs/ledger.csv"))))
trials = int(led[-1]["trials_after"]); last = led[-1]
bar = NormalDist().inv_cdf(1 - 0.05 / 2 / trials)
import re
PREV = None
if len(sys.argv) > 3 and os.path.exists(sys.argv[3]):
    m = re.search(r"const D=(\{.*?\});\n", open(sys.argv[3]).read(), re.S)
    PREV = json.loads(m.group(1)) if m else None
CAND = os.path.join(HERE, "candidate.json")
if os.path.exists(CAND):
    src = "docs/29 (candidate.json)"
    _c = json.load(open(CAND))
    name, S, SE, cagr, at, dsr, spy_in, hind = (_c[k] for k in ("name", "S", "SE", "cagr", "at", "dsr", "spyS", "hind"))
    STATUS = _c.get("status", "")
elif os.path.exists(DASH + "recent_wf.json"):
    src = "dashboard"
    wf = [r for r in json.load(open(DASH + "recent_wf.json"))["rows"] if r.get("recent_wf_sharpe") and r.get("recent_wf_se")]
    sb = {r["strategy"]: r for r in json.load(open(DASH + "scoreboard.json"))["rows"]}
    best = max(wf, key=lambda r: r["recent_wf_sharpe"]); name = best["series"]; s2 = sb.get(name, {})
    S, SE = best["recent_wf_sharpe"], best["recent_wf_se"]
    cagr = best.get("recent_cagr") or 0.035 + S * 0.10
    at, dsr = s2.get("alpha_t_vs_spy"), s2.get("deflated_sharpe")
    spy_in = best.get("spy_recent_sharpe")
    hind = "hindsight" in (s2.get("tier") or "").lower()
elif PREV:
    src = "previous page"
    name, S, SE, cagr, at, dsr, spy_in = (PREV[k] for k in ("name", "S", "SE", "cagr", "at", "dsr", "spyS"))
    hind = PREV.get("hind", False)
else:
    sys.exit("no inputs: dashboard data not mounted and no previous page given")
best = {"spy_recent_sharpe": spy_in}
# a mix assembled after seeing results (hindsight) is not counted as a clean pass (Lab rule, 9680fe1)
passes = bool(at and dsr and at >= bar and dsr >= 0.95) and not hind
spyS = best.get("spy_recent_sharpe") or 0.61
rf = 0.035; vol = max(0.06, (cagr - rf) / S)
# ---- retention of back-tested Sharpe, calibrated on our own out-of-sample record (oos_record.json)
OOS = json.load(open(os.path.join(HERE, "oos_record.json")))
use = [r for r in OOS["rows"] if r["use"]]
x = np.array([r["insample"] for r in use]); y = np.array([r["oos"] for r in use]); wt = np.array([r["years"] for r in use])
# OOS Sharpe ~ r * insample + noise with SE 1/sqrt(years): weighted least squares, then combine with the published prior
r_hat = float((wt * x * y).sum() / (wt * x * x).sum()); r_se = float(1 / np.sqrt((wt * x * x).sum()))
pm, ps = OOS["prior"]["mean"], OOS["prior"]["sd"]
prec = 1 / ps**2 + 1 / r_se**2
r_mu = (pm / ps**2 + r_hat / r_se**2) / prec; r_sd = float(np.sqrt(1 / prec))
rng = np.random.default_rng(20261203); N = 200_000
retain = rng.normal(r_mu, r_sd, N)
live = S * retain + rng.normal(0, SE * 0.5, N)
q = lambda a, p: float(np.percentile(a, p))
bins = [("Mostly lost live (under 0.5)", live < 0.5), ("Modest edge (0.5 to 0.8)", (live >= 0.5) & (live < 0.8)),
        ("Holds well (0.8 to 1.2)", (live >= 0.8) & (live < 1.2)), ("Goal reached (1.2 or more)", live >= 1.2)]
# shocks for the candidate: its own back-tested monthly returns (standardised, resampled in 6-month blocks so
# losing streaks and fat tails come from the real series) when returns_<name>.json exists; else fat-tailed t(5)
RP = os.path.join(HERE, f"returns_{name}.json")
REAL = None
if os.path.exists(RP):
    _r = np.array([m["ret_pct"] for m in json.load(open(RP))["months"]]) / 100
    _w = np.cumprod(1 + _r)
    REAL = dict(z=(_r - _r.mean()) / _r.std(ddof=1), n=len(_r), first=json.load(open(RP))["months"][0]["month"],
                last=json.load(open(RP))["months"][-1]["month"], vol=float(_r.std(ddof=1) * np.sqrt(12)),
                cagr=float(_w[-1] ** (12 / len(_r)) - 1), maxdd=float((_w / np.maximum.accumulate(_w) - 1).min()),
                neg=float((_r < 0).mean()), worst=float(_r.min()), best=float(_r.max()))
    vol = REAL["vol"]
def shocks(n, T, real=True):
    if real and REAL is not None:
        B = 6; k = -(-T // B); st = rng.integers(0, REAL["n"] - B + 1, (n, k))
        idx = (st[:, :, None] + np.arange(B)).reshape(n, -1)[:, :T]
        return REAL["z"][idx]
    return rng.standard_t(5, (n, T)) / np.sqrt(5 / 3)
def dd_sim(sh, v, years=10, n=20000, real=True):
    z = shocks(n, years * 12, real)
    r = np.clip(rf / 12 + sh * v / 12 + v / np.sqrt(12) * z, -0.6, None)
    w = np.cumprod(1 + r, 1); return q((w / np.maximum.accumulate(w, 1) - 1).min(1), 50), q((w / np.maximum.accumulate(w, 1) - 1).min(1), 10)
scen = []
for nm, m in bins:
    med = float(np.median(live[m])) if m.any() else float("nan")
    d50, d10 = dd_sim(med, vol) if m.any() else (float("nan"),) * 2
    scen.append(dict(name=nm, prob=float(m.mean()), p50=med, ret=rf + med * vol, ret16=rf + med * 0.16, dd50=d50, dd10=d10))
spy_dd = dd_sim(0.5, 0.16, real=False)
h, e = np.histogram(live, bins=np.arange(-0.4, 2.05, 0.05))
# proof / beat-SPY curves
yrs = [0.5, 1, 2, 3, 5, 10]; proof = {}
for St in [0.6, 0.8, 1.0, 1.2]:
    beat, sig = [], []
    for y in yrs:
        T = int(y * 12); n = 20000
        z1 = rng.standard_normal((n, T)); z2 = 0.3 * z1 + np.sqrt(1 - 0.09) * rng.standard_normal((n, T))
        a = St * vol / 12 + vol / np.sqrt(12) * z2; b = 0.5 * 0.16 / 12 + 0.16 / np.sqrt(12) * z1
        sa = a.mean(1) / a.std(1, ddof=1) * np.sqrt(12); sb_ = b.mean(1) / b.std(1, ddof=1) * np.sqrt(12)
        beat.append(float((sa > sb_).mean())); sig.append(float((sa * np.sqrt(y) > 2).mean()))
    proof[str(St)] = dict(beat=beat, sig=sig)
# fan: $100k over 36 months
M, n = 36, 20000; sh = live[rng.integers(0, N, n)]
z = shocks(n, M); w = 100000 * np.cumprod(1 + rf / 12 + sh[:, None] * vol / 12 + vol / np.sqrt(12) * z, 1)
zs = rng.standard_t(5, (n, M)) / np.sqrt(5 / 3); ws = 100000 * np.cumprod(1 + rf / 12 + 0.5 * 0.16 / 12 + 0.16 / np.sqrt(12) * zs, 1)
pq = lambda W: {k: np.percentile(W, v, 0).round(0).tolist() for k, v in [("p10", 10), ("p25", 25), ("p50", 50), ("p75", 75), ("p90", 90)]}
# ---- monthly return goals (Toluwani Dec 7 2026: realistic 10%+ a month (was 1.5%, changed Dec 7 7:01 PM ET), stretch 1.2x a month = +20%; drop guard -20%)
mo = lambda a: a / 12                              # yearly mean return -> average month (same model as dd_sim)
ann_live = rf + live * vol                         # live yearly return at book vol (no leverage)
GOALS = []
for gname, g in [("Realistic: 10% a month", 0.10), ("Stretch: 1.2x a month (+20%)", 0.20)]:
    need = 12 * g                                  # average month g = yearly mean 12g (compounds to (1+g)^12 before volatility drag)
    lev_med = (need - rf) / (float(np.median(live)) * vol)   # leverage on the book at the median live Sharpe
    lev_bt = (need - rf) / (S * vol)                          # at the full back-tested Sharpe
    d50, d10 = dd_sim(float(np.median(live)), vol * lev_med)
    p1x = float((mo(ann_live) >= g).mean())
    # Sharpe needed to hit the goal while the typical 10-year worst drop stays within -20%
    s_need = None
    for s_try in np.arange(0.5, 12.01, 0.1):
        if dd_sim(float(s_try), (need - rf) / s_try, n=4000)[0] >= -0.20: s_need = float(s_try); break
    GOALS.append(dict(name=gname, g=g, year=need, comp=(1 + g) ** 12, lev_med=lev_med, lev_bt=lev_bt, vol_med=vol * lev_med, dd50=d50, dd10=d10, p1x=p1x, s_need=s_need))
mo_med = mo(rf + float(np.median(live)) * vol)
D = dict(real={k: v for k, v in REAL.items() if k != "z"} if REAL else None, hind=hind, name=name, S=S, SE=SE, cagr=cagr, at=at, dsr=dsr, bar=bar, passes=passes, trials=trials, spyS=spyS, vol=vol,
         r_hat=r_hat, r_se=r_se, r_mu=float(r_mu), r_sd=r_sd, prior=[pm, ps], oos=OOS["rows"], median=float(np.median(live)), p12=float((live >= 1.2).mean()),
         p08=float((live >= 0.8).mean()), pspy=float((live <= spyS).mean()), scen=scen, spy_dd=spy_dd,
         hist=dict(counts=(h / N).tolist(), edges=e.round(2).tolist()), proof=dict(years=yrs, data=proof),
         yt={str(s): 4 * (1 + s * s / 2) / (s * s) for s in [0.6, 0.8, 1.0, 1.2]},
         fan=dict(daisy=pq(w), spy=pq(ws), p_beat=float((w[:, -1] > ws[:, -1]).mean()), p_loss12=float((w[:, 11] < 1e5).mean()),
                  p_loss12_spy=float((ws[:, 11] < 1e5).mean())),
         goals=GOALS, mo_med=mo_med, mo_bt=mo(rf + S * vol), mo_q=[mo(q(ann_live, p)) for p in (10, 50, 90)],
         last_batch=last["name"], last_note=last.get("note", ""), last_ran=last.get("ran_at", ""))
# ---- history (append only when inputs change)
fp = hashlib.sha256(json.dumps([trials, last["name"], name, S, SE, at, dsr, hind, OOS["rows"]]).encode()).hexdigest()[:12]
OUTDIR = os.path.dirname(os.path.abspath(out))
hp = os.path.join(OUTDIR, "history.json")
hist = PREV["history"] if PREV and PREV.get("history") else (json.load(open(hp)) if os.path.exists(hp) else [])
now = dt.datetime.now(dt.timezone.utc)
changed = not hist or hist[-1]["fp"] != fp
if changed:
    hist.append(dict(fp=fp, at=now.isoformat(timespec="minutes"), trials=trials, batch=last["name"], best=name, S=S,
                     median=round(D["median"], 3), p12=round(D["p12"], 4), p08=round(D["p08"], 4)))
    json.dump(hist, open(hp, "w"), indent=1)
D["src"] = src; D["status"] = globals().get("STATUS", ""); D["history"] = hist; D["changed"] = changed; D["fp"] = fp
et = now.astimezone(dt.timezone(dt.timedelta(hours=-5)))
D["checked"] = et.strftime("%a %b %-d, %-I:%M %p ET"); D["since"] = hist[-1]["at"]
json.dump(D, open(os.path.join(OUTDIR, "data.json"), "w"))
exec(open(os.path.join(HERE, "render.py")).read())
print(("CHANGED " if changed else "NOCHANGE ") + fp, name, round(D["median"], 3), round(D["p12"], 4), trials)
