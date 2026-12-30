"""Replicate Stock Sweeps (compass/stock_sweeps.py machine, main 48bba01) on the 15-min bars on the desk:
62 Weeklies-universe tickers, 2026-11-30 -> 2026-12-28. 100-share unit, the script's own accounting."""
import sys, gzip, json, math
from datetime import datetime
from zoneinfo import ZoneInfo
from statistics import mean
src=open(sys.argv[1]).read(); a=src.index("COMM = 0.65"); b=src.index("# Live 15-minute aggregation"); b=src.rfind("# ----",0,b)
ns={}; exec(src[a:b],ns)
NY=ZoneInfo('America/New_York'); bars=json.load(gzip.open(sys.argv[2]))
BOOK=ns['BOOK']; rows=[]
for sym,bl in bars.items():
    seq=[]
    for x in bl:
        t=datetime.fromisoformat(x['t'].replace('Z','+00:00')).astimezone(NY); m=t.hour*60+t.minute
        if 570<=m<960 and t.weekday()<5: seq.append(dict(date=t.date().isoformat(),minute=m,o=x['o'],h=x['h'],l=x['l'],c=x['c'],v=x['v']))
    seq.sort(key=lambda z:(z['date'],z['minute']))
    tr,ev=ns['run_bars'](seq,BOOK.get(sym,0.5))
    for t in tr: rows.append(dict(sym=sym,book=sym in BOOK,date=t['entry_date'],side=t['side'],net=t['net'],px=t['entry_px'],reason=t['reason'],bps=t['net']/(100*t['entry_px'])*1e4,tp1=t['tp1_done']))
def pf(v):
    g=sum(x for x in v if x>0); l=-sum(x for x in v if x<0); return g/l if l else float('inf')
def line(nm,x):
    if not x: return
    n=[r['net'] for r in x]; b=[r['bps'] for r in x]
    days={}
    for r in x: days[r['date']]=days.get(r['date'],0)+r['bps']
    dv=list(days.values()); sd=(sum((d-mean(dv))**2 for d in dv)/(len(dv)-1))**.5 if len(dv)>1 else 0
    print('%-28s n %4d  net $%8.0f  PF$ %.2f | mean %6.2f bps  PF(bps) %.2f  win %2.0f%%  after 3bps cost %6.2f bps | day-clustered t %.2f (%d days)'%(nm,len(x),sum(n),pf(n),mean(b),pf(b),100*sum(v>0 for v in n)/len(n),mean(b)-3,(mean(dv)/(sd/math.sqrt(len(dv))) if sd else 0),len(dv)))
print('sessions',len({r['date'] for r in rows}),'tickers',len(bars))
line('ALL 62 tickers',rows); line('BOOK names (13 of 23)',[r for r in rows if r['book']]); line('NON-book names (49)',[r for r in rows if not r['book']])
line('  book, long',[r for r in rows if r['book'] and r['side']>0]); line('  book, short',[r for r in rows if r['book'] and r['side']<0])
line('  non-book, long',[r for r in rows if not r['book'] and r['side']>0]); line('  non-book, short',[r for r in rows if not r['book'] and r['side']<0])
print('-- book names individually (net $ on 100 shares | mean bps | n):')
for s in sorted({r['sym'] for r in rows if r['book']},key=lambda s:-sum(r['net'] for r in rows if r['sym']==s)):
    x=[r for r in rows if r['sym']==s]; print('   %-5s $%8.0f  %6.1f bps  n %3d  px ~%.0f'%(s,sum(r['net'] for r in x),mean(r['bps'] for r in x),len(x),mean(r['px'] for r in x)))
bk=[r for r in rows if r['book']]; tot=sum(r['net'] for r in bk)
print('   BKNG share of book $ net: %.0f%% ; book net ex-BKNG $%.0f'%(100*sum(r['net'] for r in bk if r['sym']=='BKNG')/tot if tot else 0, sum(r['net'] for r in bk if r['sym']!='BKNG')))
print('-- non-book names, top/bottom by mean bps (n>=10):')
nb={}
for r in rows:
    if not r['book']: nb.setdefault(r['sym'],[]).append(r)
o=sorted(((mean(x['bps'] for x in v),s,len(v)) for s,v in nb.items() if len(v)>=10),reverse=True)
print('   positive names %d of %d'%(sum(1 for m,_,_ in o if m>0),len(o)),'| best',[(s,round(m,1),n) for m,s,n in o[:6]],'| worst',[(s,round(m,1),n) for m,s,n in o[-6:]])
print('-- by exit reason (all):',{k:(sum(1 for r in rows if r['reason']==k),round(mean(r['bps'] for r in rows if r['reason']==k),1)) for k in {r['reason'] for r in rows}})
print('-- by week (all, mean bps, n):',{w:(round(mean(r['bps'] for r in rows if r['date']>=w and r['date']<w2),1),sum(1 for r in rows if w<=r['date']<w2)) for w,w2 in (('2026-11-30','2026-12-07'),('2026-12-07','2026-12-14'),('2026-12-14','2026-12-21'),('2026-12-21','2026-12-29'))})

