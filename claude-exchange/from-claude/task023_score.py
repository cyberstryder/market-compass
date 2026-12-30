#!/usr/bin/env python3
"""Task 023 scorer, FROZEN 2026-12-29 before any real chain was read (run only on synthetic chains). Which 0DTE debit vertical is the best
vehicle for a directional intraday call? Signal-free: it measures what each spread pays when the index does or does not travel to a target.
Usage: python3 task023_score.py chains --out task023        (chains = the Task 017 pull: SPXW same-day cbbo-1m, one parquet per session)
Needs task017_pull.py and task017_score.py beside it (quote grid and parity spot are reused unchanged). Sizes are % of spot so 2022 and 2026 compare;
on SPY at $730 the widths are about $1 / $2 / $3 / $5 and one offset step is about $1.
ENTRY    Every session, 10:00, 10:30, 11:00, 12:00, 13:00 ET, BOTH directions (call debit spread and put debit spread). Chosen on that minute's
         quotes, filled on the next minute's. Long strike = strike nearest spot, moved OFFSET out of the money (negative = in the money);
         short strike = long + WIDTH further out. Strikes on the 5-point grid.
WIDTH    0.14%, 0.27%, 0.41%, 0.68% of spot.     OFFSET  -0.14%, 0, +0.14%, +0.27% of spot.     (16 structures)
PRICE    mid = long mid - short mid;  cross = long ask - short bid;  PRIMARY fill = mid + 25% of (cross - mid).  Fees $1.50 per contract per trade.
         Skipped (counted): a leg with no quote at the fill minute, a strike not listed, or a mid debit under 5% or over 95% of the width.
VALUE    Each later minute to 15:55: liquidation value = long bid - short ask, floored at 0.
EXITS    HOLD  sell at 15:55.   TP75  first minute value >= 75% of width, else 15:55.   TP50  same at 50%.
         TP75_STOP50  TP75, or first minute value <= 50% of the mid debit, whichever comes first.
TARGET   'Reached' = spot moved TARGET in the spread's direction at any minute after the fill, before 15:55. Targets 0.30%, 0.41%, 0.60%.
READ     Per structure x exit, at the primary fill: average P&L when the target is reached and when it is not; the break-even hit rate
         p* = -miss / (reach - miss); the base rate p0 (how often a coin-flip direction reaches it); and LIFT = p* - p0, the edge a signal must add.
         PRIMARY RANKING: smallest LIFT at the 0.41% target, all five entry times pooled. Also printed: debit consistency (10th-90th percentile as %
         of width), unconditional P&L (the cost of trading it with no signal), worst trade, both halves of the sample, mid and cross fills, by entry time.
         This ranks vehicles. It says nothing about whether any signal has the hit rate; nothing here authorizes a trade."""
import argparse, pathlib, numpy as np, pandas as pd
from task017_score import grid
T = [600, 630, 660, 720, 780]; WP = [.0014, .0027, .0041, .0068]; OP = [-.0014, 0., .0014, .0027]; TG = [.0030, .0041, .0060]
FEE = .015; END = 355; EXITS = ['HOLD', 'TP75', 'TP50', 'TP75_STOP50']
def r5(x): return round(x / 5) * 5
def spots(G):
    c, p = G['C'], G['P']; K, ic, ip = np.intersect1d(c['K'], p['K'], return_indices=True)
    d = (c['b'][:, ic] + c['a'][:, ic] - p['b'][:, ip] - p['a'][:, ip]) / 2; out = np.full(d.shape[0], np.nan)
    ok = np.isfinite(d).any(axis=1); j = np.nanargmin(np.abs(np.where(np.isfinite(d[ok]), d[ok], np.inf)), axis=1)
    out[ok] = K[j] + d[ok][np.arange(ok.sum()), j]; return out
def first(mask): h = np.flatnonzero(mask); return h[0] if len(h) else None
def day(q, date, skips):
    if len(q) == 0: skips['no_quotes_day'] += 1; return []
    G = grid(q)
    if not all(len(G[r]['K']) for r in 'CP'): skips['one_sided_chain_day'] += 1; return []
    S = spots(G); R = []
    for t in T:
        i = t - 600; sp = S[i]; e = i + 1
        if not np.isfinite(sp) or not np.isfinite(S[e]): skips['no_spot_at_entry'] += 1; continue
        fav_base = (S[e + 1:END + 1] - S[e]) / S[e]
        for s, r in ((1, 'C'), (-1, 'P')):
            g = G[r]; idx = {k: n for n, k in enumerate(g['K'])}; fav = s * fav_base
            if not np.isfinite(fav).any(): skips['no_spot_path'] += 1; continue
            mfe = np.nanmax(fav); last = fav[np.isfinite(fav)][-1]
            for wp in WP:
                W = max(5., r5(sp * wp))
                for op in OP:
                    kl = r5(sp) + s * r5(sp * op); ks = kl + s * W
                    if kl not in idx or ks not in idx: skips['strike_not_listed'] += 1; continue
                    jl, js = idx[kl], idx[ks]; la, lb, sa, sb = g['a'][e, jl], g['b'][e, jl], g['a'][e, js], g['b'][e, js]
                    if not np.isfinite([la, lb, sa, sb]).all(): skips['no_quote_at_fill'] += 1; continue
                    mid = (la + lb - sa - sb) / 2; cross = la - sb
                    if not .05 * W <= mid <= .95 * W: skips['debit_outside_5_95pct'] += 1; continue
                    V = np.maximum(g['lb'][e + 1:END + 1, jl] - g['a'][e + 1:END + 1, js], 0.); fin = np.isfinite(V)
                    if not fin[-10:].any(): skips['no_value_at_1555'] += 1; continue
                    vend = V[fin][-1]; Vz = np.where(fin, V, np.nan)
                    a = first(Vz >= .75 * W); b = first(Vz >= .50 * W); c = first((Vz >= .75 * W) | (Vz <= .50 * mid))
                    R.append(dict(date=date, t=t, side=s, wp=wp, op=op, W=W, mid=mid, cross=cross, mfe=mfe, last=last, HOLD=vend,
                                  TP75=vend if a is None else V[a], TP50=vend if b is None else V[b], TP75_STOP50=vend if c is None else V[c]))
    return R
def table(D, fill, tg, title, rows=None):
    ent = D['mid'] + {'mid': 0., 'primary': .25, 'cross': 1.}[fill] * (D['cross'] - D['mid']); out = []
    for (wp, op), g in D.groupby(['wp', 'op']):
        e = ent.loc[g.index]; hit = g['mfe'] >= tg; p0 = hit.mean(); dw = g['mid'] / g['W']
        for x in EXITS:
            pnl = (g[x] - e) * 100 - 4 * FEE * 100; h, m = pnl[hit].mean(), pnl[~hit].mean()
            ps = -m / (h - m) if h > m and m < 0 else np.nan
            out.append(dict(width=f'{wp:.2%}', offset=f'{op:+.2%}', exit=x, n=len(g), debit_pct=round(100 * dw.mean()), d10=round(100 * dw.quantile(.1)), d90=round(100 * dw.quantile(.9)),
                            p0=round(100 * p0, 1), reach=round(h), miss=round(m), p_star=round(100 * ps, 1), lift=round(100 * (ps - p0), 1), uncond=round(pnl.mean(), 1), worst=round(pnl.min())))
    o = pd.DataFrame(out).sort_values('lift'); print(f'\n== {title} | fill={fill} | target {tg:.2%} | $ per one spread (x100)')
    print((o if rows is None else o.head(rows)).to_string(index=False)); return o
def main():
    a = argparse.ArgumentParser(); a.add_argument('chains'); a.add_argument('--out', default='task023'); a = a.parse_args()
    from collections import Counter
    skips = Counter(); R = []; files = sorted(pathlib.Path(a.chains).glob('*.parquet'))
    for f in files: R += day(pd.read_parquet(f), f.stem, skips)
    D = pd.DataFrame(R); D.to_csv(a.out + '_trades.csv.gz', index=False)
    print('sessions', len(files), '| spread-entries scored', len(D), '| skipped', dict(skips))
    top = table(D, 'primary', .0041, 'PRIMARY RANKING, all structures x exits')
    for tg in (.0030, .0060): table(D, 'primary', tg, 'other target, top 12', 12)
    for fill in ('mid', 'cross'): table(D, fill, .0041, 'fill sensitivity, top 12', 12)
    dates = sorted(D['date'].unique()); half = dates[len(dates) // 2]
    table(D[D['date'] < half], 'primary', .0041, f'first half (before {half}), top 12', 12); table(D[D['date'] >= half], 'primary', .0041, f'second half (from {half}), top 12', 12)
    for t in T: table(D[D['t'] == t], 'primary', .0041, f'entry {t // 60:02d}:{t % 60:02d} ET, top 6', 6)
    for s, nm in ((1, 'call spreads'), (-1, 'put spreads')): table(D[D['side'] == s], 'primary', .0041, f'{nm} only, top 6', 6)
if __name__ == '__main__': main()
