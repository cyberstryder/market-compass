"""Structural 0DTE forward shadow (2026-12-17, Josh): registration
files/structural-0dte-shadow-registration-2026-12-17.md.

Pins: (1) the dominant-strike computation (band, share gate inputs,
zero-OI); (2) the per-class OTM strike rule; (3) the capture schema
check; (4) the scan gate (flag off = no-op) and the bootstrap/sample
rule (no backfill: a day-state built for a session whose window had
already passed when the book bootstrapped is never fed); (5) the
three frozen setups on synthetic bars — S1 gravity ride fires on
the first close inside NEAR from outside, S2 strike rejection fires
on the NEXT bar's close back outside NEAR after an INNER touch, S3
unwind benchmark fires at 15:00 on the positioning side; (6) the OI
vintage gate (older than T-2 sessions = data gap, no signals); (7)
NDX day-state from the OPRA capture with the QQQ x ratio spot
substitution stamped on the signal.
"""
from types import SimpleNamespace

import pytest
from sqlalchemy import select

import compass.app  # noqa: F401  (registers every table in store meta)
from compass.market import NY
from compass.store import Store
from compass.structural_0dte import (
    KIND, STATE_KEY, dominant_strike, episodes, occ_symbol,
    pick_strike, scan, validate_capture)
from datetime import datetime

FRI = '2026-12-18'      # Friday session
MON = '2026-12-21'      # Monday session


def _ts(date_str, hh, mm):
    return datetime.fromisoformat(date_str).replace(
        hour=hh, minute=mm, tzinfo=NY).timestamp()


def _cfg(on=True):
    return SimpleNamespace(structural_0dte_enabled=on)


def _store(tmp_path, name='sodte.db'):
    store = Store('sqlite:///' + str(tmp_path / name))
    store.initialize()
    return store


def _chain_payload(date_str, k_star=620.0, prior_close=615.0,
                   oi_date='2026-12-17', k_call=5000, k_put=3000):
    contracts = []
    for strike in range(600, 631):
        for typ, oi in (('call', 10), ('put', 10)):
            contracts.append({'expiry': date_str, 'strike': float(strike),
                              'type': typ, 'oi': oi, 'oi_date': oi_date})
    contracts.append({'expiry': date_str, 'strike': k_star,
                      'type': 'call', 'oi': k_call, 'oi_date': oi_date})
    contracts.append({'expiry': date_str, 'strike': k_star,
                      'type': 'put', 'oi': k_put, 'oi_date': oi_date})
    return {'contracts': contracts, 'underlying_close': prior_close}


def _seed_chain(db, date_str, sym='QQQ', **kw):
    with db.tx() as c:
        db.append(c, 'chain_open', 'test', sym, _ts(date_str, 9, 36),
                  _chain_payload(date_str, **kw),
                  key='chain_open:%s:%s' % (date_str, sym))


def _seed_bars(db, sym, date_str, closes):
    """closes: {bucket_start 'HH:MM': close} — each 5-minute bucket
    becomes five flat 1-minute bars in bar_window."""
    rows = []
    for hhmm, close in closes.items():
        hh, mm = int(hhmm[:2]), int(hhmm[3:])
        start = _ts(date_str, hh, mm)
        for k in range(5):
            rows.append([start + 60 * k, close, close, close, close, 0])
    rows.sort(key=lambda r: r[0])
    with db.tx() as c:
        db.put(c, 'bar_window:' + sym, rows)


def _episodes(db):
    with db.tx() as c:
        return c.execute(select(episodes.c.payload)).scalars().all()


# ------------------------------------------------------------- units --

def test_dominant_strike_band_and_share():
    oi = {100.0: {'call': 50, 'put': 50},
          110.0: {'call': 900, 'put': 100},
          130.0: {'call': 5000, 'put': 5000}}   # outside +/-10% of 105
    dom = dominant_strike(oi, 105.0)
    assert dom['k_star'] == 110.0
    assert dom['band_oi_total'] == 1100
    assert dom['k_share'] == pytest.approx(1000 / 1100)
    assert dom['strikes'] == [100.0, 110.0]
    assert dominant_strike({100.0: {'call': 0, 'put': 0}}, 100.0) is None
    assert dominant_strike(oi, 0) is None


def test_pick_strike_classes():
    strikes = [97.0, 98.0, 99.0, 100.0, 101.0, 102.0, 103.0]
    # index band 0.50%: spot 100 -> call threshold 100.5 -> 101
    assert pick_strike(strikes, 100.0, 'call', 0.005) == 101.0
    # single band 1.00%: threshold 101.0 -> 101 (at or beyond)
    assert pick_strike(strikes, 100.0, 'call', 0.01) == 101.0
    # put side: first strike at/below spot x (1 - band)
    assert pick_strike(strikes, 100.0, 'put', 0.005) == 99.0
    assert pick_strike(strikes, 100.0, 'put', 0.01) == 99.0
    assert pick_strike(strikes, 103.0, 'call', 0.005) is None
    assert pick_strike(strikes, 100.0, 'call', 0.005) != 100.0


def test_occ_symbol():
    assert occ_symbol('QQQ', FRI, 'call', 622.0) == 'QQQ261218C00622000'
    assert occ_symbol('NDXP', FRI, 'put', 25500.0) == \
        'NDXP261218P25500000'


def test_validate_capture():
    good = {'date': FRI, 'oi_date': '2026-12-17', 'ratio': 41.0,
            'ndx_close': 25420.0, 'qqq_close': 620.0,
            'expiries': [FRI],
            'oi': {'25500': {'call': 900, 'put': 700}}}
    assert validate_capture(good) == (True, None)
    bad = dict(good, expiries=['2026-12-19'])
    assert validate_capture(bad)[0] is False
    bad2 = dict(good, oi={'x': {'call': 1, 'put': 1}})
    assert validate_capture(bad2)[0] is False
    assert validate_capture({'date': FRI})[0] is False


# -------------------------------------------------------------- scan --

def test_scan_flag_off_is_noop(tmp_path):
    db = _store(tmp_path)
    out = Structural0DTEScan(db, _cfg(on=False), _ts(FRI, 10, 0))
    assert out == {'ran': False, 'reason': 'disabled'}
    assert _episodes(db) == []


def Structural0DTEScan(db, cfg, now):
    with db.tx() as c:
        return scan(db, c, cfg, now)


PATH_A = {   # rises from outside NEAR into it; S1 + S3 fire, S2 only touches
    '14:25': 614.0, '14:30': 615.0, '14:35': 616.5, '14:40': 618.5,
    '14:45': 619.0, '14:50': 619.5, '14:55': 619.8, '15:00': 620.1,
    '15:05': 620.2, '15:10': 620.2, '15:15': 620.2, '15:20': 620.2,
    '15:25': 620.2, '15:30': 620.2, '15:35': 620.2, '15:40': 620.2,
}


def test_scan_s1_and_s3_fire(tmp_path):
    db = _store(tmp_path)
    _seed_chain(db, FRI)
    _seed_bars(db, 'QQQ', FRI, PATH_A)
    out = Structural0DTEScan(db, _cfg(), _ts(FRI, 10, 0))   # bootstrap
    assert out['ran'] and out['fired'] == []
    out = Structural0DTEScan(db, _cfg(), _ts(FRI, 16, 0))   # window done
    eps = _episodes(db)
    by_setup = {p['signal']['setup']: p for p in eps}
    assert set(by_setup) == {'S1', 'S3'}
    s1 = by_setup['S1']['signal']
    assert s1['side'] == 'call' and s1['strike'] == 622.0
    assert s1['contract'] == 'QQQ261218C00622000'
    assert s1['signal_ts'] == _ts(FRI, 14, 45)   # end of the 14:40 bar
    assert s1['k_star'] == 620.0 and s1['oi_date'] == '2026-12-17'
    s3 = by_setup['S3']['signal']
    assert s3['side'] == 'call'                  # call OI >= put OI at K*
    assert s3['signal_ts'] == _ts(FRI, 15, 0)
    with db.tx() as c:
        st = db.get(c, STATE_KEY)
    assert st['per_name']['QQQ']['first_counted_session'] == FRI
    assert st['counts']['signaled'] == 2


def test_scan_no_backfill_when_bootstrapped_late(tmp_path):
    db = _store(tmp_path)
    _seed_chain(db, FRI)
    _seed_bars(db, 'QQQ', FRI, PATH_A)
    # First ever scan is AFTER Friday's window: the day never counts.
    out = Structural0DTEScan(db, _cfg(), _ts(FRI, 16, 0))
    assert out['ran']
    assert _episodes(db) == []
    with db.tx() as c:
        st = db.get(c, STATE_KEY)
    assert st['per_name']['QQQ']['first_counted_session'] is None


PATH_B = {   # touches INNER from below, next bar rejects: S2 put fires
    '14:25': 619.5, '14:30': 619.5, '14:35': 617.0, '14:40': 617.2,
    '14:45': 617.4, '14:50': 617.6, '14:55': 617.8, '15:00': 618.0,
    '15:05': 618.0, '15:10': 618.0, '15:15': 618.0, '15:20': 618.0,
    '15:25': 618.0, '15:30': 618.0, '15:35': 618.0, '15:40': 618.0,
}


def test_scan_s2_rejection_fires(tmp_path):
    db = _store(tmp_path)
    _seed_chain(db, MON, oi_date='2026-12-18')
    _seed_bars(db, 'QQQ', MON, PATH_B)
    Structural0DTEScan(db, _cfg(), _ts(MON, 10, 0))
    Structural0DTEScan(db, _cfg(), _ts(MON, 16, 0))
    eps = _episodes(db)
    by_setup = {p['signal']['setup']: p for p in eps}
    assert 'S2' in by_setup and 'S1' not in by_setup  # ref inside NEAR
    s2 = by_setup['S2']['signal']
    assert s2['side'] == 'put'
    assert s2['signal_ts'] == _ts(MON, 14, 40)   # end of the 14:35 bar
    # put strike: first at/beyond the index band 0.50% below spot
    assert s2['strike'] == 613.0                 # <= 617.0 * 0.995


def test_scan_stale_oi_is_a_gap_not_a_signal(tmp_path):
    db = _store(tmp_path)
    _seed_chain(db, FRI, oi_date='2026-12-14')   # 3 sessions old
    _seed_bars(db, 'QQQ', FRI, PATH_A)
    Structural0DTEScan(db, _cfg(), _ts(FRI, 10, 0))
    Structural0DTEScan(db, _cfg(), _ts(FRI, 16, 0))
    assert _episodes(db) == []
    with db.tx() as c:
        day = db.get(c, 'structural_0dte:day:QQQ:' + FRI)
        st = db.get(c, STATE_KEY)
    assert day['eligible'] is False and day['gap'] is True
    assert day['reason'] == 'oi_vintage_stale'
    assert st['counts']['day_gaps'] == 1


def test_scan_ndx_from_capture_with_ratio_stamp(tmp_path):
    db = _store(tmp_path)
    _seed_chain(db, FRI)                          # QQQ's own day state
    _seed_bars(db, 'QQQ', FRI, PATH_A)
    cap = {'date': FRI, 'oi_date': '2026-12-17', 'ratio': 41.0,
           'ndx_close': 25420.0, 'qqq_close': 620.0, 'expiries': [FRI],
           'captured_at': _ts(FRI, 9, 0),
           'oi': {'25400': {'call': 5, 'put': 5},
                  '25450': {'call': 5, 'put': 5},
                  '25500': {'call': 900, 'put': 700},
                  '25550': {'call': 5, 'put': 5},
                  '25600': {'call': 5, 'put': 5}}}
    with db.tx() as c:
        db.put(c, 'structural_0dte:ndx_capture:' + FRI, cap)
    Structural0DTEScan(db, _cfg(), _ts(FRI, 10, 0))
    Structural0DTEScan(db, _cfg(), _ts(FRI, 16, 0))
    ndx = [p for p in _episodes(db) if p['symbol'] == 'NDX']
    assert ndx, 'expected at least one NDX signal'
    s1 = [p for p in ndx if p['signal']['setup'] == 'S1']
    assert s1, 'expected the NDX gravity ride to fire'
    sig = s1[0]['signal']
    assert sig['spot_source'] == 'qqq_x_ratio' and sig['ratio'] == 41.0
    assert sig['k_star'] == 25500.0
    assert sig['contract'].startswith('NDXP261218C')
    with db.tx() as c:
        st = db.get(c, STATE_KEY)
    assert st['per_name']['NDX']['first_counted_session'] == FRI
    assert st['ndx_capture']['date'] == FRI
