"""Scanner x TM A/B shadow (registration 2026-12-14).

Pins: the TM stamp (fresh/stale/missing, magnet rule), B1/B2
membership, B2's TM construction through the study's own bracket
path, the freshness gate, fail-open behavior, Arm A's untouched
default path, and the readout export's coverage + paging.
"""
from datetime import datetime
import pytest
from sqlalchemy import select
from compass.config import Config
from compass.store import Store
from compass.engine import Engine, spec
from compass.setup_study import SetupStudy, trials, export_tm_ab
from compass import scanner_tm_ab
from compass.market import CT

NOW = datetime(2026, 9, 14, 9, 46, tzinfo=CT).timestamp()  # Mon 09:46 CT


@pytest.fixture
def cfg():
    return Config(local=True, stocks=('SPY',), futures=('MES.c.0',),
                  extra_futures=(), databento='', alpaca_key='',
                  alpaca_secret='', matrix='', massive='', discord='')


@pytest.fixture
def db(tmp_path):
    db = Store('sqlite:///' + str(tmp_path / 'tmab.db'))
    db.initialize()
    yield db
    db.engine.dispose()


def quote(now=NOW, bid=100, ask=100.25):
    return dict(ts=now, bid=bid, ask=ask, bid_size=10, ask_size=10)


def signal(id='s1', side='long', symbol='SPY'):
    return dict(id=id, symbol=symbol,
                strategy='compass-scanner-v2:trend_pullback',
                rule='trend_pullback', side=side, signal_time=NOW,
                signal_price=100, stop_distance=2, track='intraday')


def put_tm(db, c, spot=100.5, flip=99.0, gex_age=60, apex_age=120,
           levels=None, gex=True, apex=True):
    if gex:
        db.put(c, 'tmgex:SPY', {'symbol': 'SPY', 'spot': spot,
                                'flip_src': flip, 'flip_dist_pct': 1.5,
                                'received': NOW - gex_age})
    if apex:
        db.put(c, 'apex:SPY', {
            'received': NOW - apex_age,
            'levels': levels if levels is not None else [
                {'kind': 'apex', 'price': 103.0, 'score': 100},
                {'kind': 'apex', 'price': 101.0, 'score': 80},
                {'kind': 'other', 'price': 105.0, 'score': 100},
                {'kind': 'apex', 'price': 98.0, 'score': 90}]})


def rows(c):
    return c.execute(select(trials.c.payload)
                     .order_by(trials.c.source_id)).scalars().all()


# ---------- snapshot / stamp ----------

def test_snapshot_fresh_stamps_flip_and_trade_side_magnet(db, cfg):
    with db.tx() as c:
        put_tm(db, c)
        long_stamp = scanner_tm_ab.snapshot(db, c, 'SPY', 'long', NOW)
        short_stamp = scanner_tm_ab.snapshot(db, c, 'SPY', 'short', NOW)
    assert long_stamp['status'] == 'fresh'
    assert long_stamp['spot'] == 100.5 and long_stamp['flip'] == 99.0
    assert long_stamp['flip_side'] == 1
    assert long_stamp['age_s'] == 60
    # Highest score on the trade side wins (103 @100 over 101 @80);
    # the 'other'-kind 105 @100 is not an apex magnet.
    assert long_stamp['magnet']['price'] == 103.0
    assert long_stamp['magnet']['score'] == 100
    assert short_stamp['magnet']['price'] == 98.0


def test_snapshot_stale_and_missing_are_miss_markers(db, cfg):
    with db.tx() as c:
        put_tm(db, c, gex_age=601)
        stale = scanner_tm_ab.snapshot(db, c, 'SPY', 'long', NOW)
    assert stale['status'] == 'stale' and stale['age_s'] == 601
    with db.tx() as c:
        missing = scanner_tm_ab.snapshot(db, c, 'QQQ', 'long', NOW)
    assert missing['status'] == 'missing'


def test_snapshot_stale_apex_means_no_magnet_but_fresh_stamp(db, cfg):
    with db.tx() as c:
        put_tm(db, c, apex_age=1801)
        stamp = scanner_tm_ab.snapshot(db, c, 'SPY', 'long', NOW)
    assert stamp['status'] == 'fresh'
    assert stamp['magnet'] is None
    assert stamp['magnet_age_s'] == 1801


# ---------- membership ----------

def _stamp(spot, flip, magnet=None):
    return {'status': 'fresh', 'spot': spot, 'flip': flip,
            'magnet': magnet}


def test_b1_membership_sides_and_boundary():
    assert scanner_tm_ab.b1_member(_stamp(100.5, 99.0), 'long')
    assert not scanner_tm_ab.b1_member(_stamp(98.0, 99.0), 'long')
    assert scanner_tm_ab.b1_member(_stamp(98.0, 99.0), 'short')
    assert not scanner_tm_ab.b1_member(_stamp(100.5, 99.0), 'short')
    # spot exactly on the flip satisfies both frozen inequalities.
    assert scanner_tm_ab.b1_member(_stamp(99.0, 99.0), 'long')
    assert scanner_tm_ab.b1_member(_stamp(99.0, 99.0), 'short')
    assert not scanner_tm_ab.b1_member({'status': 'stale'}, 'long')
    assert not scanner_tm_ab.b1_member(None, 'long')


def test_b2_membership_needs_directional_magnet_and_flip_on_stop_side():
    mag = {'price': 103.0, 'score': 100, 'dist': 2.5}
    assert scanner_tm_ab.b2_member(_stamp(100.5, 99.0, mag), 'long')
    # Flip above spot is on the wrong side for a long.
    assert not scanner_tm_ab.b2_member(_stamp(100.5, 102.0, mag), 'long')
    # No magnet, no arm.
    assert not scanner_tm_ab.b2_member(_stamp(100.5, 99.0, None), 'long')
    mag_dn = {'price': 98.0, 'score': 90, 'dist': -2.5}
    assert scanner_tm_ab.b2_member(_stamp(100.5, 102.0, mag_dn), 'short')
    assert not scanner_tm_ab.b2_member(_stamp(100.5, 99.0, mag_dn), 'short')
    assert not scanner_tm_ab.b2_member({'status': 'missing'}, 'long')


# ---------- engine integration ----------

def _engine(db, cfg, on=True):
    cfg.scanner_tm_ab = on
    return Engine(db, cfg)


def test_engine_creates_a_b1_b2_with_frozen_constructions(db, cfg):
    engine = _engine(db, cfg)
    with db.tx() as c:
        db.put(c, 'quote:SPY', quote())
        put_tm(db, c)
        engine.observe_setup(c, signal(), NOW, alerted=True, primary=True)
        created = rows(c)
    assert len(created) == 3
    a, b1, b2 = created  # ordered by source_id: s1, s1:tm-b1, s1:tm-b2
    assert 'tm_arm' not in a and a['tm']['status'] == 'fresh'
    assert a['tm']['flip'] == 99.0
    # B1: identical construction to A, shadow bookkeeping only.
    assert b1['tm_arm'] == 'B1' and b1['alerted'] is False
    assert b1['primary'] is False
    assert (b1['entry'], b1['stop'], b1['target']) == \
        (a['entry'], a['stop'], a['target'])
    assert b1['strategy'].endswith('|tm-b1')
    # B2: stop = flip, target = magnet, entry = A's basis, risk from
    # the TM distance.
    assert b2['tm_arm'] == 'B2' and b2['alerted'] is False
    assert b2['entry'] == a['entry']
    assert b2['stop'] == 99.0 and b2['target'] == 103.0
    assert b2['initial_risk'] == pytest.approx(b2['entry'] - 99.0)
    assert b2['status'] == 'open'
    assert b2['flatten_at'] == a['flatten_at']


def test_engine_b2_short_construction(db, cfg):
    engine = _engine(db, cfg)
    with db.tx() as c:
        db.put(c, 'quote:SPY', quote())
        put_tm(db, c, spot=100.5, flip=102.0)
        engine.observe_setup(c, signal(side='short'), NOW)
        created = rows(c)
    b2 = [p for p in created if p.get('tm_arm') == 'B2']
    assert len(b2) == 1
    b2 = b2[0]
    assert b2['stop'] == 102.0 and b2['target'] == 98.0
    assert b2['initial_risk'] == pytest.approx(102.0 - b2['entry'])


def test_engine_disagreement_creates_no_b_arms(db, cfg):
    engine = _engine(db, cfg)
    with db.tx() as c:
        db.put(c, 'quote:SPY', quote())
        # Long into spot below the flip: B1 gate fails; the flip is
        # also on the wrong side for B2.
        put_tm(db, c, spot=98.0, flip=99.0)
        engine.observe_setup(c, signal(), NOW)
        created = rows(c)
    assert len(created) == 1
    assert created[0]['tm']['status'] == 'fresh'


def test_engine_stale_tm_stamps_miss_and_creates_no_b_arms(db, cfg):
    engine = _engine(db, cfg)
    with db.tx() as c:
        db.put(c, 'quote:SPY', quote())
        put_tm(db, c, gex_age=3600)
        engine.observe_setup(c, signal(), NOW)
        created = rows(c)
    assert len(created) == 1
    assert created[0]['tm']['status'] == 'stale'


def test_engine_flag_off_leaves_a_byte_identical(db, cfg):
    engine = _engine(db, cfg, on=False)
    with db.tx() as c:
        db.put(c, 'quote:SPY', quote())
        put_tm(db, c)
        engine.observe_setup(c, signal(), NOW)
        created = rows(c)
    assert len(created) == 1
    assert 'tm' not in created[0] and 'tm_arm' not in created[0]


def test_engine_uncovered_symbol_gets_no_stamp(db, cfg):
    engine = _engine(db, cfg)
    with db.tx() as c:
        db.put(c, 'quote:CRM', quote())
        engine.observe_setup(c, signal(id='u1', symbol='CRM'), NOW)
        created = rows(c)
    assert len(created) == 1 and 'tm' not in created[0]


def test_engine_dedupes_arms_on_repeat_observe(db, cfg):
    engine = _engine(db, cfg)
    with db.tx() as c:
        db.put(c, 'quote:SPY', quote())
        put_tm(db, c)
        engine.observe_setup(c, signal(), NOW)
        engine.observe_setup(c, signal(), NOW)
        assert len(rows(c)) == 3


def test_engine_fail_open_when_snapshot_raises(db, cfg, monkeypatch):
    engine = _engine(db, cfg)

    def boom(*a, **k):
        raise RuntimeError('tm read exploded')

    monkeypatch.setattr(scanner_tm_ab, 'snapshot', boom)
    with db.tx() as c:
        db.put(c, 'quote:SPY', quote())
        trial = engine.observe_setup(c, signal(), NOW)
        created = rows(c)
    assert trial is not None
    assert len(created) == 1 and 'tm' not in created[0]


def test_b2_degenerate_geometry_is_excluded_not_repaired(db, cfg):
    engine = _engine(db, cfg)
    with db.tx() as c:
        db.put(c, 'quote:SPY', quote())
        # Magnet at 100.10 is beyond TM spot (100.05) but inside the
        # executable entry (ask + tick = 100.26): unbuildable.
        put_tm(db, c, spot=100.05, flip=99.0,
               levels=[{'kind': 'apex', 'price': 100.10, 'score': 100}])
        engine.observe_setup(c, signal(), NOW)
        created = rows(c)
    b2 = [p for p in created if p.get('tm_arm') == 'B2']
    assert len(b2) == 1
    assert b2[0]['status'] == 'excluded'
    assert 'TM construction' in (b2[0]['reason'] or '')


# ---------- study-level defaults ----------

def test_study_start_default_has_no_tm_fields(db, cfg):
    study = SetupStudy(db, cfg)
    with db.tx() as c:
        db.put(c, 'quote:SPY', quote())
        study.start(c, signal(), NOW, spec('SPY'),
                    alerted=False, primary=False)
        created = rows(c)
    assert len(created) == 1
    assert 'tm' not in created[0] and 'tm_arm' not in created[0]


# ---------- export ----------

def test_export_covers_only_covered_symbols_and_pages_fully(db, cfg):
    engine = _engine(db, cfg)
    with db.tx() as c:
        db.put(c, 'quote:SPY', quote())
        db.put(c, 'quote:CRM', quote())
        put_tm(db, c)
        engine.observe_setup(c, signal(), NOW)
        engine.observe_setup(c, signal(id='u1', symbol='CRM'), NOW)
        all_rows = export_tm_ab(c, since=NOW - 10, limit=200)
    assert len(all_rows) == 3  # SPY A + B1 + B2; the CRM trial is out
    assert all(p['symbol'] == 'SPY' for p in all_rows)
    # Page through with limit=1: every row exactly once, in order.
    seen, cursor = [], (None, None)
    with db.tx() as c:
        while True:
            page = export_tm_ab(c, since=NOW - 10,
                                after_started=cursor[0],
                                after_id=cursor[1], limit=1)
            if not page:
                break
            seen.extend(page)
            cursor = (page[-1]['started'], page[-1]['id'])
            if len(page) < 1:
                break
    assert [p['id'] for p in seen] == [p['id'] for p in all_rows]
