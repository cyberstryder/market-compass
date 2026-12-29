"""Task 020 add-on 2 (post-hoc, after the frozen output was seen). Does the ORDERING matter?
Re-walk the nine diversity boards under each rank field the board payload carries
(quality_rank / cost_rank / board_rank), governed rule (cap 2000, sector 2) at sizes 5 and 10, touch and hold.
Run: python3 -I this.py ../from-quill/weeklies-keep-cap-remove-2026-12-29"""
import sys, os, json, importlib.util
from pathlib import Path
spec = importlib.util.spec_from_file_location('k', os.path.join(os.path.dirname(os.path.abspath(__file__)), '2026-12-29-task020_keep_cap_remove.py'))
k = importlib.util.module_from_spec(spec); spec.loader.exec_module(k)
PK = Path(sys.argv[1]); P = k.load(); W9 = k.WEEKS[:9]
ranks = {}
for wk in W9:
    b = json.load(open(PK / 'diversity' / 'boards' / f'board_{wk}.json'))
    nats = [r['native'] for r in b['rows'] if (r.get('native') or {}).get('contract')]
    print(wk, k.ERA[wk], 'natives', len(nats), {f: sum(1 for n in nats if n.get(f) is not None) for f in ('quality_rank', 'cost_rank', 'board_rank', 'quality_score')})
    for n in nats: ranks[n['contract']['symbol']] = n
for ruler in ('touch', 'hold'):
    weeks = [w for w in W9 if not (ruler == 'hold' and w == '2026-12-14')]
    for size in (5, 10):
        for f in ('actual', 'quality_rank', 'cost_rank', 'board_rank'):
            pb = []
            for wk in weeks:
                u = [p for p in P if p['week'] == wk and p['ask']]
                if f == 'actual': u.sort(key=lambda p: p['ord'])
                else:
                    if sum(1 for p in u if ranks.get(p['contract'], {}).get(f) is not None) < len(u) * 0.8: pb.append(None); continue
                    u.sort(key=lambda p: (ranks.get(p['contract'], {}).get(f) is None, ranks.get(p['contract'], {}).get(f) or 0, p['ticker']))
                pb.append(k.z1f(k.walk(u, 2, 2000, size), ruler))
            v = [x for x in pb if x is not None]
            print(f"  {ruler:5s} size {size:2d} order {f:13s}: boards {len(v)}  total {sum(v):7.0f}  mean/board {sum(v) / len(v) if v else 0:6.0f} | " + ' '.join('   n/a' if x is None else f'{x:6.0f}' for x in pb))
