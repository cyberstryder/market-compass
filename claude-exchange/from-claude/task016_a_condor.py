#!/usr/bin/env python3
"""Task 016-A, FROZEN 2026-12-26. Is the same-day condor credit richer than its historical break-even?
Usage: python3 task016_a_condor.py chain_open.jsonl --spy SPY.parquet --qqq QQQ.parquet --vix VIX_History.csv --stage 1|2
Input: one event row per line as served by /api/admin/events-export (payload = chain_open payload). Stage 2 uses the same row shape.
Spot = parity (K + call mid - put mid) at the strike where the two mids are closest. sd = spot x prior VIX close/100/sqrt(252).
Shorts = listed strikes nearest spot +/-0.6 sd; longs nearest +/-0.9 sd, at least one strike further out. Sell at bid, buy at ask, 1 lot.
Settle = intrinsic at the 15:59 close. Costs = $0.65 x 4 to open, plus $0.65 + $0.01/share per leg in the money at the close."""
import argparse,json,datetime as dt,collections,numpy as np,pandas as pd
from zoneinfo import ZoneInfo
from task016_common import bars,vix_prior
BE={'SPY':(9.6,11.7,22.4),'QQQ':(20.0,27.4,31.9)}  # break-even credit, % of wing, entry 09:37 ET; prior VIX <16, 16-20, >=20
a=argparse.ArgumentParser();a.add_argument('events');a.add_argument('--spy');a.add_argument('--qqq');a.add_argument('--vix');a.add_argument('--stage',type=int,default=1);a.add_argument('--out',default='task016_a_days.csv');a=a.parse_args()
C={'SPY':bars(a.spy)[1][389],'QQQ':bars(a.qqq)[1][389]};gap=collections.Counter();R=[];seen=set()
for line in open(a.events):
    if not line.strip():continue
    p=json.loads(line);p=p.get('payload',p);p=json.loads(p) if isinstance(p,str) else p;s,d=p['symbol'],p['date']
    if s not in C or (s,d) in seen:continue
    seen.add((s,d));t=dt.datetime.fromtimestamp(p['asof'],ZoneInfo('America/New_York'));mins=t.hour*60+t.minute
    if not 570<mins<=585:gap[s,'snapshot_outside_0931_0945']+=1;continue
    if d not in C[s].index:gap[s,'no_full_session_bars']+=1;continue
    if not p.get('complete',True):gap[s,'chain_incomplete']+=1;continue
    Q={'call':{},'put':{}};stale=0
    for r in p['contracts']:
        if r['expiry']!=d:continue
        q=r['quote'];b,k=q.get('bid'),q.get('ask');ty=str(r['type']).lower();ty='call' if ty[0]=='c' else 'put'
        if q.get('ts') is None or abs(p['asof']-q['ts'])>120:stale+=1;continue
        if b is None or not k or k<b or k<=0:continue
        Q[ty][float(r['strike'])]=(b,k)
    K=sorted(set(Q['call'])&set(Q['put']))
    if len(K)<8:gap[s,'stale_quotes' if stale else 'no_same_day_chain']+=1;continue
    mid=lambda ty,k:sum(Q[ty][k])/2
    k0=min(K,key=lambda k:abs(mid('call',k)-mid('put',k)));S=k0+mid('call',k0)-mid('put',k0)
    v=vix_prior(a.vix,[d]).iloc[0];sd=S*v/100/252**.5
    if not v>0:gap[s,'no_vix']+=1;continue
    near=lambda x,ks:min(ks,key=lambda k:abs(k-x))
    try:
        cs=near(S+.6*sd,[k for k in Q['call'] if k>S]);cl=near(S+.9*sd,[k for k in Q['call'] if k>cs]);ps=near(S-.6*sd,[k for k in Q['put'] if k<S]);pl=near(S-.9*sd,[k for k in Q['put'] if k<ps])
    except ValueError:gap[s,'strike_missing']+=1;continue
    X=C[s][d];w=((cl-cs)+(ps-pl))/2;cr=Q['call'][cs][0]-Q['call'][cl][1]+Q['put'][ps][0]-Q['put'][pl][1]
    li=min(max(X-cs,0),cl-cs)+min(max(ps-X,0),ps-pl);itm=(X>cs)+(X>cl)+(X<ps)+(X<pl);cost=.026+itm*.0165
    be=BE[s][0 if v<16 else 1 if v<20 else 2]
    R.append((d,s,v,S,ps,pl,cs,cl,w,cr,100*(cr-.026)/w,be,100*(cr-.026)/w-be,li,cr-li-cost,mid('call',k0)+mid('put',k0),abs(X-k0)))
c='date sym vix spot short_put long_put short_call long_call width credit credit_net_pct breakeven_pct richness_pts liability net straddle_mid straddle_payoff'.split()
R=pd.DataFrame(R,columns=c).sort_values(['sym','date']);R.to_csv(a.out,index=False);rng=np.random.default_rng(16)
print('gaps',{' '.join(k):n for k,n in gap.items()});V={}
def ci(x):
    x=np.asarray(x,float);return x.mean(),*np.percentile(x[rng.integers(0,len(x),(10000,len(x)))].mean(1),[2.5,97.5])
for s,g in R.groupby('sym'):
    n=len(g);miss=sum(v for k,v in gap.items() if k[0]==s and k[1]!='no_full_session_bars');m,l,h=ci(g.richness_pts);r=100*g.net/g.width;pm,pl_,ph=ci(r)
    print(f"{s} n={n} missing={miss} | credit {g.credit_net_pct.mean():.1f}% vs break-even {g.breakeven_pct.mean():.1f}% -> richness {m:+.1f} pts [{l:+.1f}, {h:+.1f}] | P&L {pm:+.1f}% of wing [{pl_:+.1f}, {ph:+.1f}], ${100*g.net.sum():.0f} on 1 lot, worst ${100*g.net.min():.0f} | straddle payoff/mid {g.straddle_payoff.sum()/g.straddle_mid.sum():.2f}")
    if n<25 or miss>.2*(n+miss):V[s]='NO READ';continue
    if a.stage==1:V[s]='RICH' if m>=3 and l>0 else 'CLOSE' if h<=0 else 'UNDECIDED'
    else:
        g=g[g.richness_pts>=3];r=(100*g.net/g.width).values;n=len(g)
        if n<150:V[s]=f'NO READ (n={n} gated days)';continue
        pm,l,h=ci(r);k=-(-n//100);full=np.sort(r)[:1].repeat(k);L=dict(lower_gt_0=l>0,halves=r[:n//2].mean()>0 and r[n//2:].mean()>0,extra_worst_days=np.r_[r,full].mean()>0)
        V[s]=('PASS' if all(L.values()) else 'FAIL',n,round(pm,2),L)
print('STAGE',a.stage,V)
