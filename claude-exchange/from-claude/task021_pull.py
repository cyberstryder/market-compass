#!/usr/bin/env python3
"""Task 021 data pull, FROZEN 2026-12-29. OPRA.PILLAR cbbo-1m for every recorded Weeklies contract on the ten completed boards.
  Quote only (default, buys nothing):  python3 task021_pull.py --package ../from-quill/weeklies-keep-cap-remove-2026-12-29 --out task021_quotes
  Buy (Josh approved the $0.1723 quote on 2026-12-29; cap $1.00):  add --approve-usd 1.00
Needs DATABENTO_API_KEY in the environment, databento and pandas. Writes one quotes_<monday>.csv.gz per board:
  contract (as recorded, unpadded), ts_utc (ISO, minute END, UTC), bid, ask   -- last quote of each minute.
Contracts: diversity/priced.json (nine boards) + hold-vs-touch/weeks/2026-12-21/per-pick.csv. Window per board:
Monday 10:25 ET -> the latest recorded expiry on that board, 16:01 ET. One request per board (<= 67 symbols).
The .csv.gz files are licensed market data: keep them local, do NOT push them to the desk (the repo is public)."""
import argparse, csv, gzip, json, os, pathlib, re, time
WEEKS = ['2026-10-19', '2026-10-26', '2026-11-02', '2026-11-09', '2026-11-16', '2026-11-23', '2026-11-30', '2026-12-07', '2026-12-14', '2026-12-21']
def osi(c):
    m = re.fullmatch(r'([A-Z.]+)(\d{6})([CP])(\d{8})', c); assert m, c
    return f'{m.group(1):<6}{m.group(2)}{m.group(3)}{m.group(4)}'
def contracts(pk):
    out = {w: {} for w in WEEKS}
    for p in json.load(open(pk / 'diversity' / 'priced.json')):
        if p.get('contract'): out[p['week']][p['contract']] = p['expiry']
    for r in csv.DictReader(open(pk / 'hold-vs-touch' / 'weeks' / '2026-12-21' / 'per-pick.csv')):
        out['2026-12-21'][r['contract']] = r['expiry']
    return out
def main():
    a = argparse.ArgumentParser(); a.add_argument('--package', required=True); a.add_argument('--out', default='task021_quotes'); a.add_argument('--approve-usd', type=float); a = a.parse_args()
    import databento as db, pandas as pd
    c = db.Historical(os.environ['DATABENTO_API_KEY']); out = pathlib.Path(a.out); out.mkdir(exist_ok=True); C = contracts(pathlib.Path(a.package))
    def args(w):
        return dict(dataset='OPRA.PILLAR', schema='cbbo-1m', stype_in='raw_symbol', symbols=[osi(x) for x in C[w]],
                    start=pd.Timestamp(w + ' 10:25', tz='America/New_York'), end=pd.Timestamp(max(C[w].values()) + ' 16:01', tz='America/New_York'))
    def call(f, **k):
        for i in range(6):
            try: return f(**k)
            except Exception as e:
                if i == 5 or getattr(e, 'http_status', 500) in (400, 401, 403, 422): raise
                time.sleep(2 ** i)
    Q = {w: call(c.metadata.get_cost, **args(w)) for w in WEEKS}; full = sum(Q.values())
    (out / 'quotes.json').write_text(json.dumps(Q, indent=1))
    print('contracts', sum(len(v) for v in C.values()), 'quote per board', {w: round(q, 4) for w, q in Q.items()}, f'full quote ${full:.4f}')
    if a.approve_usd is None: return print('QUOTE ONLY. Nothing bought.')
    if full > a.approve_usd: return print(f'Full quote exceeds the approved ${a.approve_usd:.2f}. Nothing bought.')
    for w in WEEKS:
        f = out / f'quotes_{w}.csv.gz'
        if f.exists(): continue
        df = call(c.timeseries.get_range, **args(w)).to_df().reset_index()
        back = {osi(x): x for x in C[w]}
        df['ts'] = pd.DatetimeIndex(pd.to_datetime(df['ts_recv'], utc=True)).ceil('min')
        df = df.sort_values('ts_recv').drop_duplicates(['symbol', 'ts'], keep='last')
        tmp = out / f'quotes_{w}.tmp'
        with gzip.open(tmp, 'wt', newline='') as g:
            wr = csv.writer(g); wr.writerow(['contract', 'ts_utc', 'bid', 'ask'])
            for s, t, b, k in zip(df['symbol'], df['ts'], df['bid_px_00'], df['ask_px_00']):
                wr.writerow([back.get(s, s.replace(' ', '')), t.strftime('%Y-%m-%dT%H:%M:%SZ'), '' if pd.isna(b) else f'{b:.2f}', '' if pd.isna(k) else f'{k:.2f}'])
        tmp.rename(f); print(w, 'rows', len(df), 'contracts with quotes', df['symbol'].nunique(), 'of', len(C[w]), flush=True)
if __name__ == '__main__': main()
