"""Task 021 add-on (post-hoc, written after Quill's Task 021 output was read). Recorded data only, no quotes.
Rule TPH = take profit at the touch whenever it comes (recorded touch net); a pick that never touches is held to expiry
(recorded hold net). Missing values are shown two ways: counted $0 (as the frozen score did) and counted as a total loss
of premium (-100%, the worst case). This is the executable 'never cut' baseline the frozen HOLD row was meant to be:
the frozen HOLD row counts no-bid-at-expiry picks as $0, which flatters it.
Run: python3 -I this.py ../from-quill/weeklies-keep-cap-remove-2026-12-29"""
import sys, os, importlib.util
spec = importlib.util.spec_from_file_location('k', os.path.join(os.path.dirname(os.path.abspath(__file__)), '2026-12-29-task020_keep_cap_remove.py'))
k = importlib.util.module_from_spec(spec); spec.loader.exec_module(k)
P = k.load()
def val(p, worst):
    if p['status'] == 'WIN': v = p['touch']
    elif p['status'] == 'LOSS': v = p['hold']
    else: v = None                       # UNRESOLVED / OPEN on the record
    if v is None: return (-(p['ask'] * 100) - 1.32 if worst else 0.0), True
    return v, False
for lname, sel in (('GOVERNED top-10', lambda u: k.walk(u, 2, 2000, 10)), ('TOP5', lambda u: k.walk(u, 2, 2000, 5)), ('BOARD', lambda u: u)):
    for worst in (False, True):
        pb, miss, one = {}, 0, 0.0
        for w in k.WEEKS:
            s = sel(k.universe(P, w, 'touch', 'U2')); a = k.BAL / len(s); t = 0.0
            for p in s:
                v, m = val(p, worst); miss += m; t += a / (p['ask'] * 100) * v; one += v
            pb[w] = t
        print(f"{lname:16s} TPH missing={'-100%' if worst else '$0   '} | total {sum(pb.values()):7.0f}  boards+ {sum(1 for v in pb.values() if v > 0)}/10  worst {min(pb.values()):6.0f}  early {sum(v for w, v in pb.items() if w in k.EARLY):7.0f}  late {sum(v for w, v in pb.items() if w not in k.EARLY):7.0f} | 1-each {one:7.0f} | missing {miss} | " + ' '.join(f'{pb[w]:6.0f}' for w in k.WEEKS))
