"""Weeklies picks expressed on the UNDERLYING (shares), 8 boards with hourly bars on the desk (Nov 2 -> Dec 21).
Rule: sell at the target when touched (recorded status), else hold to the recorded expiry's close. Signed bps of entry price."""
import sys, os, json, csv, gzip, importlib.util, math, random
from datetime import datetime, date
from zoneinfo import ZoneInfo
from statistics import mean
PK=sys.argv[1]; BARS=sys.argv[2]; sys.argv=['k',PK]
spec=importlib.util.spec_from_file_location('k',os.path.join(os.path.dirname(os.path.abspath(__file__)),'2026-12-29-task020_keep_cap_remove.py')); k=importlib.util.module_from_spec(spec); spec.loader.exec_module(k)
P=k.load(); NY=ZoneInfo('America/New_York'); bars=json.load(gzip.open(BARS))
meta={}
for p in json.load(open(PK+'/diversity/priced.json')):
    if p.get('contract'): meta[(p['week'],p['contract'])]=(p.get('entry_price'),p.get('target'),p['expiry'])
b21={(q['t'],q['dir']):q for q in json.load(open(PK+'/boards/board-2026-12-21.json'))['picks']}
for r in csv.DictReader(open(PK+'/hold-vs-touch/weeks/2026-12-21/per-pick.csv')):
    q=b21.get((r['ticker'],r['dir']),{}); meta[('2026-12-21',r['contract'])]=(q.get('entry'),q.get('target'),r['expiry'])
def close_on(tk,d):
    v=[x for x in bars.get(tk,[]) if datetime.fromisoformat(x['t'].replace('Z','+00:00')).astimezone(NY).date()==d and 9<=datetime.fromisoformat(x['t'].replace('Z','+00:00')).astimezone(NY).hour<16]
    return v[-1]['c'] if v else None
W8=[w for w in k.WEEKS if w>='2026-11-02']
for p in P:
    e,t,x=meta[(p['week'],p['contract'])]; p['ubps']=None
    if p['week'] not in W8 or not e or not t: continue
    sgn=1 if p['dir']=='CALL' else -1
    if p['status']=='WIN': p['ubps']=abs(t-e)/e*1e4
    elif p['status']=='LOSS':
        c=close_on(p['ticker'],min(date.fromisoformat(x),date(2026,12,29)))
        if c: p['ubps']=sgn*(c-e)/e*1e4
    p['tdist']=abs(t-e)/e*1e4
def rep(nm,sel):
    allv=[]; pb=[]
    for w in W8:
        s=[p for p in sel(k.universe(P,w,'touch','U2')) if p['ubps'] is not None]
        pb.append(mean(p['ubps'] for p in s) if s else 0); allv+=s
    v=[p['ubps'] for p in allv]; wn=[x for x in v if x>0]; ls=[x for x in v if x<=0]
    sd=(sum((x-mean(pb))**2 for x in pb)/(len(pb)-1))**.5
    print('%-26s n %3d  mean %6.1f bps/pick  win %2.0f%%  avg win %5.0f  avg loss %6.0f  worst %6.0f | per-board mean bps: %s | boards+ %d/8  t(boards) %.2f'%(nm,len(v),mean(v),100*len(wn)/len(v),mean(wn),mean(ls) if ls else 0,min(v),' '.join('%5.0f'%x for x in pb),sum(x>0 for x in pb),mean(pb)/(sd/math.sqrt(len(pb)))))
    return allv
g=rep('GOVERNED top-10',lambda u:k.walk(u,2,2000,10)); rep('TOP5',lambda u:k.walk(u,2,2000,5)); rep('top-10 no caps',lambda u:k.walk(u,None,None,10)); b=rep('BOARD',lambda u:u)
print('mean target distance: governed %.0f bps, board %.0f bps'%(mean(p['tdist'] for p in g),mean(p['tdist'] for p in b)))
random.seed(5); tots=[]
for _ in range(20000):
    s=0
    for w in W8:
        u=[p for p in k.universe(P,w,'touch','U2') if p['ubps'] is not None]; s+=mean(p['ubps'] for p in random.sample(u,10))
    tots.append(s/len(W8))
gm=mean(mean(p['ubps'] for p in k.walk(k.universe(P,w,'touch','U2'),2,2000,10) if p['ubps'] is not None) for w in W8)
print('governed per-board mean %.1f bps vs random-10 mean %.1f bps; beats %.1f%% of draws'%(gm,mean(tots),100*sum(t<gm for t in tots)/20000))
for d in ('CALL','PUT'):
    v=[p['ubps'] for p in g if p['dir']==d]; print(' governed',d,len(v),'mean %.1f bps'%mean(v))
print('===== robustness: recompute from hourly bars (independent of the recorded status)')
from datetime import timedelta
def path(tk,wk,exp):
    mon=date.fromisoformat(wk); out=[]
    for x in bars.get(tk,[]):
        t=datetime.fromisoformat(x['t'].replace('Z','+00:00')).astimezone(NY)
        if t.date()<mon or t.date()>min(date.fromisoformat(exp),date(2026,12,29)) or not (9<=t.hour<16) or t.weekday()>4: continue
        out.append((t,x['o'],x['h'],x['l'],x['c']))
    return sorted(out)
def sim(p,entry_mode,mirror=False,mult=1.0):
    e,t,x=meta[(p['week'],p['contract'])]; pa=path(p['ticker'],p['week'],x)
    if not pa or not e or not t: return None
    mon=date.fromisoformat(p['week'])
    if entry_mode=='rec':   # recorded entry price, path from the Monday 11:00 ET bar on (first full bar after 10:30)
        ent=e; pa2=[b for b in pa if b[0]>=datetime(mon.year,mon.month,mon.day,11,tzinfo=NY)]
    else:                   # enter at the OPEN of the Monday 11:00 ET bar
        pa2=[b for b in pa if b[0]>=datetime(mon.year,mon.month,mon.day,11,tzinfo=NY)]
        if not pa2: return None
        ent=pa2[0][1]
    if not pa2: return None
    dist=abs(t-e)*mult; sgn=(1 if p['dir']=='CALL' else -1)*(-1 if mirror else 1); tgt=ent+sgn*dist
    for b in pa2:
        if (b[2]>=tgt) if sgn>0 else (b[3]<=tgt): return dist/ent*1e4, True
    return sgn*(pa2[-1][4]-ent)/ent*1e4, False
def table(nm,sel):
    for mode in ('rec','open11'):
        for mirror in (False,True):
            for mult in (1.0,):
                pb=[];v=[];tch=0
                for w in W8:
                    r=[sim(p,mode,mirror,mult) for p in sel(k.universe(P,w,'touch','U2'))]; r=[x for x in r if x]
                    pb.append(mean(x[0] for x in r)); v+=[x[0] for x in r]; tch+=sum(x[1] for x in r)
                ls=[x for x in v if x<=0]
                print('  %-16s entry=%-6s %-6s n %3d touch %3.0f%%  mean %6.1f bps  avg loss %6.0f worst %6.0f | %s'%(nm,mode,'MIRROR' if mirror else 'pick',len(v),100*tch/len(v),mean(v),mean(ls) if ls else 0,min(v),' '.join('%5.0f'%x for x in pb)))
table('GOVERNED top-10',lambda u:k.walk(u,2,2000,10)); table('TOP5',lambda u:k.walk(u,2,2000,5)); table('BOARD',lambda u:u)
# is the recorded entry price inside the Monday 10:00 ET hourly bar's range?
ins=tot=0; gap=[]
for w in W8:
    for p in k.universe(P,w,'touch','U2'):
        e,t,x=meta[(p['week'],p['contract'])]; pa=path(p['ticker'],w,x); mon=date.fromisoformat(w)
        b=[z for z in pa if z[0]==datetime(mon.year,mon.month,mon.day,10,tzinfo=NY)]
        if b and e:
            tot+=1; ins+=b[0][3]<=e<=b[0][2]
            b11=[z for z in pa if z[0]==datetime(mon.year,mon.month,mon.day,11,tzinfo=NY)]
            if b11: gap.append((1 if p['dir']=='CALL' else -1)*(b11[0][1]-e)/e*1e4)
print('recorded entry price inside the Monday 10:00-11:00 ET bar range: %d of %d | mean move from recorded entry to the 11:00 open, in the pick direction: %.1f bps'%(ins,tot,mean(gap)))
print('===== rank decay (entry = Monday 11:00 ET open, TP at target else hold to expiry close, 3 bps round-trip cost)')
for lo,hi in ((0,5),(5,10),(10,20),(20,30),(30,45),(45,70)):
    v=[];t=0;pb=[]
    for w in W8:
        u=k.universe(P,w,'touch','U2')[lo:hi]; r=[sim(p,'open11') for p in u]; r=[x for x in r if x]
        v+=[x[0]-3 for x in r]; t+=sum(x[1] for x in r); pb.append(mean(x[0]-3 for x in r) if r else 0)
    m=[];
    for w in W8:
        r=[sim(p,'open11',True) for p in k.universe(P,w,'touch','U2')[lo:hi]]; m+=[x[0]-3 for x in r if x]
    print('  board rank %2d-%2d  n %3d  touch %3.0f%%  mean %6.1f bps  mirror %6.1f bps | boards+ %d/8 | %s'%(lo+1,hi,len(v),100*t/len(v),mean(v),mean(m),sum(x>0 for x in pb),' '.join('%5.0f'%x for x in pb)))
print('===== dollars: $10,000 per board in SHARES, equal weight, governed top-10, entry Monday 11:00 ET open, 3 bps cost')
for nm,sel,n in (('governed top-10',lambda u:k.walk(u,2,2000,10),10),('top-5',lambda u:k.walk(u,2,2000,5),5)):
    pb=[]
    for w in W8:
        r=[sim(p,'open11') for p in sel(k.universe(P,w,'touch','U2'))]; r=[x for x in r if x]
        pb.append(sum((x[0]-3)/1e4*(10000/n) for x in r))
    print('  %-16s total $%.0f over 8 boards | per board: %s | worst board $%.0f'%(nm,sum(pb),' '.join('%4.0f'%x for x in pb),min(pb)))
# holding time for governed picks: sessions until touch
import collections
c=collections.Counter()
for w in W8:
    for p in k.walk(k.universe(P,w,'touch','U2'),2,2000,10):
        e,t,x=meta[(p['week'],p['contract'])]; pa=path(p['ticker'],w,x); mon=date.fromisoformat(w)
        pa2=[b for b in pa if b[0]>=datetime(mon.year,mon.month,mon.day,11,tzinfo=NY)]
        if not pa2: continue
        ent=pa2[0][1]; sgn=1 if p['dir']=='CALL' else -1; tgt=ent+sgn*abs(t-e); d='none'
        for b in pa2:
            if (b[2]>=tgt) if sgn>0 else (b[3]<=tgt): d=(b[0].date()-mon).days; break
        c[d]+=1
print('governed picks, day of touch (0=Mon):',dict(sorted(c.items(),key=lambda z:str(z[0]))))
print('governed tickers by frequency:',collections.Counter(p['ticker'] for w in W8 for p in k.walk(k.universe(P,w,'touch','U2'),2,2000,10)).most_common(14))
