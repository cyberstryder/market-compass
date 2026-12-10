"""Alert charts (2026-12-10): the drawing is copied from the stored
record's own payload — these tests pin the per-family payload mapping,
the Discord link append (one line, covered alerts only), the
/api/alert-detail endpoint, and the sweep formatters' link line."""
import asyncio
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from compass import alert_chart
from compass.alerts import dispatch
from compass.app import create_app
from compass.config import Config
from compass.store import Store, events, stock_sweeps_episodes


NOW = 1796904120.0  # 2026-12-10 12:02 UTC, the proof alert's bar


def row(kind, source, symbol, payload, ts=NOW, rid=42):
    return {'id': rid, 'kind': kind, 'source': source, 'symbol': symbol,
            'ts': ts, 'payload': payload}


# ---------------- payload mapping: futures pack ----------------

def test_golden_zone_signal_drawing():
    payload = {
        'symbol': 'MNQ.c.0', 'concept': 'golden_zone', 'direction': 'short',
        'signal_ts': NOW, 'level_price': 26638.895, 'level_kind': 'golden_zone',
        'leg_origin': 26623.25, 'leg_extreme': 26675.75,
        'leg_origin_ts': NOW - 780, 'leg_extreme_ts': NOW - 300,
        'zone_lo': 26634.485, 'zone_hi': 26643.305, 'vwap': 26643.488,
        'entry': 26638.75, 'stop': 26646.96, 'target': 26623.25, 'rr': 1.888,
    }
    d = alert_chart.drawing_for(row('ict_golden_zone_signal', 'ict_futures',
                                    'MNQ.c.0', payload))
    assert d['family'] == 'futures' and d['method'] == 'Golden Zone'
    assert d['symbol'] == 'MNQ.c.0' and d['direction'] == 'short'
    assert d['anchor_ts'] == NOW
    lines = {(l['role'], l['label']): l['price'] for l in d['lines']}
    assert lines[('entry', 'Entry')] == 26638.75
    assert lines[('stop', 'Stop')] == 26646.96
    assert lines[('target', 'Target')] == 26623.25
    assert lines[('vwap', 'VWAP')] == 26643.488
    assert len(d['bands']) == 1
    band = d['bands'][0]
    assert band['lo'] == 26634.485 and band['hi'] == 26643.305
    assert band['from_ts'] == NOW - 780
    points = {p['role']: p for p in d['points']}
    assert points['leg_origin']['price'] == 26623.25
    assert points['leg_extreme']['ts'] == NOW - 300


def test_turtle_soup_signal_drawing():
    payload = {'direction': 'short', 'level_price': 26610.0,
               'level_kind': 'session_high:london', 'sweep_ts': NOW - 60,
               'signal_ts': NOW, 'sweep_extreme': 26616.5,
               'entry': 26599.25, 'stop': 26627.225, 'target': 26542.75}
    d = alert_chart.drawing_for(row('ict_turtle_soup_signal', 'ict_futures',
                                    'MNQ.c.0', payload))
    assert d['family'] == 'futures' and d['method'] == 'Turtle Soup'
    labels = {l['label'] for l in d['lines']}
    assert any('Swept level' in x for x in labels)
    assert d['points'][0]['role'] == 'sweep'
    assert d['points'][0]['price'] == 26616.5


def test_aoi_fade_signal_notes_missing_zone_bounds():
    payload = {'direction': 'long', 'entry': 82.5, 'stop': 81.9,
               'target': 84.5, 'level_price': 82.9, 'level_kind': 'aoi'}
    d = alert_chart.drawing_for(row('ict_aoi_fade_signal', 'ict_futures',
                                    'MCL.v.0', payload))
    assert d['family'] == 'futures'
    assert d['bands'] == []
    assert any('zone bounds were not' in g for g in d['gaps'])


def test_engine_closed_alert_drawing_and_horizon_gap():
    payload = {'status': 'closed', 'asset': 'future', 'detector': 'ict-turtle-soup',
               'side': 'long', 'entered_at': NOW - 600, 'entry': 100.0,
               'stop': 99.0, 'target': 102.0, 'exit': 102.0,
               'exit_reason': 'target'}
    d = alert_chart.drawing_for(row('alert', 'engine', 'MES.c.0', payload))
    assert d['family'] == 'futures' and d['method'] == 'Turtle Soup'
    roles = {l['role'] for l in d['lines']}
    assert roles == {'entry', 'stop', 'target', 'exit'}
    horizon = {'status': 'closed', 'asset': 'future', 'side': 'long',
               'entered_at': NOW - 600, 'entry': 100.0, 'exit': 99.5,
               'exit_reason': 'session_flatten'}
    d2 = alert_chart.drawing_for(row('alert', 'engine', 'MES.c.0', horizon))
    assert d2 is not None
    assert {l['role'] for l in d2['lines']} == {'entry', 'exit'}
    assert any('no stop/target bracket' in g for g in d2['gaps'])


# ---------------- payload mapping: 0DTE pack ----------------

def test_scanner_setup_drawing():
    payload = {'status': 'setup_triggered', 'strategy': 'compass-scanner-v2',
               'rule': 'orb_retest', 'side': 'long', 'signal_time': NOW - 30,
               'entry': 150.0, 'stop': 149.0, 'invalidation': 149.0,
               'target': 152.0}
    d = alert_chart.drawing_for(row('alert', 'scanner', 'AAPL', payload))
    assert d['family'] == 'odte' and d['symbol'] == 'AAPL'
    assert {l['role'] for l in d['lines']} == {'entry', 'stop', 'target'}


def test_setup_result_drawing_has_exit():
    payload = {'status': 'setup_result', 'side': 'short', 'signal_time': NOW - 900,
               'entry': 50.0, 'stop': 51.0, 'target': 48.0, 'exit': 48.0,
               'outcome': 'win'}
    d = alert_chart.drawing_for(row('alert', 'setup_study', 'BAC', payload))
    assert d['family'] == 'odte'
    assert {l['role'] for l in d['lines']} == {'entry', 'stop', 'target', 'exit'}


def test_earnings_option_setup_draws_on_underlying():
    payload = {'status': 'option_setup_new', 'strategy': 'earnings-play-v1',
               'direction': 'long', 'entry': 87.5, 'stop': 86.0, 'target': 90.0,
               'publication': {'category': 'options_0dte', 'contract': {
                   'symbol': 'BABA261204P00087000', 'underlying': 'BABA',
                   'strike': 87.0, 'type': 'put', 'expiry': '2026-12-04'}}}
    d = alert_chart.drawing_for(row('alert', 'setup_study',
                                    'BABA261204P00087000', payload))
    assert d['family'] == 'odte' and d['symbol'] == 'BABA'
    assert {l['role'] for l in d['lines']} == {'entry', 'stop', 'target'}


def test_trend_day_premium_bracket_not_drawn_on_underlying():
    payload = {'status': 'option_setup_new', 'strategy': 'trend_day_watcher',
               'underlying': 'AMD', 'entry': 2.84, 'premium_stop': 1.42,
               'premium_target': 4.26,
               'publication': {'category': 'options_0dte', 'contract': {
                   'symbol': 'AMD261207C00430000', 'underlying': 'AMD',
                   'strike': 430.0, 'type': 'call', 'expiry': '2026-12-07'}},
               'trend_day': {'rule': 'grind', 'direction': 'up',
                             'spot': 428.9618, 'trigger_ts': NOW - 120}}
    d = alert_chart.drawing_for(row('alert', 'trend_day',
                                    'AMD261207C00430000', payload))
    assert d['family'] == 'odte' and d['symbol'] == 'AMD'
    assert [l['price'] for l in d['lines']] == [428.9618]
    assert any('option premium' in g for g in d['gaps'])
    panel = {f['label']: f['value'] for f in d['panel']}
    assert panel['Premium stop'] == 1.42


def test_option_idea_underlying_bracket():
    payload = {'status': 'option_idea_new', 'entry': 3.10,
               'premium_stop': 1.55, 'premium_target': 6.20,
               'underlying_stop': 148.0, 'underlying_target': 160.0,
               'contract': {'symbol': 'XYZ260102C00150000', 'underlying': 'XYZ',
                            'strike': 150.0, 'type': 'call', 'expiry': '2026-01-02'}}
    d = alert_chart.drawing_for(row('alert', 'option_ideas',
                                    'XYZ260102C00150000', payload))
    assert d['family'] == 'odte' and d['symbol'] == 'XYZ'
    roles = {l['role'] for l in d['lines']}
    assert roles == {'stop', 'target', 'strike'}


# ---------------- payload mapping: weeklies pack ----------------

def test_swing_idea_weeklies_drawing():
    payload = {'status': 'swing_idea_new', 'opened_at': NOW - 86400,
               'underlying': 'ABC', 'underlying_side': 'long',
               'entry': 2.50, 'premium_stop': 1.25, 'premium_target': 5.0,
               'underlying_stop': 95.0, 'underlying_target': 110.0,
               'contract': {'symbol': 'ABC260109C00100000', 'strike': 100.0,
                            'type': 'call', 'expiry': '2026-01-09'},
               'daily': {}, 'flow': {}}
    d = alert_chart.drawing_for(row('alert', 'swing_ideas',
                                    'ABC260109C00100000', payload))
    assert d['family'] == 'weeklies' and d['symbol'] == 'ABC'
    roles = {l['role'] for l in d['lines']}
    assert roles == {'strike', 'stop', 'target'}


# ---------------- payload mapping: sweeps pack ----------------

EPISODE = {'id': 'ep-1', 'symbol': 'AAPL', 'side': 'long', 'status': 'closed',
           'outcome': 'win',
           'signal': {'date': '2026-12-10', 'bar_ts': NOW - 3600,
                      'price': 150.0, 'stop': 149.2, 'or_mid': 150.4,
                      'or_high': 150.8, 'or_low': 149.9, 'buffer': 0.1}}


def test_sweeps_drawing_from_episode():
    event_row = row('stock_sweeps', 'stock_sweeps', 'AAPL',
                    {'episode_id': 'ep-1', 'event': 'episode_created',
                     'price': 150.0, 'stop': 149.2}, ts=NOW - 3600)
    d = alert_chart.drawing_for(event_row, episode=EPISODE)
    assert d['family'] == 'sweeps' and d['method'] == 'Stock Sweeps'
    assert {l['role'] for l in d['lines']} == {'entry', 'stop', 'target'}
    assert len(d['bands']) == 1
    assert d['bands'][0]['lo'] == 149.9 and d['bands'][0]['hi'] == 150.8


def test_sweeps_drawing_without_episode_notes_gap():
    event_row = row('stock_sweeps', 'stock_sweeps', 'AAPL',
                    {'episode_id': 'ep-1', 'event': 'episode_created',
                     'price': 150.0, 'stop': 149.2}, ts=NOW - 3600)
    d = alert_chart.drawing_for(event_row)
    assert d is not None and d['bands'] == []
    assert any('Episode record not found' in g for g in d['gaps'])


# ---------------- uncovered records ----------------

def test_uncovered_records_return_none():
    invalidated = {'status': 'setup_invalidated', 'side': 'long',
                   'rule': 'orb_retest'}
    assert alert_chart.drawing_for(
        row('alert', 'scanner', 'IREN', invalidated)) is None
    review = {'status': 'secondary_review', 'reference_price': 100.0,
              'verdict': 'support'}
    assert alert_chart.drawing_for(
        row('alert', 'secondary', 'MESZ6@10252', review)) is None
    assert alert_chart.no_drawing_reason(
        row('alert', 'scanner', 'IREN', invalidated))


# ---------------- link line + base url ----------------

def test_link_line_covered_and_uncovered(monkeypatch):
    monkeypatch.setenv('PUBLIC_BASE_URL', 'https://example.test')
    covered = row('alert', 'engine', 'MNQ.c.0',
                  {'status': 'entered', 'asset': 'future', 'side': 'long',
                   'entry': 100.0, 'stop': 99.0, 'target': 102.0}, rid=7)
    assert alert_chart.link_line(covered) == \
        '\nChart: https://example.test/chart?symbol=MNQ.c.0&alert=7'
    uncovered = row('alert', 'scanner', 'IREN',
                    {'status': 'setup_invalidated', 'side': 'long'}, rid=8)
    assert alert_chart.link_line(uncovered) == ''
    brief = row('alert', 'spy_brief', 'SPY',
                {'status': 'spy_morning_brief', 'entry': 1.0}, rid=9)
    assert alert_chart.link_line(brief) == ''


def test_public_base_url_chain(monkeypatch):
    monkeypatch.delenv('PUBLIC_BASE_URL', raising=False)
    monkeypatch.delenv('RAILWAY_PUBLIC_DOMAIN', raising=False)
    assert alert_chart.public_base_url() == 'https://marketcompass.up.railway.app'
    monkeypatch.setenv('RAILWAY_PUBLIC_DOMAIN', 'x.up.railway.app')
    assert alert_chart.public_base_url() == 'https://x.up.railway.app'
    monkeypatch.setenv('PUBLIC_BASE_URL', 'https://wins.test/')
    assert alert_chart.public_base_url() == 'https://wins.test'


# ---------------- Discord dispatch append ----------------

@pytest.fixture
def db(tmp_path):
    store = Store('sqlite:///' + str(tmp_path / 'alert_chart.db'))
    store.initialize()
    yield store
    store.engine.dispose()


def _capture_dispatch(db, payload, source='engine', symbol='MNQ.c.0'):
    with db.tx() as c:
        db.append(c, 'alert', source, symbol, time.time(), payload)
        record = db.recent(c, 'alert')[0]
    sent = {}

    def handler(request):
        import json as _json
        sent['body'] = _json.loads(request.content)
        return httpx.Response(200, json={'id': '123456789'})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await dispatch(client, db, 'https://discord.com/api/webhooks/1/x', record)
    asyncio.run(run())
    return sent['body']['content']


def test_dispatch_appends_chart_link_for_covered_alert(db):
    content = _capture_dispatch(db, {
        'status': 'entered', 'mode': 'SIMULATED', 'asset': 'future',
        'strategy': 'ict-golden-zone', 'side': 'long',
        'entry': 100.0, 'stop': 99.0, 'target': 102.0, 'qty': 1})
    assert '\nChart: https://marketcompass.up.railway.app/chart?symbol=MNQ.c.0&alert=' in content


def test_dispatch_leaves_uncovered_alert_unchanged(db):
    content = _capture_dispatch(db, {
        'status': 'skipped', 'mode': 'SIMULATED', 'reason': 'Fixture only'},
        source='fixture', symbol='SPY')
    assert 'Chart:' not in content


# ---------------- /api/alert-detail endpoint ----------------

def make_client(tmp_path, monkeypatch):
    monkeypatch.setenv('COMPASS_PASSWORD', 'test-password-12345678')
    monkeypatch.setenv('COMPASS_LOCAL', 'true')
    cfg = Config()
    cfg.db = 'sqlite:///' + str(tmp_path / 'detail.db')
    cfg.password = 'test-password-12345678'
    cfg.local = True
    store = Store(cfg.db)
    store.initialize()
    app = create_app(cfg)
    client = TestClient(app, raise_server_exceptions=False)
    client.__enter__()
    return client, store


def test_alert_detail_endpoint(tmp_path, monkeypatch):
    client, store = make_client(tmp_path, monkeypatch)
    try:
        with store.tx() as c:
            store.append(c, 'ict_golden_zone_signal', 'ict_futures', 'MNQ.c.0',
                         NOW, {'direction': 'short', 'signal_ts': NOW,
                               'entry': 26638.75, 'stop': 26646.96,
                               'target': 26623.25, 'zone_lo': 26634.485,
                               'zone_hi': 26643.305, 'vwap': 26643.488,
                               'level_price': 26638.895,
                               'leg_origin_ts': NOW - 780},
                         key='gz:test:1')
            store.append(c, 'alert', 'scanner', 'IREN', NOW,
                         {'status': 'setup_invalidated', 'side': 'long'},
                         key='inv:test:1')
            store.append(c, 'stock_sweeps', 'stock_sweeps', 'AAPL', NOW - 3600,
                         {'episode_id': 'ep-1', 'event': 'episode_created',
                          'price': 150.0, 'stop': 149.2},
                         key='sweeps:test:1')
            c.execute(stock_sweeps_episodes.insert().values(
                id='ep-1', underlying='AAPL', status='closed', created=NOW - 3600,
                updated=NOW, payload=EPISODE))
            ids = {r['key']: r['id'] for r in
                   c.execute(select(events)).mappings()}
        # Session gate: no login, no detail.
        r = client.get('/api/alert-detail?id=%d' % ids['gz:test:1'])
        assert r.status_code == 401
        r = client.post('/login', json={'password': 'test-password-12345678'})
        assert r.status_code == 200
        r = client.get('/api/alert-detail?id=%d' % ids['gz:test:1'])
        assert r.status_code == 200
        body = r.json()
        assert body['drawing']['family'] == 'futures'
        assert body['drawing']['bands'][0]['hi'] == 26643.305
        assert body['reason'] is None
        r = client.get('/api/alert-detail?id=%d' % ids['inv:test:1'])
        body = r.json()
        assert body['drawing'] is None and 'no' in body['reason']
        r = client.get('/api/alert-detail?id=%d' % ids['sweeps:test:1'])
        body = r.json()
        assert body['drawing']['family'] == 'sweeps'
        assert body['drawing']['bands'][0]['lo'] == 149.9
        r = client.get('/api/alert-detail?id=999999999')
        assert r.status_code == 404
        # Markers now carry event ids for prev/next stepping.
        with store.tx() as c:
            store.append(c, 'bar', 'fixture', 'MNQ.c.0', NOW,
                         {'o': 26600.0, 'h': 26700.0, 'l': 26590.0, 'c': 26650.0},
                         key='bar:test:1')
        r = client.get('/api/chart-markers?symbol=MNQ.c.0')
        assert r.status_code == 200
        marked = [m for m in r.json() if m.get('label') == 'Golden Zone']
        assert marked and marked[0]['id'] == ids['gz:test:1']
        # Chart page wires the panel + alert-detail fetch.
        js = client.get('/static/chart.js')
        assert '/api/alert-detail' in js.text
        assert 'alertPanel' in client.get('/chart').text
    finally:
        client.__exit__(None, None, None)


# ---------------- sweep formatters ----------------

def test_sweep_formatters_append_link_only_with_event_id():
    from compass.stock_sweeps import format_entry_message as stock_entry
    from compass.futures_sweep import format_entry_message as futures_entry
    base = {'side': 1, 'symbol': 'AAPL', 'date': '2026-12-10',
            'entry_px': 150.0, 'stop': 149.2, 'or_mid': 150.4,
            'or_low': 149.9, 'or_high': 150.8, 'buffer': 0.1}
    plain = stock_entry(dict(base))['content']
    assert 'Chart:' not in plain
    linked = stock_entry({**base, 'chart_event_id': 555})['content']
    assert 'Chart: https://marketcompass.up.railway.app/chart?symbol=AAPL&alert=555' in linked
    fbase = {'side': 1, 'symbol': 'MNQ', 'date': '2026-12-10',
             'entry_fill': 26600.0, 'entry_close': 26599.0, 'stop': 26580.0,
             'target': 26640.0, 'or_low': 26590.0, 'or_high': 26610.0,
             'cutoff_label': '11:30 ET'}
    flinked = futures_entry({**fbase, 'chart_event_id': 556})['content']
    assert 'alert=556' in flinked and 'symbol=MNQ' in flinked
