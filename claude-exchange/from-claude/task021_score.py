#!/usr/bin/env python3
"""Task 021 — Weeklies: when to cut a pick. FROZEN 2026-12-29 before any real quote existed (tested on synthetic quotes only).
Run (stdlib only):
  python3 -I task021_score.py --package ../from-quill/weeklies-keep-cap-remove-2026-12-29 --quotes task021_quotes [--bars bars_15m.json.gz]
  --quotes: directory written by task021_pull.py.  --bars: optional Alpaca 15-min bars {ticker: [{t,o,h,l,c}]}, adjustment=raw,
  feed=sip, 2026-10-19 -> 2026-12-24, all board tickers. Without it the two stock-based rules are skipped and said so.

POPULATION  The ten completed boards and selection exactly as in 2026-12-29-task020_keep_cap_remove.py (imported): every pick with a
  recorded ask enters the walk in board order. Three lists per board: GOVERNED (price cap $2,000, sector cap 2, size 10), TOP5 (same
  caps, size 5), BOARD (every pick with an ask).
PRICES  Entry = the recorded ask, $1.32 fee, per contract (as the record). Every exit = the quoted BID: the last cbbo-1m quote at or
  before the exit minute and no more than 30 minutes old, same session; otherwise the pick is UNPRICED for that rule (counted, $0).
TAKE PROFIT (all rules)  A pick with a recorded touch exits at the bid of the recorded touch minute (quote data; +/-2 minutes
  fallback as the recorded ruler), unless a cut fired at or before that minute. A cut forfeits any later touch.
RULES  (ET; a time cut applies only if the contract has not expired before it)
  REC      the RECORDED touch ruler re-priced from quotes: a touch at any time through expiry exits at the touch; a pick that never
           touches is valued at Wednesday 15:55. Reference only - NOT executable (on Wednesday nobody knows which picks will touch later).
  WED      no cut; picks untouched by Wednesday 15:55 are sold then (later touches forfeited). The executable version of REC.
  HOLD     no cut; untouched picks sold 15:55 on expiry day (12:55 on an early close)
  T_MON    sell untouched picks Monday 15:55        T_TUE12  Tuesday 12:00        T_TUE  Tuesday 15:55        T_WED12  Wednesday 12:00
  L25 / L40 / L50   sell at the first minute the bid is <= 75% / 60% / 50% of the recorded ask, at that bid; else as WED
  S50 / S100        sell at the end of the first 15-min RTH bar whose CLOSE is 0.5x / 1.0x the target distance against the pick; else as WED
  L40_TUE           L40, else T_TUE
SIZING  $10,000 per board split evenly over the list (fractional contracts); one-contract-each totals alongside.
REPORT  per rule x list: total, boards positive, worst board, early five / late five, one-each total, cuts fired, later touches
  forfeited, unpriced; then per board.  VALIDATION (printed first, no rule is tuned on it): quote-derived touch nets vs recorded
  touch nets, and quote-derived Wednesday nets vs recorded loser nets.  SPREAD: quoted bid/ask at Monday 10:30 by price band, and
  recorded ask vs quoted ask.  Nothing here authorizes anything live."""
import argparse, csv, gzip, importlib.util, json, os
from bisect import bisect_right
from datetime import datetime, timedelta, timezone, date
from pathlib import Path
from statistics import mean, median
from zoneinfo import ZoneInfo
ET = ZoneInfo('America/New_York'); UTC = timezone.utc; FEE = 1.32
HOL = {date(2026, 11, 26), date(2026, 12, 25)}; EARLYC = {date(2026, 11, 27), date(2026, 12, 24)}
def close_hm(d): return (12, 55) if d in EARLYC else (15, 55)
def is_sess(d): return d.weekday() < 5 and d not in HOL
def at(d, h, m): return datetime(d.year, d.month, d.day, h, m, tzinfo=ET)
def fnum(v):
    try: return float(v)
    except (TypeError, ValueError): return None

def load_k(package):
    import sys
    spec = importlib.util.spec_from_file_location('k', os.path.join(os.path.dirname(os.path.abspath(__file__)), '2026-12-29-task020_keep_cap_remove.py'))
    k = importlib.util.module_from_spec(spec); old = sys.argv; sys.argv = ['k', package]
    try: spec.loader.exec_module(k)
    finally: sys.argv = old
    return k

def enrich(k, pk, picks):
    """Attach touch time, expiry, entry spot and target to every pick."""
    meta = {}
    for p in json.load(open(pk / 'diversity' / 'priced.json')):
        if p.get('contract'):
            meta[(p['week'], p['contract'])] = dict(tt=datetime.fromtimestamp(p['touch_ts'], UTC) if p['status'] == 'WIN' and p.get('touch_ts') else None,
                                                   expiry=p['expiry'], spot=p.get('entry_price'), target=p.get('target'))
    b21 = {(q['t'], q['dir']): q for q in json.load(open(pk / 'boards' / 'board-2026-12-21.json'))['picks']}
    ts = {r['contract']: r for r in csv.DictReader(open(pk / 'touch-shadow' / 'weeks' / '2026-12-21' / 'per-pick.csv'))}
    for r in csv.DictReader(open(pk / 'hold-vs-touch' / 'weeks' / '2026-12-21' / 'per-pick.csv')):
        q = b21.get((r['ticker'], r['dir']), {}); t = ts.get(r['contract'], {})
        tt = datetime.strptime(t['touch_time_utc'], '%Y-%m-%d %H:%M').replace(tzinfo=UTC) if r['status'] == 'WIN' and t.get('touch_time_utc') else None
        meta[('2026-12-21', r['contract'])] = dict(tt=tt, expiry=r['expiry'], spot=q.get('entry'), target=fnum(r.get('target')) or q.get('target'))
    for p in picks:
        p.update(meta[(p['week'], p['contract'])]); p['exp_d'] = date.fromisoformat(p['expiry'])
    return picks

class Quotes:
    def __init__(self, qdir, weeks):
        self.q = {}
        for w in weeks:
            f = Path(qdir) / f'quotes_{w}.csv.gz'
            if not f.exists(): raise SystemExit(f'missing {f}')
            for r in csv.DictReader(gzip.open(f, 'rt')):
                self.q.setdefault((w, r['contract']), []).append((datetime.strptime(r['ts_utc'], '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=UTC), fnum(r['bid']), fnum(r['ask'])))
        for v in self.q.values(): v.sort(key=lambda x: x[0])
        self.t = {key: [x[0] for x in v] for key, v in self.q.items()}
    def row(self, p, when, stale=30):
        key = (p['week'], p['contract']); ts = self.t.get(key)
        if not ts: return None
        i = bisect_right(ts, when) - 1
        if i < 0: return None
        r = self.q[key][i]
        if when - r[0] > timedelta(minutes=stale) or r[0].astimezone(ET).date() != when.astimezone(ET).date(): return None
        return r
    def bid(self, p, when, stale=30):
        r = self.row(p, when, stale); return None if r is None else r[1]
    def first_below(self, p, level, start, end):
        for t, b, a in self.q.get((p['week'], p['contract']), []):
            if t <= start: continue
            if t > end: break
            if b is not None and b <= level: return t, b
        return None

def net(p, bid): return None if bid is None else (bid - p['ask']) * 100 - FEE

def exits(p, Q, bars):
    """Return {rule: (net or None, tag)}; tag in touch / cut / end / unpriced."""
    mon = date.fromisoformat(p['week']); entry = at(mon, 10, 30); wed = mon + timedelta(days=2)
    def sess_close(d): return at(d, *close_hm(d))
    wed_x = sess_close(wed) if wed <= p['exp_d'] else sess_close(p['exp_d'])
    exp_x = sess_close(p['exp_d'])
    tch = p['tt']; tbid = None
    if tch is not None:
        for off in (0, 1, -1, 2, -2):
            tbid = Q.bid(p, tch + timedelta(minutes=off), stale=1)
            if tbid is not None: break
    def finish(cut_time, cut_bid, end_time):
        """cut_time None -> no cut. Earliest of cut and touch; ties to the cut."""
        if cut_time is not None and (tch is None or cut_time <= tch):
            return (net(p, cut_bid), 'cut') if cut_bid is not None else (None, 'unpriced')
        if tch is not None and tch <= end_time:
            return (net(p, tbid), 'touch') if tbid is not None else (None, 'unpriced')
        b = Q.bid(p, end_time); return (net(p, b), 'end') if b is not None else (None, 'unpriced')
    out = {'WED': finish(None, None, wed_x), 'HOLD': finish(None, None, exp_x)}
    out['REC'] = ((net(p, tbid), 'touch') if tbid is not None else (None, 'unpriced')) if tch is not None else out['WED']
    for name, d, hm in (('T_MON', mon, None), ('T_TUE12', mon + timedelta(days=1), (12, 0)), ('T_TUE', mon + timedelta(days=1), None), ('T_WED12', wed, (12, 0))):
        if not is_sess(d) or d > p['exp_d']: out[name] = out['WED']; continue
        t = at(d, *(hm or close_hm(d))); out[name] = finish(t, Q.bid(p, t), t)
    for name, frac in (('L25', .75), ('L40', .60), ('L50', .50)):
        hit = Q.first_below(p, p['ask'] * frac, entry, wed_x)
        out[name] = finish(hit[0], hit[1], wed_x) if hit else out['WED']
    tue = mon + timedelta(days=1); tue_x = at(tue, *close_hm(tue))
    hit = Q.first_below(p, p['ask'] * .60, entry, tue_x)
    out['L40_TUE'] = finish(hit[0], hit[1], tue_x) if hit else out['T_TUE']
    for name, m in (('S50', .5), ('S100', 1.0)):
        if bars is None or p['spot'] is None or p['target'] is None or p['ticker'] not in bars: out[name] = (None, 'nobars'); continue
        if not any(x['t'].startswith(p['week']) for x in bars[p['ticker']]): out[name] = (None, 'nobars'); continue   # bars must cover this board
        level = p['spot'] - m * (p['target'] - p['spot']); up = p['target'] > p['spot']; hit = None
        for b in bars[p['ticker']]:
            t0 = datetime.fromisoformat(b['t'].replace('Z', '+00:00')); t1 = t0 + timedelta(minutes=15); e = t0.astimezone(ET)
            if t0 < entry or t1 > wed_x: continue
            if (e.hour, e.minute) < (9, 30) or t1.astimezone(ET) > at(e.date(), *close_hm(e.date())) + timedelta(minutes=5): continue
            if (b['c'] <= level) if up else (b['c'] >= level): hit = t1; break
        out[name] = finish(hit, Q.bid(p, hit), wed_x) if hit else out['WED']
    return out

def main():
    a = argparse.ArgumentParser(); a.add_argument('--package', required=True); a.add_argument('--quotes', required=True); a.add_argument('--bars'); a = a.parse_args()
    k = load_k(a.package); pk = Path(a.package)
    picks = enrich(k, pk, k.load()); Q = Quotes(a.quotes, k.WEEKS)
    bars = json.load(gzip.open(a.bars, 'rt')) if a.bars else None
    RULES = ['REC', 'WED', 'HOLD', 'T_MON', 'T_TUE12', 'T_TUE', 'T_WED12', 'L25', 'L40', 'L50', 'L40_TUE', 'S50', 'S100']
    live = [p for p in picks if p['ask']]
    for p in live: p['x'] = exits(p, Q, bars)
    print('== COVERAGE  picks with an ask', len(live), '| contracts with any quote', sum(1 for p in live if (p['week'], p['contract']) in Q.q))
    # ---- validation
    d1 = [abs(p['x']['REC'][0] - p['touch']) for p in live if p['status'] == 'WIN' and p['touch'] is not None and p['x']['REC'][1] == 'touch' and p['x']['REC'][0] is not None]
    print(f"== VALIDATION  touch exits: n {len(d1)}  median |quote-derived - recorded| ${median(d1) if d1 else 0:.2f}  within $5: {sum(1 for x in d1 if x <= 5)}  over $25: {sum(1 for x in d1 if x > 25)}")
    d2 = [abs(p['x']['WED'][0] - p['touch']) for p in live if p['status'] == 'LOSS' and p['touch'] is not None and p['x']['WED'][0] is not None]
    print(f"               Wednesday exits (recorded losers): n {len(d2)}  median |diff| ${median(d2) if d2 else 0:.2f}  within $5: {sum(1 for x in d2 if x <= 5)}  over $25: {sum(1 for x in d2 if x > 25)}")
    newly = sum(1 for p in live if p['touch'] is None and p['x']['REC'][0] is not None)
    print(f"               picks unpriced on the record but priced from quotes under REC: {newly}; still unpriced: {sum(1 for p in live if p['x']['REC'][0] is None)}")
    # ---- spread at entry
    print('== SPREAD at Monday 10:30 ET (quoted)  band | n | mean ask | mean bid | half-spread $/contract | half-spread % of mid | recorded ask - quoted ask')
    def band(c): return '<$500' if c < 500 else '$500-1k' if c < 1000 else '$1k-2k' if c < 2000 else '>$2k'
    g = {}
    for p in live:
        r = Q.row(p, at(date.fromisoformat(p['week']), 10, 30), stale=10)
        if r and r[1] is not None and r[2] is not None and r[2] > 0: g.setdefault(band(p['ask'] * 100), []).append((r[2], r[1], p['ask']))
    for b in ('<$500', '$500-1k', '$1k-2k', '>$2k'):
        v = g.get(b, [])
        if v: print(f"   {b:8s} | {len(v):3d} | {mean(x[0] for x in v):6.2f} | {mean(x[1] for x in v):6.2f} | {mean((x[0] - x[1]) * 50 for x in v):7.1f} | {100 * mean((x[0] - x[1]) / (x[0] + x[1]) for x in v):5.1f}% | {mean(x[2] - x[0] for x in v):+.2f}")
    # ---- rules
    for lname, sel in (('GOVERNED top-10 (cap $2,000, sector 2)', lambda u: k.walk(u, 2, 2000, 10)), ('TOP5 (same caps)', lambda u: k.walk(u, 2, 2000, 5)), ('BOARD (every pick with an ask)', lambda u: u)):
        print(f'== {lname}   sizing: $10k per board, even split')
        print('   rule     |   total  boards+  worst   early    late | 1-each | cuts  forfeited-touches  unpriced | per board')
        lists = {w: sel(k.universe(picks, w, 'touch', 'U2')) for w in k.WEEKS}
        for rule in RULES:
            if any(p['x'][rule][1] == 'nobars' for w in k.WEEKS for p in lists[w]): print(f'   {rule:8s} | skipped: underlying bars missing for at least one pick on this list'); continue
            pb, one, cuts, forf, unp = {}, 0.0, 0, 0, 0
            for w in k.WEEKS:
                s = lists[w]; alloc = k.BAL / len(s) if s else 0; tot = 0.0
                for p in s:
                    n, tag = p['x'][rule]
                    if n is None: unp += 1; continue
                    tot += alloc / (p['ask'] * 100) * n; one += n
                    if tag == 'cut':
                        cuts += 1
                        if p['tt'] is not None: forf += 1
                pb[w] = tot
            t = sum(pb.values())
            print(f"   {rule:8s} | {t:7.0f}  {sum(1 for v in pb.values() if v > 0):2d}/10  {min(pb.values()):6.0f} {sum(v for w, v in pb.items() if w in k.EARLY):7.0f} {sum(v for w, v in pb.items() if w not in k.EARLY):7.0f} | {one:6.0f} | {cuts:4d}  {forf:4d}  {unp:4d} | " + ' '.join(f'{pb[w]:6.0f}' for w in k.WEEKS))
if __name__ == '__main__': main()
