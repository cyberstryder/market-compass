#!/usr/bin/env python3
"""Task 017 data pull, FROZEN 2026-12-26. SPXW same-day chains, Databento OPRA.PILLAR cbbo-1m, 10:00-16:00 ET.
  Quote only (default, buys nothing):  python3 task017_pull.py --spx SPX_daily.csv --vix VIX_History.csv --out chains
  Buy, only after Josh approves a cap: add --approve-usd 25
Key comes from the DATABENTO_API_KEY environment variable. Writes one parquet per session; finished sessions are skipped on a re-run.
Strikes: multiples of 5 within prior SPX close x (1 +/- 3.5 x prior VIX/100/sqrt(252)) +/- 60 points."""
import argparse,json,math,os,time,pathlib,pandas as pd,exchange_calendars as xc
START,END='2022-06-01','2026-12-23';NY='America/New_York'
def series(path):
    v=pd.read_csv(path);v.columns=[c.strip().upper() for c in v.columns];col='CLOSE' if 'CLOSE' in v else v.columns[1]
    return pd.Series(v[col].astype(float).values,pd.to_datetime(v[v.columns[0]]).dt.strftime('%Y-%m-%d')).sort_index()
def sessions():
    c=xc.get_calendar('XNYS');e=set(c.early_closes.strftime('%Y-%m-%d'))
    return [d for d in c.sessions_in_range(START,END).strftime('%Y-%m-%d') if d not in e]
def symbols(day,spx,vix):
    p,v=spx[spx.index<day].iloc[-1],vix[vix.index<day].iloc[-1];r=3.5*p*v/100/252**.5+60
    ks=range(5*math.ceil((p-r)/5),5*math.floor((p+r)/5)+1,5);y=day[2:4]+day[5:7]+day[8:]
    return [f'SPXW  {y}{t}{k*1000:08d}' for k in ks for t in 'CP']
def shape(df):
    """Raw frame -> minute, right, strike, bid, ask. minute = whole ET minutes since midnight, stamped UP to the minute end.
    2023-03-28 to 2025-02-20 carries event time in ts_recv (known Databento issue); rounding up puts both forms on the same clock."""
    df=df.reset_index();t=pd.DatetimeIndex(pd.to_datetime(df['ts_recv'],utc=True)).ceil('min').tz_convert(NY)
    o=pd.DataFrame(dict(minute=t.hour*60+t.minute,right=df['symbol'].str[12],strike=df['symbol'].str[13:].astype(int)/1000,bid=df['bid_px_00'].values,ask=df['ask_px_00'].values,ts=df['ts_recv'].values))
    return o.sort_values('ts').drop_duplicates(['minute','right','strike'],keep='last').drop(columns='ts').astype({'minute':'int16'})
def main():
    a=argparse.ArgumentParser();a.add_argument('--spx',required=True);a.add_argument('--vix',required=True);a.add_argument('--out',default='chains');a.add_argument('--approve-usd',type=float);a.add_argument('--max-sessions',type=int,help='pull at most this many now (first check)');a=a.parse_args()
    import databento as db
    c=db.Historical(os.environ['DATABENTO_API_KEY']);out=pathlib.Path(a.out);out.mkdir(exist_ok=True);spx,vix=series(a.spx),series(a.vix)
    qf=out/'quotes.json';Q=json.loads(qf.read_text()) if qf.exists() else {}
    def args(d):return dict(dataset='OPRA.PILLAR',schema='cbbo-1m',stype_in='raw_symbol',symbols=symbols(d,spx,vix),start=pd.Timestamp(d+' 09:59',tz=NY),end=pd.Timestamp(d+' 16:01',tz=NY))
    def retry(f,**k):
        for i in range(6):
            try:return f(**k)
            except Exception as e:
                if i==5 or getattr(e,'http_status',500) in(400,401,403,422):raise
                time.sleep(2**i)
    S=sessions()
    assert spx.index[-1]>=END and vix.index[-1]>=S[-2],'SPX or VIX file ends too early'
    for i,d in enumerate(S):
        if d not in Q:
            Q[d]=retry(c.metadata.get_cost,**args(d))
            if i%25==0:qf.write_text(json.dumps(Q))
    qf.write_text(json.dumps(Q));todo=[d for d in S if not (out/f'{d}.parquet').exists()];full,left=sum(Q[d] for d in S),sum(Q[d] for d in todo)
    print(f'{len(S)} sessions, full quote ${full:.2f}; not yet pulled {len(todo)}, ${left:.2f}')
    if a.approve_usd is None:return print('QUOTE ONLY. Nothing bought.')
    if full>a.approve_usd:return print(f'Full quote exceeds the approved ${a.approve_usd:.2f}. Nothing bought.')
    for d in todo[:a.max_sessions]:
        x=retry(c.timeseries.get_range,**args(d)).to_df();x=shape(x) if len(x) else pd.DataFrame(columns='minute right strike bid ask'.split())
        t=out/f'{d}.tmp';x.to_parquet(t,index=False);t.rename(out/f'{d}.parquet');print(d,len(x),flush=True)
if __name__=='__main__':main()
