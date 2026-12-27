#!/usr/bin/env python3
"""Task 018 scorer, FROZEN 2026-12-26. Task 017's trade on ten stocks. ONE pooled verdict. Needs task017_pull.py, task017_score.py, task018_pull.py beside it.
Usage: python3 task018_score.py stock_chains --closes closes.csv --earnings earnings.csv --out task018
SCALE  M = at-the-money straddle mid at 10:00 ET. Wing = listed strike nearest 0.7 x M beyond the short.
ENTRY  Same six times. Each side: short out of the money, mid credit nearest 8% of its wing, within 6-10%. Both sides needed.
       Skip unless the two mids total at least $0.50 (otherwise commissions decide the result).
FILL   Next minute. Credit C = mids - max(S, half the gap between mid and crossing the quotes). S = 5% of the mids, at least $0.02.
STOP   Per side, when its mid reaches C: short at ask, long at bid, + S.
CLOSE  15:55 ET: a side whose short is at least 1% out of the money is left to expire (charged intrinsic at the official close); any other is bought back like a stop.
COST   $0.65 per contract per trade. SCORE  P&L as % of the wider wing, averaged over all condors that day, then over days."""
import argparse,pathlib,numpy as np,pandas as pd
from task017_score import grid,spot,T
from task018_pull import NAMES,plan,load_closes,load_earnings
FEE=.0065;LV={'low':(.02,.01),'base':(.05,.02),'high':(.08,.03)}
def pick(g,s,i,S,M):
    K=g['K'];best=None;m=(g['b'][i]+g['a'][i])/2
    for j,k in enumerate(K):
        if (k-S)*s<=0 or not np.isfinite(m[j]):continue
        o=np.flatnonzero(((K-k)*s>0)&np.isfinite(m))
        if not len(o):continue
        h=o[np.argmin(np.round(abs((K[o]-k)*s-.7*M),6))];w=abs(K[h]-k);c=m[j]-m[h]
        if abs(w-.7*M)>.35*M or not .06<=round(c/w,6)<=.10:continue
        z=(round(abs(c/w-.08),6),-abs(k-S))
        if best is None or z<best[0]:best=(z,j,h)
    return best and best[1:]
def day(q,close,prior,lv='base',cross=False):
    if len(q)==0:return [],'empty_file'
    G=grid(q)
    if not all(len(G[r]['K']) for r in 'CP'):return [],'one_sided_chain'
    s0,e=spot(G,0),spot(G,359)
    if not np.isfinite(s0):return [],'no_quotes_at_entry'
    if abs(s0/prior-1)>.25:return [],'price_jump_vs_prior_close'
    if not abs(e/close-1)<.01:return [],'close_disagrees_with_1559_chain'
    c,p=G['C'],G['P'];_,ic,ip=np.intersect1d(c['K'],p['K'],return_indices=True);st=(c['b'][0,ic]+c['a'][0,ic]+p['b'][0,ip]+p['a'][0,ip])/2;M=np.nanmin(st)
    pc,mn=LV[lv];R=[]
    for t in T:
        i=t-600;sp=spot(G,i)
        if not np.isfinite(sp):return [],'no_quotes_at_entry'
        L=[(r,s,pick(G[r],s,i,sp,M)) for r,s in(('C',1),('P',-1))]
        if any(x[2] is None for x in L):R.append(dict(t=t,skip='no_strikes'));continue
        md=lambda i:[(G[r]['b'][i,j]+G[r]['a'][i,j]-G[r]['b'][i,h]-G[r]['a'][i,h])/2 for r,s,(j,h) in L]
        if sum(md(i))<.5-1e-9:R.append(dict(t=t,skip='credit_under_0.50'));continue
        i+=1;m=sum(md(i));nat=sum(G[r]['b'][i,j]-G[r]['a'][i,h] for r,s,(j,h) in L)
        if not np.isfinite(m+nat):return [],'no_quotes_at_entry'
        S=max(pc*m,mn);C=nat if cross else m-max(S,(m-nat)/2)
        if C<=0:R.append(dict(t=t,skip='no_credit_after_costs'));continue
        pnl=C-4*FEE;stops=0;W=0
        for r,s,(j,h) in L:
            g=G[r];w=abs(g['K'][h]-g['K'][j]);W=max(W,w);sm=(g['b'][i+1:356,j]+g['a'][i+1:356,j])/2;lm=(g['lb'][i+1:356,h]+g['la'][i+1:356,h])/2
            if np.isnan(sm).mean()>.05:return [],'short_leg_quotes_missing'
            hit=np.flatnonzero(sm-lm>=C-1e-9);sx=spot(G,355)
            if len(hit):n=i+1+hit[0];stops+=1
            elif (g['K'][j]-sx)*s>=.01*sx:n=None
            else:n=355
            if n is None:pnl-=min(max((close-g['K'][j])*s,0),w)
            else:
                x=g['a'][n,j]-g['lb'][n,h]
                if not np.isfinite(x):return [],'no_quotes_at_exit'
                pnl-=min(x,w)+S+2*FEE
        R.append(dict(t=t,skip='',credit=C,wing=W,stops=stops,pnl=100*pnl,ret=100*pnl/W))
    return R,None
def main():
    a=argparse.ArgumentParser();a.add_argument('chains');a.add_argument('--closes',required=True);a.add_argument('--earnings',required=True);a.add_argument('--out',default='task018');a=a.parse_args()
    C=load_closes(a.closes);P=plan(load_earnings(a.earnings));runs={'base':('base',False),'low slippage':('low',False),'high slippage':('high',False),'cross quotes at entry':('base',True)};O={k:[] for k in runs};gap={};n_ok=0;good=set();off=0
    for n,d,w in P:
        f=pathlib.Path(a.chains)/f'{n}_{d}.parquet'
        if not f.exists():
            if w:gap[n,d]='weekly_expiry_not_pulled_or_listed'
            else:off+=1
            continue
        if d not in C.index or not C.at[d,n]>0:gap[n,d]='close_missing';continue
        q=pd.read_parquet(f);pr=C[n][C.index<d].dropna().iloc[-1];tmp={}
        for k,(lv,x) in runs.items():
            r,why=day(q,C.at[d,n],pr,lv,x)
            if why:gap[n,d]=why;break
            tmp[k]=[dict(name=n,date=d,**z) for z in r]
        else:
            n_ok+=1;good.add(d)
            for k in runs:O[k]+=tmp[k]
    pd.DataFrame([(n,d,r) for (n,d),r in gap.items()],columns='name date reason'.split()).to_csv(a.out+'_gaps.csv',index=False)
    print(f'name-days planned {len(P)} | usable {n_ok} | Mon/Wed not listed {off} | gaps {len(gap)}',pd.Series(list(gap.values()),dtype=object).value_counts().to_dict());rng=np.random.default_rng(18);V=None
    for k in runs:
        t=pd.DataFrame(O[k])
        if not len(t) or not (t.skip=='').any():print(k,'no trades');continue
        t.to_csv(f"{a.out}_{k.replace(' ','_')}.csv",index=False);tr=t[t.skip==''];x=tr.groupby('date').ret.mean();g=x.groupby(pd.to_datetime(x.index).strftime('%G-%V')).agg(['sum','count']).values
        i=rng.integers(0,len(g),(10000,len(g)));b=np.percentile(g[i,0].sum(1)/g[i,1].sum(1),[2.5,97.5]);h=len(x)//2;tail=np.r_[x.values,np.repeat(x.min(),-(-len(x)//100))].mean()
        tot=tr.groupby('name').ret.sum();best=tot.idxmax();y=tr[tr.name!=best];wo=y.groupby('date').ret.mean().mean() if len(y) else np.nan
        print(f"\n{k}: {len(tr)} condors on {len(x)} days, skipped {t[t.skip!=''].skip.value_counts().to_dict()} | average {x.mean():+.2f}% of wing a day, 95% [{b[0]:+.2f}, {b[1]:+.2f}] | halves {x[:h].mean():+.2f} {x[h:].mean():+.2f} | without best name ({best}) {wo:+.2f} | worst day {x.min():+.1f}% | {100*tr.pnl.sum()/(100*tr.credit.sum()):+.1f}% of credit kept | win {100*(tr.pnl>0).mean():.0f}% | stops none/one/both {' / '.join(f'{100*(tr.stops==j).mean():.0f}%' for j in range(3))}")
        print('  by name (condors, avg % of wing):',{m:(len(z),round(z.ret.mean(),2)) for m,z in tr.groupby('name')},'\n  by year:',{m:round(z.mean(),2) for m,z in x.groupby(x.index.str[:4])})
        if k=='base':V=dict(L1_lower_bound_gt_0=bool(b[0]>0),L2_both_halves_gt_0=bool(x[:h].mean()>0 and x[h:].mean()>0),L3_extra_worst_days_gt_0=bool(tail>0),L4_without_best_name_gt_0=bool(wo>0));size=len(x)>=200 and len(tr)>=1500
    ok=V is not None and size and len(gap)<=.1*(len(P)-off)
    print('\nbase limbs',V,'\nVERDICT:','NO READ' if not ok else 'PASS' if all(V.values()) else 'FAIL')
if __name__=='__main__':main()
