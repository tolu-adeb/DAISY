# rendered by update.py; uses D, HERE, out
pc = lambda x: ("under 1%" if 0 < x < 0.01 else f"{x*100:.0f}%")
f2 = lambda x: "not in data" if x is None else f"{x:.2f}"
sc = D["scen"]
rows = "".join(f"""<tr><td>{s['name']}<div class="bar" style="width:{s['prob']*100:.0f}%"></div></td><td class="n">{pc(s['prob'])}</td><td class="n">{s['p50']:.2f}</td><td class="n">{s['ret']*100:.1f}%</td><td class="n">{s['ret16']*100:.1f}%</td><td class="n">{s['dd50']*100:.0f}%<br><span class="note">bad case {s['dd10']*100:.0f}%</span></td></tr>""" for s in sc if s['prob'] > 0)
rows += f"""<tr><td><b>SPY (benchmark)</b></td><td class="n">n/a</td><td class="n">0.50</td><td class="n" colspan="2" style="text-align:center">{(0.035+0.08)*100:.1f}%</td><td class="n">{D['spy_dd'][0]*100:.0f}%<br><span class="note">bad case {D['spy_dd'][1]*100:.0f}%; real 2008 about -55%</span></td></tr>"""
R = D.get("real")
pathnote = (f"Paths for the candidate resample its own back-tested monthly returns ({R['first']} to {R['last']}, {R['n']} months) in 6-month blocks, so its real losing streaks and worst months are kept, re-centred on each simulated live Sharpe. In the back-test it lost money in {R['neg']*100:.0f}% of months, its worst month was {R['worst']*100:.1f}% and its deepest drop {R['maxdd']*100:.0f}%. SPY paths are fat-tailed random returns; real crashes cluster, so real drawdowns can run deeper." if R else "Drawdowns come from fat-tailed simulated paths; real crashes cluster, so real drawdowns run deeper.")
oosrows = "".join(f"<tr style='{'' if o['use'] else 'color:var(--mute)'}'><td>{o['name']}</td><td>{o['kind']}</td><td class='n'>{o['insample']:.2f}</td><td class='n'>{o['oos']:.2f}</td></tr>" for o in D["oos"])
nuse = sum(1 for o in D["oos"] if o["use"])
verdict = ("passes the bar" if D["passes"] else (f"clears the bar on paper (alpha t {f2(D['at'])} vs {D['bar']:.2f}) but was assembled after seeing results, so it counts as hindsight, not a clean pass" if D.get("hind") else f"does not pass the bar (alpha t {f2(D['at'])} vs {D['bar']:.2f} needed)"))
upd = "New results came in since the previous update." if D["changed"] else "No new batch results since the last change; numbers unchanged."
med = D["median"]
title = (f"Most likely live Sharpe about {med:.1f}: better than SPY, short of 1.2" if med < 1.2 else f"Most likely live Sharpe about {med:.1f}: at or above the 1.2 goal")
GL = D.get("goals") or []
lv = lambda x: f"{x:.1f}x" if x < 10 else f"{x:.0f}x"
grows = "".join(f"""<tr><td><b>{g['name']}</b><br><span class="note">compounds to {g['comp']:.1f}x a year before swings</span></td><td class="n">{g['g']*100:.1f}%</td><td class="n">{pc(g['p1x']) if g['p1x'] > 0 else 'about 0%'}</td><td class="n">{lv(g['lev_med'])}<br><span class="note">{lv(g['lev_bt'])} if the back-test held</span></td><td class="n">{g['vol_med']*100:.0f}%</td><td class="n">{g['dd50']*100:.0f}%<br><span class="note">bad case {g['dd10']*100:.0f}%</span></td><td class="n">{'not found' if g['s_need'] is None else f"{g['s_need']:.1f}"}</td></tr>""" for g in GL)
goalsec = (f"""
<section class="band" style="padding-top:0"><div class="wrap">
<h2>Monthly profit goals: 10% a month realistic, 1.2x a month stretch</h2>
<p class="note">Goals set Dec 7: a realistic target of at least 10% a month (raised from 1.5%), applied when searching for and testing strategies, and a stretch of 1.2x a month (+20%), with the -20% worst-drop guard unchanged. The best candidate's estimated live average month is <b>{D['mo_med']*100:.1f}%</b> at its own risk level (likely range {D['mo_q'][0]*100:.1f}% to {D['mo_q'][2]*100:.1f}%; {D['mo_bt']*100:.1f}% if the back-test held in full). SPY averages about {(0.035+0.08)/12*100:.1f}% a month.</p>
<div class="scroll"><table>
<thead><tr><th>Goal</th><th class="n">Average month</th><th class="n">Chance at no leverage</th><th class="n">Leverage needed (median live)</th><th class="n">Yearly swings at that leverage</th><th class="n">Typical 10-yr worst drop</th><th class="n">Sharpe that meets it within -20%</th></tr></thead>
<tbody>{grows}</tbody></table></div>
<p class="note">Leverage scales return and risk together; it cannot raise the Sharpe. So 10% a month at our current Sharpe needs about {lv(GL[0]['lev_med'])} leverage (typical worst drop {GL[0]['dd50']*100:.0f}%); inside the -20% guard it needs a Sharpe of about {GL[0]['s_need']:.1f}. 1.2x a month at our current Sharpe needs {lv(GL[1]['lev_med'])} leverage and would almost surely wipe out the book; meeting it inside the drop guard needs a Sharpe of about {GL[1]['s_need']:.1f}, far above anything tested. Borrowing costs and fees are left out, which flatters the leverage rows.</p>
</div></section>
""" if GL else "")
body = f"""
<section class="band"><div class="wrap">
<div class="stamp">Estimate calibrated on our own data, not a promise · updated {D['checked']}</div>
<div class="top">
<div><h1>{title}</h1>
<p class="lede">Best candidate now: <b>{D['name']}</b>, back-tested 2020-on Sharpe {D['S']:.2f} (give or take {D['SE']:.2f}), {D['cagr']*100:.1f}% a year. It {verdict} at {D['trials']} trials. {D.get('status', '')} Back-tests shrink on unseen data, so this page estimates what it is likely to earn with real money, using our own out-of-sample record.</p>
<p class="note">{upd} Latest batch in the ledger: {D['last_batch']} ({D['last_note']}). Refreshes every hour and after each batch. Candidate numbers from: {D['src']}.</p></div>
<div class="kpis">
<div class="kpi"><b>{med:.2f}</b><span>median estimated live Sharpe (SPY about 0.5)</span></div>
<div class="kpi"><b>{pc(D['p08'])}</b><span>chance of 0.8 or better live</span></div>
<div class="kpi"><b>{pc(D['p12'])}</b><span>chance of 1.2 or better live</span></div>
<div class="kpi"><b>{pc(D['pspy'])}</b><span>chance it does no better than SPY's Sharpe</span></div>
<div class="kpi"><b>{D.get('mo_med', 0)*100:.1f}%</b><span>estimated live average month (goal 10%; stretch +20%)</span></div>
<div class="kpi"><b>{lv(GL[1]['lev_med']) if GL else 'n/a'}</b><span>leverage the 1.2x-a-month stretch would need</span></div>
</div></div>
<div class="panel"><h2>Where the live Sharpe is likely to land</h2>
<p class="note">200,000 simulated outcomes. Each keeps a share of the back-tested Sharpe drawn from what our own out-of-sample record and the published studies say together (about {D['r_mu']*100:.0f}%, give or take {D['r_sd']*100:.0f} points), plus measurement noise.</p>
<div class="fig tall" id="hist"></div></div>
</div></section>

{goalsec}<section class="band" style="padding-top:0"><div class="wrap two">
<div class="panel" style="margin-top:0"><h2>How the estimate has moved</h2><p class="note">Median live Sharpe and chance of 1.2, one point per change in results (date · trials on the ledger). The first point is the Dec 3 estimate from planned books, before any blend existed.</p><div class="fig" id="trend"></div></div>
<div class="panel" style="margin-top:0"><h2>What our own record says</h2>
<p class="note">Every time one of our books met data it had never seen, its back-tested Sharpe against what it actually did.</p>
<div class="scroll"><table><thead><tr><th>Book</th><th>Unseen data</th><th class="n">Back-test</th><th class="n">Unseen</th></tr></thead><tbody>{oosrows}</tbody></table></div>
<p class="note" style="margin-top:8px">Counted rows say we kept about <b>{D['r_hat']*100:.0f}%</b> of back-tested Sharpe (give or take {D['r_se']*100:.0f} points: only {nuse} short windows). Published studies say about {D['prior'][0]*100:.0f}%. Combined: <b>{D['r_mu']*100:.0f}%</b>. Greyed rows are blend_v6's parts in the same months, shown but not counted twice. Each new holdout, fresh-data test or month of forward paper adds a row and moves this.</p></div>
</div></section>

<section class="band" style="padding-top:0"><div class="wrap">
<h2>Four outcomes for the best candidate</h2><p class="note">Book volatility {D['vol']*100:.1f}%, implied by its return and Sharpe; risk-free 3.5%. Bar: Bonferroni t {D['bar']:.2f} at {D['trials']} trials.</p>
<div class="scroll"><table>
<thead><tr><th>Outcome</th><th class="n">Chance</th><th class="n">Median Sharpe</th><th class="n">Return at book vol</th><th class="n">Return at 16% vol</th><th class="n">Typical 10-yr max drawdown</th></tr></thead>
<tbody>{rows}</tbody></table></div>
<p class="note">16% vol is SPY-like risk and needs leverage on the book. {pathnote}</p>
</div></section>

<section class="band" style="padding-top:0"><div class="wrap">
<h2>When change could show up</h2>
<div class="panel" style="margin-top:0"><div class="gantt" id="gantt"></div>
<p class="note" style="margin-top:10px">Roadmap dates; each slips if a test fails. Brick bars are when something real could first be seen. Small size means dollar profit stays small before 2028.</p></div>
</div></section>

<section class="band" style="padding-top:0"><div class="wrap two">
<div class="panel" style="margin-top:0"><h2>Proving it live takes years</h2><p class="note">Chance the live record shows t above 2, by years, for each true Sharpe.</p><div class="fig" id="proof"></div>
<p class="note">Expected years to t of 2: {D['yt']['1.2']:.1f} at 1.2, {D['yt']['1.0']:.1f} at 1.0, {D['yt']['0.8']:.1f} at 0.8. Paper trading catches broken books; it cannot prove good ones.</p></div>
<div class="panel" style="margin-top:0"><h2>A better book still often trails SPY in a year</h2><p class="note">Chance the realized Sharpe beats SPY's over the window (SPY true 0.5, correlation 0.3).</p><div class="fig" id="beat"></div></div>
</div></section>

<section class="band" style="padding-top:0"><div class="wrap">
<div class="panel" style="margin-top:0"><h2>$100,000 over the first three live years</h2>
<p class="note">Illustrative, not the fund's size. Ends ahead of SPY in {pc(D['fan']['p_beat'])} of paths; down after 12 months in {pc(D['fan']['p_loss12'])} of paths versus {pc(D['fan']['p_loss12_spy'])} for SPY.</p>
<div class="legend"><span><i style="background:var(--brick)"></i>Best candidate (book vol)</span><span><i style="background:var(--blue)"></i>SPY</span></div>
<div class="fig tall" id="fan"></div></div>
<p class="note">Method: Python Monte Carlo (seed 20261203), research/outlook/update.py. Inputs fingerprint {D['fp']}. Nothing here is a new back-test; every number is a model estimate calibrated on our out-of-sample record, not a promise.</p>
</div></section>
"""
js = open(os.path.join(HERE, "charts.js")).read()
open(out, "w").write(open(os.path.join(HERE, "head.html")).read() + body + "<script>{const D=" + json.dumps(D) + ";\n" + js + "\n}</script>")
