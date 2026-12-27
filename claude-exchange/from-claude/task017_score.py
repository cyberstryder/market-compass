#!/usr/bin/env python3
"""Task 017 scorer, FROZEN 2026-12-26. Six SPX same-day iron condors a day, separate stop on each side.
Usage: python3 task017_score.py chains --spx SPX_daily.csv --out task017
ENTRY  Chosen on the quotes at 10:00, 10:45, 11:30, 12:15, 13:00, 13:45 ET, filled on the next minute's quotes. Each side: 25 points wide,
       short strike out of the money, mid credit nearest $1.50 and within $1.25-1.75 (tie: further out). No qualifying spread on either side: no entry.
FILL   Total credit C = both mids - S.
STOP   Per side. First minute the side's mid reaches C: buy the short at the ask, sell the long at the bid, + S.
EXIT   Otherwise cash settlement at the official SPX close. No profit target.
COST   $1.50 per contract per trade: 4 to open, 2 per stopped side, 0 at settlement. S = slippage in SPX points ($0.15 = $15)."""
import argparse,pathlib,numpy as np,pandas as pd,exchange_calendars as xc
from task017_pull import series,sessions
T=[600,645,690,735,780,825];W=25.;FEE=.015;M=np.arange(600,961)
def grid(q):
    """Quotes to minute x strike arrays. A short leg's quote is carried at most 10 minutes; a long leg's until it changes, and no bid = 0."""
    G={}
    for r in 'CP':
        x=q[(q.right==r)&(q.ask>0)];b,k=[x.pivot(index='minute',columns='strike',values=v).reindex(M) for v in('bid','ask')]
        b=b.fillna(0).where(k.notna());ok=~(k<b);b,k=b.where(ok),k.where(ok)
        G[r]=dict(K=k.columns.values.astype(float),b=b.ffill(limit=10).values,a=k.ffill(limit=10).values,lb=b.ffill().fillna(0).values,la=k.ffill().values)
    return G
def spot(G,i):
    c,p=G['C'],G['P'];K,ic,ip=np.intersect1d(c['K'],p['K'],return_indices=True)
    d=(c['b'][i,ic]+c['a'][i,ic]-p['b'][i,ip]-p['a'][i,ip])/2
    if not np.isfinite(d).any():return np.nan
    j=np.nanargmin(abs(d));return K[j]+d[j]
def pick(g,s,i,S):
    K=g['K'];best=None
    for j,k in enumerate(K):
        if (k-S)*s<=0:continue
        h=np.searchsorted(K,k+s*W)
        if h>=len(K) or K[h]!=k+s*W:continue
        m=(g['b'][i,j]+g['a'][i,j]-g['b'][i,h]-g['a'][i,h])/2
        if not 1.25<=round(m,6)<=1.75:continue
        z=(round(abs(m-1.5),6),-abs(k-S))
        if best is None or z<best[0]:best=(z,j,h)
    return best and best[1:]
def day(q,close,S,mode='stop'):
    """Returns (rows, reason). rows = one dict per condor; reason set = the whole day is a data gap."""
    if len(q)==0:return [],'no_quotes'
    G=grid(q)
    if not all(len(G[r]['K']) for r in 'CP'):return [],'one_sided_chain'
    e=spot(G,359)
    if not abs(e/close-1)<.005:return [],'close_disagrees_with_1559_chain'
    R=[]
    for t in T:
        i=t-600;sp=spot(G,i)
        if not np.isfinite(sp):return [],'no_quotes_at_entry'
        L=[(r,s,pick(G[r],s,i,sp)) for r,s in(('C',1),('P',-1))]
        if any(x[2] is None for x in L):R.append(dict(t=t,skip=1));continue
        i+=1;mids=[];nat=[]
        for r,s,(j,h) in L:
            g=G[r];mids.append((g['b'][i,j]+g['a'][i,j]-g['b'][i,h]-g['a'][i,h])/2);nat.append(g['b'][i,j]-g['a'][i,h])
        if not np.isfinite(mids+nat).all():return [],'no_quotes_at_entry'
        C=(sum(nat) if mode=='cross' else sum(mids))-S;pnl=C-4*FEE;st=0;d=dict(t=t,skip=0,credit=C)
        for r,s,(j,h) in L:
            g=G[r];sm=(g['b'][i+1:360,j]+g['a'][i+1:360,j])/2;lm=(g['lb'][i+1:360,h]+g['la'][i+1:360,h])/2
            if np.isnan(sm).mean()>.05:return [],'short_leg_quotes_missing'
            hit=np.flatnonzero(sm-lm>=C-1e-9)
            if mode!='nostop' and len(hit):
                n=i+1+hit[0];pnl-=min(g['a'][n,j]-g['lb'][n,h],W)+S+2*FEE;st+=1
            else:pnl-=min(max((close-g['K'][j])*s,0),W)
            d['short'+r]=g['K'][j]
        d.update(stops=st,pnl=100*pnl);R.append(d)
    return R,None
def main():
    a=argparse.ArgumentParser();a.add_argument('chains');a.add_argument('--spx',required=True);a.add_argument('--out',default='task017');a=a.parse_args()
    spx=series(a.spx);D=sessions();runs={'S=0.05':(.05,'stop'),'S=0.15':(.15,'stop'),'S=0.25':(.25,'stop'),'cross quotes at entry, S=0.15 on stops only':(None,'cross'),'no stops, S=0.15':(.15,'nostop')};O={k:[] for k in runs};gap={}
    for d in D:
        f=pathlib.Path(a.chains)/f'{d}.parquet'
        if not f.exists() or d not in spx.index:gap[d]='file_or_close_missing';continue
        q=pd.read_parquet(f)
        for k,(S,m) in runs.items():
            if S is None:                      # entry crosses the quotes with no extra S; stops still pay S
                r,why=day(q,spx[d],0.,'cross')
                for x in r:
                    if not x['skip']:x['pnl']-=15*x['stops']
            else:r,why=day(q,spx[d],S,m)
            if why:gap[d]=why;break
            O[k]+=[dict(date=d,**x) for x in r]
    pd.Series(gap,name='reason',dtype=object).rename_axis('date').to_csv(a.out+'_gaps.csv')
    good=[d for d in D if d not in gap];rng=np.random.default_rng(17);print(f'sessions {len(D)} | usable {len(good)} | gaps {len(gap)}',pd.Series(gap,dtype=object).value_counts().to_dict())
    if gap:
        c=spx.pct_change().abs()*100;print(f'mean |SPX day move|: gap days {c.reindex(list(gap)).mean():.2f}%, usable days {c.reindex(good).mean():.2f}%')
    if not good:return print('VERDICT: NO READ')
    V={}
    for k in runs:
        t=pd.DataFrame(O[k]);t.to_csv(f"{a.out}_{k.split(',')[0].replace(' ','_').replace('=','')}.csv",index=False);tr=t[t.skip==0]
        if not len(tr):print(k,'no trades');continue
        x=tr.groupby('date').pnl.sum().reindex(good).fillna(0);wk=x.groupby(pd.to_datetime(x.index).strftime('%G-%V')).agg(['sum','count']).values
        i=rng.integers(0,len(wk),(10000,len(wk)));b=np.percentile(wk[i,0].sum(1)/wk[i,1].sum(1),[2.5,97.5]);n=len(x)//2;eq=np.r_[0,x.cumsum()];dd=(np.maximum.accumulate(eq)-eq).max()
        tail=np.r_[x.values,np.repeat(x.min(),-(-len(x)//250))].mean()
        print(f"\n{k}: {len(tr)} condors, {int(t.skip.sum())} skipped | ${x.sum():,.0f} total, ${x.mean():.2f}/day 95% [{b[0]:.2f}, {b[1]:.2f}] | per condor ${tr.pnl.mean():.2f} = {100*tr.pnl.sum()/(100*tr.credit.sum()):.1f}% of credit | win {100*(tr.pnl>0).mean():.0f}% | stops none/one/both {' / '.join(f'{100*(tr.stops==j).mean():.0f}%' for j in range(3))} | halves ${x[:n].mean():.2f} ${x[n:].mean():.2f} | worst day ${x.min():,.0f}, max drawdown ${dd:,.0f}")
        print('  by year $',x.groupby(x.index.str[:4]).sum().round().astype(int).to_dict(),'| per condor by entry $',{f'{h//60}:{h%60:02d}':round(v,2) for h,v in tr.groupby('t').pnl.mean().items()})
        V[k]=dict(L1_lower_bound_gt_0=bool(b[0]>0),L2_both_halves_gt_0=bool(x[:n].mean()>0 and x[n:].mean()>0),L3_extra_worst_days_gt_0=bool(tail>0))
    L=V.get('S=0.15');ok=len(good)>=800 and len(gap)<=.05*len(D)
    print('\nS=0.15 limbs',L,'\nVERDICT:','NO READ' if not ok or L is None else 'PASS' if all(L.values()) else 'FAIL')
if __name__=='__main__':main()
