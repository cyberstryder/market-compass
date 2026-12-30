#!/usr/bin/env python3
"""Task 024 scorer, FROZEN 2026-12-29. Morning fade: do the stocks that moved most by 11:00 ET give it back by the close?
Usage: python3 task024_score.py <bars_1m dir> --out task024        (pandas, numpy, pyarrow; no network)
Input: one parquet per symbol as written by from-claude/2026-10-29-ice-stock-sweep/pull_stock_bars.py (1-minute bars: ts UTC, open, high, low, close, ...).

PRICES (ET, per symbol-session)   OPEN  = open of the first bar in 09:30-09:35.     REF = close of the last bar in 10:30-10:59 (the 11:00 price).
        ENTRY = open of the first bar in 11:00-11:05.     EXIT = close of the last bar in 15:45-15:54.     PRIOR = EXIT of the previous session in the file.
        A session missing any of these is skipped for that symbol (counted). So early-close sessions drop out.
SIGNAL  morning move M = REF / OPEN - 1.   OUTCOME  rest-of-day return R = EXIT / ENTRY - 1.   Entry is one bar after the signal: no look-ahead.
FILTERS ENTRY >= $5.  News proxy: a symbol-session whose overnight gap |OPEN / PRIOR - 1| >= 3% is a GAP DAY and is left out of the primary rules
        (scored separately). A session needs >= 40 eligible symbols.
R1 (PRIMARY)  Each session rank eligible symbols on M. Buy the weakest fifth, short the strongest fifth, equal weight, 11:00 -> 15:55, no stop.
        Daily result = mean R of the longs - mean R of the shorts, minus 6 bps (3 bps round trip on each side).
R2 (context)  Fade every eligible symbol with |M| >= 2% (also 1%, 3%): R signed against M, minus 3 bps. Per trade and per day.
SEEN DATA  2026-11-02 onward is the window the idea was found in (Claude, 2026-12-29, 62 symbols). It is reported but NEVER counts toward the verdict.
VERDICT (R1, sessions before 2026-11-02 only; all must hold)
        L0 at least 250 sessions.   L1 95% lower bound of the mean daily result > 0 (10,000 bootstrap resamples of days, seed 24).
        L2 first half and second half of the sessions both > 0.   L3 mean > 0 with the best 5% of days removed.
        L4 long leg and short leg each > 0 against the same-day eligible universe, before costs.
        PASS earns a proposal to Josh for a forward paper test. FAIL closes the idea on this data: no new entry time, cutoff, hold or stop.
ALSO PRINTED, context only: R by morning fifth; by calendar year; gap days alone; entry-time sensitivity is deliberately NOT computed."""
import argparse, pathlib, numpy as np, pandas as pd
SEEN = '2026-11-02'; NY = 'America/New_York'
def one(path):
    d = pd.read_parquet(path, columns=['ts', 'open', 'close']); t = pd.DatetimeIndex(pd.to_datetime(d['ts'], utc=True)).tz_convert(NY)
    d = d.assign(date=t.strftime('%Y-%m-%d'), m=t.hour * 60 + t.minute, wd=t.weekday); d = d[(d.m >= 570) & (d.m < 960) & (d.wd < 5)].sort_values(['date', 'm'])
    def pick(lo, hi, col, how):
        x = d[(d.m >= lo) & (d.m <= hi)].groupby('date')[col]; return x.first() if how == 'first' else x.last()
    o = pd.DataFrame(dict(open=pick(570, 575, 'open', 'first'), ref=pick(630, 659, 'close', 'last'), entry=pick(660, 665, 'open', 'first'), exit=pick(945, 954, 'close', 'last')))
    allday = pd.Index(sorted(d['date'].unique())); o = o.reindex(allday); o['prior'] = o['exit'].shift(1); o['sym'] = path.stem
    return o.reset_index(names='date')
def boot(v, n=10000, seed=24):
    r = np.random.default_rng(seed); m = r.choice(v, (n, len(v))).mean(axis=1); return np.percentile(m, 2.5), np.percentile(m, 97.5)
def r1(P):
    rows = []
    for date, g in P.groupby('date'):
        if len(g) < 40: continue
        g = g.sort_values('M'); n = len(g) // 5; u = g['R'].mean(); lo, hi = g['R'].iloc[:n].mean(), g['R'].iloc[-n:].mean()
        rows.append(dict(date=date, n=len(g), res=(lo - hi) * 1e4 - 6, long_leg=(lo - u) * 1e4, short_leg=(u - hi) * 1e4))
    return pd.DataFrame(rows)
def show(tag, D):
    if len(D) < 5: print(f'  {tag}: {len(D)} sessions'); return
    v = D['res'].values; lo, hi = boot(v); h = len(v) // 2; k = max(1, int(round(.05 * len(v)))); s = np.sort(v)
    print(f"  {tag}: sessions {len(v)} | mean {v.mean():.1f} bps/day after costs, 95% [{lo:.1f}, {hi:.1f}] | positive {100 * (v > 0).mean():.0f}% | halves {v[:h].mean():.1f} {v[h:].mean():.1f} | without best 5% {s[:-k].mean():.1f} | long leg {D['long_leg'].mean():.1f} short leg {D['short_leg'].mean():.1f} | worst day {v.min():.0f} best {v.max():.0f}")
    return dict(L0_sessions_ge_250=len(v) >= 250, L1_lower_bound_gt_0=lo > 0, L2_both_halves_gt_0=v[:h].mean() > 0 and v[h:].mean() > 0, L3_without_best_5pct_gt_0=s[:-k].mean() > 0, L4_both_legs_gt_0=D['long_leg'].mean() > 0 and D['short_leg'].mean() > 0)
def main():
    a = argparse.ArgumentParser(); a.add_argument('bars'); a.add_argument('--out', default='task024'); a = a.parse_args()
    files = sorted(pathlib.Path(a.bars).glob('*.parquet')); A = pd.concat([one(f) for f in files], ignore_index=True)
    tot = len(A); miss = A[['open', 'ref', 'entry', 'exit']].isna().any(axis=1); A = A[~miss].copy()
    A['M'] = A['ref'] / A['open'] - 1; A['R'] = A['exit'] / A['entry'] - 1; A['gap'] = A['open'] / A['prior'] - 1
    cheap = A['entry'] < 5; nogap = A['gap'].isna(); A = A[~cheap & ~nogap]; G = A[A['gap'].abs() >= .03]; P = A[A['gap'].abs() < .03]
    print(f"symbols {len(files)} | symbol-sessions {tot} | skipped: missing a price {int(miss.sum())}, under $5 {int(cheap.sum())}, no prior session {int(nogap.sum())} | gap days set aside {len(G)} | eligible {len(P)} | {P['date'].min()} .. {P['date'].max()}")
    D = r1(P); D.to_csv(a.out + '_r1_days.csv', index=False); H = D[D['date'] < SEEN]; S = D[D['date'] >= SEEN]
    print('== R1 cross-sectional fade (PRIMARY)'); L = show('HOLDOUT, before ' + SEEN + ' (the verdict sample)', H); show('seen window, ' + SEEN + ' on (never counts)', S)
    for y, g in H.groupby(H['date'].str[:4]): show(f'  holdout {y}', g)
    Ph = P[P['date'] < SEEN].copy(); Ph['f'] = Ph.groupby('date')['M'].transform(lambda x: pd.qcut(x.rank(method='first'), 5, labels=False)); Ph['Rx'] = Ph['R'] - Ph.groupby('date')['R'].transform('mean')
    print('  holdout, rest-of-day return vs universe by morning fifth (weakest -> strongest), bps:', ' '.join(f'{1e4 * x:.1f}' for x in Ph.groupby('f')['Rx'].mean()))
    print('== R2 threshold fade (context), holdout')
    for src, nm in ((P, 'no gap'), (G, 'GAP DAYS only')):
        X = src[src['date'] < SEEN]
        for thr in (.01, .02, .03):
            x = X[X['M'].abs() >= thr]; r = (-np.sign(x['M']) * x['R']) * 1e4 - 3
            if len(x) < 20: print(f'  {nm} |M|>={thr:.0%}: n {len(x)}'); continue
            dd = r.groupby(x['date']).mean().values; lo, hi = boot(dd)
            print(f"  {nm} |M|>={thr:.0%}: trades {len(x)} on {len(dd)} days | mean {r.mean():.1f} bps/trade, win {100 * (r > 0).mean():.0f}% | per-day mean {dd.mean():.1f} bps, 95% [{lo:.1f}, {hi:.1f}] | worst trade {r.min():.0f}")
    print('== R1 including gap days in the ranking (context)'); show('holdout', r1(A)[lambda d: d['date'] < SEEN])
    print('R1 limbs', L); print('VERDICT:', 'NO READ' if L is None else ('PASS' if all(L.values()) else 'FAIL'))
if __name__ == '__main__': main()
