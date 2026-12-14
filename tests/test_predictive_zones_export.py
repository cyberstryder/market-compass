"""Predictive Zones shadow export endpoint (2026-12-14, Josh:
'Build the export and list the trades').

Until this endpoint, NO HTTP surface at any auth level served this
book's rows: the records are state rows under shadow:predictive-zones-
(not events), /api/state's snapshots exclude the prefix, and
/api/simple serves only scorecard() aggregates — so the book's
figures could not be recounted from its own records and its frozen
January verdict would have been unrecountable (verification note
files/predictive-zones-c2-verification-2026-12-14.md).

Pins: cron-token gating exactly like the other admin endpoints
(CRON_TOKEN_PATHS pattern from test_ice_shadow_export.py), parameter
validation, rows returned RAW (every stored field), (ts, id) composite
cursor paging over (arm, family, symbol, close-ts window) filters via
predictive_zones.export_records, and the reconciliation contract: the
exported rows, scored by scorecard()'s own rule (arm closed,
non-data_gap, numeric pnl), sum to scorecard()'s per-arm totals.
"""
from fastapi.testclient import TestClient

from compass import predictive_zones as pz
from compass.app import CRON_TOKEN_ENDPOINTS, CRON_TOKEN_PATHS, create_app
from compass.config import Config
from compass.store import Store

CRON = 'test-cron-token-' + 'x' * 40
AUTH = {'Authorization': 'Bearer ' + CRON}
PATH = '/api/admin/predictive-zones-export'

T = 1796700000.0  # arbitrary epoch base; only ordering matters


def make_client(tmp_path, monkeypatch, token=CRON):
    db_path = str(tmp_path / 'pz_export.db')
    monkeypatch.setenv('COMPASS_PASSWORD', 'test-password-12345678')
    monkeypatch.setenv('COMPASS_LOCAL', 'true')
    if token is None:
        monkeypatch.delenv('COMPASS_CRON_TOKEN', raising=False)
    else:
        monkeypatch.setenv('COMPASS_CRON_TOKEN', token)
    cfg = Config()
    cfg.cron_token = token
    cfg.db = 'sqlite:///' + db_path
    cfg.password = 'test-password-12345678'
    cfg.local = True
    # Role 'web' + seed-before-start (the fbb8315 pattern, as in
    # test_ice_shadow_export.py): role 'all' would spawn the engine
    # and background writers on the same sqlite file.
    cfg.role = 'web'
    db = Store(cfg.db)
    db.initialize()
    app = create_app(cfg)
    client = TestClient(app, raise_server_exceptions=False)
    return client, db


def _arm(status='closed', pnl=None, data_gap=False, exit_reason='stop',
         exited_at=None, exit_px=None):
    return {'status': status, 'exit': exit_px, 'exited_at': exited_at,
            'exit_reason': exit_reason if status == 'closed' else None,
            'pnl': pnl, 'data_gap': data_gap,
            'post_fav': 0.0, 'post_adv': 0.0}


def _rec(rid, symbol, module, entry_time, closed_at, arms,
         direction='long'):
    return {'id': rid, 'kind': 'predictive_zones_shadow',
            'symbol': symbol,
            'root': symbol.split('.')[0],
            'direction': direction, 'side': direction,
            'qty': 2, 'multiplier': 2.0, 'fee': 1.5,
            'entry_module': module,
            'swept_level': None, 'swept_kind': None,
            'families': ['sweep'], 'gz_coincident': False,
            'components': ['sweep'], 'confluence': 1,
            'trigger_bar_ts': entry_time - 900,
            'entry_time': entry_time, 'entered_at': entry_time,
            'entry': 100.0, 'stop_initial': 99.0, 'buffer': 0.5,
            'risk': 1.0, 'vwap_at_entry': 100.5, 'atr_w': 1.2,
            'pdh': 101.0, 'pdl': 98.0, 'flatten_at': entry_time + 7200,
            'session_date': '2026-12-07',
            'status': 'closed' if closed_at is not None else 'open',
            'closed_at': closed_at, 'arms': arms,
            'discord': {'status': 'not_posted'},
            'created_at': entry_time}


def _fixtures():
    """Five records in (export_ts, id) order R1..R5. R2/R3 share a
    close ts (cursor tie-break by id); R3 is the V1 module with an
    excluded A arm and a data_gap C2 arm; R4 is still open (sorts by
    entry ts, invisible to since/until windows)."""
    r1 = _rec(pz.PREFIX + '2026-12-07-MES.c.0-1796700000',
              'MES.c.0', 'control', T, T + 3600, {
                  'A': _arm(pnl=100.0, exited_at=T + 3000),
                  'C': _arm(pnl=-50.0, exited_at=T + 3600),
                  'C2': _arm(pnl=200.0, exited_at=T + 3300)})
    r2 = _rec(pz.PREFIX + '2026-12-07-MNQ.c.0-1796707200',
              'MNQ.c.0', 'control', T + 7200, T + 10800, {
                  'A': _arm(pnl=-80.0, exited_at=T + 10000),
                  'C': _arm(pnl=120.0, exited_at=T + 10800),
                  'C2': _arm(pnl=-30.0, exited_at=T + 10500)},
              direction='short')
    r3 = _rec(pz.PREFIX + '2026-12-07-MNQ.c.0-1796707300-v1',
              'MNQ.c.0', 'hypothesis_v1', T + 7300, T + 10800, {
                  'A': _arm(status='excluded'),
                  'C': _arm(pnl=60.0, exited_at=T + 10800),
                  'C2': _arm(pnl=90.0, data_gap=True,
                             exited_at=T + 10800)})
    r4 = _rec(pz.PREFIX + '2026-12-07-MGC.v.0-1796711000',
              'MGC.v.0', 'control', T + 11000, None, {
                  'A': _arm(status='open', exit_reason=None),
                  'C': _arm(status='open', exit_reason=None),
                  'C2': _arm(status='open', exit_reason=None)})
    r5 = _rec(pz.PREFIX + '2026-12-07-MES.c.0-1796714000',
              'MES.c.0', 'control', T + 14000, T + 18000, {
                  'A': _arm(pnl=0.0, exited_at=T + 17000),
                  'C': _arm(pnl=-200.0, exited_at=T + 18000),
                  'C2': _arm(pnl=45.5, exited_at=T + 17500)},
              direction='short')
    return [r1, r2, r3, r4, r5]


def seed(db):
    with db.tx() as c:
        for rec in _fixtures():
            db.put(c, rec['id'], rec)


def _page_all(client, **params):
    seen, after_ts, after_id = [], None, None
    while True:
        p = dict(params)
        if after_ts is not None:
            p['after_ts'] = after_ts
            p['after_id'] = after_id
        r = client.get(PATH, params=p, headers=AUTH)
        assert r.status_code == 200
        body = r.json()
        seen.extend(body['rows'])
        if body['next_after_ts'] is None:
            assert body['next_after_id'] is None
            return seen
        after_ts = body['next_after_ts']
        after_id = body['next_after_id']


def test_export_path_is_cron_token_locked():
    assert PATH in CRON_TOKEN_PATHS
    assert ('GET', PATH) in CRON_TOKEN_ENDPOINTS
    assert ('POST', PATH) in CRON_TOKEN_ENDPOINTS


def test_export_rejects_missing_and_wrong_token(tmp_path, monkeypatch):
    client, db = make_client(tmp_path, monkeypatch)
    with client:
        assert client.get(PATH).status_code == 401
        assert client.get(PATH, headers={
            'Authorization': 'Bearer wrong'}).status_code == 401


def test_export_503_when_token_unconfigured(tmp_path, monkeypatch):
    client, db = make_client(tmp_path, monkeypatch, token=None)
    with client:
        assert client.get(PATH).status_code == 503


def test_export_validates_params(tmp_path, monkeypatch):
    client, db = make_client(tmp_path, monkeypatch)
    with client:
        for params in ({'arm': 'B'}, {'arm': 'c2'}, {'family': 'v2'},
                       {'limit': 0}, {'limit': 201},
                       {'after_ts': -1.0}, {'since': -5.0},
                       {'until': -5.0}):
            r = client.get(PATH, params=params, headers=AUTH)
            assert r.status_code == 400, params
            assert r.json()['ok'] is False


def test_export_pages_all_rows_exactly_once(tmp_path, monkeypatch):
    client, db = make_client(tmp_path, monkeypatch)
    seed(db)  # before client startup: no app writer exists yet
    with client:
        rows = _page_all(client, limit=2)
        want = [r['id'] for r in _fixtures()]
        assert [r['id'] for r in rows] == want
        # Rows are RAW: the full stored record, arms and all.
        assert rows[0]['arms']['C2']['pnl'] == 200.0
        assert rows[0]['discord'] == {'status': 'not_posted'}
        assert rows[2]['entry_module'] == 'hypothesis_v1'
        assert rows[3]['status'] == 'open'


def test_export_filters(tmp_path, monkeypatch):
    client, db = make_client(tmp_path, monkeypatch)
    seed(db)
    fx = _fixtures()
    with client:
        # arm=C2: every record whose C2 arm closed (incl. the
        # data_gap one — export is raw; scoring rules are the
        # caller's). The open record is out.
        rows = _page_all(client, arm='C2', limit=200)
        assert [r['id'] for r in rows] == [fx[0]['id'], fx[1]['id'],
                                           fx[2]['id'], fx[4]['id']]
        # arm=A: R3's A arm is 'excluded', not closed.
        rows = _page_all(client, arm='A', limit=200)
        assert [r['id'] for r in rows] == [fx[0]['id'], fx[1]['id'],
                                           fx[4]['id']]
        rows = _page_all(client, family='v1', limit=200)
        assert [r['id'] for r in rows] == [fx[2]['id']]
        rows = _page_all(client, family='control', limit=200)
        assert [r['id'] for r in rows] == [fx[0]['id'], fx[1]['id'],
                                           fx[3]['id'], fx[4]['id']]
        rows = _page_all(client, symbol='MES.c.0', limit=200)
        assert [r['id'] for r in rows] == [fx[0]['id'], fx[4]['id']]
        # since/until window on closed_at: R2, R3, R5 — the open
        # record has no close ts and falls outside any window.
        rows = _page_all(client, since=T + 10800, until=T + 18000,
                         limit=200)
        assert [r['id'] for r in rows] == [fx[1]['id'], fx[2]['id'],
                                           fx[4]['id']]


def test_export_reconciles_with_scorecard(tmp_path):
    """The recount contract: exported rows scored by scorecard()'s
    rule (arm closed, non-data_gap, numeric pnl) reproduce
    scorecard()'s per-arm totals exactly, pooled and per module."""
    db = Store('sqlite:///' + str(tmp_path / 'pz_recon.db'))
    db.initialize()
    seed(db)
    with db.tx() as c:
        card = pz.scorecard(db, c)
        rows, after_ts, after_id = [], None, None
        while True:
            page = pz.export_records(db, c, after_ts=after_ts,
                                     after_id=after_id, limit=2)
            rows.extend(page)
            if len(page) < 2:
                break
            last = page[-1]
            after_ts = pz._export_ts(last)
            after_id = last['id']
    assert len(rows) == 5
    for name in ('A', 'C', 'C2'):
        pairs = [(r, r['arms'][name]) for r in rows
                 if r['arms'][name].get('status') == 'closed'
                 and not r['arms'][name].get('data_gap')
                 and pz._num(r['arms'][name].get('pnl')) is not None]
        stats = pz._arm_stats(pairs)
        want = card['arms'][name]
        for field in ('trades', 'net', 'gross_profit', 'gross_loss',
                      'pf'):
            assert stats[field] == want[field], (name, field)
        # Per module too (control / hypothesis_v1 blocks).
        for module, block in (('control', 'control'),
                              ('hypothesis_v1', 'hypothesis_v1')):
            mpairs = [(r, a) for r, a in pairs
                      if (r.get('entry_module') or 'control') == module]
            mstats = pz._arm_stats(mpairs)
            mwant = card['by_module'][block]['arms'][name]
            for field in ('trades', 'net', 'pf'):
                assert mstats[field] == mwant[field], (module, name,
                                                       field)
