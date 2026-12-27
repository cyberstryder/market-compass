#!/usr/bin/env python3
"""Task 018 data pull, FROZEN 2026-12-26. Ten stocks, same-day expirations, OPRA.PILLAR cbbo-1m, 10:00-16:00 ET. Needs task017_pull.py beside it.
  Quote only (default, buys nothing):  python3 task018_pull.py --closes closes.csv --earnings earnings.csv --out stock_chains
  Buy, only after Josh approves a cap: add --approve-usd N
closes.csv: DATE,SYMBOL,CLOSE, official daily closes, NOT split-adjusted, from 2022-04-01. earnings.csv: SYMBOL,DATE of every quarterly report.
Sessions: the last trading day of each week from 2022-06-01, plus Mondays and Wednesdays from 2026-01-26, full sessions only.
Skipped: a session on which the company reports, or whose previous session was a report day.
Strikes: every 0.5 under $300, else every 1 and 2.5, within prior close +/- max(6%, 5 x typical daily move). Unlisted ones cost nothing.
Deviation 1 (2026-12-26, before any purchase): Databento allows 2,000 symbols a request, so longer lists are sent in parts of at most 1,900.
Quotes are summed and frames joined. The strikes asked for and every rule are unchanged."""
import argparse,json,os,time,pathlib,numpy as np,pandas as pd,exchange_calendars as xc
from task017_pull import shape,NY
MAXSYM=1900
NAMES=['TSLA','NVDA','AAPL','AMZN','META','MSFT','GOOGL','AVGO','AMD','MU'];START,END,MW='2022-06-01','2026-12-23','2026-01-26'
def calendar():
    """[(session, weekly?)], and previous-session lookup."""
    c=xc.get_calendar('XNYS');A=c.sessions_in_range('2022-04-01','2026-12-31');early=set(c.early_closes.strftime('%Y-%m-%d'));last=set(pd.Series(A,A).groupby(A.strftime('%G-%V')).max().dt.strftime('%Y-%m-%d'))
    s=list(A.strftime('%Y-%m-%d'));prev=dict(zip(s[1:],s[:-1]))
    return [(d,d in last) for d,t in zip(s,A) if START<=d<=END and d not in early and (d in last or (d>=MW and t.weekday() in(0,2)))],prev
def load_closes(p):
    x=pd.read_csv(p);x.columns=[c.strip().upper() for c in x.columns];x['DATE']=pd.to_datetime(x.DATE).dt.strftime('%Y-%m-%d');return x.pivot(index='DATE',columns='SYMBOL',values='CLOSE').sort_index()
def load_earnings(p):
    x=pd.read_csv(p);x.columns=[c.strip().upper() for c in x.columns];x['DATE']=pd.to_datetime(x.DATE).dt.strftime('%Y-%m-%d');E={n:set(x[x.SYMBOL==n].DATE) for n in NAMES}
    bad=[n for n in NAMES if sum('2022-06-01'<=d<=END for d in E[n])<17];assert not bad,f'earnings.csv is missing reports for {bad} (about 18 each expected)'
    return E
def plan(E):
    D,prev=calendar();return [(n,d,w) for d,w in D for n in NAMES if d not in E[n] and prev[d] not in E[n]]
def symbols(n,d,C):
    h=C[n][C.index<d].dropna().iloc[-21:];p=h.iloc[-1];r=p*max(.06,5*1.48*np.log(h).diff().abs().median())
    st=[.5] if p<300 else [1.,2.5];K=sorted({round(k*s,2) for s in st for k in range(int((p-r)/s)+1,int((p+r)/s)+1)});y=d[2:4]+d[5:7]+d[8:]
    return [f'{n:<6}{y}{t}{round(k*1000):08d}' for k in K for t in 'CP']
def main():
    a=argparse.ArgumentParser();a.add_argument('--closes',required=True);a.add_argument('--earnings',required=True);a.add_argument('--out',default='stock_chains');a.add_argument('--approve-usd',type=float);a.add_argument('--max-files',type=int);a=a.parse_args()
    import databento as db
    c=db.Historical(os.environ['DATABENTO_API_KEY']);out=pathlib.Path(a.out);out.mkdir(exist_ok=True);C=load_closes(a.closes);P=plan(load_earnings(a.earnings));assert C.index[-1]>=END
    qf=out/'quotes.json';Q=json.loads(qf.read_text()) if qf.exists() else {}
    def args(n,d):return dict(dataset='OPRA.PILLAR',schema='cbbo-1m',stype_in='raw_symbol',symbols=symbols(n,d,C),start=pd.Timestamp(d+' 09:59',tz=NY),end=pd.Timestamp(d+' 16:01',tz=NY))
    def call(f,**k):
        for i in range(6):
            try:return f(**k)
            except Exception as e:
                s=getattr(e,'http_status',500)
                if s==422 and 'resolve' in str(e).lower():return None      # no contract listed that day
                if i==5 or s in(400,401,403,422):raise
                time.sleep(2**i)
    def parts(n,d):
        k=args(n,d);S=k['symbols'];return [dict(k,symbols=S[i:i+MAXSYM]) for i in range(0,len(S),MAXSYM)]
    for i,(n,d,w) in enumerate(P):
        k=f'{n}_{d}'
        if k not in Q:Q[k]=sum(call(c.metadata.get_cost,**x) or 0. for x in parts(n,d))
        if i%50==0:qf.write_text(json.dumps(Q))
    qf.write_text(json.dumps(Q));f=lambda n,d:out/f'{n}_{d}.parquet';todo=[(n,d) for n,d,w in P if Q[f'{n}_{d}']>0 and not f(n,d).exists()];full=sum(Q[f'{n}_{d}'] for n,d,w in P)
    print(f"{len(P)} name-days planned, {sum(Q[f'{n}_{d}']==0 for n,d,w in P)} with nothing listed, full quote ${full:.2f}, still to pull {len(todo)} for ${sum(Q[f'{n}_{d}'] for n,d in todo):.2f}")
    print('  weekly expiries with nothing listed:',[f'{n}_{d}' for n,d,w in P if w and Q[f'{n}_{d}']==0])
    if a.approve_usd is None:return print('QUOTE ONLY. Nothing bought.')
    if full>a.approve_usd:return print(f'Full quote exceeds the approved ${a.approve_usd:.2f}. Nothing bought.')
    for n,d in todo[:a.max_files]:
        r=[call(c.timeseries.get_range,**x) for x in parts(n,d)];r=[x.to_df() for x in r if x is not None];r=[x for x in r if len(x)];x=shape(pd.concat(r)) if r else pd.DataFrame(columns='minute right strike bid ask'.split())
        t=out/f'{n}_{d}.tmp';x.to_parquet(t,index=False);t.rename(f(n,d));print(n,d,len(x),flush=True)
if __name__=='__main__':main()
