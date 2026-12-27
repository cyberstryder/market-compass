"""Shared loaders for Task 016. Bars parquet: ts (UTC), open, high, low, close, volume. VIX csv: DATE,OPEN,HIGH,LOW,CLOSE."""
import numpy as np,pandas as pd
def bars(path,start=None,end=None):
    d=pd.read_parquet(path);ts=pd.DatetimeIndex(pd.to_datetime(d['ts'],utc=True)).tz_convert('America/New_York')
    d['d']=ts.strftime('%Y-%m-%d');d['m']=ts.hour*60+ts.minute-570
    d=d[(d.m>=0)&(d.m<390)]
    if start:d=d[d.d>=start]
    if end:d=d[d.d<=end]
    P=lambda c:d.pivot_table(index='d',columns='m',values=c,aggfunc='last').reindex(columns=range(390))
    o,c=P('open'),P('close');ok=c.notna().sum(axis=1)>=385   # full sessions only
    c=c.ffill(axis=1);pc=c[389].shift(1);o=o.fillna(c.shift(1,axis=1))
    return o[ok],c[ok],pc[ok]
def vix_prior(path,index):
    v=pd.read_csv(path);v.columns=[x.strip().upper() for x in v.columns]
    s=pd.Series(v.CLOSE.astype(float).values,pd.to_datetime(v.DATE).dt.strftime('%Y-%m-%d')).sort_index()
    p=np.searchsorted(s.index.values,np.asarray(index,dtype=object))-1   # last close strictly before the session
    return pd.Series([s.iloc[i] if i>=0 else np.nan for i in p],index)
