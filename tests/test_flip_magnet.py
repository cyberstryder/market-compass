"""Flip/Magnet multi-name paper book (2026-12-18, Josh):
registration files/flip-magnet-multiname-registration-2026-12-18.md.

Pins: (1) the structure builder (short leg at the magnet strike,
long leg 3 listed strikes inside, tie-to-inside, insufficient
grid); (2) the magnet rule (strongest score on the trade side);
(3) the scan gate (flag off = no-op) and the bootstrap/sample rule
(no backfill); (4) selection outcomes — dead zone no-trade, stale
apex at the cutoff = data gap (never a silent zero), magnet
missing = no-trade; (5) the 5-min-close trigger through the long
strike and the flip invalidation stamp; (6) the NDX proxy arm —
QQQ levels x the morning capture ratio, capture strike grid,
PROXY stamps; (7) PLTR never enters the machinery (NOT
APPLICABLE); (8) weekday gates + the holiday shift (Thu
2026-12-24 carries the Mon/Wed/Fri names).
"""
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from sqlalchemy import select

import compass.app  # noqa: F401  (registers every table in store meta)
from compass.flip_magnet import (
    DAY_PREFIX, KIND, STATE_KEY, build_structure, episodes, scan,
    strongest_magnet, _calendar_eligible)
from compass.store import Store

CT = ZoneInfo("America/Chicago")
MON = '2026-12-21'      # Monday session
TUE = '2026-12-22'
WED = '2026-12-23'
THU = '2026-12-24'      # early-close session; Fri 25th is Christmas
FRI = '2026-12-18'      # Friday session


def _ts(date_str, hh, mm):
    return datetime.fromisoformat(date_str).replace(
        hour=hh, minute=mm, tzinfo=CT).timestamp()


def _cfg(on=True):
    return SimpleNamespace(flip_magnet_enabled=on)


def _store(tmp_path, name='fm.db'):
    store = Store('sqlite:///' + str(tmp_path / name))
    store.initialize()
    return store


def _scan(db, cfg, now):
    with db.tx() as c:
        return scan(db, c, cfg, now)


def _seed_gex(db, sym, now, spot=618.0, flip=622.0):
    with db.tx() as c:
        db.put(c, 'tmgex:' + sym, {
            'spot': spot, 'flip_src': flip, 'total_gex': -1.2e9,
            'bias': 'short_gamma', 'received': now, 'source_ts': now})


def _seed_apex(db, sym, now, levels=None):
    levels = levels if levels is not None else [
        {'kind': 'apex', 'price': 610.0, 'score': 100},
        {'kind': 'apex', 'price': 612.0, 'score': 90},
        {'kind': 'apex', 'price': 630.0, 'score': 100},
        {'kind': 'gamma_flip', 'price': 622.0}]
    with db.tx() as c:
        db.put(c, 'apex:' + sym, {'levels': levels, 'received': now,
                                  'source_ts': now})


def _seed_chain(db, date_str, sym, lo=600, hi=640):
    contracts = []
    for strike in range(lo, hi + 1):
        for typ in ('call', 'put'):
            contracts.append({'expiry': date_str,
                              'strike': float(strike), 'type': typ,
                              'oi': 10, 'oi_date': '2026-12-17'})
    with db.tx() as c:
        db.append(c, 'chain_open', 'test', sym, _ts(date_str, 8, 35),
                  {'contracts': contracts, 'underlying_close': 615.0},
                  key='chain_open:%s:%s' % (date_str, sym))


def _seed_bars(db, sym, date_str, closes):
    """closes: {bucket_start 'HH:MM' (CT): close} — five flat
    1-minute bars per 5-minute bucket in bar_window."""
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


def _day(db, name, date_str):
    with db.tx() as c:
        return db.get(c, DAY_PREFIX + name + ':' + date_str)


def _state(db):
    with db.tx() as c:
        return db.get(c, STATE_KEY)


def _seed_qqq_monday(db, sel_now):
    _seed_gex(db, 'QQQ', sel_now)                 # spot 618 < flip 622
    _seed_apex(db, 'QQQ', sel_now)
    _seed_chain(db, MON, 'QQQ')


# ------------------------------------------------------------- units --

def test_build_structure_put_and_call():
    grid = [float(s) for s in range(600, 631)]
    st, reason = build_structure(grid, 'put', 610.0)
    assert reason is None
    assert st['short'] == 610.0 and st['long'] == 613.0
    assert st['width'] == 3.0 and st['tp_value'] == 2.25
    st, _ = build_structure(grid, 'call', 625.0)
    assert st['short'] == 625.0 and st['long'] == 622.0


def test_build_structure_wide_grid_and_ties():
    grid = [float(s) for s in range(25300, 25801, 25)]
    st, _ = build_structure(grid, 'put', 25510.0)
    assert st['short'] == 25500.0 and st['long'] == 25575.0
    assert st['width'] == 75.0
    # equidistant strikes: the inside one wins (put -> higher)
    tie_grid = [694.0, 696.0, 698.0, 700.0, 702.0, 704.0, 706.0,
                708.0, 710.0]
    st, _ = build_structure(tie_grid, 'put', 703.0)
    assert st['short'] == 704.0
    st, _ = build_structure(tie_grid, 'call', 703.0)
    assert st['short'] == 702.0


def test_build_structure_insufficient():
    grid = [700.0, 701.0, 702.0]
    st, reason = build_structure(grid, 'put', 702.0)
    assert st is None and reason == 'insufficient_strikes'
    st, reason = build_structure([], 'put', 700.0)
    assert st is None and reason == 'no_grid'


def test_strongest_magnet_side_and_score():
    levels = [{'kind': 'apex', 'price': 610.0, 'score': 100},
              {'kind': 'apex', 'price': 612.0, 'score': 90},
              {'kind': 'apex', 'price': 630.0, 'score': 100},
              {'kind': 'gamma_flip', 'price': 622.0, 'score': 999}]
    m = strongest_magnet(levels, 618.0, 'put')
    assert m == {'price': 610.0, 'score': 100}
    m = strongest_magnet(levels, 618.0, 'call')
    assert m == {'price': 630.0, 'score': 100}
    assert strongest_magnet(levels, 640.0, 'call') is None


def test_calendar_eligible_weekdays_and_shift():
    assert _calendar_eligible('QQQ', MON)
    assert _calendar_eligible('AMD', MON)
    assert not _calendar_eligible('AMD', TUE)
    assert _calendar_eligible('AMD', WED)
    # Christmas week: Fri 25th is not a session, Thu 24th is the
    # week's last session and carries the Mon/Wed/Fri names.
    assert _calendar_eligible('MSFT', THU)
    assert _calendar_eligible('QQQ', THU)
    assert not _calendar_eligible('MSFT', TUE)


# -------------------------------------------------------------- scan --

def test_scan_flag_off_is_noop(tmp_path):
    db = _store(tmp_path)
    out = _scan(db, _cfg(on=False), _ts(MON, 10, 0))
    assert out == {'ran': False, 'reason': 'disabled'}
    assert _episodes(db) == []


def test_selection_and_trigger_qqq(tmp_path):
    db = _store(tmp_path)
    sel = _ts(MON, 9, 36)
    _seed_qqq_monday(db, sel)
    _seed_bars(db, 'QQQ', MON, {
        '09:35': 617.0, '09:40': 617.0, '09:45': 616.0,
        '09:50': 615.0, '09:55': 614.0, '10:00': 612.5,
        '10:05': 612.0})
    _scan(db, _cfg(), _ts(MON, 8, 0))            # bootstrap
    out = _scan(db, _cfg(), sel)
    assert 'QQQ:selected' in out['actions']
    day = _day(db, 'QQQ', MON)
    assert day['status'] == 'selected' and day['counted'] is True
    assert day['side'] == 'put'
    assert day['magnet'] == {'price': 610.0, 'score': 100}
    assert day['short_strike'] == 610.0 and day['long_strike'] == 613.0
    assert day['width'] == 3.0 and day['tp_value'] == 2.25
    out = _scan(db, _cfg(), _ts(MON, 10, 10))
    assert 'QQQ:triggered' in out['actions']
    eps = _episodes(db)
    assert len(eps) == 1
    p = eps[0]
    assert p['symbol'] == 'QQQ' and p['status'] == 'triggered'
    assert p['selection']['long_symbol'] == 'QQQ261221P00613000'
    assert p['selection']['short_symbol'] == 'QQQ261221P00610000'
    assert p['trigger']['bar_end'] == _ts(MON, 10, 5)
    st = _state(db)
    assert st['per_name']['QQQ']['first_counted_session'] == MON
    assert st['counts']['triggers'] == 1


def test_invalidation_stamped_after_trigger(tmp_path):
    db = _store(tmp_path)
    sel = _ts(MON, 9, 36)
    _seed_qqq_monday(db, sel)
    _seed_bars(db, 'QQQ', MON, {
        '09:35': 617.0, '09:40': 616.0, '09:45': 615.0,
        '09:50': 614.0, '09:55': 614.0, '10:00': 612.5,
        '10:05': 612.0, '10:10': 615.0, '10:15': 623.0,
        '10:20': 624.0})
    _scan(db, _cfg(), _ts(MON, 8, 0))
    _scan(db, _cfg(), sel)
    _scan(db, _cfg(), _ts(MON, 10, 10))
    out = _scan(db, _cfg(), _ts(MON, 10, 25))
    assert 'QQQ:invalidation' in out['actions']
    day = _day(db, 'QQQ', MON)
    assert day['invalidation']['bar_end'] == _ts(MON, 10, 20)
    assert day['invalidation']['close'] == 623.0


def test_dead_zone_no_trade(tmp_path):
    db = _store(tmp_path)
    sel = _ts(MON, 9, 36)
    _seed_gex(db, 'QQQ', sel, spot=621.5, flip=622.0)  # within 0.15%
    _seed_apex(db, 'QQQ', sel)
    _seed_chain(db, MON, 'QQQ')
    _scan(db, _cfg(), _ts(MON, 8, 0))
    _scan(db, _cfg(), sel)
    day = _day(db, 'QQQ', MON)
    assert day['status'] == 'no_trade' and day['reason'] == 'dead_zone'
    assert _episodes(db) == []


def test_magnet_missing_no_trade(tmp_path):
    db = _store(tmp_path)
    sel = _ts(MON, 9, 36)
    _seed_gex(db, 'QQQ', sel)                     # put side (below flip)
    _seed_apex(db, 'QQQ', sel, levels=[           # nothing below spot
        {'kind': 'apex', 'price': 630.0, 'score': 100},
        {'kind': 'gamma_flip', 'price': 622.0}])
    _seed_chain(db, MON, 'QQQ')
    _scan(db, _cfg(), _ts(MON, 8, 0))
    _scan(db, _cfg(), sel)
    day = _day(db, 'QQQ', MON)
    assert day['status'] == 'no_trade'
    assert day['reason'] == 'magnet_missing'


def test_stale_apex_is_a_gap_at_cutoff_never_a_zero(tmp_path):
    db = _store(tmp_path)
    sel = _ts(MON, 9, 36)
    _seed_gex(db, 'QQQ', sel)
    _seed_apex(db, 'QQQ', _ts(MON, 9, 0))          # 36+ min old: stale
    _seed_chain(db, MON, 'QQQ')
    _scan(db, _cfg(), _ts(MON, 8, 0))
    out = _scan(db, _cfg(), sel)
    assert any('waiting:apex_stale' in a for a in out['actions'])
    assert _day(db, 'QQQ', MON) is None           # not yet decided
    _seed_gex(db, 'QQQ', _ts(MON, 11, 5))         # poller keeps GEX fresh
    _scan(db, _cfg(), _ts(MON, 11, 5))            # past the cutoff
    day = _day(db, 'QQQ', MON)
    assert day['status'] == 'data_gap' and day['reason'] == 'apex_stale'
    assert day['counted'] is True
    st = _state(db)
    assert st['per_name']['QQQ']['day_gaps'] == 1
    assert _episodes(db) == []


def test_no_backfill_when_bootstrapped_late(tmp_path):
    db = _store(tmp_path)
    sel = _ts(MON, 10, 0)
    _seed_qqq_monday(db, sel)
    _seed_bars(db, 'QQQ', MON, {
        '09:35': 617.0, '09:40': 616.0, '09:45': 615.0,
        '09:50': 614.0, '09:55': 614.0, '10:00': 612.5,
        '10:05': 612.0})
    _scan(db, _cfg(), sel)                        # first ever scan
    _scan(db, _cfg(), _ts(MON, 10, 10))
    day = _day(db, 'QQQ', MON)
    assert day['status'] == 'selected' and day['counted'] is False
    assert _episodes(db) == []                    # never fed
    st = _state(db)
    assert st['per_name']['QQQ']['first_counted_session'] is None


def test_expired_no_trigger(tmp_path):
    db = _store(tmp_path)
    sel = _ts(MON, 9, 36)
    _seed_qqq_monday(db, sel)
    _seed_bars(db, 'QQQ', MON, {
        '09:35': 617.0, '09:40': 617.0, '09:45': 617.0,
        '09:50': 617.0, '09:55': 617.0, '10:00': 617.0})
    _scan(db, _cfg(), _ts(MON, 8, 0))
    _scan(db, _cfg(), sel)
    out = _scan(db, _cfg(), _ts(MON, 14, 5))
    assert 'QQQ:expired_no_trigger' in out['actions']
    assert _day(db, 'QQQ', MON)['status'] == 'expired_no_trigger'
    assert _episodes(db) == []


def test_ndx_proxy_arm_from_capture(tmp_path):
    db = _store(tmp_path)
    sel = _ts(MON, 9, 36)
    _seed_gex(db, 'QQQ', sel, spot=618.0, flip=615.0)   # above -> call
    _seed_apex(db, 'QQQ', sel, levels=[
        {'kind': 'apex', 'price': 625.0, 'score': 100},
        {'kind': 'apex', 'price': 600.0, 'score': 90}])
    _seed_chain(db, MON, 'QQQ')
    oi = {}
    for s in range(25300, 25801, 25):
        oi[str(s)] = {'call': 50, 'put': 50}
    cap = {'date': MON, 'oi_date': '2026-12-18', 'ratio': 41.0,
           'ndx_close': 25338.0, 'qqq_close': 618.0, 'expiries': [MON],
           'captured_at': _ts(MON, 9, 0), 'oi': oi}
    with db.tx() as c:
        db.put(c, 'structural_0dte:ndx_capture:' + MON, cap)
    _seed_bars(db, 'QQQ', MON, {
        '09:35': 618.0, '09:40': 618.0, '09:45': 619.0,
        '09:50': 620.0, '09:55': 622.0, '10:00': 624.0,
        '10:05': 624.0})
    _scan(db, _cfg(), _ts(MON, 8, 0))
    _scan(db, _cfg(), sel)
    day = _day(db, 'NDX', MON)
    assert day['status'] == 'selected' and day['proxy'] is True
    assert day['spot'] == 618.0 * 41.0 and day['flip'] == 615.0 * 41.0
    assert day['magnet']['price'] == 625.0 * 41.0
    assert day['magnet']['qqq_price'] == 625.0
    assert day['short_strike'] == 25625.0
    assert day['long_strike'] == 25550.0 and day['width'] == 75.0
    assert day['strikes_source'] == 'ndx_capture'
    _scan(db, _cfg(), _ts(MON, 10, 10))
    ndx = [p for p in _episodes(db) if p['symbol'] == 'NDX']
    assert len(ndx) == 1
    sel_rec = ndx[0]['selection']
    assert sel_rec['proxy'] is True and sel_rec['ratio'] == 41.0
    assert sel_rec['long_symbol'] == 'NDXP261221C25550000'
    assert sel_rec['short_symbol'] == 'NDXP261221C25625000'


def test_pltr_not_applicable_never_built(tmp_path):
    db = _store(tmp_path)
    _scan(db, _cfg(), _ts(FRI, 8, 0))
    _scan(db, _cfg(), _ts(FRI, 9, 36))
    assert _day(db, 'PLTR', FRI) is None
    st = _state(db)
    pltr = st['per_name']['PLTR']
    assert pltr['applicable'] is False
    assert pltr['status'] == 'not_applicable'


def test_weekday_gate_amd(tmp_path):
    db = _store(tmp_path)
    sel = _ts(TUE, 9, 36)
    _seed_gex(db, 'AMD', sel)
    _seed_apex(db, 'AMD', sel)
    _seed_chain(db, TUE, 'AMD')
    _scan(db, _cfg(), _ts(TUE, 8, 0))
    _scan(db, _cfg(), sel)
    assert _day(db, 'AMD', TUE) is None            # Tuesday: not eligible
    sel = _ts(WED, 9, 36)
    _seed_gex(db, 'AMD', sel)
    _seed_apex(db, 'AMD', sel)
    _seed_chain(db, WED, 'AMD')
    _scan(db, _cfg(), sel)
    assert _day(db, 'AMD', WED)['status'] == 'selected'


def test_holiday_shift_msft_thursday(tmp_path):
    db = _store(tmp_path)
    sel = _ts(THU, 9, 36)
    _seed_gex(db, 'MSFT', sel, spot=480.0, flip=485.0)
    _seed_apex(db, 'MSFT', sel, levels=[
        {'kind': 'apex', 'price': 470.0, 'score': 100}])
    _seed_chain(db, THU, 'MSFT', lo=450, hi=510)
    _scan(db, _cfg(), _ts(THU, 8, 0))
    _scan(db, _cfg(), sel)
    day = _day(db, 'MSFT', THU)
    assert day is not None and day['status'] == 'selected'
    assert day['counted'] is True
