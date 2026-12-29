#!/usr/bin/env python3
"""Task 020 — Weeklies keep / cap / remove (Claude, FROZEN 2026-12-29 before any output was produced).

Run:  python3 -I 2026-12-29-task020_keep_cap_remove.py ../from-quill/weeklies-keep-cap-remove-2026-12-29
Inputs: only files in that package. No network. Output to stdout.

POPULATION  Ten completed boards. Nine (2026-10-19 .. 2026-12-14) from diversity/priced.json
  (entry_ask, naked_touch_net, naked_hold_net), board order from diversity/boards via the scorer's
  order_map precedence (board_rank, else cost_rank, else quality_rank). 2026-12-21 from
  hold-vs-touch/weeks/2026-12-21/per-pick.csv, order from boards/board-2026-12-21.json board_rank.
  Dec-14 hold nets: priced.json carries 3 (the lookback fill file is not in the package); hold-vs-touch
  Dec-14 values are filled in where present, and Dec-14 is EXCLUDED from every hold table (incomplete).
  So: touch ruler = 10 boards, hold ruler = 9 boards. Sectors: code/board_flags.py SECTORS (imported).
RULERS  touch = recorded touch net (wins exit at touch-minute bid, losers at Wednesday close);
  hold = recorded hold-to-expiry net. Per contract, after $1.32, entry at the recorded ask.
SIZING  Primary: the rule's own $10,000 per board split evenly across selected picks, fractional
  contracts (scorer pnl_z1f). Secondary: one contract each.
SELECTION UNIVERSES
  U1 "scorer"   = the scorer's discipline: only picks with a recorded ask AND a priced outcome on the
                  ruler enter the walk. Used for the parity check. It uses hindsight (unpriced picks
                  vanish and the next pick takes the slot).
  U2 "decision" = PRIMARY: every pick with a recorded ask enters the walk (what is knowable Monday);
                  a selected pick with no priced outcome contributes $0 and is counted as unpriced.
RULE GRID (45)  price cap {none, 1000, 1500, 2000, 3000} x sector cap {none, 2, 3} x list size {5, 10, 15};
  walk in board order, skip ask*100 > price cap, skip if sector already at cap, stop at list size.
BENCHMARK  20,000 random same-size draws per rule (seed 20261229): for each board draw `size` picks
  uniformly from that board's U2 universe, same sizing; report the share of draws the rule beats.
SPLITS  per board; per ordering era (quality / cost / board_rank); early five boards vs late five.
KEEP / REMOVE (whole board, all priced picks, both rulers)  groups: sector, price band, direction,
  and names with >= 6 appearances. Metric: mean return on premium (net / (ask*100)).
  REMOVE flag (pre-specified): n >= 8 AND mean return negative on touch in BOTH early and late halves
  AND negative on hold overall.  KEEP flag: n >= 8 AND positive on touch in both halves AND hold >= 0.
PARITY  U1, price cap 1000, sector cap none / 2, size 10, nine boards, touch must reproduce the
  2026-12-22 adoption note: +$12,988.16 uncapped, +$17,095.43 capped.
"""
import csv, importlib.util, json, random, sys
from pathlib import Path
from statistics import mean
PK = Path(sys.argv[1])
spec = importlib.util.spec_from_file_location('board_flags', PK / 'code' / 'board_flags.py')
BF = importlib.util.module_from_spec(spec); spec.loader.exec_module(BF)
sector_of = BF.sector_of
ERA = {'2026-10-19': 'quality', '2026-10-26': 'quality', '2026-11-02': 'cost', '2026-11-09': 'cost',
       '2026-11-16': 'cost', '2026-11-23': 'cost', '2026-11-30': 'board_rank', '2026-12-07': 'board_rank',
       '2026-12-14': 'board_rank', '2026-12-21': 'board_rank'}
WEEKS = sorted(ERA); EARLY = set(WEEKS[:5]); HOLD_WEEKS = [w for w in WEEKS if w != '2026-12-14']
BAL = 10000.0

def fnum(v):
    try: return float(v)
    except (TypeError, ValueError): return None

def order_map(board):
    nats = [r['native'] for r in board.get('rows') or [] if (r.get('native') or {}).get('contract')]
    o = {}
    if any(n.get('board_rank') is not None for n in nats):
        for n in nats: o[n['contract']['symbol']] = (0, n['board_rank'], '')
    elif any(n.get('cost_rank') is not None for n in nats):
        for n in nats:
            o[n['contract']['symbol']] = (0, n['cost_rank'], '') if n.get('cost_rank') is not None else (1, 0, n['ticker'])
    else:
        for n in nats: o[n['contract']['symbol']] = (0, n['quality_rank'], '')
    return o

def load():
    picks = []
    hvt14 = {r['contract']: fnum(r['hold_net']) for r in csv.DictReader(open(PK / 'hold-vs-touch/weeks/2026-12-14/per-pick.csv'))}
    order = {}
    for wk in WEEKS[:9]:
        order.update(order_map(json.load(open(PK / 'diversity' / 'boards' / f'board_{wk}.json'))))
    for p in json.load(open(PK / 'diversity' / 'priced.json')):
        if not p.get('contract'):
            continue
        hold = p.get('naked_hold_net')
        if hold is None and p['week'] == '2026-12-14': hold = hvt14.get(p['contract'])
        picks.append({'week': p['week'], 'ticker': p['ticker'], 'dir': p['dir'], 'contract': p['contract'],
                      'ask': p.get('entry_ask') or None, 'touch': p.get('naked_touch_net'), 'hold': hold,
                      'status': p['status'], 'ord': order.get(p['contract'], (2, 0, p['ticker']))})
    b21 = {(q['t'], q['dir']): q for q in json.load(open(PK / 'boards' / 'board-2026-12-21.json'))['picks']}
    for r in csv.DictReader(open(PK / 'hold-vs-touch/weeks/2026-12-21/per-pick.csv')):
        q = b21.get((r['ticker'], r['dir']))
        picks.append({'week': r['week'], 'ticker': r['ticker'], 'dir': r['dir'], 'contract': r['contract'],
                      'ask': fnum(r['entry_ask']) or None, 'touch': fnum(r['touch_net']), 'hold': fnum(r['hold_net']),
                      'status': r['status'],
                      'ord': (0, q['board_rank'], '') if q and q.get('board_rank') is not None else (2, 0, r['ticker'])})
    for p in picks: p['sector'] = sector_of(p['ticker'])
    return picks

def walk(rows, sector_cap, price_cap, size):
    out, sec = [], {}
    for p in rows:
        if len(out) >= size: break
        if price_cap is not None and p['ask'] * 100 > price_cap: continue
        if sector_cap is not None and sec.get(p['sector'], 0) >= sector_cap: continue
        out.append(p); sec[p['sector']] = sec.get(p['sector'], 0) + 1
    return out

def z1f(sel, ruler):
    if not sel: return 0.0
    a = BAL / len(sel)
    return sum(a / (p['ask'] * 100) * p[ruler] for p in sel if p[ruler] is not None)

def one_each(sel, ruler): return sum(p[ruler] for p in sel if p[ruler] is not None)

def universe(picks, wk, ruler, mode):
    rows = [p for p in picks if p['week'] == wk and p['ask'] and (mode == 'U2' or p[ruler] is not None)]
    return sorted(rows, key=lambda p: p['ord'])

def main():
    picks = load()
    print('== POPULATION'); print('picks', len(picks))
    for wk in WEEKS:
        x = [p for p in picks if p['week'] == wk]
        print(f"  {wk} {ERA[wk]:10s} n {len(x)}  ask {sum(1 for p in x if p['ask'])}  touch-priced {sum(1 for p in x if p['ask'] and p['touch'] is not None)}  hold-priced {sum(1 for p in x if p['ask'] and p['hold'] is not None)}  unranked {sum(1 for p in x if p['ord'][0] == 2)}")
    print('== PARITY (U1, price cap 1000, size 10, nine boards, touch)')
    for sc, want in ((None, 12988.16), (2, 17095.43)):
        tot = sum(z1f(walk(universe(picks, wk, 'touch', 'U1'), sc, 1000, 10), 'touch') for wk in WEEKS[:9])
        print(f'  sector cap {sc}: {tot:.2f}  (adoption note {want:.2f})  diff {tot - want:+.2f}')
    PCS = (None, 1000, 1500, 2000, 3000); SCS = (None, 2, 3); NS = (5, 10, 15)
    rng = random.Random(20261229)
    for ruler, weeks in (('touch', WEEKS), ('hold', HOLD_WEEKS)):
        uni = {wk: universe(picks, wk, ruler, 'U2') for wk in weeks}
        rand = {}
        for n in NS:
            tots = [0.0] * 20000
            for wk in weeks:
                u = uni[wk]
                for i in range(20000): tots[i] += z1f(rng.sample(u, min(n, len(u))), ruler)
            rand[n] = tots
        print(f'== RULE GRID  ruler={ruler}  boards={len(weeks)}  universe=U2  sizing=$10k even split per board')
        print('  price  sector size |   total  boards+  worst   early    late | quality    cost boardrk | 1-each  unpriced | beats-random% | per board')
        rows = []
        for pc in PCS:
            for sc in SCS:
                for n in NS:
                    pb, oe, unp = {}, 0.0, 0
                    for wk in weeks:
                        sel = walk(uni[wk], sc, pc, n)
                        pb[wk] = z1f(sel, ruler); oe += one_each(sel, ruler); unp += sum(1 for p in sel if p[ruler] is None)
                    tot = sum(pb.values())
                    er = {e: sum(v for w, v in pb.items() if ERA[w] == e) for e in ('quality', 'cost', 'board_rank')}
                    beats = 100 * sum(1 for t in rand[n] if t < tot) / 20000
                    rows.append((pc, sc, n, tot))
                    print(f"  {str(pc):>5s} {str(sc):>6s} {n:4d} | {tot:7.0f}  {sum(1 for v in pb.values() if v > 0):2d}/{len(weeks)}  {min(pb.values()):6.0f} {sum(v for w, v in pb.items() if w in EARLY):7.0f} {sum(v for w, v in pb.items() if w not in EARLY):7.0f} | {er['quality']:7.0f} {er['cost']:7.0f} {er['board_rank']:7.0f} | {oe:6.0f}  {unp:3d} | {beats:5.1f} | " + ' '.join(f'{pb[w]:6.0f}' for w in weeks))
        print(f'  random-draw means: ' + ', '.join(f'size {n}: {mean(rand[n]):.0f}' for n in NS))
        print('  marginal means over the grid (total $):')
        for nm, idx, vals in (('price cap', 0, PCS), ('sector cap', 1, SCS), ('list size', 2, NS)):
            print('    ' + nm + ': ' + '  '.join(f'{v}: {mean(r[3] for r in rows if r[idx] == v):.0f}' for v in vals))
    print('== KEEP / REMOVE  (whole board, priced picks; return on premium = net / (ask*100))')
    def band(a):
        c = a * 100
        return '<$500' if c < 500 else '$500-1k' if c < 1000 else '$1k-2k' if c < 2000 else '$2k-3k' if c < 3000 else '>$3k'
    def stat(x, ruler, weeks=None):
        v = [p[ruler] / (p['ask'] * 100) for p in x if p['ask'] and p[ruler] is not None and (weeks is None or p['week'] in weeks)]
        return (len(v), 100 * mean(v)) if v else (0, None)
    def f(t): return '   n/a' if t[1] is None else f'{t[1]:6.1f}'
    groups = [('sector', lambda p: p['sector']), ('price band', lambda p: band(p['ask']) if p['ask'] else None),
              ('direction', lambda p: p['dir']), ('era', lambda p: ERA[p['week']]), ('name (>=6)', lambda p: p['ticker'])]
    for gname, key in groups:
        print(f'  -- by {gname}:  group | n touch | touch% all / early / late | win% | n hold | hold% | $ touch 1-each | $ hold 1-each | boards+ touch | flag')
        ks = {}
        for p in picks:
            k = key(p)
            if k is not None and p['ask']: ks.setdefault(k, []).append(p)
        out = []
        for k, x in ks.items():
            if gname.startswith('name') and len(x) < 6: continue
            ta, te, tl = stat(x, 'touch'), stat(x, 'touch', EARLY), stat(x, 'touch', set(WEEKS) - EARLY)
            hx = [p for p in x if p['week'] != '2026-12-14']; ha = stat(hx, 'hold')
            tp = [p for p in x if p['touch'] is not None]
            bp = sum(1 for w in WEEKS if sum(p['touch'] for p in tp if p['week'] == w) > 0); bn = len({p['week'] for p in tp})
            flag = ''
            if ta[0] >= 8 and te[1] is not None and tl[1] is not None and ha[1] is not None:
                if te[1] < 0 and tl[1] < 0 and ha[1] < 0: flag = 'REMOVE'
                elif te[1] > 0 and tl[1] > 0 and ha[1] >= 0: flag = 'KEEP'
            win = 100 * sum(1 for p in tp if p['status'] == 'WIN') / len(tp) if tp else 0
            out.append((ta[1] if ta[1] is not None else 0, f"    {str(k):24s} | {ta[0]:3d} | {f(ta)} / {f(te)} / {f(tl)} | {win:3.0f} | {ha[0]:3d} | {f(ha)} | {sum(p['touch'] for p in tp):8.0f} | {sum(p['hold'] for p in hx if p['hold'] is not None):8.0f} | {bp}/{bn} | {flag}"))
        for _, line in sorted(out, key=lambda t: -t[0]): print(line)
    print('== UNPRICED  picks with an ask but no touch net, by board:', {wk: sum(1 for p in picks if p['week'] == wk and p['ask'] and p['touch'] is None) for wk in WEEKS})

if __name__ == '__main__':
    main()
