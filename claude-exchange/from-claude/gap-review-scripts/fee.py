import sys;sys.path.insert(0,'/home/claude/work/t16')
from task016_common import bars;import numpy as np
from scipy.stats import norm
sp=dict(SPY=.57,NVDA=1.56,TSLA=2.54,MU=2.81,AAPL=3.22,AMD=4.51,AMZN=3.43,MSFT=4.88,META=5.58,GOOGL=4.47,AVGO=5.13)
o,c,_=bars('/home/claude/data/SPY.parquet');o,c=[x[x.index>='2026-01-26'] for x in(o,c)]
def f(s):
    o,c,_=bars(f'/home/claude/data/{s}.parquet');o,c=[x[x.index>='2026-01-26'] for x in(o,c)]
    P=o[30].median();mv=((c[389]-o[30]).abs()/o[30]).mean();sd=mv*P/.798   # $ sd 10:00->close
    d=norm.isf(.13);pr=lambda z:sd*(norm.pdf(z)-z*norm.sf(z));W=.7*mv*P;one=pr(d)-pr(d+W/sd);return P,mv,W,one
print('name price |move|% wing$ credit/condor$  entry fee(2.6c)%  one-side-stopped fees(3.9c)%  half-spread cost at entry % (4 legs, quoted % of premium)')
for s in sp:
    P,mv,W,x=f(s);C=2*x;print(f"{s:5} {P:7.1f} {100*mv:5.2f} {W:6.2f} {C:6.2f} {2.6/C:6.1f}% {3.9/C:6.1f}%")
P,mv,W,x=f('SPY');print('SPX~',W*10,2*x*10,'fee 6c',6/(20*x),'%')
