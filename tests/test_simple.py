"""Focused tests for the Simple view aggregations (compass/simple.py)."""
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from compass.store import Store
from compass import simple
from compass.native_smoothers import weekly as smoothers_weekly

CT = ZoneInfo("America/Chicago")
NOW = time.time()


@pytest.fixture
def db(tmp_path):
    db = Store('sqlite:///' + str(tmp_path / 'simple.db'))
    db.initialize()
    yield db
    db.engine.dispose()


def _smoothers_payload(net_pnl, resolved_at):
    # entry ask 2.0, exit bid chosen so net = (bid-2.0)*100 - 1.32
    exit_bid = round((net_pnl + 1.32) / 100 + 2.0, 2)
    contract = {'symbol': 'DEMO260925C00100000', 'multiplier': 100}
    def q(bid, ask, at_ms):
        return dict(status='available', bid=bid, ask=ask, quote_at_ms=at_ms,
                    quote_age_seconds=1, contract=contract)
    return dict(ticker='DEMO', status='WIN', contract=contract,
                resolution_time=resolved_at,
                quote=q(1.9, 2.0, int(resolved_at * 1000) - 60000),
                exit_quote=q(exit_bid, exit_bid + 0.1, int(resolved_at * 1000)))


def test_trend_day_enabled_comes_from_status_row(db):
    # /api/simple runs in the dashboard process, whose Config never
    # carries TREND_DAY_WATCHER_ENABLED (engine service only) — the
    # readout must take `enabled` from the engine-written status
    # row. Fresh row -> True even though this process's Config()
    # defaults the flag off; stale or absent row -> False.
    now = NOW
    with db.tx() as c:
        out = simple._tracking_trend_day(db, c, now)
        assert out['available'] is True and out['enabled'] is False
        db.put(c, 'trend_day:status',
               {'at': now, 'date': '2026-12-06', 'enabled': True,
                'watch': [], 'triggers': []})
        out = simple._tracking_trend_day(db, c, now)
        assert out['enabled'] is True
        assert out['last_eval_at'] == now
        db.put(c, 'trend_day:status',
               {'at': now - 301, 'date': '2026-12-06', 'enabled': True,
                'watch': [], 'triggers': []})
        out = simple._tracking_trend_day(db, c, now)
        assert out['enabled'] is False


def test_smoothers_and_futures_aggregation(db):
    now = NOW
    with db.tx() as c:
        c.execute(db.insert(smoothers_weekly).values(
            id='s1', week='2026-10-05', ticker='DEMO', status='WIN',
            payload=_smoothers_payload(50.0, now)))
        db.put(c, 'trade:ict-1', {'id': 'ict-1', 'symbol': 'SIL.v.0', 'direction': 'long',
                                  'qty': 1, 'strategy': 'ict-aoi-fade', 'entry': 61.3,
                                  'exit': 61.24, 'pnl': -63.0, 'exit_reason': 'stop',
                                  'traderspost_sent': True,
                                  'entered_at': now - 3600, 'exited_at': now})
        db.put(c, 'flow_pulse_track:k1', {'symbol': 'MRK', 'direction': 'bearish',
                                          'status': 'closed', 'entry': 2.0, 'exit': 2.5,
                                          'exited_at': now, 'pnl': 48.7,
                                          'peak_return_pct': 60.0, 'fired_at': now - 86400})
        db.append(c, 'pick_check', 'dashboard', 'AAPL', now,
                   {'ticker': 'AAPL', 'direction': 'long', 'source': 'flash_agentic',
                    'pattern': 'FLOOR BOUNCE #4', 'at': now}, key='pc1')
        db.append(c, 'alert', 'spy_brief', 'SPY', now, {'decision': 'CALL'}, key='sb1')
        out = simple.summary(db, c, now)
    sm = out['types']['smoothers']
    assert sm['stats']['tracked'] == 1 and sm['stats']['wins'] == 1
    assert sm['stats']['pnl'] == 49.68  # (2.51-2.00)*100 - 1.32 fee
    assert sm['drill'][0]['name'] == 'DEMO'
    fu = out['types']['futures']
    # 2026-10-14: All detectors shown (filter removed).
    # The test trade uses ict-aoi-fade, so it counts. Only 1 drill
    # entry because only 1 detector has trades in this test DB.
    assert fu['stats']['pnl'] == -63.0 and fu['stats']['tracked'] == 1
    assert len(fu['drill']) == 1
    fade = [d for d in fu['drill'] if d['name'] == 'AOI 50/20 Fade'][0]
    assert fade['stats']['tracked'] == 1 and fade['stats']['pnl'] == -63.0
    # 2026-10-14: BOS+GZ/VWAP not in drill (no trades in test DB, filter removed)
    fp = out['types']['flow_pulse']
    assert fp['stats']['pnl'] == 48.7 and fp['stats']['peak_50_plus'] == 1
    zd = out['types']['0dte']
    assert zd['stats']['plans'] == 1


def test_calendar_groups_by_chicago_day(db):
    now = NOW
    d = datetime.fromtimestamp(now, CT).date()
    with db.tx() as c:
        db.put(c, 'trade:ict-9', {'id': 'ict-9', 'symbol': 'MCL.v.0', 'direction': 'short',
                                  'qty': 1, 'strategy': 'ict-aoi-fade', 'pnl': 25.0,
                                  'traderspost_sent': True,
                                  'entered_at': now - 7200, 'exited_at': now})
        out = simple.calendar(db, c, now, d.year, d.month)
    assert out['days'][d.isoformat()]['futures']['pnl'] == 25.0


def test_empty_db_returns_empty_blocks(db):
    with db.tx() as c:
        out = simple.summary(db, c, 1_000_000_000.0)
    assert set(out['types']) == {'smoothers', 'futures', 'flow_pulse', 'tape', '0dte', 'swings'}
    assert all(t['stats']['tracked'] == 0 for t in out['types'].values())


def test_public_page_has_no_inline_script_or_style():
    # The app's Content-Security-Policy blocks inline scripts and styles;
    # the public page must load its JS/CSS from /static instead, or it
    # renders stuck on "Loading…".
    import re
    from pathlib import Path
    html = (Path(__file__).parent.parent / "compass" / "static" / "simple-public.html").read_text()
    assert "<style>" not in html
    assert re.search(r"<script(?![^>]*\bsrc=)", html) is None
    assert 'style="' not in html


def test_public_landing_and_detailed_dashboard_routing(tmp_path):
    from compass.app import create_app
    from compass.config import Config
    from fastapi.testclient import TestClient
    cfg = Config(local=True, role="web", db="sqlite:///" + str(tmp_path / "web.db"),
                 password="fixture-password-16")
    app = create_app(cfg)
    with TestClient(app) as client:
        # Simple results page is the public default landing page
        r = client.get("/")
        assert r.status_code == 200
        assert "Market Compass — Trading, in plain English" in r.text
        assert "The books, one by one" in r.text
        assert client.get("/simple").status_code == 200
        # Simple APIs are public
        assert client.get("/api/simple").status_code == 200
        assert client.get("/api/simple/calendar?month=2026-10").status_code == 200
        # The detailed workspace still requires auth
        r = client.get("/detailed", follow_redirects=False)
        assert r.status_code in (303, 307)
        client.post("/login", json={"password": "fixture-password-16"})
        assert client.get("/detailed").status_code == 200


def _detail_fixtures(db, now):
    with db.tx() as c:
        c.execute(db.insert(smoothers_weekly).values(
            id='d1', week='2026-09-28', ticker='DEMO', status='LOSS',
            payload=_smoothers_payload(-20.0, now - 7 * 86400)))
        c.execute(db.insert(smoothers_weekly).values(
            id='d2', week='2026-10-05', ticker='DEMO', status='WIN',
            payload=_smoothers_payload(50.0, now)))
        db.put(c, 'trade:ict-d1', {'id': 'ict-d1', 'symbol': 'MNQ.c.0', 'side': 'long',
                                   'qty': 2, 'strategy': 'ict-golden-zone', 'entry': 25000.0,
                                   'exit': 25010.0, 'pnl': 40.0, 'exit_reason': 'target',
                                   'status': 'closed', 'stop': 24990.0, 'target': 25010.0,
                                   'traderspost_sent': True,
                                   'entered_at': now - 7200, 'exited_at': now - 3600})
        db.put(c, 'flow_pulse_track:kd', {'symbol': 'TSLA', 'direction': 'bullish',
                                          'status': 'closed', 'entry': 3.0, 'exit': 2.0,
                                          'exited_at': now, 'pnl': -101.3, 'strike': 500,
                                          'type': 'call', 'expiry': '2026-10-16',
                                          'peak_return_pct': 55.0, 'fired_at': now - 86400})
        db.append(c, 'pick_check', 'dashboard', 'MU', now,
                  {'ticker': 'MU', 'direction': 'long', 'source': 'flash_agentic',
                   'pattern': 'FLOOR BOUNCE #4', 'at': now, 'entry': 100.0,
                   'target': 105.0, 'invalidation': 98.0, 'setup_score': 92},
                  key='pcd1')
        db.append(c, 'alert', 'spy_brief', 'SPY', now,
                  {'decision': 'CALL SETUP CONFIRMED',
                   'plans': {'call': {'stop': 769.21, 'target': 773.51},
                             'put': {'stop': 771.0, 'target': 767.0}}}, key='sbd1')
        db.append(c, 'alert', 'scanner', 'NVDA', now,
                  {'publication': {'category': 'options_0dte', 'event': 'breakout',
                                   'contract': {'underlying': 'NVDA', 'strike': 285,
                                                'type': 'call'}}}, key='od1')


def test_detail_smoothers_weeks(db):
    now = NOW
    _detail_fixtures(db, now)
    with db.tx() as c:
        d = simple.detail(db, c, now, 'smoothers', 'DEMO')
    assert d['title'] == 'DEMO — week by week'
    assert len(d['items']) == 2
    assert d['items'][0]['title'].startswith('Week of Oct')
    assert d['items'][0]['result_cls'] == 'pos'
    assert d['items'][1]['result_cls'] == 'neg'


def test_detail_smoothers_current_week(db):
    # Regression: _detail_smoothers_this_week used func.max without importing
    # func, so detail() fell into the exception fallback (title 'current-week',
    # empty items). The public route must return the real picks.
    now = NOW
    _detail_fixtures(db, now)
    with db.tx() as c:
        d = simple.detail(db, c, now, 'smoothers', 'current-week')
    assert d['title'].startswith("This Week's Picks")
    assert len(d['items']) == 1
    assert d['items'][0]['tag'] == 'DEMO'
    assert d['items'][0]['result_cls'] == 'pos'


def test_futures_data_gap_excluded(db):
    # Trades that flew blind (no fresh quotes) are not counted as wins/losses.
    now = NOW
    with db.tx() as c:
        db.put(c, 'trade:ict-g1', {'id': 'ict-g1', 'symbol': 'MES.c.0', 'side': 'long',
                                   'qty': 1, 'strategy': 'ict-aoi-fade', 'entry': 7800.0,
                                   'exit': 7810.0, 'pnl': 50.0, 'exit_reason': 'session_flatten',
                                   'status': 'closed', 'data_gap': True,
                                   'traderspost_sent': True,
                                   'entered_at': now - 7200, 'exited_at': now - 3600})
        db.put(c, 'trade:ict-g2', {'id': 'ict-g2', 'symbol': 'MES.c.0', 'side': 'long',
                                   'qty': 1, 'strategy': 'ict-aoi-fade', 'entry': 7800.0,
                                   'exit': 7810.0, 'pnl': 50.0, 'exit_reason': 'target',
                                   'status': 'closed', 'traderspost_sent': True,
                                   'entered_at': now - 7200, 'exited_at': now - 3600})
        out = simple.summary(db, c, now)
    fu = out['types']['futures']
    assert fu['stats']['tracked'] == 1
    assert fu['stats']['wins'] == 1
    assert fu['stats']['data_gaps'] == 1
    assert fu['stats']['data_gap_pnl'] == 50.0
    with db.tx() as c:
        d = simple.detail(db, c, now, 'futures', 'AOI 50/20 Fade')
    assert len(d['items']) == 2
    gapped = [i for i in d['items'] if '⚠️' in i['result']]
    assert len(gapped) == 1
    assert any(r[0] == 'Data' for r in gapped[0]['rows'])


def test_futures_shows_only_traderspost_sent(db):
    # Josh 2026-10-20: the webpage futures view shows ONLY trades
    # TradersPost took. Paper-only trades (skipped or flagless) are
    # excluded from stats, drill, open count, and the detail view.
    now = NOW
    base = {'symbol': 'MNQ.c.0', 'side': 'long', 'qty': 2,
            'strategy': 'ict-golden-zone', 'entry': 25000.0, 'exit': 25010.0,
            'status': 'closed', 'entered_at': now - 7200, 'exited_at': now - 3600}
    with db.tx() as c:
        db.put(c, 'trade:ict-s1', dict(base, id='ict-s1', pnl=40.0,
                                       traderspost_sent=True))
        db.put(c, 'trade:ict-s2', dict(base, id='ict-s2', pnl=999.0,
                                       traderspost_sent=False,
                                       traderspost_skip_reason='hedging'))
        db.put(c, 'trade:ict-s3', dict(base, id='ict-s3', pnl=999.0))
        out = simple.summary(db, c, now)
    fu = out['types']['futures']
    assert fu['stats']['tracked'] == 1
    assert fu['stats']['pnl'] == 40.0
    assert 'live' not in fu['stats'] and 'paper_only' not in fu['stats']
    with db.tx() as c:
        d = simple.detail(db, c, now, 'futures', 'Golden Zone + VWAP')
    assert len(d['items']) == 1
    assert d['items'][0]['result'] == '+$40'


def test_detail_futures_trades(db):
    now = NOW
    _detail_fixtures(db, now)
    with db.tx() as c:
        d = simple.detail(db, c, now, 'futures', 'Golden Zone + VWAP')
    assert len(d['items']) == 1
    it = d['items'][0]
    assert it['title'] == 'MNQ long'
    assert it['result'] == '+$40' and it['result_cls'] == 'pos'
    assert any(r[0] == 'Exit reason' and r[1] == 'Target hit' for r in it['rows'])


def test_detail_0dte_plans_and_alerts(db):
    now = NOW
    _detail_fixtures(db, now)
    with db.tx() as c:
        plans = simple.detail(db, c, now, '0dte', 'SPY morning plan')
        alerts = simple.detail(db, c, now, '0dte', '0DTE scanner')
    assert len(plans['items']) == 1
    assert 'CALL SETUP CONFIRMED' in plans['items'][0]['title']
    assert any(r[0] == 'Call stop/target' for r in plans['items'][0]['rows'])
    assert len(alerts['items']) == 1
    assert 'NVDA' in alerts['items'][0]['title']


def test_detail_unknown_type_returns_none(db):
    with db.tx() as c:
        assert simple.detail(db, c, NOW, 'nope', 'x') is None
        assert simple.detail(db, c, NOW, 'futures', '') is None


def test_detail_endpoint_is_public(tmp_path):
    from compass.app import create_app
    from compass.config import Config
    from fastapi.testclient import TestClient
    cfg = Config(local=True, role="web", db="sqlite:///" + str(tmp_path / "web2.db"),
                 password="fixture-password-16")
    app = create_app(cfg)
    with TestClient(app) as client:
        r = client.get("/api/simple/detail", params={"type": "futures", "name": "ICC"})
        assert r.status_code == 200
        assert r.json()["name"] == "ICC"
        r = client.get("/api/simple/detail", params={"type": "nope", "name": "x"})
        assert r.status_code == 400


def _zdtp_now():
    # Fixed Monday 10:00am CT — inside the equity session, before any flatten.
    from datetime import datetime
    return datetime(2026, 10, 5, 10, 0, tzinfo=CT).timestamp()


def _zdtp_fixtures(db, now):
    """One confirmed SPY plan + fresh quotes + SPY minute bars."""
    with db.tx() as c:
        db.append(c, 'alert', 'spy_brief', 'SPY', now - 3600,
                  {'decision': 'CALL SETUP CONFIRMED',
                   'plans': {'call': {'stop': 769.0, 'target': 773.0}},
                   'options': {'call': {'symbol': 'SPY261005C00770000', 'strike': 770}}},
                  key='zsb1')
        db.put(c, 'quote:SPY261005C00770000',
               {'bid': 1.00, 'ask': 1.05, 'ts': now - 30})
        # SPY minute bars AFTER the plan: touch the target
        db.put(c, 'bar_window:SPY', [
            [now - 1800, 0, 771.0, 770.0, 770.5, 100],
            [now - 900, 0, 773.5, 771.0, 773.0, 100],
        ])


def test_zero_dte_paper_opens_spy_plan_trade(db):
    from compass import zero_dte_paper as zdp
    from compass.config import Config
    now = _zdtp_now()
    _zdtp_fixtures(db, now)
    # Plan enabled explicitly: retired by default since 2026-10-25.
    cfg = Config(spy_morning_brief=True)
    with db.tx() as c:
        db.put(c, 'zero_dte_paper:spy_ts', now - 7200)  # running system
        out = zdp.scan(db, c, cfg, now)
    assert out['ran'] is True and out['opened'] == 1
    with db.tx() as c:
        t = db.get(c, 'trade:0dte-spy-2026-10-05-call')
    assert t['kind'] == 'spy_plan' and t['qty'] == 1 and t['status'] == 'open'
    assert t['entry'] == 1.06  # ask + 1c slippage


def test_zero_dte_paper_spy_plan_retired_by_default(db):
    """Retirement (Josh, 2026-10-25): with the plan flag off — the code
    default and the production state — a confirmed SPY plan report books
    NO plan trade. The scanner path is unaffected (covered by the scanner
    tests below, which run on a bare Config)."""
    from compass import zero_dte_paper as zdp
    from compass.config import Config
    now = _zdtp_now()
    _zdtp_fixtures(db, now)
    cfg = Config()
    assert cfg.spy_morning_brief is False
    with db.tx() as c:
        db.put(c, 'zero_dte_paper:spy_ts', now - 7200)  # running system
        out = zdp.scan(db, c, cfg, now)
    assert out['ran'] is True and out['opened'] == 0
    with db.tx() as c:
        assert len(db.prefix(c, 'trade:0dte-')) == 0


def test_zero_dte_paper_closes_on_spy_target(db):
    from compass import zero_dte_paper as zdp
    from compass.config import Config
    now = _zdtp_now()
    _zdtp_fixtures(db, now)
    cfg = Config(spy_morning_brief=True)
    with db.tx() as c:
        db.put(c, 'zero_dte_paper:spy_ts', now - 7200)
        out1 = zdp.scan(db, c, cfg, now)
        assert out1['opened'] == 1 and out1['closed'] == 0
        # a post-entry bar touches the SPY target
        bars = db.get(c, 'bar_window:SPY', [])
        bars.append([now + 30, 0, 774.0, 772.0, 773.5, 100])
        db.put(c, 'bar_window:SPY', bars)
        out = zdp.scan(db, c, cfg, now + 61)
    assert out['closed'] == 1
    with db.tx() as c:
        t = db.get(c, 'trade:0dte-spy-2026-10-05-call')
    assert t['status'] == 'closed' and t['exit_reason'] == 'target hit'
    assert t['pnl'] < 0  # exited at the 1.00 bid below the 1.06 entry


def test_zero_dte_paper_no_backfill(db):
    from compass import zero_dte_paper as zdp
    from compass.config import Config
    now = _zdtp_now()
    _zdtp_fixtures(db, now)
    cfg = Config(spy_morning_brief=True)
    with db.tx() as c:
        # fresh DB: watermark starts at now, the hour-old plan is ignored
        out = zdp.scan(db, c, cfg, now)
    assert out['opened'] == 0
    with db.tx() as c:
        assert len(db.prefix(c, 'trade:0dte-')) == 0


def test_zero_dte_paper_no_duplicates(db):
    from compass import zero_dte_paper as zdp
    from compass.config import Config
    now = _zdtp_now()
    _zdtp_fixtures(db, now)
    cfg = Config(spy_morning_brief=True)
    with db.tx() as c:
        db.put(c, 'zero_dte_paper:spy_ts', now - 7200)
        zdp.scan(db, c, cfg, now)
        zdp.scan(db, c, cfg, now + 61)
        n = len(db.prefix(c, 'trade:0dte-'))
    assert n == 1  # opened once, never duplicated


def test_zero_dte_paper_opens_scanner_alert_trade(db):
    from compass import zero_dte_paper as zdp
    from compass.config import Config
    now = _zdtp_now()
    cfg = Config()
    with db.tx() as c:
        db.append(c, 'alert', 'engine', 'NVDA261005C00285000', now - 600,
                  {'publication': {'category': 'options_0dte', 'event': 'ENTRY',
                                   'contract': {'symbol': 'NVDA261005C00285000',
                                                'underlying': 'NVDA', 'strike': 285,
                                                'type': 'call', 'expiry': '2026-10-05'}}},
                  key='zod1')
        db.put(c, 'quote:NVDA261005C00285000', {'bid': 2.00, 'ask': 2.10, 'ts': now - 20})
        db.put(c, 'zero_dte_paper:scan_ts', now - 7200)
        out = zdp.scan(db, c, cfg, now)
    assert out['opened'] == 1
    with db.tx() as c:
        t = db.get(c, 'trade:0dte-scan-zod1')
    assert t['kind'] == 'scanner' and t['qty'] == 1 and t['status'] == 'open'
    assert t['entry'] == 2.11


def test_zero_dte_paper_scanner_exits_on_half(db):
    from compass import zero_dte_paper as zdp
    from compass.config import Config
    now = _zdtp_now()
    cfg = Config()
    with db.tx() as c:
        db.append(c, 'alert', 'engine', 'NVDA261005C00285000', now - 600,
                  {'publication': {'category': 'options_0dte', 'event': 'ENTRY',
                                   'contract': {'symbol': 'NVDA261005C00285000',
                                                'underlying': 'NVDA', 'strike': 285,
                                                'type': 'call', 'expiry': '2026-10-05'}}},
                  key='zod2')
        db.put(c, 'quote:NVDA261005C00285000', {'bid': 2.00, 'ask': 2.10, 'ts': now - 20})
        db.put(c, 'zero_dte_paper:scan_ts', now - 7200)
        zdp.scan(db, c, cfg, now)
        # premium doubles -> +50% target
        db.put(c, 'quote:NVDA261005C00285000', {'bid': 3.30, 'ask': 3.40, 'ts': now + 30})
        out = zdp.scan(db, c, cfg, now + 61)
    assert out['closed'] == 1
    with db.tx() as c:
        t = db.get(c, 'trade:0dte-scan-zod2')
    assert t['status'] == 'closed' and t['exit_reason'] == 'target hit (+50%)'
    assert t['pnl'] > 0


def test_simple_0dte_aggregates_paper_trades(db):
    now = NOW
    with db.tx() as c:
        db.put(c, 'trade:0dte-spy-2026-10-05-call',
               {'id': 'x', 'kind': 'spy_plan', 'status': 'closed', 'pnl': 25.0,
                'exited_at': now})
        db.put(c, 'trade:0dte-spy-2026-10-04-put',
               {'id': 'y', 'kind': 'spy_plan', 'status': 'closed', 'pnl': -10.0,
                'exited_at': now - 86400})
        out = simple.summary(db, c, now)
    zd = out['types']['0dte']
    assert zd['stats']['tracked'] == 2
    assert zd['stats']['wins'] == 1
    assert zd['stats']['pnl'] == 15.0
    # The SPY morning plan was retired 2026-10-25 and its drills were
    # dropped from the lead 2026-11-16 (the trades still aggregate
    # into the headline stats above); the funnel publications lead.
    assert not any('SPY morning plan' in d['name'] for d in zd['drill'])
    assert zd['drill'][0]['name'] == 'Published trades (setup funnel)'


def test_detail_flow_pulses(db):
    now = NOW
    with db.tx() as c:
        db.append(c, 'flow_pulse', 'flow_pulse', 'MRK', now - 3600,
                  {'symbol': 'MRK', 'direction': 'bearish',
                   'directional_premium': 1735771, 'opposing_premium': 200000,
                   'print_count': 12, 'max_score': 94,
                   'suggested_contract': {'strike': 95, 'type': 'put', 'expiry': '2026-11-21'},
                   'first_seen': now - 3600},
                  key='flowpulse:2026-10-05:MRK:bearish')
        db.append(c, 'flow_pulse', 'flow_pulse', 'TSLA', now - 1800,
                  {'symbol': 'TSLA', 'direction': 'bullish',
                   'directional_premium': 5300000, 'opposing_premium': 100000,
                   'print_count': 20, 'max_score': 97,
                   'first_seen': now - 1800},
                  key='flowpulse:2026-10-05:TSLA:bullish')
        db.put(c, 'flow_pulse_track:flowpulse:2026-10-05:MRK:bearish',
               {'key': 'flowpulse:2026-10-05:MRK:bearish', 'symbol': 'MRK',
                'direction': 'bearish', 'status': 'open', 'fired_at': now - 3600})
        d = simple.detail(db, c, now, 'flow_pulse', 'Bearish flow')
    assert d['title'] == 'Bearish flow — pulse by pulse'
    assert len(d['items']) == 1
    it = d['items'][0]
    assert it['title'] == 'MRK bearish'
    assert '$1.7M' in it['sub']
    assert any(r[0] == 'Suggested contract' and '95P' in r[1] for r in it['rows'])
    assert any(r[0] == 'Track' and r[1] == 'Track open' for r in it['rows'])
    with db.tx() as c:
        d2 = simple.detail(db, c, now, 'flow_pulse', 'Bullish flow')
    assert len(d2['items']) == 1
    assert any(r[0] == 'Track' and r[1] == 'No track opened' for r in d2['items'][0]['rows'])


def test_flow_pulse_drill_includes_pulse_counts(db):
    now = NOW
    with db.tx() as c:
        db.append(c, 'flow_pulse', 'flow_pulse', 'MRK', now,
                  {'symbol': 'MRK', 'direction': 'bearish',
                   'directional_premium': 1735771, 'first_seen': now},
                  key='flowpulse:2026-10-05:MRK:bearish')
        out = simple.summary(db, c, now)
    fp = out['types']['flow_pulse']
    assert fp['stats']['pulses'] == 1
    bear = [d for d in fp['drill'] if d['name'] == 'Bearish flow'][0]
    assert bear['stats']['pulses'] == 1


def test_smoother_headline_counts_status_and_tallies_unmeasurable(db):
    # Headline (2026-10-26): every resolved pick counts by status; a
    # resolved pick without a usable exit quote is tallied as 'excluded',
    # not dropped. The detail view remains the measured-P&L listing.
    now = NOW
    measurable = _smoothers_payload(50.0, now)  # WIN with good quotes
    no_quotes = dict(_smoothers_payload(50.0, now), exit_quote=None)
    open_week = dict(_smoothers_payload(50.0, now), status='OPEN')
    with db.tx() as c:
        c.execute(db.insert(smoothers_weekly).values(
            id='s1', week='2026-10-05', ticker='DEMO', status='WIN',
            payload=measurable))
        c.execute(db.insert(smoothers_weekly).values(
            id='s2', week='2026-09-28', ticker='DEMO', status='WIN',
            payload=no_quotes))
        c.execute(db.insert(smoothers_weekly).values(
            id='s3', week='2026-10-12', ticker='DEMO', status='OPEN',
            payload=open_week))
        out = simple.summary(db, c, now)
    sm = out['types']['smoothers']
    assert sm['stats']['tracked'] == 2
    assert sm['stats']['wins'] == 2
    assert sm['stats']['measured'] == 1
    assert sm['stats']['excluded'] == 1
    assert sm['stats']['pnl'] == 49.68
    with db.tx() as c:
        d = simple.detail(db, c, now, 'smoothers', 'DEMO')
    assert len(d['items']) == 1
    assert d['items'][0]['result'] == '+$50'


def _tiered_payload(net_pnl, resolved_at, tier):
    p = _smoothers_payload(net_pnl, resolved_at)
    p['quality_tier'] = tier
    p['direction'] = 'long'
    return p


def test_weeklies_weeks_history(db):
    # The public page's Weeklies section lists one entry per board
    # week (newest first) on the headline basis, with the tier
    # breakdown the Friday tier series uses; only the current week
    # carries its status groups and every pick.
    now = NOW
    with db.tx() as c:
        c.execute(db.insert(smoothers_weekly).values(
            id='w1', week='2026-09-28', ticker='DEMO', status='LOSS',
            payload=_tiered_payload(-20.0, now - 7 * 86400, 'B')))
        c.execute(db.insert(smoothers_weekly).values(
            id='w2', week='2026-10-05', ticker='DEMO', status='WIN',
            payload=_tiered_payload(50.0, now, 'A+')))
        c.execute(db.insert(smoothers_weekly).values(
            id='w3', week='2026-10-05', ticker='OTHR', status='LOSS',
            payload=_tiered_payload(-20.0, now, 'A')))
        out = simple.summary(db, c, now)
    weeks = out['types']['smoothers']['weeks']
    assert [w['week'] for w in weeks] == ['2026-10-05', '2026-09-28']
    cur, past = weeks
    assert cur['current'] is True and past['current'] is False
    assert cur['picks'] == 2 and cur['scored'] == 2 and cur['hits'] == 1
    assert cur['net'] == round(49.68 - 20.32, 2)
    assert {t['tier'] for t in cur['tiers']} == {'A+', 'A'}
    aplus = [t for t in cur['tiers'] if t['tier'] == 'A+'][0]
    assert aplus['n'] == 1 and aplus['wins'] == 1 and aplus['net'] == 49.68
    assert {g['status'] for g in cur['groups']} == {'WIN', 'LOSS'}
    assert {p['ticker'] for p in cur['picks_detail']} == {'DEMO', 'OTHR'}
    assert past['hits'] == 0 and past['losses'] == 1
    assert past['tiers'][0]['tier'] == 'B'
    assert 'picks_detail' not in past and 'groups' not in past


def test_futures_week_aggregation(db):
    # Current-week futures record from the engine's own close events:
    # grouped session -> method group -> trade, futures symbols only.
    now = NOW
    with db.tx() as c:
        db.append(c, 'alert', 'engine', 'MNQ.c.0', now,
                  {'status': 'closed', 'strategy': 'survivor_s2_asia',
                   'symbol': 'MNQ.c.0', 'pnl': 10.0}, key='fw1')
        db.append(c, 'alert', 'engine', 'MES.c.0', now,
                  {'status': 'closed', 'strategy': 'ict-aoi-fade',
                   'symbol': 'MES.c.0', 'pnl': -4.0}, key='fw2')
        db.append(c, 'alert', 'engine', 'AAPL', now,
                  {'status': 'closed', 'strategy': 'survivor_s2_asia',
                   'symbol': 'AAPL', 'pnl': 999.0}, key='fw3')
        db.append(c, 'alert', 'engine', 'MNQ.c.0', now,
                  {'status': 'open', 'strategy': 'survivor_s2_asia',
                   'symbol': 'MNQ.c.0', 'pnl': 999.0}, key='fw4')
        db.append(c, 'alert', 'scanner', 'MNQ.c.0', now,
                  {'status': 'closed', 'strategy': 'survivor_s2_asia',
                   'symbol': 'MNQ.c.0', 'pnl': 999.0}, key='fw5')
        out = simple.summary(db, c, now)
    fw = out['tracking']['futures_week']
    assert fw is not None
    assert fw['closes'] == 2 and fw['net'] == 6.0
    assert len(fw['sessions']) == 1
    sess = fw['sessions'][0]
    assert sess['date'] == datetime.fromtimestamp(now, CT).date().isoformat()
    assert [g['name'] for g in sess['groups']] == ['Survivors',
                                                   'ICT detectors']
    surv = sess['groups'][0]
    assert surv['closes'] == 1 and surv['net'] == 10.0
    assert surv['trades'][0]['symbol'] == 'MNQ.c.0'


def test_glance_from_same_aggregates(db):
    now = NOW
    with db.tx() as c:
        db.put(c, 'trade:ict-g9', {'id': 'ict-g9', 'symbol': 'MCL.v.0',
                                   'direction': 'short', 'qty': 1,
                                   'strategy': 'ict-aoi-fade', 'pnl': 25.0,
                                   'traderspost_sent': True,
                                   'entered_at': now - 7200,
                                   'exited_at': now})
        out = simple.summary(db, c, now)
    g = out['glance']
    assert g is not None
    today = datetime.fromtimestamp(now, CT).date().isoformat()
    assert g['today']['date'] == today
    assert g['today']['pnl'] == 25.0
    assert g['week']['pnl'] == 25.0 and g['month']['pnl'] == 25.0
    assert g['win_rate']['tracked'] == 1 and g['win_rate']['pct'] == 100.0
