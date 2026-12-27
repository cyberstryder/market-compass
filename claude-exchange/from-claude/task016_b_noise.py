#!/usr/bin/env python3
"""Task 016-B, FROZEN 2026-12-26. QQQ noise-area, first entry by 11:00 ET, same-day ATM option held to the close.
Usage: python3 task016_b_noise.py QQQ.parquet --start 2016-01-04 --end 2024-10-21 --out b.csv
Checks at 10:00, 10:30, 11:00 ET on the last completed 1-min close. Upper = max(open, prior close) x (1 + avg), lower = min(...) x (1 - avg);
avg = mean over the prior 14 full sessions of |close at that minute / open - 1|. First close outside the band sets the side. One trade a day.
Entry = open of the check minute. Exit = 15:59 close. Fair premium = trailing-20-session mean |move to close| from that minute / 2,
x (today's realised vol so far / its trailing-20 mean at that minute)."""
import argparse,numpy as np,pandas as pd
from task016_common import bars
a=argparse.ArgumentParser();a.add_argument('bars');a.add_argument('--start');a.add_argument('--end');a.add_argument('--out',default='task016_b_trades.csv');a=a.parse_args()
o,c,pc=bars(a.bars,a.start,a.end);cl=c[389];op=o[0]
mv=(c.div(op,axis=0)-1).abs().rolling(14).mean().shift(1);hi=np.maximum(op,pc);lo=np.minimum(op,pc)
rv=((np.log(c).diff(axis=1)**2).cumsum(axis=1))**.5;fair={}
for m in(30,60,90):fair[m]=((cl/o[m]-1).abs()*1e4).rolling(20).mean().shift(1)/2*(rv[m-1]/rv[m-1].rolling(20).mean().shift(1))
T=[]
for d in c.index:
    if np.isnan(mv.at[d,29]) or np.isnan(hi[d]):continue
    for m in(30,60,90):
        p=c.at[d,m-1];s=1 if p>hi[d]*(1+mv.at[d,m-1]) else -1 if p<lo[d]*(1-mv.at[d,m-1]) else 0
        if s:
            r=(cl[d]/o.at[d,m]-1)*1e4*s;T.append((d,m,s,r,max(r,0),fair[m][d]));break
t=pd.DataFrame(T,columns='date minute side move_bps payoff fair'.split()).dropna();t.to_csv(a.out,index=False)
pay=lambda x:x.payoff.sum()/x.fair.sum()
rng=np.random.default_rng(16);i=rng.integers(0,len(t),(10000,len(t)));w,f=t.payoff.values,t.fair.values
b=np.percentile(w[i].sum(1)/f[i].sum(1),[2.5,97.5]);n=len(t)//2;x5=t.drop(t.move_bps.nlargest(5).index);ds=t.payoff.sum()/t.move_bps.abs().sum()
print(f"sessions {len(c)} {c.index[0]}..{c.index[-1]} | trades {len(t)} | payoff/$1 {pay(t):.3f} 95% [{b[0]:.3f}, {b[1]:.3f}] | halves {pay(t[:n]):.3f} {pay(t[n:]):.3f} | without best 5 {pay(x5):.3f} | direction share {ds:.3f} | mean {t.move_bps.mean():.1f} bps")
print('by year',{y:(len(g),round(pay(g),2)) for y,g in t.groupby(t.date.str[:4])})
L=dict(L0_n_ge_400=len(t)>=400,L1_lower_bound_gt_1=b[0]>1,L2_both_halves_gt_1=pay(t[:n])>1 and pay(t[n:])>1,L3_without_best5_gt_1=pay(x5)>1,L4_direction_share_gt_half=ds>.5)
print(L,'VERDICT:','NO READ (sample too small)' if not L['L0_n_ge_400'] else 'PASS' if all(L.values()) else 'FAIL')
