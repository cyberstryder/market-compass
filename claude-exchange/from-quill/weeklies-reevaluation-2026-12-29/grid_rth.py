#!/usr/bin/env python3
"""Weeklies reevaluation — RTH-ONLY companion grid (2026-12-31).

Companion to grid.py (the frozen protocol run), requested by Claude's
verification (claude-exchange commit 9349066): grid.py keeps hourly
bars starting 09:00-15:00 ET on ALL session days, including
early-close days. On an early-close day (e.g. 2026-12-24, XNYS close
13:00 ET) the bars starting 13:00/14:00/15:00 ET are AFTER-HOURS
prints, so a pick expiring that day gets an after-hours expiry spot
instead of the 13:00 close, and the walk can register touches on
after-hours closes.

This companion is identical to the frozen grid in every respect
EXCEPT the walked series: bars whose START is at or after that
session's XNYS close are dropped (bar start = close_dt - 1h), and
each pick's expiry spot is recomputed as the last remaining close of
its expiry session. On full sessions (close 16:00 ET) no bar in the
frozen set starts at/after the close, so those paths are unchanged
by construction.

The frozen run is reported AS IS in RESULTS.md; this companion's
figures are reported beside it for the affected cells. Nothing
frozen is modified: this script writes only grid_results_rth.csv
and per_pick_grid_rth.csv. ALL figures are MODELED.

Validation: with the filter disabled (identity), this machinery is
grid.py's own (imported, not copied) — the same import-and-reuse
pattern grid_dailyvol.py validated exactly against grid_results.csv.

Run: ~/workspace/.mc-replay-venv/bin/python grid_rth.py
"""
import csv
import importlib.util
import json
import sys
from datetime import timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('gridmod',
                                              HERE / 'grid.py')
G = importlib.util.module_from_spec(spec)
spec.loader.exec_module(G)


def rth_filter(p):
    """Drop after-hours bars (start >= session close) from p's series
    and recompute its expiry spots from the filtered series."""
    kept = []
    for (sd, close_dt, close) in p['series']:
        bar_start = close_dt - timedelta(hours=1)
        if bar_start < G.SESSIONS[sd][1]:
            kept.append((sd, close_dt, close))
    p['series'] = kept
    for label, ed in (('same', p['exp_same']), ('next', p['exp_next'])):
        closes = [c for (sd, _, c) in kept if sd == ed]
        if closes:
            p[f'spot_exp_{label}'] = closes[-1]


def main():
    picks = G.assemble()
    gov = G.governed_sets()
    for p in picks:
        p['governed'] = (p['ticker'], p['dir']) in gov[p['week']]

    stored_sigma = {}
    with open(G.PLACEBO / 'per_pick_null_placebo.csv') as f:
        for row in csv.DictReader(f):
            if row['sigma_hourly']:
                stored_sigma[(row['week'], row['ticker'],
                              row['dir'])] = float(row['sigma_hourly'])

    tickers = sorted({p['ticker'] for p in picks})
    bars1h = G.load_bars_1h(tickers)
    for p in picks:
        G.prep_pick(p, bars1h, stored_sigma)
    in_pop = [p for p in picks if p['exclusion'] is None]
    print(f'in-population: {len(in_pop)}', file=sys.stderr)
    assert len(in_pop) == 246, \
        f'population drift: {len(in_pop)} != 246'

    # count dropped bars, by session date, for the report
    dropped = {}
    for p in in_pop:
        before = len(p['series'])
        rth_filter(p)
        # dropped count is per pick-path, not per underlying bar
        dropped[p['week']] = dropped.get(p['week'], 0) + \
            (before - len(p['series']))

    results, per_pick_rows = {}, []
    for p in in_pop:
        for cell in G.CELLS:
            r = G.eval_cell(p, cell)
            r.update({'week': p['week'], 'ticker': p['ticker'],
                      'dir': p['dir'], 'governed': p['governed'],
                      'cell': cell[0]})
            per_pick_rows.append(r)
            results.setdefault((cell[0], 'all'), []).append(r)
            if p['governed']:
                results.setdefault((cell[0], 'governed'), []).append(r)

    cell_meta = {c[0]: c for c in G.CELLS}
    with open(HERE / 'grid_results_rth.csv', 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['cell', 'view', 'delta', 'expiry', 'target_mult',
                    'n', 'total_net_modeled', 'expectancy_modeled',
                    'pf_modeled', 'win_pct_modeled'] +
                   [f'net_{wk}' for wk in G.WEEKS])
        for (cid, view), rows in sorted(results.items()):
            m = G.metrics(rows)
            _, delta, expkind, mult = cell_meta[cid]
            per_board = []
            for wk in G.WEEKS:
                wr = [r for r in rows if r['week'] == wk]
                per_board.append(round(sum(r['net'] for r in wr), 2))
            w.writerow([cid, view,
                        'recorded' if delta is None else delta,
                        expkind, mult, m['n'], m['total_net'],
                        m['expectancy'], m['pf'], m['win_pct']]
                       + per_board)

    with open(HERE / 'per_pick_grid_rth.csv', 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['week', 'ticker', 'dir', 'governed', 'cell',
                    'entry_premium_modeled', 'strike_used',
                    'target_price', 'touched', 'touch_close_dt',
                    'exit_value_modeled', 'net_modeled'])
        for r in per_pick_rows:
            w.writerow([r['week'], r['ticker'], r['dir'],
                        int(r['governed']), r['cell'],
                        round(r['entry_premium'], 4),
                        round(r['strike_used'], 4),
                        round(r['target_price'], 4), int(r['touched']),
                        r['touch_close_dt'], round(r['exit_value'], 4),
                        round(r['net'], 2)])

    summary = {'dropped_bars_per_pickpath_by_board': dropped,
               'baseline_all': G.metrics(results[('baseline', 'all')]),
               'baseline_governed': G.metrics(
                   results[('baseline', 'governed')]),
               'top_governed_cell': None}
    best = None
    for (cid, view), rows in results.items():
        if view != 'governed' or cid == 'baseline':
            continue
        m = G.metrics(rows)
        if best is None or m['expectancy'] > best[1]['expectancy']:
            best = (cid, m)
    summary['top_governed_cell'] = {'cell': best[0], **best[1]}
    print(json.dumps(summary, indent=1))


if __name__ == '__main__':
    main()
