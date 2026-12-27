import sys;sys.argv=['x','/home/claude/data/vix/vix/VIX_History.csv']
import io,contextlib,numpy as np,pandas as pd
src=open('/home/claude/work/gap_tests.py').read().split("rows=[]")[0]
with contextlib.redirect_stdout(io.StringIO()): exec(src); L={s:load(s) for s in('SPY','QQQ')}
rng=np.random.default_rng(3)
for s in L:
    o,h,l,c,vo,pc=L[s];vx=vix.reindex(c.index);S=o[7];sd=vx/252**.5/100*S;x=(c[389]-S)/sd
    w=((x.abs()-.6).clip(0,.3)/.3).dropna();v=vx.reindex(w.index)
    b=[w.values[rng.integers(0,len(w),len(w))].mean() for _ in range(4000)]
    print(s,'0937 open',round(w.mean()*100,1),np.percentile(b,[2.5,97.5]).round(3),'sd',round(w.std(),3),'n',len(w),{k:(round(w[m].mean()*100,1),int(m.sum())) for k,m in {'<16':v<16,'16-20':(v>=16)&(v<20),'>=20':v>=20}.items()},'se35',round(w.std()/35**.5,3),'se250',round(w.std()/250**.5,3),'width $',round((.3*sd).iloc[-1],2),'short dist',round((.6*sd).iloc[-1],2))
