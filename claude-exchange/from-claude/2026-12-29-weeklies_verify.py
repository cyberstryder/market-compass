import csv, gzip, json, math, sys
from datetime import date, datetime, timedelta
from statistics import stdev, mean
from zoneinfo import ZoneInfo
from collections import defaultdict
P=sys.argv[1]; S=P+'/supporting/weeklies-null-placebo-2026-12-28'
ET=ZoneInfo('America/New_York')
def ts(s): return datetime.fromisoformat(s.replace('Z','+00:00')).astimezone(ET)
HOL={date(2026,11,26),date(2026,12,25),date(2027,1,1)}; EARLY={date(2026,11,27),date(2026,12,24)}
SESS={}
d=date(2026,11,2)
while d<=date(2027,1,8):
    if d.weekday()<5 and d not in HOL:
        o=datetime(d.year,d.month,d.day,9,30,tzinfo=ET); c=o.replace(hour=13 if d in EARLY else 16,minute=0)
        SESS[d]=(o,c)
    d+=timedelta(days=1)
def th(a,b):
    t=0; d=a.date()
    while d<=b.date():
        iv=SESS.get(d)
        if iv:
            lo,hi=max(iv[0],a),min(iv[1],b)
            if hi>lo: t+=(hi-lo).total_seconds()/3600
        d+=timedelta(days=1)
    return t
def exps(n):
    while n not in SESS: n-=timedelta(days=1)
    return n
b15=json.load(gzip.open(S+'/bars_15m.json.gz')); b1=json.load(gzip.open(P+'/bars_1h_full.json.gz'))
pl=list(csv.DictReader(open(S+'/per_pick_null_placebo.csv')))
print('== A. Gate 1a (213 scored, 15m bars)')
mm=0; tch=0
for r in pl:
    mon=datetime.fromisoformat(r['week']).replace(tzinfo=ET); ws=mon.replace(hour=10,minute=30)
    we=datetime.fromisoformat(r['exp']).replace(tzinfo=ET,hour=16)
    tg=float(r['target']); hit=False
    for b in b15[r['ticker']]:
        t=ts(b['t'])
        if t<ws or t>we or not((t.hour,t.minute)>=(9,30) and t.hour<16): continue
        if (r['dir']=='CALL' and b['h']>=tg) or (r['dir']=='PUT' and b['l']<=tg): hit=True;break
    r['hit']=hit; tch+=hit
    if hit!=(r['status']=='WIN'): mm+=1; print(' MISMATCH',r['week'],r['ticker'],r['status'],hit)
print(' n',len(pl),'touches',tch,'mismatches',mm)
nets=[float(r['arm_b_net']) for r in pl]
W=[float(r['arm_b_net']) for r in pl if r['status']=='WIN']; L=[float(r['arm_b_net']) for r in pl if r['status']=='LOSS']
print(' total %.2f exp %.2f  wins %d avg %.2f  losses %d avg %.2f'%(sum(nets),mean(nets),len(W),mean(W),len(L),mean(L)))
print(' breakeven touch rate %.1f%%'%(100*-mean(L)/(mean(W)-mean(L))))
for wk in sorted({r['week'] for r in pl}):
    x=[r for r in pl if r['week']==wk]
    print('  ',wk,'n',len(x),'W',sum(r['status']=='WIN' for r in x),'L',sum(r['status']=='LOSS' for r in x),'net %.2f'%sum(float(r['arm_b_net']) for r in x))
# grid file
g=list(csv.DictReader(open(P+'/per_pick_grid.csv')))
keys=sorted({(r['week'],r['ticker'],r['dir']) for r in g}); print('== grid picks',len(keys),'rows',len(g))
inpop=set(keys)
sin=[r for r in pl if (r['week'],r['ticker'],r['dir']) in inpop]; sout=[r for r in pl if (r['week'],r['ticker'],r['dir']) not in inpop]
print(' scored in-pop %d net %.2f (%.2f/pick) | scored excluded %d net %.2f'%(len(sin),sum(float(r['arm_b_net']) for r in sin),mean(float(r['arm_b_net']) for r in sin),len(sout),sum(float(r['arm_b_net']) for r in sout)))
G=defaultdict(dict)
for r in g: G[(r['week'],r['ticker'],r['dir'])][r['cell']]=r
bm=[float(G[(r['week'],r['ticker'],r['dir'])]['baseline']['net_modeled']) for r in sin]
print(' modeled baseline on same 165: %.2f/pick ; gap %.2f'%(mean(bm),mean(bm)-mean(float(r['arm_b_net']) for r in sin)))
print(' mean BS entry (165): %.2f'%mean(float(G[(r['week'],r['ticker'],r['dir'])]['baseline']['entry_premium_modeled']) for r in sin))
for st in('WIN','LOSS'):
    x=[r for r in sin if r['status']==st]
    print('  recorded',st,len(x),'rec avg %.2f model avg %.2f'%(mean(float(r['arm_b_net']) for r in x),mean(float(G[(r['week'],r['ticker'],r['dir'])]['baseline']['net_modeled']) for r in x)))
ht=sum(int(G[(r['week'],r['ticker'],r['dir'])]['baseline']['touched']) for r in sin); print(' hourly touches',ht,'recorded wins',sum(r['status']=='WIN' for r in sin))
# unscored
u=json.load(open(P+'/unscored35.json'))
from collections import Counter
print('== E. unscored',len(u),Counter((x['status'],x['touch_status']) for x in u),'wed sum %.2f n %d'%(sum(x['wed_net'] for x in u if x['wed_net'] is not None),sum(x['wed_net'] is not None for x in u)))
uk={(x['week'],x['ticker'],x['dir']) for x in u}; sk={(r['week'],r['ticker'],r['dir']) for r in pl}
print(' overlap scored∩unscored',len(uk&sk),'union',len(uk|sk),'grid picks not in union',len(inpop-(uk|sk)),'unscored in grid',len(uk&inpop), 'by board',Counter(k[0] for k in uk|sk))
# C. independent grid
def phi(x): return .5*(1+math.erf(x/math.sqrt(2)))
def bs(S0,K,t,s,cp):
    if t<=0 or s<=0: return max(cp*(S0-K),0)
    d1=(math.log(S0/K)+.5*s*s*t)/(s*math.sqrt(t)); d2=d1-s*math.sqrt(t)
    return S0*phi(d1)-K*phi(d2) if cp>0 else K*phi(-d2)-S0*phi(-d1)
from statistics import NormalDist
def kdelta(S0,t,s,cp,dl):
    q=dl if cp>0 else 1-dl; d1=NormalDist().inv_cdf(q)
    return S0*math.exp(-(d1*s*math.sqrt(t)-.5*s*s*t))
def sig_h(bars,lo,hi):
    bd=defaultdict(list)
    for b in bars:
        t=ts(b['t'])
        if t<lo or t>=hi or t.minute or not 9<=t.hour<=15: continue
        bd[t.date()].append((t,b['c']))
    rr=[]
    for l in bd.values():
        l.sort()
        for (t1,c1),(t2,c2) in zip(l,l[1:]):
            if t2-t1==timedelta(hours=1): rr.append(math.log(c2/c1))
    return stdev(rr)
def sig_daily(bars,lo,hi):
    # full close-to-close incl. overnight: last RTH hourly close per session (bar start <= close-1h)
    dc={}
    for b in bars:
        t=ts(b['t'])
        if t<lo or t>=hi or t.date() not in SESS: continue
        if t.minute==0 and t+timedelta(hours=1)<=SESS[t.date()][1] and t.hour>=9: dc[t.date()]=b['c']
    ds=sorted(dc); rr=[math.log(dc[b]/dc[a]) for a,b in zip(ds,ds[1:])]
    return stdev(rr)*math.sqrt(252)
pm={(r['week'],r['ticker'],r['dir']):r for r in pl}; um={(x['week'],x['ticker'],x['dir']):x for x in u}
picks=[]
for k in keys:
    wk,tk,dr=k; c=G[k]; mon=datetime.fromisoformat(wk).replace(tzinfo=ET)
    t10=float(c['d0.50_same_1.0x']['target_price']); t15=float(c['d0.50_same_1.5x']['target_price'])
    entry=t10-2*(t15-t10)
    if k in pm:
        assert abs(entry-float(pm[k]['entry']))<0.02,(k,entry,pm[k]['entry']); entry=float(pm[k]['entry']); exp=pm[k]['exp']; sig=float(pm[k]['sigma_hourly'])
    else:
        cs=um[k]['contract']; i=len(tk); exp='20%s-%s-%s'%(cs[i:i+2],cs[i+2:i+4],cs[i+4:i+6]); sig=sig_h(b1[tk],mon-timedelta(days=28),mon.replace(hour=9,minute=30))
    p=dict(k=k,wk=wk,dr=dr,entry=entry,target=t10,K=float(c['baseline']['strike_used']),sig=sig,gov=c['baseline']['governed']=='1',
           sigd=sig_daily(b1[tk],mon-timedelta(days=28),mon.replace(hour=9,minute=30)))
    ed=date.fromisoformat(exp); p['es']=exps(ed); p['en']=exps(ed+timedelta(days=7)); p['edt']=mon.replace(hour=10,minute=30)
    ser=[]; serR=[]
    for b in b1[tk]:
        t=ts(b['t'])
        if t<mon.replace(hour=10) or t.date() not in SESS or t>SESS[p['en']][1] or t.minute or not 9<=t.hour<=15: continue
        ser.append((t.date(),t+timedelta(hours=1),b['c']))
        if t+timedelta(hours=1)<=SESS[t.date()][1]: serR.append((t.date(),t+timedelta(hours=1),b['c']))
    p['ser']=sorted(ser,key=lambda x:x[1]); p['serR']=sorted(serR,key=lambda x:x[1]); picks.append(p)
CELLS=[('baseline',None,'same',1.0)]+[('d%.2f_%s_%.1fx'%(d,e,m),d,e,m) for d in(.5,.65,.8) for e in('same','next') for m in(1,1.5,2)]
def ev(p,cell,sigann=None,rth=False,exit_at_close=False,ivmult=1.0):
    cid,dl,e,m=cell; cp=1 if p['dr']=='CALL' else -1
    ed=p['es'] if e=='same' else p['en']; xc=SESS[ed][1]; t=th(p['edt'],xc)/1638
    s=(sigann or p['sig']*math.sqrt(1638))*ivmult
    K=p['K'] if dl is None else kdelta(p['entry'],t,s,cp,dl)
    ep=bs(p['entry'],K,t,s,cp); tp=p['entry']+m*(p['target']-p['entry'])
    ser=p['serR'] if rth else p['ser']; last=None
    for sd,cd,c in ser:
        if sd>ed: break
        last=c
        if (c>=tp) if cp>0 else (c<=tp):
            return (bs(c if exit_at_close else tp,K,th(cd,xc)/1638,s,cp)-ep)*100, True, ep
    return (max(cp*(last-K),0)-ep)*100, False, ep
print('== C. independent grid vs per_pick_grid.csv')
md=0;nd=0;tm=0
for p in picks:
    for c in CELLS:
        n,t,ep=ev(p,c); r=G[p['k']][c[0]]; dd=abs(n-float(r['net_modeled'])); md=max(md,dd); nd+=dd>0.05; tm+=(int(r['touched'])!=t)
print(' pick-cells',len(picks)*len(CELLS),'max abs net diff $%.2f'%md,'cells off >5c',nd,'touch mismatches',tm)
gr={(r['cell'],r['view']):r for r in csv.DictReader(open(P+'/grid_results.csv'))}
WK=['2026-11-30','2026-12-07','2026-12-14']
def table(label,**kw):
    print('--',label)
    out={}
    for view in('governed','all'):
        for c in CELLS:
            rows=[(p['wk'],ev(p,c,**({k:(v(p) if callable(v) else v) for k,v in kw.items()}))[0]) for p in picks if view=='all' or p['gov']]
            tot=sum(n for _,n in rows); pb=[sum(n for w,n in rows if w==wk) for wk in WK]
            pos=sum(n for _,n in rows if n>0); neg=sum(n for _,n in rows if n<0)
            out[(c[0],view)]=(len(rows),tot/len(rows),pb,pos/abs(neg) if neg else None)
    return out
base=table('as-shipped')
bad=0
for k,(n,e,pb,pf) in base.items():
    r=gr[k]
    if abs(e-float(r['expectancy_modeled']))>0.02 or any(abs(a-float(r['net_'+w]))>0.5 for a,w in zip(pb,WK)) or n!=int(r['n']): bad+=1; print(' DIFF',k,n,e,r['n'],r['expectancy_modeled'])
print(' grid_results rows checked',len(base),'diffs',bad)
def show(t,views=('governed','all')):
    for v in views:
        bl=t[('baseline',v)][1]
        print('  view',v,'baseline %.2f'%bl)
        for c in CELLS[1:]:
            n,e,pb,pf=t[(c[0],v)]
            print('   %-16s exp %8.2f  boards+ %d/3  beats_base %s  %s'%(c[0],e,sum(x>0 for x in pb),e>bl,' '.join('%.0f'%x for x in pb)))
show(base,('governed',))
# F sensitivities
r_=[p['sigd']/(p['sig']*math.sqrt(1638)) for p in picks]
print('== F. vol: daily close-to-close ann / intraday-hourly ann: median %.2f mean %.2f  p25 %.2f p75 %.2f'%(sorted(r_)[len(r_)//2],mean(r_),sorted(r_)[len(r_)//4],sorted(r_)[3*len(r_)//4]))
# entry-ask calibration on unscored-in-grid with asks
cal=[(um[p['k']]['entry_ask'],ev(p,CELLS[0])[2]) for p in picks if p['k'] in um and um[p['k']]['entry_ask']]
print(' unscored-in-grid with asks n=%d mean ask %.2f mean BS %.2f'%(len(cal),mean(a for a,_ in cal),mean(b for _,b in cal)))
# implied multiplier needed so BS(entry)=ask on those
def ivm(p,ask):
    lo,hi=.2,10
    for _ in range(60):
        mid=(lo+hi)/2
        if ev(p,CELLS[0],ivmult=mid)[2]<ask: lo=mid
        else: hi=mid
    return mid
ms=sorted(ivm(p,um[p['k']]['entry_ask']) for p in picks if p['k'] in um and um[p['k']]['entry_ask'])
print(' implied vol multiplier on those: median %.2f min %.2f max %.2f'%(ms[len(ms)//2],ms[0],ms[-1]))
show(table('RTH-only bars (no after-hours closes on early-close days)',rth=True),('governed',))
show(table('vol = daily close-to-close (incl. overnight)',sigann=lambda p:p['sigd']),('governed','all'))
for k_ in (1.3,1.5):
    show(table('vol x%.1f (entry and exit)'%k_,ivmult=k_),('governed','all'))
