import sys,csv,math,json,gzip
sys.argv=['v',sys.argv[1]]
src=open(__import__('os').path.join(__import__('os').path.dirname(__import__('os').path.abspath(__file__)),'2026-12-29-weeklies_verify.py')).read().split("print('== C. independent grid")[0]
import io,contextlib
with contextlib.redirect_stdout(io.StringIO()): exec(src)
# governed recorded on 3 boards
gs=[r for r in sin if G[(r['week'],r['ticker'],r['dir'])]['baseline']['governed']=='1']
print('governed scored in-pop n',len(gs),'rec net %.2f (%.2f/pick) modeled %.2f/pick'%(sum(float(r['arm_b_net']) for r in gs),mean(float(r['arm_b_net']) for r in gs),mean(float(G[(r['week'],r['ticker'],r['dir'])]['baseline']['net_modeled']) for r in gs)))
print('governed in grid',sum(p['gov'] for p in picks))
# Dec-21 preview: same-week delta cells, 46 scored picks
d21=[]
for r in pl:
    if r['week']!='2026-12-21': continue
    mon=datetime.fromisoformat(r['week']).replace(tzinfo=ET); ed=exps(date.fromisoformat(r['exp']))
    if ed>date(2026,12,28): print('skip',r['ticker'],r['exp']); continue
    p=dict(k=(r['week'],r['ticker'],r['dir']),wk=r['week'],dr=r['dir'],entry=float(r['entry']),target=float(r['target']),K=None,sig=float(r['sigma_hourly']),es=ed,en=ed,edt=mon.replace(hour=10,minute=30))
    ser=[]
    for b in b1[r['ticker']]:
        t=ts(b['t'])
        if t<mon.replace(hour=10) or t.date() not in SESS or t.date()>ed or t.minute or not 9<=t.hour<=15: continue
        if t+timedelta(hours=1)<=SESS[t.date()][1]: ser.append((t.date(),t+timedelta(hours=1),b['c']))
    p['ser']=p['serR']=sorted(ser,key=lambda x:x[1]); p['rec']=float(r['arm_b_net']); d21.append(p)
print('Dec-21 preview picks',len(d21),'recorded net %.2f'%sum(p['rec'] for p in d21))
three=[p for p in picks]
for iv in (1.0,1.3,1.5):
    print(' vol x%.1f  cell: Dec-21 net (44 scored, same-week) | 3-board all-view net | 4-board exp/pick'%iv)
    for c in CELLS[1:]:
        if c[2]!='same': continue
        n21=sum(ev(p,c,ivmult=iv)[0] for p in d21); t21=sum(ev(p,c,ivmult=iv)[1] for p in d21)
        n3=sum(ev(p,c,ivmult=iv)[0] for p in three)
        print('   %-16s %9.0f (touch %d/44) | %9.0f | %7.2f'%(c[0],n21,t21,n3,(n21+n3)/(len(d21)+len(three))))
