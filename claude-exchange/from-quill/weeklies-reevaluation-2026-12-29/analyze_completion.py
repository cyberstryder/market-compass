#!/usr/bin/env python3
"""Completion analysis digest (2026-12-31) — read-only.

Reads the full 4-board frozen grid outputs, the daily-vol companion,
the RTH-only companion, and both reprice legs, and prints every
figure RESULTS.md's completion section needs, computed directly
from those files. Changes nothing.
"""
import csv
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
WEEKS = ['2026-11-30', '2026-12-07', '2026-12-14', '2026-12-21']


def load(name):
    with open(HERE / name) as f:
        return {(r['cell'], r['view']): r for r in csv.DictReader(f)}


def cell_summary(tbl, view='governed'):
    out = {}
    base = tbl[('baseline', view)]
    base_exp = float(base['expectancy_modeled'])
    for (cid, v), r in tbl.items():
        if v != view:
            continue
        boards = [float(r[f'net_{wk}']) for wk in WEEKS]
        out[cid] = {
            'n': int(r['n']), 'total': float(r['total_net_modeled']),
            'exp': float(r['expectancy_modeled']),
            'pf': r['pf_modeled'], 'win': r['win_pct_modeled'],
            'boards': boards, 'boards_pos': sum(1 for b in boards if b > 0),
            'beats_baseline': float(r['expectancy_modeled']) > base_exp,
            'candidate': (cid != 'baseline'
                          and float(r['expectancy_modeled']) > 0
                          and sum(1 for b in boards if b > 0) >= 3
                          and float(r['expectancy_modeled']) > base_exp),
        }
    return out


def main():
    frozen = load('grid_results.csv')
    dv = load('grid_results_dailyvol.csv')
    rth = load('grid_results_rth.csv')
    val = json.load(open(HERE / 'validation.json'))

    digest = {'validation': {
        'gate1a': val['gate1a_15min_reproduction'],
        'gate1b_n': val['gate1b_hourly_close_vs_record']['n'],
        'gate1b_hourly': val['gate1b_hourly_close_vs_record']
            ['hourly_close_touches'],
        'gate1b_recorded': val['gate1b_hourly_close_vs_record']
            ['recorded_touches_same_population'],
        'gate1b_n_diffs': len(val['gate1b_hourly_close_vs_record']
                              ['differences']),
        'gate1b_diffs': val['gate1b_hourly_close_vs_record']
            ['differences'],
        'gate3': val['gate3_accounting'],
        'recorded': val['recorded'],
        'gate2': val['gate2_modeled_vs_recorded'],
    }}

    # identical-picks modeled-vs-recorded gap (gate 2 expanded)
    per = {}
    with open(HERE / 'per_pick_grid.csv') as f:
        for r in csv.DictReader(f):
            if r['cell'] == 'baseline':
                per[(r['week'], r['ticker'], r['dir'])] = \
                    float(r['net_modeled'])
    # recorded arm_b from the shadow ledgers via grid.py assembly is in
    # validation only in aggregate; recompute from unscored+validation:
    # use run_full_out.json's validation block if present
    try:
        runout = json.load(open(HERE / 'run_full_out.json'))
        digest['runout_baseline_all'] = runout.get('baseline_all')
        digest['runout_baseline_gov'] = runout.get('baseline_governed')
    except Exception as e:
        digest['runout_err'] = str(e)

    for name, tbl in (('frozen', frozen), ('dailyvol', dv),
                      ('rth', rth)):
        for view in ('governed', 'all'):
            cs = cell_summary(tbl, view)
            cands = [c for c, s in cs.items() if s['candidate']]
            top = max((s['exp'], c) for c, s in cs.items()
                      if c != 'baseline')
            digest[f'{name}_{view}'] = {
                'baseline': cs['baseline'], 'candidates': cands,
                'n_candidates': len(cands),
                'top_cell': {'cell': top[1], **cs[top[1]]},
                'cells': cs}

    # RTH vs frozen diffs (governed + all), per cell
    diffs = []
    for (cid, view), r in frozen.items():
        rr = rth[(cid, view)]
        d = float(rr['total_net_modeled']) - float(r['total_net_modeled'])
        if abs(d) > 0.005:
            diffs.append({'cell': cid, 'view': view,
                          'frozen_total': float(r['total_net_modeled']),
                          'rth_total': float(rr['total_net_modeled']),
                          'diff': round(d, 2),
                          'frozen_boards': [float(r[f'net_{wk}'])
                                            for wk in WEEKS],
                          'rth_boards': [float(rr[f'net_{wk}'])
                                         for wk in WEEKS]})
    digest['rth_diffs'] = diffs

    # reprice: combine 3-board + dec21 legs
    def reprice_rows(name):
        with open(HERE / name) as f:
            return list(csv.DictReader(f))
    try:
        r3 = reprice_rows('reprice_3boards.csv')
        r1 = reprice_rows('reprice_dec21.csv')
        def agg(rows, key):
            nets = [float(r[key]) for r in rows
                    if r.get(key) not in ('', None)]
            tot = sum(nets)
            pos = sum(x for x in nets if x > 0)
            neg = sum(x for x in nets if x < 0)
            return {'n': len(nets), 'total': round(tot, 2),
                    'exp': round(tot / len(nets), 2) if nets else None,
                    'pf': round(pos / abs(neg), 3) if neg else None,
                    'win_pct': round(100.0 * sum(1 for x in nets
                                                 if x > 0)
                                     / len(nets), 1) if nets else None}
        digest['reprice'] = {
            'cand_3boards': agg(r3, 'cand_net_real'),
            'cand_dec21': agg(r1, 'cand_net_real'),
            'cand_4boards': agg(r3 + r1, 'cand_net_real'),
            'base_3boards': agg(r3, 'base_net_real'),
            'base_dec21': agg(r1, 'base_net_real'),
            'base_4boards': agg(r3 + r1, 'base_net_real'),
            'cand_dec21_per_pick': [
                [r['week'], r['ticker'], r['dir'],
                 r.get('cand_net_real'), r.get('cand_exit_kind'),
                 r.get('cand_flags'), r.get('cand_unpriceable')]
                for r in r1],
            'base_dec21_per_pick': [
                [r['week'], r['ticker'], r['dir'],
                 r.get('base_net_real'), r.get('base_exit_kind'),
                 r.get('base_flags'), r.get('base_unpriceable')]
                for r in r1],
            'dec21_unpriceable': [
                [r['week'], r['ticker'], r['dir'],
                 r.get('cand_unpriceable'), r.get('base_unpriceable')]
                for r in r1 if r.get('cand_unpriceable')
                or r.get('base_unpriceable')],
            'dec21_recorded': [
                [r['ticker'], r['dir'], r['recorded_status'],
                 r['recorded_arm_b_net']] for r in r1],
        }
        log1 = json.load(open(HERE / 'pull_log_dec21.json'))
        log3 = json.load(open(HERE / 'pull_log.json'))
        digest['reprice']['spend_dec21'] = log1['total_quoted']
        digest['reprice']['spend_3boards'] = log3['total_quoted']
        digest['reprice']['n_requests_dec21'] = len(log1['requests'])
    except FileNotFoundError as e:
        digest['reprice'] = {'missing': str(e)}

    print(json.dumps(digest, indent=1))


if __name__ == '__main__':
    main()
