"""Task 015 replay. Runs the production Feed / run_bars code over data-foundation-v1.
Usage: python3 task-015-replay.py <repo checkout @ c3a406e> <dir holding bars_*.csv>"""
import sys,pickle,csv
R=sys.argv[1];sys.path.insert(0,R)
import compass.predictive_zones as P, compass.futures_sweep as F
from compass.futures import futures_session as FS
_o=P.day_label; P.day_label=lambda ts,_c={}:_c.setdefault(int(ts//3600),None) or _c.__setitem__(int(ts//3600),_o(ts)) or _c[int(ts//3600)]
D=sys.argv[2]+'/bars_%s.csv'
def load(a):
    with open(D%a) as f:
        return [dict(ts=float(r[0]),o=float(r[1]),h=float(r[2]),l=float(r[3]),c=float(r[4]),v=float(r[5])) for r in list(csv.reader(f))[1:]]
def pz(a):
    bars=load(a); f=P.Feed(a); f.armed_from=bars[0]['ts']+3*86400  # 3-day warm-up
    recs={};out=[]
    for b in bars:
        for k,r in f.process_bar(b):
            if k=='opened': recs[r['id']]=dict(bar0=b)
            x=r['arms']['C2']
            i=recs.get(r['id'])
            if i is not None and x['status']=='closed' and 'done' not in i:
                i['done']=1
                out.append(dict(book='PZ',sym=r['root'],mod=r['entry_module'],side=1 if r['direction']=='long' else -1,
                  t0=r['entry_time'],t1=x['exited_at'],entry=r['entry'],exit=x['exit'],stop0=r['stop_initial'],why=x['exit_reason'],gap=x['data_gap'],pnl=x['pnl'],
                  e_o=i['bar0']['o'],e_c=i['bar0']['c'],x_o=b['o'],x_c=b['c'],mult=r['multiplier'],tick=f.tick,day=r['session_date'],rid=r['id']))
            if i is not None:
                for n in('A','C'):
                    y=r['arms'][n]
                    if y['status']=='closed' and n not in i:
                        i[n]=1; out.append(dict(book='PZ_'+n,sym=r['root'],mod=r['entry_module'],t0=r['entry_time'],t1=y['exited_at'],pnl=y['pnl'],gap=y['data_gap'],day=r['session_date']))
    return out
def sw(root):
    bars=load(root+'.c.0'); bk=F.aggregate_buckets(bars); 
    out=[]
    for one in(True,False):
        tr,_=F.run_bars(bk,root,one_per_day=one)
        for t in tr:
            t0=F.bucket_start_ts(t['entry_date'],t['entry_minute'])+300
            t1=F.bucket_start_ts(t['exit_date'],570+5*t['exit_idx'])+300
            out.append(dict(book='SW1' if one else 'SW',sym=root,side=t['side'],t0=t0,t1=t1,pnl=2*t['net'],why=t['reason'],day=t['entry_date'],entry=t['entry_fill'],exit=t['exit_fill']))
    return out
if __name__=='__main__':
    from multiprocessing import Pool
    with Pool(2) as p:
        a=[p.apply_async(pz,(s,)) for s in P.SYMBOLS]+[p.apply_async(sw,(s,)) for s in('MES','MNQ','MYM')]
        o=sum((x.get() for x in a),[])
    pickle.dump(o,open('tr.pkl','wb')); print(len(o))
    import pickle,sys,pandas as pd,numpy as np
    d=pd.DataFrame(pickle.load(open('tr.pkl','rb')))
    def st(p):
        p=np.asarray(p,float);e=np.cumsum(p);w=p[p>0].sum();l=-p[p<0].sum();h=len(p)//2
        return f"n={len(p):5d} net={p.sum():10.0f} PF={w/l if l else 9:.3f} avg={p.mean():7.2f} halves={p[:h].sum():8.0f}/{p[h:].sum():8.0f} maxDD={(np.maximum.accumulate(np.r_[0,e])-np.r_[0,e]).max():7.0f}"
    for b in['PZ_A','PZ_C','PZ']:
        x=d[(d.book==b)&(~d.gap.fillna(False).astype(bool))].sort_values('t1');print(b,st(x.pnl))
        for (s,m),g in x.groupby(['sym','mod']):print('   ',s,m,st(g.pnl))
    z=d[(d.book=='PZ')&(~d.gap.astype(bool))].sort_values('t1').copy()
    print(z.why.value_counts().to_dict())
    def pn(en,ex):return (ex-en)*z.side*z.mult*2-6
    print('check',abs(pn(z.entry,z.exit)-z.pnl).max())
    s=z.side;tk=z.tick
    print('1 tick each side   ',st(pn(z.entry+s*tk,z.exit-s*tk)))
    gapx=np.where(s>0,np.minimum(z.exit,z.x_o),np.maximum(z.exit,z.x_o));gapx=np.where(z.why=='session_flatten',z.exit,gapx)
    print('gap-honest exits    ',st(pn(z.entry,gapx)))
    trail=z.why=='trail_stop'
    xx=np.where(trail,z.x_c,gapx)
    print('trail exit @bar close, entry model',st(pn(z.entry,xx)))
    print('entry next open, trail@close, 1tk ',st(pn(z.e_o+s*tk,xx-s*tk)))
    print('entry +1min close, trail@close,1tk',st(pn(z.e_c+s*tk,xx-s*tk)))
    z['p2']=pn(z.e_c+s*tk,xx-s*tk)
    z['m']=pd.to_datetime(z.t1,unit='s').dt.to_period('M');print(z.groupby('m')[['pnl','p2']].sum().round(0).T.to_string())
    # 16-day (12 session) rolling windows: how often C2 shows >= PF1.295 & net>=9311
    dd=z.groupby('day').pnl.agg(['sum','size']);r=dd['sum'].rolling(12).sum().dropna();print('12-session windows net: mean %.0f sd %.0f max %.0f share>=9311 %.3f'%(r.mean(),r.std(),r.max(),(r>=9311).mean()))
    dp=dd['sum'];print('daily mean %.1f sd %.0f t=%.2f'%(dp.mean(),dp.std(),dp.mean()/dp.std()*len(dp)**.5))
    for b in['SW1','SW']:
        x=d[d.book==b].sort_values('t1');print(b,'(2 micros)',st(x.pnl))
        for q,g in x.groupby('sym'):print('   ',q,st(g.pnl))
    # overlap
    def ov(A,B,same=False):
        n=opp=cut=0;ids=set()
        for sy in set(A.sym)&set(B.sym):
            a=A[A.sym==sy];bb=B[B.sym==sy]
            for r in a.itertuples():
                k=bb[(bb.t0<r.t1)&(bb.t1>r.t0)]
                if len(k):
                    n+=len(k);opp+=(k.side!=r.side).sum()
        return n,opp
    w=d[d.book=='SW'];zz=d[d.book=='PZ']
    print('sweep x PZ overlaps',ov(w,zz),'of sweep MES/MNQ',len(w[w.sym!='MYM']),'days',w.day.nunique())
    c=zz[(zz.sym=='MNQ')&(zz['mod']=='control')];v=zz[(zz.sym=='MNQ')&(zz['mod']!='control')]
    print('PZ control x V1',ov(v,c),'of V1',len(v))
    def aff(a,b):
        return sum(((b.sym==r.sym)&(b.t0<r.t1)&(b.t1>r.t0)).any() for r in a.itertuples())
    print('sweep trades overlapped',aff(w[w.sym!='MYM'],zz),'V1 trades overlapped',aff(v,c))
    days=set(r.day for r in w[w.sym!='MYM'].itertuples() if ((zz.sym==r.sym)&(zz.t0<r.t1)&(zz.t1>r.t0)).any());print('days with a cross-book collision',len(days),'of',w.day.nunique())
    # netting sim: single broker position per symbol, exit=flatten all
    both=pd.concat([w,zz]).sort_values('t1');dly=both.groupby('day').pnl.sum()
    e=dly.cumsum();print('combined modeled net',round(dly.sum()),'max DD eod',round((e.cummax()-e).max()),'worst day',round(dly.min()))
    
    import pickle,pandas as pd,numpy as np
    from math import comb
    d=pd.DataFrame(pickle.load(open('tr.pkl','rb')))
    def kill(b,lim):
        x=d[d.book==b].sort_values('t1');g=x.groupby('day').pnl.apply(list);days=list(g.index);res=[]
        for i in range(len(days)-60):
            c=h=0;hit=None
            for j in range(i,len(days)):
                for p in g.iloc[j]:
                    c+=p;h=max(h,c)
                    if h-c>=lim:hit=j-i+1;break
                if hit:break
            res.append(hit if hit else 999)
        r=np.array(res);print(b,lim,'median sessions to trip',np.median(r),'p25/p75',np.percentile(r,[25,75]),'tripped<=10',(r<=10).mean().round(2),'<=60',(r<=60).mean().round(2))
    kill('PZ',1500);kill('SW',1500);kill('SW',3500)
    z=d[(d.book=='PZ')&(~d.gap.fillna(False).astype(bool))]
    print('trades/session PZ',len(z)/z.day.nunique(),'sessions',z.day.nunique(),z.day.min(),z.day.max())
    # cluster bootstrap mean per day
    s=z.groupby('day').pnl.sum().values;rng=np.random.default_rng(1);b=rng.choice(s,(20000,len(s))).sum(1);print('boot 95% net',np.percentile(b,[2.5,97.5]).round())
    w=d[d.book=='SW'].groupby('day').pnl.sum().values;b=rng.choice(w,(20000,len(w))).sum(1);print('SW boot',np.percentile(b,[2.5,97.5]).round())
    x=d[d.book=='SW'].sort_values('t1');print('SW last date',x.day.max(),'by month');x['m']=x.day.str[:7];print(x.groupby('m').pnl.sum().round().to_dict())
    r=x.groupby('day').pnl.sum().rolling(21).sum().dropna();print('SW 21-session window share >=5644*21/21',(r>=5644).mean(),r.max())
