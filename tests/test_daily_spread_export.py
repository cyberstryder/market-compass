"""Daily Spread paper book export endpoint (2026-12-25, Josh:
'Build the path').

Until this endpoint, NO HTTP surface at any auth level served this
book's rows: the records are state rows under daily_spread:day:
(not events), /api/state's snapshots exclude the prefix, and the
engine-written status row carries only the current day's ledger
summary — so the book's figures could never be recounted from its
own records (blind spot documented 2026-12-17; the same gap the
Predictive Zones export closed for that book).

Pins: cron-token gating exactly like the other admin endpoints
(CRON_TOKEN_PATHS pattern from test_predictive_zones_export.py),
parameter validation, rows returned RAW (every stored field), date
cursor paging and since/until windows via daily_spread.export_days,
the stored ledger returned beside the rows with its derived PF, and
the reconciliation contract: the exported closed rows' exit pnl
sums to the stored ledger's net and trade count.
"""
from fastapi.testclient import TestClient

from compass import daily_spread as ds
from compass.app import CRON_TOKEN_ENDPOINTS, CRON_TOKEN_PATHS, create_app
from compass.config import Config
from compass.store import Store

CRON = 'test-cron-token-' + 'x' * 40
AUTH = {'Authorization': 'Bearer ' + CRON}
PATH = '/api/admin/daily-spread-export'


def make_client(tmp_path, monkeypatch, token=CRON):
    db_path = str(tmp_path / 'ds_export.db')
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
    # test_predictive_zones_export.py): role 'all' would spawn the
    # engine and background writers on the same sqlite file.
    cfg.role = 'web'
    db = Store(cfg.db)
    db.initialize()
    app = create_app(cfg)
    client = TestClient(app, raise_server_exceptions=False)
    return client, db


def _day(date, status, **kw):
    rec = {'date': date, 'version': 1, 'selected_at': 1797000000.0,
           'status': status, 'side': None, 'expiry': date}
    rec.update(kw)
    return rec


def _fixtures():
    """Five day records D1..D5 in date order: a window-missed
    no-trade, a TP close, a stop close, an untriggered expiry and a
    data gap — the book's terminal shapes."""
    d1 = _day('2026-12-14', 'no_trade',
              reason='selection_window_missed')
    d2 = _day('2026-12-15', 'closed', side='put', spot=728.72,
              flip=725.43, long_strike=695.0, short_strike=692.0,
              trigger=695.0, debit_est=1.02,
              long_symbol='SPY261215P00695000',
              short_symbol='SPY261215P00692000',
              entry={'debit': 1.02, 'debit_ask_crossed': 1.10,
                     'at': 1797100000.0, 'trigger_bar_end': 1797099900.0,
                     'trigger_close': 694.8,
                     'long_quote': {'bid': 2.00, 'ask': 2.04},
                     'short_quote': {'bid': 0.98, 'ask': 1.02}},
              exit={'reason': 'tp', 'value': 2.145,
                    'basis': 'fresh_quote', 'at': 1797110000.0,
                    'pnl': 225.0, 'pnl_ask_crossed': 209.0})
    d3 = _day('2026-12-16', 'closed', side='call', spot=730.10,
              flip=725.43, long_strike=733.0, short_strike=736.0,
              trigger=733.0, debit_est=0.95,
              entry={'debit': 0.95, 'debit_ask_crossed': 1.00,
                     'at': 1797200000.0, 'trigger_bar_end': 1797199900.0,
                     'trigger_close': 733.2,
                     'long_quote': {'bid': 1.50, 'ask': 1.54},
                     'short_quote': {'bid': 0.55, 'ask': 0.59}},
              exit={'reason': 'stop', 'value': 0.35,
                    'basis': 'fresh_quote', 'at': 1797210000.0,
                    'pnl': -120.0, 'pnl_ask_crossed': -130.0})
    d4 = _day('2026-12-17', 'expired_no_trigger', side='put',
              long_strike=720.0, short_strike=717.0, trigger=720.0,
              ended_at=1797300000.0)
    d5 = _day('2026-12-18', 'data_gap', side='call',
              long_strike=735.0, short_strike=738.0, trigger=735.0)
    return [d1, d2, d3, d4, d5]


def _ledger():
    return {'trades': 2, 'wins': 1, 'losses': 1, 'net': 105.0,
            'gross_profit': 225.0, 'gross_loss': -120.0,
            'net_ask_crossed': 79.0,
            'history': [{'date': '2026-12-15', 'pnl': 225.0,
                         'reason': 'tp'},
                        {'date': '2026-12-16', 'pnl': -120.0,
                         'reason': 'stop'}],
            'first_trade_date': '2026-12-15'}


def seed(db):
    with db.tx() as c:
        for rec in _fixtures():
            db.put(c, ds.DAY_PREFIX + rec['date'], rec)
        db.put(c, ds.LEDGER_KEY, _ledger())


def _page_all(client, **params):
    seen, after = [], None
    while True:
        p = dict(params)
        if after is not None:
            p['after_date'] = after
        r = client.get(PATH, params=p, headers=AUTH)
        assert r.status_code == 200
        body = r.json()
        seen.extend(body['rows'])
        if body['next_after_date'] is None:
            return seen
        after = body['next_after_date']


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
        for params in ({'since': '12/15/2026'}, {'until': '2026-13-01'},
                       {'after_date': 'yesterday'},
                       {'limit': 0}, {'limit': 201}):
            r = client.get(PATH, params=params, headers=AUTH)
            assert r.status_code == 400, params
            assert r.json()['ok'] is False


def test_export_pages_all_rows_exactly_once(tmp_path, monkeypatch):
    client, db = make_client(tmp_path, monkeypatch)
    seed(db)  # before client startup: no app writer exists yet
    with client:
        rows = _page_all(client, limit=2)
        want = [r['date'] for r in _fixtures()]
        assert [r['date'] for r in rows] == want
        # Rows are RAW: the full stored record, entry/exit and all.
        assert rows[1]['exit']['pnl'] == 225.0
        assert rows[1]['entry']['long_quote'] == {'bid': 2.00,
                                                  'ask': 2.04}
        assert rows[0]['reason'] == 'selection_window_missed'
        assert rows[3]['status'] == 'expired_no_trigger'


def test_export_filters(tmp_path, monkeypatch):
    client, db = make_client(tmp_path, monkeypatch)
    seed(db)
    with client:
        rows = _page_all(client, since='2026-12-15',
                         until='2026-12-17', limit=200)
        assert [r['date'] for r in rows] == ['2026-12-15',
                                             '2026-12-16',
                                             '2026-12-17']
        rows = _page_all(client, since='2026-12-18', limit=200)
        assert [r['date'] for r in rows] == ['2026-12-18']
        rows = _page_all(client, until='2026-12-13', limit=200)
        assert rows == []


def test_export_returns_ledger_and_pf(tmp_path, monkeypatch):
    client, db = make_client(tmp_path, monkeypatch)
    seed(db)
    with client:
        r = client.get(PATH, headers=AUTH)
        assert r.status_code == 200
        body = r.json()
        assert body['ledger'] == _ledger()
        assert body['pf'] == 1.875


def test_export_reconciles_with_ledger(tmp_path):
    """The recount contract: the exported closed rows' exit pnl
    sums to the stored ledger's net, and their count is its trade
    count — the figures the frozen verdict reads."""
    db = Store('sqlite:///' + str(tmp_path / 'ds_recon.db'))
    db.initialize()
    seed(db)
    with db.tx() as c:
        rows, after = [], None
        while True:
            page = ds.export_days(db, c, after_date=after, limit=2)
            rows.extend(page)
            if len(page) < 2:
                break
            after = page[-1]['date']
        snap = ds.ledger_snapshot(db, c)
    assert len(rows) == 5
    closed = [r for r in rows if r['status'] == 'closed']
    led = snap['ledger']
    assert len(closed) == led['trades']
    assert sum(r['exit']['pnl'] for r in closed) == led['net']
    assert snap['pf'] == round(led['gross_profit']
                               / abs(led['gross_loss']), 3)
