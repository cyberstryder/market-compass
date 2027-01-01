#!/usr/bin/env python3
"""Databento two-step pull + real-quotes reprice — Dec-21 board leg (completion, 2026-12-31).

Executes REPRICE-3BOARDS.md exactly as written (conventions frozen
there before this run). Scope: governed top-10 picks of board 2026-12-21 (10 picks),
under the identical conventions frozen in REPRICE-3BOARDS.md.

  1) OPRA.PILLAR definition (parent scope, board-Monday snapshots)
     -> identify the listed contract nearest grid.py's solved 0.80d
        strike at the next-week expiry, per pick.
  2) OPRA.PILLAR cbbo-1m for the identified candidate contracts
     (Mon 10:30 ET -> next-week expiry close).
  3) OPRA.PILLAR cbbo-1m for the recorded baseline contracts
     (Mon 10:30 ET -> same-week expiry close).
  4) Reprice the candidate cell (0.80d / next / 1.5x) and the
     baseline at REAL bid/ask under the frozen conventions.

Spend discipline: a metadata.get_cost with identical parameters is
taken immediately before every get_range and logged; the pull aborts
before any request that would push the cumulative quoted total over
the $1.00 hard cap. The API key is read from railway_vars.json
(collector block, the Sweeps scorer's source) and never printed.

Outputs (this directory): candidate_contracts_dec21.csv,
reprice_dec21.csv, pull_log_dec21.json, databento-pull-dec21/*.dbn
(raw cache), and a summary JSON on stdout. The 3-board artifacts
(candidate_contracts.csv, reprice_3boards.csv, pull_log.json,
databento-pull-3boards/) are NOT touched. Spend cap for THIS leg:
$1.00 (Josh approved 2026-12-29 for the Dec-21 leg).
Run: ~/workspace/.mc-replay-venv/bin/python pull_reprice_dec21.py
"""
import csv
import importlib.util
import json
import math
import re
import sys
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import databento as db

HERE = Path(__file__).resolve().parent
GOAL = HERE.parent.parent
PULL_DIR = HERE / 'databento-pull-dec21'
PULL_DIR.mkdir(exist_ok=True)
WEEKS1 = ['2026-12-21']
ET = ZoneInfo('America/New_York')
UTC = ZoneInfo('UTC')
CAP = 1.00

spec = importlib.util.spec_from_file_location('gridmod', HERE / 'grid.py')
G = importlib.util.module_from_spec(spec)
spec.loader.exec_module(G)

VARS = json.load(open(GOAL / 'hidden_files' / 'futures-backtest-oos-2026-10-24'
                           / 'railway_vars.json'))
CLIENT = db.Historical(VARS['collector']['DATABENTO_API_KEY'])
_rng = CLIENT.metadata.get_dataset_range('OPRA.PILLAR')
AVAIL_END = _rng['end']
if isinstance(AVAIL_END, str):
    AVAIL_END = datetime.fromisoformat(AVAIL_END.replace('Z', '+00:00'))

PULL_LOG = []
SPENT = [0.0]


def clamp(end_dt):
    return min(end_dt, AVAIL_END)


def quote_and_pull(piece, key, fname, **kw):
    """get_cost (identical params) -> cap check -> get_range to file."""
    kw['end'] = clamp(kw['end'])
    c = CLIENT.metadata.get_cost(dataset='OPRA.PILLAR', **kw)
    if SPENT[0] + c > CAP:
        raise SystemExit(f'HARD CAP: {piece} {key} quoted ${c:.4f} would '
                         f'push cumulative ${SPENT[0]:.4f} over ${CAP:.2f} '
                         f'— aborting before the pull.')
    path = PULL_DIR / fname
    store = CLIENT.timeseries.get_range(dataset='OPRA.PILLAR',
                                        path=str(path), **kw)
    SPENT[0] += c
    PULL_LOG.append({
        'piece': piece, 'key': key,
        'symbols': kw['symbols'], 'schema': kw['schema'],
        'stype_in': kw['stype_in'], 'start': str(kw['start']),
        'end': str(kw['end']), 'quoted_cost': round(c, 6),
        'cumulative_quoted': round(SPENT[0], 6), 'file': fname})
    print(f'  pulled {piece} {key}: quoted ${c:.4f} '
          f'(cum ${SPENT[0]:.4f})', file=sys.stderr)
    return store


def to_db(occ):
    m = re.match(r"^([A-Z.]+)(\d{6})([CP])(\d{8})$", occ)
    root, ymd, cp, strike = m.groups()
    return f"{root:<6}{ymd}{cp}{strike}"


def parse_raw(raw):
    s = raw.replace(' ', '')
    m = re.match(r"^([A-Z]+)(\d{6})([CP])(\d{8})$", s)
    if not m:
        return None
    root, ymd, cp, strike = m.groups()
    exp = date(2000 + int(ymd[:2]), int(ymd[2:4]), int(ymd[4:6]))
    return root, exp, cp, int(strike) / 1000.0


def valid_px(s):
    return s.notna() & (s > 0) & (s < 100000)


# ------------------------------------------------------------ population
def build_picks():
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
    bars1h = G.load_bars_1h(sorted({p['ticker'] for p in picks}))
    for p in picks:
        G.prep_pick(p, bars1h, stored_sigma)
    work = [p for p in picks
            if p['governed'] and p['week'] in WEEKS1]
    assert len(work) == 10, f'expected 10 governed picks, got {len(work)}'
    for p in work:
        assert p['exclusion'] is None, \
            f"governed pick excluded from grid: {p['week']} {p['ticker']}"
    grid_rows = {}
    with open(HERE / 'per_pick_grid.csv') as f:
        for r in csv.DictReader(f):
            grid_rows[(r['week'], r['ticker'], r['dir'], r['cell'])] = r
    dv_rows = {}
    with open(HERE / 'per_pick_grid_dailyvol.csv') as f:
        for r in csv.DictReader(f):
            dv_rows[(r['week'], r['ticker'], r['dir'], r['cell'])] = r
    for p in work:
        k = (p['week'], p['ticker'], p['dir'])
        p['cand_grid'] = grid_rows[k + ('d0.80_next_1.5x',)]
        p['base_grid'] = grid_rows[k + ('baseline',)]
        p['cand_dv'] = dv_rows[k + ('d0.80_next_1.5x',)]
    return work


# ------------------------------------------------------- step 1: definitions
def pull_definitions(work):
    seen = {}
    for p in work:
        key = (p['week'], p['ticker'])
        if key in seen:
            continue
        mon = date.fromisoformat(p['week'])
        store = quote_and_pull(
            'definition', f"{p['week']} {p['ticker']}",
            f"def_{p['week']}_{p['ticker']}.dbn",
            symbols=[p['ticker'] + '.OPT'], schema='definition',
            stype_in='parent',
            start=datetime.combine(mon, dtime(0, 0), UTC),
            end=datetime.combine(mon + timedelta(days=1),
                                  dtime(0, 0), UTC))
        df = store.to_df(price_type='float')
        seen[key] = df
        print(f"  def {key}: {len(df)} records", file=sys.stderr)
    return seen


def identify(p, defs):
    df = defs[(p['week'], p['ticker'])]
    solved = float(p['cand_grid']['strike_used'])
    want_exp = p['exp_next']
    want_cp = p['dir'][0]
    cands = {}
    for raw in df['raw_symbol'].unique():
        parsed = parse_raw(raw)
        if parsed is None:
            continue
        root, exp, cp, strike = parsed
        if root != p['ticker'] or exp != want_exp or cp != want_cp:
            continue
        cands[raw] = strike
    if not cands:
        return None, 0
    best_raw, best_K = min(
        cands.items(),
        key=lambda kv: (abs(kv[1] - solved), kv[1]))
    return (best_raw, best_K), len(cands)


# ------------------------------------------------------------ step 2/3: cbbo
def pull_cbbo(piece, p, raw_symbol, start_dt, end_dt, fname):
    store = quote_and_pull(
        piece, f"{p['week']} {p['ticker']} {p['dir']}", fname,
        symbols=[raw_symbol], schema='cbbo-1m', stype_in='raw_symbol',
        start=start_dt, end=end_dt)
    df = store.to_df(price_type='float')
    df.index = df.index.tz_convert(ET)
    return df


# ---------------------------------------------------------------- reprice
def first_valid(df, col, ts):
    sub = df.loc[df.index >= ts]
    sub = sub[valid_px(sub[col])]
    if len(sub) == 0:
        return None, None
    return float(sub[col].iloc[0]), sub.index[0]


def last_valid(df, col, ts):
    sub = df.loc[df.index <= ts]
    sub = sub[valid_px(sub[col])]
    if len(sub) == 0:
        return None, None
    return float(sub[col].iloc[-1]), sub.index[-1]


def price_one(df, entry_dt, touched, touch_close_dt, exp_close,
              exp_open, spot_exp, strike, cp):
    """Frozen conventions; returns dict of pricing results + flags."""
    out = {'flags': []}
    ask, ask_ts = first_valid(df, 'ask_px_00', entry_dt)
    if ask is None:
        out['unpriceable'] = 'no_entry_ask'
        return out
    out['entry_ask'] = ask
    out['entry_ts'] = str(ask_ts)
    if touched:
        bid, bid_ts = first_valid(df, 'bid_px_00', touch_close_dt)
        kind = 'touch'
        if bid is None:
            bid, bid_ts = last_valid(df, 'bid_px_00', exp_close)
            if bid is not None:
                out['flags'].append('no_bid_after_touch__last_bid_used')
    else:
        bid, bid_ts = last_valid(df, 'bid_px_00', exp_close)
        kind = 'expiry'
        if bid is not None and bid_ts < exp_open:
            out['flags'].append('stale_exit_bid')
    if bid is None:
        bid = max(spot_exp - strike, 0.0) if cp > 0 \
            else max(strike - spot_exp, 0.0)
        bid_ts = None
        kind = 'intrinsic'
        out['flags'].append('intrinsic_fallback_no_bid')
    out['exit_bid'] = bid
    out['exit_ts'] = str(bid_ts) if bid_ts is not None else ''
    out['exit_kind'] = kind
    out['net_real'] = round((bid - ask) * 100.0, 2)
    return out


def metrics(nets):
    n = len(nets)
    if n == 0:
        return {'n': 0, 'total': 0.0, 'expectancy': None, 'pf': None,
                'win_pct': None}
    tot = sum(nets)
    pos = sum(x for x in nets if x > 0)
    neg = sum(x for x in nets if x < 0)
    return {'n': n, 'total': round(tot, 2),
            'expectancy': round(tot / n, 2),
            'pf': round(pos / abs(neg), 3) if neg else None,
            'win_pct': round(100.0 * sum(1 for x in nets if x > 0) / n, 1)}


def main():
    work = build_picks()
    print(f'work list: {len(work)} governed picks on the Dec-21 board',
          file=sys.stderr)

    defs = pull_definitions(work)

    mapping = []
    for p in work:
        got, n_listed = identify(p, defs)
        solved = float(p['cand_grid']['strike_used'])
        if got is None:
            p['cand_raw'] = None
            p['unidentified'] = (f"no listed {p['dir']} at expiry "
                                 f"{p['exp_next']} in the Monday "
                                 f"definition snapshot")
            mapping.append([p['week'], p['ticker'], p['dir'],
                            p['exp_next'], round(solved, 4), '', '',
                            n_listed, p['unidentified']])
        else:
            raw, K = got
            p['cand_raw'] = raw
            p['cand_K'] = K
            p['unidentified'] = ''
            occ = raw.replace(' ', '')
            mapping.append([p['week'], p['ticker'], p['dir'],
                            p['exp_next'], round(solved, 4),
                            round(K, 4), occ, n_listed, ''])
    with open(HERE / 'candidate_contracts_dec21.csv', 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['week', 'ticker', 'dir', 'exp_next', 'solved_strike',
                    'listed_strike', 'candidate_occ', 'n_listed_at_expiry',
                    'unidentified_reason'])
        w.writerows(mapping)
    n_unid = sum(1 for p in work if p['cand_raw'] is None)
    print(f'identified {len(work) - n_unid}/10 candidate contracts; '
          f'unidentified: {n_unid}', file=sys.stderr)

    rows = []
    for p in work:
        cp = 1 if p['dir'] == 'CALL' else -1
        row = {'week': p['week'], 'ticker': p['ticker'], 'dir': p['dir'],
               'recorded_arm_b_net': p['arm_b_net'],
               'recorded_status': p['status'],
               'cand_net_modeled_dv': float(p['cand_dv']['net_modeled']),
               'cand_entry_prem_modeled_dv':
                   float(p['cand_dv']['entry_premium_modeled']),
               'cand_exit_value_modeled_dv':
                   float(p['cand_dv']['exit_value_modeled']),
               'cand_net_modeled_grid':
                   float(p['cand_grid']['net_modeled'])}
        # ---- candidate
        if p['cand_raw'] is None:
            row['cand_unpriceable'] = p['unidentified']
        else:
            df = pull_cbbo('cbbo_cand', p, p['cand_raw'],
                           p['entry_dt'], p['exp_next_close'],
                           f"cbbo_cand_{p['week']}_{p['ticker']}_"
                           f"{p['dir']}.dbn")
            tcd = p['cand_grid']['touch_close_dt']
            res = price_one(
                df, p['entry_dt'],
                p['cand_grid']['touched'] == '1',
                datetime.fromisoformat(tcd) if tcd else None,
                p['exp_next_close'], G.SESSIONS[p['exp_next']][0],
                p['spot_exp_next'], p['cand_K'], cp)
            row['cand_occ'] = p['cand_raw'].replace(' ', '')
            row['cand_listed_strike'] = p['cand_K']
            row['cand_solved_strike'] = float(
                p['cand_grid']['strike_used'])
            row['cand_touched'] = p['cand_grid']['touched']
            row['cand_touch_close_dt'] = tcd
            if 'unpriceable' in res:
                row['cand_unpriceable'] = res['unpriceable']
            else:
                row.update({
                    'cand_entry_ask': res['entry_ask'],
                    'cand_entry_ts': res['entry_ts'],
                    'cand_exit_bid': res['exit_bid'],
                    'cand_exit_ts': res['exit_ts'],
                    'cand_exit_kind': res['exit_kind'],
                    'cand_net_real': res['net_real'],
                    'cand_flags': ';'.join(res['flags'])})
        # ---- baseline (recorded contract)
        braw = to_db(p['contract'])
        dfb = pull_cbbo('cbbo_base', p, braw, p['entry_dt'],
                        p['exp_same_close'],
                        f"cbbo_base_{p['week']}_{p['ticker']}_"
                        f"{p['dir']}.dbn")
        tcd = p['base_grid']['touch_close_dt']
        resb = price_one(
            dfb, p['entry_dt'], p['base_grid']['touched'] == '1',
            datetime.fromisoformat(tcd) if tcd else None,
            p['exp_same_close'], G.SESSIONS[p['exp_same']][0],
            p['spot_exp_same'], p['strike'], cp)
        row['base_occ'] = p['contract']
        row['base_touched'] = p['base_grid']['touched']
        if 'unpriceable' in resb:
            row['base_unpriceable'] = resb['unpriceable']
        else:
            row.update({
                'base_entry_ask': resb['entry_ask'],
                'base_exit_bid': resb['exit_bid'],
                'base_exit_kind': resb['exit_kind'],
                'base_net_real': resb['net_real'],
                'base_flags': ';'.join(resb['flags'])})
        rows.append(row)
        print(f"  {p['week']} {p['ticker']} {p['dir']}: "
              f"cand_net={row.get('cand_net_real')} "
              f"base_net={row.get('base_net_real')}", file=sys.stderr)

    (HERE / 'pull_log_dec21.json').write_text(json.dumps(
        {'avail_end': str(AVAIL_END), 'cap': CAP,
         'total_quoted': round(SPENT[0], 6), 'requests': PULL_LOG},
        indent=1))

    cols = ['week', 'ticker', 'dir', 'cand_occ', 'cand_listed_strike',
            'cand_solved_strike', 'cand_entry_ask', 'cand_entry_ts',
            'cand_touched', 'cand_touch_close_dt', 'cand_exit_bid',
            'cand_exit_ts', 'cand_exit_kind', 'cand_net_real',
            'cand_flags', 'cand_unpriceable', 'cand_net_modeled_dv',
            'cand_entry_prem_modeled_dv', 'cand_exit_value_modeled_dv',
            'cand_net_modeled_grid', 'base_occ', 'base_entry_ask',
            'base_touched', 'base_exit_bid', 'base_exit_kind',
            'base_net_real', 'base_flags', 'base_unpriceable',
            'recorded_arm_b_net', 'recorded_status']
    with open(HERE / 'reprice_dec21.csv', 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, '') for c in cols})

    # ------------------------------------------------------------ summary
    priced = [r for r in rows if 'cand_net_real' in r]
    unpriced = [r for r in rows if 'cand_net_real' not in r]
    summ = {'total_quoted_spend': round(SPENT[0], 6),
            'n_requests': len(PULL_LOG),
            'candidate_real': {'pooled': metrics(
                [r['cand_net_real'] for r in priced])},
            'candidate_unpriceable': [
                [r['week'], r['ticker'], r['dir'],
                 r.get('cand_unpriceable', '')] for r in unpriced]}
    for wk in WEEKS1:
        summ['candidate_real'][wk] = metrics(
            [r['cand_net_real'] for r in priced if r['week'] == wk])
    dv_nets = [r['cand_net_modeled_dv'] for r in rows]
    summ['candidate_modeled_dv_all10'] = metrics(dv_nets)
    summ['candidate_modeled_dv_priced'] = metrics(
        [r['cand_net_modeled_dv'] for r in priced])
    summ['candidate_modeled_grid_all10'] = metrics(
        [r['cand_net_modeled_grid'] for r in rows])
    if priced:
        hc = [r['cand_net_modeled_dv'] - r['cand_net_real']
              for r in priced]
        hc_e = [(r['cand_entry_ask'] - r['cand_entry_prem_modeled_dv'])
                * 100.0 for r in priced]
        hc_x = [(r['cand_exit_value_modeled_dv'] - r['cand_exit_bid'])
                * 100.0 for r in priced]
        summ['haircut'] = {
            'avg_total_per_pick': round(sum(hc) / len(hc), 2),
            'avg_entry_side': round(sum(hc_e) / len(hc_e), 2),
            'avg_exit_side': round(sum(hc_x) / len(hc_x), 2)}
    both = [r for r in rows
            if 'base_net_real' in r and r['recorded_arm_b_net'] is not None]
    summ['baseline_check'] = {
        'n_scored_and_priced': len(both),
        'real_total': round(sum(r['base_net_real'] for r in both), 2),
        'recorded_total': round(
            sum(r['recorded_arm_b_net'] for r in both), 2)}
    scored = [r for r in rows if r['recorded_arm_b_net'] is not None]
    summ['recorded_ledger_governed_dec21'] = {
        'n_scored': len(scored),
        'total': round(sum(r['recorded_arm_b_net'] for r in scored), 2),
        'unscored': [[r['week'], r['ticker'], r['dir']]
                     for r in rows if r['recorded_arm_b_net'] is None]}
    base_priced = [r for r in rows if 'base_net_real' in r]
    summ['baseline_real'] = {'pooled': metrics(
        [r['base_net_real'] for r in base_priced])}
    for wk in WEEKS1:
        summ['baseline_real'][wk] = metrics(
            [r['base_net_real'] for r in base_priced
             if r['week'] == wk])
    summ['flagged'] = [[r['week'], r['ticker'], r['dir'],
                        r.get('cand_flags', ''), r.get('base_flags', '')]
                       for r in rows
                       if r.get('cand_flags') or r.get('base_flags')]
    print(json.dumps(summ, indent=1))


if __name__ == '__main__':
    main()
