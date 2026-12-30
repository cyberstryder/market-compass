import csv,sys,math,random
from statistics import mean,stdev,median
from collections import defaultdict
D=sys.argv[1]
def boot_days(byday,n=5000,seed=1):
    random.seed(seed); ks=list(byday); out=[]
    for _ in range(n):
        s=[byday[random.choice(ks)] for _ in ks]; out.append(sum(s)/len(s))
    out.sort(); return out[int(.025*n)],out[int(.975*n)]
print('===== A. QQQ noise-band breakout (task016_b), underlying move per trade, bps, signed in trade direction, held to close, no stop')
r=list(csv.DictReader(open(D+'/from-quill/task016_b_trades.csv')))
m=[float(x['move_bps']) for x in r]
print(' n',len(m),'mean %.2f bps  median %.2f  sd %.1f  t %.2f  win %.1f%%  sum %.0f bps'%(mean(m),median(m),stdev(m),mean(m)/(stdev(m)/math.sqrt(len(m))),100*sum(x>0 for x in m)/len(m),sum(m)))
by=defaultdict(list)
for x in r: by[x['date'][:4]].append(float(x['move_bps']))
print(' by year mean bps (n):',' '.join('%s %.1f(%d)'%(y,mean(v),len(v)) for y,v in sorted(by.items())))
print(' by side:',{s:(round(mean(float(x['move_bps']) for x in r if x['side']==s),2),sum(x['side']==s for x in r)) for s in ('1','-1')})
bm=defaultdict(list)
for x in r: bm[x['minute']].append(float(x['move_bps']))
print(' by entry minute (min after open): ',' '.join('%s:%.1f(%d)'%(k,mean(v),len(v)) for k,v in sorted(bm.items(),key=lambda z:int(z[0]))))
w=sorted(m); print(' worst 5',[round(x) for x in w[:5]],'best 5',[round(x) for x in w[-5:]],'| mean w/o best 5: %.2f'%mean(w[:-5]),'| mean w/o best 1%%: %.2f'%mean(w[:-9]))
# equity in bps, max drawdown, after 1.5 bps round-trip cost
c=1.5; eq=0; pk=0; dd=0
for x in r:
    eq+=float(x['move_bps'])-c; pk=max(pk,eq); dd=max(dd,pk-eq)
print(' after %.1f bps round trip: total %.0f bps over %s..%s, max drawdown %.0f bps, per year %.0f bps'%(c,eq,r[0]['date'],r[-1]['date'],dd,eq/8.8))
# what a capped-loss version looks like: stop at -X bps (assumes stop fills at level; optimistic - no path data)
print(' (no intraday path in the file, so a stop cannot be tested here)')
print('===== B. SPX multi-entry condors (task017): by entry time')
def load(f): return [x for x in csv.DictReader(open(D+'/from-quill/'+f)) if x['skip'] in ('0','','0.0') and x['pnl'] not in ('',None)]
for f in ('task017_no_stops.csv','task017_S0.05.csv','task017_S0.15.csv'):
    r=load(f); print(' --',f,'condors',len(r))
    for t in sorted({x['t'] for x in r},key=int):
        v=[x for x in r if x['t']==t]; byd={x['date']:float(x['pnl']) for x in v}
        lo,hi=boot_days(byd)
        yrs=defaultdict(float)
        for x in v: yrs[x['date'][:4]]+=float(x['pnl'])
        p=[float(x['pnl']) for x in v]; h=len(v)//2
        print('   entry %02d:%02d n %4d  mean $%7.2f  95%% [%7.2f, %7.2f]  win %2.0f%%  worst %7.0f  halves %7.2f %7.2f | by year %s | mean credit %.2f'%(int(t)//60,int(t)%60,len(v),mean(p),lo,hi,100*sum(z>0 for z in p)/len(p),min(p),mean(p[:h]),mean(p[h:]),' '.join('%s:%.0f'%(y,s) for y,s in sorted(yrs.items())),mean(float(x['credit']) for x in v)))
