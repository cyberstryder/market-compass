"""/api/chart-markers window + scale guard (2026-12-10 fix).

The endpoint used to return the newest 60 signal rows per detector kind
with no time bound, so detectors that last fired weeks ago (when MNQ
traded 29,000-31,500) kept serving markers into a chart whose 600-bar
window sits at 26,100-27,300 -- they rendered as a wrong-scale stack
clamped to the left edge. The endpoint now serves only markers inside
the bar window /api/bars would draw and on a sane price scale relative
to those bars. Historical signal rows are not rewritten.
"""
import time as _time

from fastapi.testclient import TestClient

from compass.config import Config
from compass.store import Store
from compass.app import create_app

BAR = {'o': 26200.0, 'h': 26300.0, 'l': 26100.0, 'c': 26250.0, 'v': 10}


def make_client(tmp_path, monkeypatch):
    db_path = str(tmp_path / 'markers.db')
    monkeypatch.setenv('COMPASS_PASSWORD', 'test-password-12345678')
    monkeypatch.setenv('COMPASS_LOCAL', 'true')
    cfg = Config()
    cfg.db = 'sqlite:///' + db_path
    cfg.password = 'test-password-12345678'
    cfg.local = True
    # Web role only, as in test_bars_api.make_client: /api/chart-markers
    # is a dashboard (web) route, and role 'all' starts the collector+
    # engine worker fleet against this throwaway sqlite DB, whose write
    # contention intermittently locks the test's own seed writes
    # (observed in the local full-suite run 2026-12-29: seed insert ->
    # OperationalError 'database is locked'). The endpoint logic under
    # test is identical on the web role.
    cfg.role = 'web'
    db = Store(cfg.db)
    db.initialize()
    app = create_app(cfg)
    client = TestClient(app, raise_server_exceptions=False)
    client.__enter__()
    r = client.post('/login', json={'password': 'test-password-12345678'})
    assert r.status_code == 200, (r.status_code, r.text[:200])
    return client, db


def seed_mnq_bars(db, base):
    stamps = [base, base + 60, base + 120]
    with db.tx() as c:
        db.append_bars(c, 'bar', 'databento',
                       [('MNQZ6@4242', ts, dict(BAR)) for ts in stamps])
        db.put(c, 'bar_window:MNQZ6@4242',
               [[ts, BAR['o'], BAR['h'], BAR['l'], BAR['c'], BAR['v']]
                for ts in stamps])


def seed_marker(db, ts, entry):
    with db.tx() as c:
        db.append(c, 'ict_golden_zone_signal', 'ict_futures', 'MNQ.c.0',
                  ts, {'direction': 'short', 'entry': entry,
                       'stop': entry + 5, 'target': entry - 10})


def test_stale_and_off_scale_markers_are_not_served(tmp_path, monkeypatch):
    client, db = make_client(tmp_path, monkeypatch)
    try:
        base = _time.time() - 3600
        seed_mnq_bars(db, base)
        seed_marker(db, base + 120, 26200.0)        # in-window, on-scale
        seed_marker(db, base - 40 * 86400, 29039.5)  # October: real then, stale now
        seed_marker(db, base + 180, 30172.5)         # in-window ts, wrong scale

        r = client.get('/api/chart-markers', params={'symbol': 'MNQ.c.0'})
        assert r.status_code == 200
        rows = r.json()
        assert len(rows) == 1
        assert rows[0]['entry'] == 26200.0
        assert rows[0]['label'] == 'Golden Zone'
    finally:
        client.__exit__(None, None, None)


def test_markers_pass_unfiltered_when_no_bars(tmp_path, monkeypatch):
    client, db = make_client(tmp_path, monkeypatch)
    try:
        seed_marker(db, 5000.0, 21000.5)
        r = client.get('/api/chart-markers', params={'symbol': 'MNQ.c.0'})
        assert r.status_code == 200
        rows = r.json()
        assert len(rows) == 1
        assert rows[0]['entry'] == 21000.5
    finally:
        client.__exit__(None, None, None)
