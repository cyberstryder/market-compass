"""Task 020 add-on (written AFTER the frozen run's output was seen — post-hoc, labelled as such).
Question: do name / sector results persist? Classify on the early five boards only, score on the late five.
Also: governed rule (cap 2000, sector 2, size 10) on the late five boards with early-half losers removed.
Run: python3 -I this.py ../from-quill/weeklies-keep-cap-remove-2026-12-29"""
import sys, os, importlib.util
from statistics import mean
spec = importlib.util.spec_from_file_location('k', os.path.join(os.path.dirname(os.path.abspath(__file__)), '2026-12-29-task020_keep_cap_remove.py'))
k = importlib.util.module_from_spec(spec); spec.loader.exec_module(k)
P = k.load(); LATE = [w for w in k.WEEKS if w not in k.EARLY]
def ret(p, r): return p[r] / (p['ask'] * 100)
def rank(v):
    s = sorted(range(len(v)), key=lambda i: v[i]); r = [0] * len(v)
    for j, i in enumerate(s): r[i] = j
    return r
def spearman(a, b):
    ra, rb = rank(a), rank(b); ma, mb = mean(ra), mean(rb)
    return sum((x - ma) * (y - mb) for x, y in zip(ra, rb)) / (sum((x - ma) ** 2 for x in ra) * sum((y - mb) ** 2 for y in rb)) ** .5
for ruler in ('touch', 'hold'):
    for gname, key in (('name', lambda p: p['ticker']), ('sector', lambda p: p['sector']), ('direction', lambda p: p['dir'])):
        g = {}
        for p in P:
            if p['ask'] and p[ruler] is not None and not (ruler == 'hold' and p['week'] == '2026-12-14'):
                g.setdefault(key(p), {'e': [], 'l': []})['e' if p['week'] in k.EARLY else 'l'].append(ret(p, ruler))
        ok = {n: v for n, v in g.items() if len(v['e']) >= 3 and len(v['l']) >= 3}
        e = [mean(v['e']) for v in ok.values()]; l = [mean(v['l']) for v in ok.values()]
        neg = [n for n, v in ok.items() if mean(v['e']) < 0]; pos = [n for n in ok if n not in neg]
        ln = [x for n in neg for x in ok[n]['l']]; lp = [x for n in pos for x in ok[n]['l']]
        print(f"{ruler:5s} by {gname:9s}: groups {len(ok):2d}  rank corr early vs late {spearman(e, l) if len(ok) > 2 else float('nan'):+.2f} | early-losers ({len(neg)}) late mean {100 * mean(ln) if ln else float('nan'):6.1f}%  n {len(ln)} | early-winners ({len(pos)}) late mean {100 * mean(lp) if lp else float('nan'):6.1f}%  n {len(lp)}")
# governed rule on late boards, with exclusions learned on early boards only
def early_losers(key, ruler='touch', nmin=3):
    g = {}
    for p in P:
        if p['week'] in k.EARLY and p['ask'] and p[ruler] is not None: g.setdefault(key(p), []).append(ret(p, ruler))
    return {n for n, v in g.items() if len(v) >= nmin and mean(v) < 0}
ex_names = early_losers(lambda p: p['ticker']); ex_sec = early_losers(lambda p: p['sector'], nmin=8)
print('excluded sectors (early-half touch losers):', sorted(ex_sec)); print('excluded names:', len(ex_names))
for ruler in ('touch', 'hold'):
    weeks = [w for w in LATE if not (ruler == 'hold' and w == '2026-12-14')]
    for label, filt in (('governed rule as is', lambda p: True), ('minus early-loser names', lambda p: p['ticker'] not in ex_names), ('minus early-loser sectors', lambda p: p['sector'] not in ex_sec), ('PUTs only', lambda p: p['dir'] == 'PUT'), ('CALLs only', lambda p: p['dir'] == 'CALL')):
        pb = [k.z1f(k.walk([p for p in k.universe(P, w, ruler, 'U2') if filt(p)], 2, 2000, 10), ruler) for w in weeks]
        print(f"  late boards, {ruler:5s}, {label:26s}: total {sum(pb):7.0f} | " + ' '.join(f'{x:6.0f}' for x in pb))
# calls vs puts by board, whole board, touch
print('whole board by direction per board (touch, mean return on premium %, n):')
for w in k.WEEKS:
    o = []
    for d in ('CALL', 'PUT'):
        v = [ret(p, 'touch') for p in P if p['week'] == w and p['dir'] == d and p['ask'] and p['touch'] is not None]
        o.append(f"{d} {100 * mean(v) if v else 0:6.1f}% n {len(v):2d}")
    print('  ', w, ' | '.join(o))
