const css=n=>getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const G=[["Batch runner keeps testing new books",0,13,0],["Best blend forward paper test (from Dec 7)",0.2,1.6,0],["Decision on going live at small size",1.5,1.8,1],["Live at small size, kill bands on",1.8,13,1],["Add or drop books as batches pass or fail",3,13,0],["Size-up decision after about 12 months live",12,13,1]];
const MO=["Dec 26","Feb","Apr","Jun","Aug","Oct","Dec 27"];const span=13;
document.getElementById("gantt").innerHTML=G.map(g=>`<div class="lab">${g[0]}</div><div><div class="track"><span class="${g[3]?'hot':''}" style="left:${g[1]/span*100}%;width:${(g[2]-g[1])/span*100}%"></span></div></div>`).join("")+`<div></div><div class="months">${MO.map(m=>`<span>${m}</span>`).join("")}</div>`;
function fig(id,draw){const s=document.getElementById(id);const ro=new ResizeObserver(()=>{s.innerHTML=draw(s.clientWidth,s.clientHeight)});ro.observe(s);}
const fx0=v=>(Math.round(v*100)/100).toString();
const fx=v=>(Math.round(v*100)/100).toString();
fig("hist",(W,H)=>{const L=44,R=16,T=20,B=36,e=D.hist.edges,a=D.hist.counts,n=a.length,mx=Math.max(...a)*1.15;
 const x=v=>L+(v-e[0])/(e[n]-e[0])*(W-L-R),y=v=>H-B-v/mx*(H-T-B),bw=(W-L-R)/n;let o="";
 for(let i=0;i<n;i++){o+=`<rect x="${x(e[i])+1}" y="${y(a[i])}" width="${Math.max(1,bw-2)}" height="${H-B-y(a[i])}" fill="${e[i]>=1.2?'var(--ink)':'var(--brick)'}"/>`}
 const st=W<520?0.2:0.1;for(let v=Math.ceil(e[0]*10)/10;v<=e[n]+1e-9;v+=st)o+=`<text x="${x(v)}" y="${H-B+18}" text-anchor="middle">${(Math.abs(v)<1e-9?0:v).toFixed(1)}</text>`;
 for(const t of [0.05,0.1]) if(t<mx)o+=`<line x1="${L}" x2="${W-R}" y1="${y(t)}" y2="${y(t)}" stroke="var(--rule)"/><text x="${L-6}" y="${y(t)+4}" text-anchor="end">${t*100}%</text>`;
 o+=`<line x1="${L}" x2="${W-R}" y1="${H-B}" y2="${H-B}" stroke="var(--ink)"/>`;
 for(const [v,l] of [[0.5,"SPY 0.5"],[1.2,"Goal 1.2"],[D.S,"Back-test "+D.S.toFixed(2)]])o+=`<line x1="${x(v)}" x2="${x(v)}" y1="${T}" y2="${H-B}" stroke="var(--ink)" stroke-dasharray="4 4"/><text class="k" x="${x(v)+6}" y="${T+12}">${l}</text>`;
 o+=`<text class="k" x="${x(D.median)}" y="${y(Math.max(...a))-8}" text-anchor="middle">median ${fx(D.median)}</text>`;
 return `<svg>${o}</svg>`});
function lines(id,key){fig(id,(W,H)=>{const L=44,R=60,T=14,B=34,ys=D.proof.years,xs=ys.map((_,i)=>i);const x=i=>L+i/(ys.length-1)*(W-L-R),y=v=>H-B-v*(H-T-B);let o="";
 for(const t of [0,0.25,0.5,0.75,1])o+=`<line x1="${L}" x2="${W-R}" y1="${y(t)}" y2="${y(t)}" stroke="var(--rule)"/><text x="${L-6}" y="${y(t)+4}" text-anchor="end">${t*100}%</text>`;
 ys.forEach((v,i)=>o+=`<text x="${x(i)}" y="${H-B+18}" text-anchor="middle">${v}${i==ys.length-1?' yrs':''}</text>`);
 const ks=["0.6","0.8","1.0","1.2"],col={"0.6":"var(--slate)","0.8":"var(--soft)","1.0":"var(--blue)","1.2":"var(--brick)"};
 ks.forEach(k=>{const v=D.proof.data[k][key];o+=`<polyline fill="none" stroke="${col[k]}" stroke-width="${k=='1.2'?3:2}" points="${v.map((p,i)=>x(i)+','+y(p)).join(' ')}"/><text class="k" x="${x(v.length-1)+6}" y="${y(v[v.length-1])+4}">S ${k}</text>`});
 return `<svg>${o}</svg>`})}
lines("proof","sig");lines("beat","beat");
fig("fan",(W,H)=>{const L=58,R=78,T=14,B=34,M=36,f=D.fan,all=[...f.daisy.p10,...f.spy.p10,...f.daisy.p90,...f.spy.p90],lo=Math.min(...all)*0.97,hi=Math.max(...all)*1.02;
 const x=i=>L+i/(M-1)*(W-L-R),y=v=>H-B-(v-lo)/(hi-lo)*(H-T-B);let o="";
 const step=hi-lo>150000?50000:25000;for(let t=Math.ceil(lo/step)*step;t<=hi;t+=step)o+=`<line x1="${L}" x2="${W-R}" y1="${y(t)}" y2="${y(t)}" stroke="var(--rule)"/><text x="${L-6}" y="${y(t)+4}" text-anchor="end">$${t/1000}k</text>`;
 for(const m of [0,11,23,35])o+=`<text x="${x(m)}" y="${H-B+18}" text-anchor="middle">${m==0?'start':'yr '+((m+1)/12)}</text>`;
 const band=(q,a,b,c,op)=>`<polygon fill="${c}" opacity="${op}" points="${q[a].map((v,i)=>x(i)+','+y(v)).join(' ')} ${q[b].map((v,i)=>x(i)+','+y(v)).reverse().join(' ')}"/>`;
 o+=band(f.spy,"p10","p90","var(--blue)",0.12)+band(f.daisy,"p10","p90","var(--brick)",0.14)+band(f.daisy,"p25","p75","var(--brick)",0.22);
 for(const [q,c,n] of [[f.spy,"var(--blue)","SPY"],[f.daisy,"var(--brick)","Terminal"]]){const v=q.p50;o+=`<polyline fill="none" stroke="${c}" stroke-width="2.5" points="${v.map((p,i)=>x(i)+','+y(p)).join(' ')}"/><text class="k" x="${x(M-1)+6}" y="${y(v[M-1])+(n=='SPY'?-4:12)}">$${Math.round(v[M-1]/1000)}k</text>`}
 return `<svg>${o}</svg>`});

fig("trend",(W,H)=>{const h=D.history,L=44,R=70,T=16,B=34,n=h.length;const x=i=>n<2?(L+W-R)/2:L+i/(n-1)*(W-L-R),y=v=>H-B-v/1.6*(H-T-B);let o="";
 for(const t of [0,0.5,1.0,1.5])o+=`<line x1="${L}" x2="${W-R}" y1="${y(t)}" y2="${y(t)}" stroke="var(--rule)"/><text x="${L-6}" y="${y(t)+4}" text-anchor="end">${t.toFixed(1)}</text>`;
 o+=`<line x1="${L}" x2="${W-R}" y1="${y(1.2)}" y2="${y(1.2)}" stroke="var(--ink)" stroke-dasharray="4 4"/><text class="k" x="${W-R+6}" y="${y(1.2)+4}">goal 1.2</text>`;
 o+=`<polyline fill="none" stroke="var(--brick)" stroke-width="2.5" points="${h.map((p,i)=>x(i)+','+y(p.median)).join(' ')}"/>`;
 h.forEach((p,i)=>{o+=`<circle cx="${x(i)}" cy="${y(p.median)}" r="4" fill="var(--brick)"/>`;if(i==0||i==n-1||n<6)o+=`<text x="${x(i)}" y="${H-B+18}" text-anchor="middle">${p.at.slice(5,10)} · ${p.trials}</text>`});
 const l=h[n-1];o+=`<text class="k" x="${x(n-1)+8}" y="${y(l.median)-6}">${l.median.toFixed(2)}</text><text x="${x(n-1)+8}" y="${y(l.median)+12}">P(1.2) ${(l.p12*100).toFixed(0)}%</text>`;
 return `<svg>${o}</svg>`});