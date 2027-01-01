#!/usr/bin/env python3
"""Weeklies reevaluation — VOL-CORRECTED companion grid (2026-12-29).

Companion to grid.py (the frozen protocol run). Identical in every
respect EXCEPT the sigma fed to Black-Scholes:

  - grid.py (frozen): sigma = stdev of same-session consecutive
    clock-hour close-to-close log returns over the 4 pre-board weeks
    (intraday-only; overnight variance excluded while the walked
    paths include overnight gaps).
  - this companion: sigma = stdev of DAILY close-to-close log
    returns over the same 4 pre-board weeks (same window endpoints:
    board Monday minus 28 days through the board Monday 09:30 ET
    boundary — in daily terms, sessions with ET date in
    [Monday-28d, Monday) ).

Annualization / BS-clock consistency: grid.py measures BS time in
trading hours with TRADING_HOURS_YEAR = 1638 (= 252 sessions x 6.5 h)
and annualizes a per-hour sigma as sigma * sqrt(1638). A daily
close-to-close return spans one session = 6.5 trading hours, so its
annualized vol is sigma_daily * sqrt(252); expressed as the per-hour
sigma grid.py's eval_cell expects, that is

    sigma_hour_equiv = sigma_daily / sqrt(6.5)

because (sigma_daily / sqrt(6.5)) * sqrt(1638) = sigma_daily *
sqrt(252). The companion therefore swaps ONLY p['sigma'] with that
per-hour equivalent and reuses grid.py's eval_cell / metrics /
population machinery unchanged (imported, not copied).

Nothing frozen is modified: this script writes only
grid_results_dailyvol.csv and per_pick_grid_dailyvol.csv (plus the
daily-bar cache bars_1d_sigma.json.gz). Population is grid.py's own
prep over the cached hourly bars — the same 184 picks on the 3
available boards (2026-11-30, 2026-12-07, 2026-12-14); the Dec-21
board remains excluded by the same population rule (its expiry
sessions are still in the future). ALL figures are MODELED.

Validation (a): before swapping sigma, the companion re-evaluates
every cell with the ORIGINAL intraday sigma and diffs the result
against grid_results.csv (baseline + top cell must match to the
cent; the full-table max difference is reported).
Validation (b): the per-pick ratio ann-daily-vol / ann-intraday-vol
across the 184 picks (median, IQR) is reported for comparison with
Claude's independently measured median of 1.67.

Run: ~/workspace/.mc-replay-venv/bin/python grid_dailyvol.py
"""
import csv
import gzip
import importlib.util
import json
import math
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from statistics import median, quantiles, stdev

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('gridmod',
                                              HERE / 'grid.py')
G = importlib.util.module_from_spec(spec)
spec.loader.exec_module(G)

SESSIONS_PER_YEAR = 252.0
HOURS_PER_SESSION = G.TRADING_HOURS_YEAR / SESSIONS_PER_YEAR  # 6.5


# ------------------------------------------------------------ daily bars
def load_bars_1d(tickers):
    cache = HERE / 'bars_1d_sigma.json.gz'
    if cache.exists():
        with gzip.open(cache, 'rt') as f:
            return json.load(f)
    bars = {}
    for i, t in enumerate(tickers):
        try:
            bars[t] = G.fetch_bars(t, '1Day', '2026-10-30T05:00:00Z',
                                   '2026-12-22T05:00:00Z')
        except Exception as e:
            print(f'DAILY BAR FAIL {t}: {type(e).__name__}: {e}',
                  file=sys.stderr)
            bars[t] = []
        if (i + 1) % 25 == 0:
            print(f'  1Day bars {i + 1}/{len(tickers)}', file=sys.stderr)
        time.sleep(0.05)
    with gzip.open(cache, 'wt') as f:
        json.dump(bars, f)
    return bars


def daily_sigma(bars, mon):
    """Stdev of consecutive daily close-to-close log returns over the
    same window grid.py's hourly_sigma uses: sessions with ET date in
    [(mon - 28d).date(), mon.date()). Mirrors hourly_sigma's >= 10
    return requirement. Returns (sigma_per_day, n_returns)."""
    lo = (mon - timedelta(days=28)).date()
    hi = mon.date()
    closes = []
    for b in bars:
        d = G.parse_ts(b['t']).date()
        if lo <= d < hi:
            closes.append((d, float(b['c'])))
    closes.sort()
    rets = [math.log(c2 / c1) for (_, c1), (_, c2)
            in zip(closes, closes[1:]) if c1 > 0 and c2 > 0]
    if len(rets) < 10:
        return None, len(rets)
    return stdev(rets), len(rets)


# ------------------------------------------------------------ evaluation
def evaluate(in_pop):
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
    return results, per_pick_rows


def write_results(results, path):
    cell_meta = {c[0]: c for c in G.CELLS}
    with open(path, 'w', newline='') as f:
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


def write_per_pick(per_pick_rows, path):
    with open(path, 'w', newline='') as f:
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


def read_results_csv(path):
    out = {}
    with open(path) as f:
        for row in csv.DictReader(f):
            out[(row['cell'], row['view'])] = row
    return out


def row_diffs(mine, frozen_row):
    """Max abs difference over the numeric result columns."""
    diffs = {}
    m = G.metrics(mine)
    for col, key in (('total_net_modeled', 'total_net'),
                     ('expectancy_modeled', 'expectancy'),
                     ('pf_modeled', 'pf'),
                     ('win_pct_modeled', 'win_pct')):
        fv = frozen_row[col]
        fv = float(fv) if fv not in ('', None) else None
        mv = m[key]
        if fv is None and mv is None:
            diffs[col] = 0.0
        elif fv is None or mv is None:
            diffs[col] = float('inf')
        else:
            diffs[col] = abs(fv - mv)
    for wk in G.WEEKS:
        fv = float(frozen_row[f'net_{wk}'])
        mv = round(sum(r['net'] for r in mine if r['week'] == wk), 2)
        diffs[f'net_{wk}'] = abs(fv - mv)
    return diffs


# ------------------------------------------------------------------- main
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
    # Completion run (2026-12-31): full 4-board population. The interim
    # run asserted 184 (3 boards); the frozen grid's own accounting
    # (validation.json gate 3) is the population authority here:
    # 246 in-population + 2 named exclusions (SMCI CALL and UBER CALL,
    # 2026-12-21 board — next-week expiry session 2027-01-07 had not
    # occurred on the run date).
    assert len(in_pop) == 246, \
        f'population drift: {len(in_pop)} != 246'

    # ---- Validation (a): original sigma reproduces the frozen grid --
    frozen = read_results_csv(HERE / 'grid_results.csv')
    orig_results, _ = evaluate(in_pop)
    all_diffs = {}
    for key, rows in orig_results.items():
        all_diffs[key] = row_diffs(rows, frozen[key])
    worst = max((max(d.values()) for d in all_diffs.values()),
                default=0.0)
    base_a = all_diffs[('baseline', 'all')]
    base_g = all_diffs[('baseline', 'governed')]
    top_g = all_diffs[('d0.80_next_1.5x', 'governed')]
    val_a = {'max_abs_diff_all_rows': worst,
             'baseline_all_max_diff': max(base_a.values()),
             'baseline_governed_max_diff': max(base_g.values()),
             'top_cell_governed_max_diff': max(top_g.values()),
             'pass_to_the_cent': worst <= 0.01}
    print(f'validation(a): worst diff across all rows = {worst}',
          file=sys.stderr)

    # ---- Daily sigma -------------------------------------------------
    tickers_pop = sorted({p['ticker'] for p in in_pop})
    bars1d = load_bars_1d(tickers_pop)
    ratios, missing = [], []
    for p in in_pop:
        mon = datetime.fromisoformat(p['week']).replace(tzinfo=G.ET)
        sd, nret = daily_sigma(bars1d.get(p['ticker'], []), mon)
        p['sigma_daily'] = sd
        p['sigma_daily_n'] = nret
        if sd is None:
            missing.append((p['week'], p['ticker'], p['dir'], nret))
            continue
        ann_intra = p['sigma'] * math.sqrt(G.TRADING_HOURS_YEAR)
        ann_daily = sd * math.sqrt(SESSIONS_PER_YEAR)
        p['sigma_ratio'] = ann_daily / ann_intra
        ratios.append(p['sigma_ratio'])
    assert not missing, f'daily sigma missing for: {missing}'
    q1, q2, q3 = quantiles(ratios, n=4, method='inclusive')
    val_b = {'n_picks': len(ratios), 'median_ratio': round(q2, 3),
             'q1_ratio': round(q1, 3), 'q3_ratio': round(q3, 3),
             'min_ratio': round(min(ratios), 3),
             'max_ratio': round(max(ratios), 3),
             'claude_median': 1.67}
    print(f'validation(b): sigma ratio median={q2:.3f} '
          f'IQR=[{q1:.3f}, {q3:.3f}]', file=sys.stderr)

    # ---- Swap sigma and re-run ---------------------------------------
    for p in in_pop:
        p['sigma_intraday_used'] = p['sigma']
        p['sigma'] = p['sigma_daily'] / math.sqrt(HOURS_PER_SESSION)
    dv_results, dv_rows = evaluate(in_pop)
    write_results(dv_results, HERE / 'grid_results_dailyvol.csv')
    write_per_pick(dv_rows, HERE / 'per_pick_grid_dailyvol.csv')

    boards_all = G.WEEKS
    gov_pos_all = []
    summary = {'validation_a': val_a, 'validation_b': val_b,
               'baseline_all': G.metrics(dv_results[('baseline',
                                                      'all')]),
               'baseline_governed': G.metrics(dv_results[('baseline',
                                                          'governed')]),
               'governed_cells': {}, 'all_cells': {}}
    for cid, meta in ((c[0], c) for c in G.CELLS):
        for view, store in (('governed', 'governed_cells'),
                            ('all', 'all_cells')):
            rows = dv_results[(cid, view)]
            m = G.metrics(rows)
            per_board = {wk: round(sum(r['net'] for r in rows
                                       if r['week'] == wk), 2)
                         for wk in boards_all}
            summary[store][cid] = {'expectancy': m['expectancy'],
                                   'total': m['total_net'],
                                   'pf': m['pf'],
                                   'win_pct': m['win_pct'],
                                   'per_board': per_board}
        grows = dv_results[(cid, 'governed')]
        if all(sum(r['net'] for r in grows if r['week'] == wk) > 0
               for wk in boards_all):
            gov_pos_all.append(cid)
    summary['governed_positive_all_4_boards'] = gov_pos_all
    print(json.dumps(summary, indent=1))


if __name__ == '__main__':
    main()
