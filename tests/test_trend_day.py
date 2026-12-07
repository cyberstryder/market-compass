"""Trend-Day Watcher shadow book (2026-12-05).

Two halves:
- Recording + dual-ruler scoring machinery (DESIGN-INDEPENDENT,
  final): record shape, born-gap accounting, bracket resolution,
  15:45 ET flatten resolution, quoteless force-close, scorecard
  aggregation and verdict progress. These mirror the funnel shadow
  book's conventions (zero_dte_paper / scanner_shadow) and must not
  drift.
- Detector tests (FROZEN 2026-12-06, registration
  files/trend-day-watcher-registration-2026-12-05.md): watch-set
  limbs including the chain crowding screen, range-break sustained
  closes + pace gate, grind VWAP fraction, first-trigger semantics
  of evaluate_symbol, and the admission paths stamped on records.
"""
from datetime import datetime, timezone

import pytest

from compass.store import Store
from compass.config import Config
from compass import trend_day as td

UTC = timezone.utc
# Friday 2026-12-04: RTH open 09:30 ET = 14:30 UTC, close 21:00 UTC,
# watcher flatten 15:45 ET = 20:45 UTC.
OPEN = datetime(2026, 12, 4, 14, 30, tzinfo=UTC).timestamp()
FLATTEN = datetime(2026, 12, 4, 20, 45, tzinfo=UTC).timestamp()
NOW = datetime(2026, 12, 4, 15, 0, tzinfo=UTC).timestamp()
SYM = "AAPL251204P00345000"


@pytest.fixture
def db(tmp_path):
    s = Store('sqlite:///' + str(tmp_path / 'trend.db'))
    s.initialize()
    yield s
    s.engine.dispose()


@pytest.fixture
def cfg():
    c = Config(local=True, risk=100)
    c.trend_day_watcher = True
    return c


def seed_chain_quote(db, ask=2.10, bid=2.00, ts=NOW):
    with db.tx() as c:
        db.put(c, 'chain:AAPL', {'contracts': [
            {'symbol': SYM, 'expiry': '2026-12-04', 'strike': 345,
             'type': 'put'},
            {'symbol': 'AAPL251204P00340000', 'expiry': '2026-12-04',
             'strike': 340, 'type': 'put'},
            {'symbol': 'AAPL251204C00345000', 'expiry': '2026-12-04',
             'strike': 345, 'type': 'call'},
        ]})
        db.put(c, 'quote:' + SYM, {'bid': bid, 'ask': ask, 'ts': ts})


def trigger(**kw):
    base = {'rule': 'range_break', 'direction': 'down',
            'trigger_ts': NOW - 60, 'spot': 346.0,
            'evidence': {'pace': 1.3}}
    base.update(kw)
    return base


def open_aapl(db, cfg, **kw):
    with db.tx() as c:
        return td.open_record(db, c, cfg, NOW, 'AAPL', trigger(**kw))


# ------------------------------------------------------- recording --

def test_open_record_priced_nearest_the_money(db, cfg):
    seed_chain_quote(db)
    key = open_aapl(db, cfg)
    assert key == 'shadow:trend-day-2026-12-04-AAPL'
    with db.tx() as c:
        rec = db.get(c, key)
    assert rec['status'] == 'open'
    assert rec['symbol'] == SYM  # strike 345 nearest spot 346, put side
    assert rec['entry'] == 2.11  # ask + funnel slippage convention
    assert rec['flatten_at'] == FLATTEN
    assert rec['brk_exit_reason'] is None
    assert rec['entry_quote']['ask'] == 2.10


def test_open_record_born_gap_without_quote(db, cfg):
    # Amendment semantics (2026-12-07): a contract with no fresh
    # quote first holds the trigger pending the rendezvous; the
    # born-gap record lands only when the bounded wait expires.
    with db.tx() as c:
        db.put(c, 'chain:AAPL', {'contracts': [
            {'symbol': SYM, 'expiry': '2026-12-04', 'strike': 345,
             'type': 'put'}]})
        assert td.open_record(db, c, cfg, NOW, 'AAPL', trigger()) is None
        key = td.open_record(db, c, cfg, NOW + td.RENDEZVOUS_WAIT_S + 1,
                             'AAPL', trigger())
        rec = db.get(c, key)
    assert rec['status'] == 'closed'
    assert rec['data_gap'] is True
    assert rec['pnl'] is None and rec['brk_pnl'] is None
    assert rec['brk_data_gap'] is True
    assert rec['rendezvous']['served'] is False


def test_open_record_born_gap_without_contract(db, cfg):
    with db.tx() as c:
        key = td.open_record(db, c, cfg, NOW, 'AAPL', trigger())
        rec = db.get(c, key)
    assert rec['symbol'] is None
    assert rec['data_gap'] is True
    assert 'chain snapshot' in rec['exit_reason']


def test_open_record_first_trigger_only(db, cfg):
    seed_chain_quote(db)
    assert open_aapl(db, cfg) is not None
    assert open_aapl(db, cfg) is None  # same name/day never re-opens


# --------------------------------------------------------- scoring --

def test_bracket_target_then_flatten(db, cfg):
    seed_chain_quote(db)
    key = open_aapl(db, cfg)
    with db.tx() as c:
        db.put(c, 'quote:' + SYM, {'bid': 3.20, 'ask': 3.30, 'ts': NOW + 600})
    with db.tx() as c:
        td.update(db, c, NOW + 600)
        rec = db.get(c, key)
    # Bracket resolved at +50% touch; primary still open.
    assert rec['status'] == 'open'
    assert rec['brk_exit_reason'] == 'bracket target (+50%)'
    assert rec['brk_exit'] == 3.19
    assert rec['brk_pnl'] == 106.70
    assert rec['brk_data_gap'] is False
    with db.tx() as c:
        db.put(c, 'quote:' + SYM, {'bid': 2.50, 'ask': 2.60, 'ts': FLATTEN})
    with db.tx() as c:
        closed = td.update(db, c, FLATTEN)
        rec = db.get(c, key)
    assert closed == 1
    assert rec['status'] == 'closed'
    assert rec['exit_reason'] == 'session flatten'
    assert rec['exit'] == 2.49
    assert rec['pnl'] == 36.70
    assert rec['data_gap'] is False
    # The bracket outcome is untouched by the flatten resolution.
    assert rec['brk_pnl'] == 106.70


def test_bracket_stop(db, cfg):
    seed_chain_quote(db)
    key = open_aapl(db, cfg)
    with db.tx() as c:
        db.put(c, 'quote:' + SYM, {'bid': 1.00, 'ask': 1.10, 'ts': NOW + 300})
    with db.tx() as c:
        td.update(db, c, NOW + 300)
        rec = db.get(c, key)
    assert rec['brk_exit_reason'] == 'bracket stop (-50%)'
    assert rec['brk_exit'] == 0.99
    assert rec['brk_pnl'] == round((0.99 - 2.11) * 100 - 2 * td.FEE, 2)


def test_flatten_resolves_pending_bracket_at_same_basis(db, cfg):
    seed_chain_quote(db)
    key = open_aapl(db, cfg)
    with db.tx() as c:
        db.put(c, 'quote:' + SYM, {'bid': 2.50, 'ask': 2.60, 'ts': FLATTEN})
    with db.tx() as c:
        td.update(db, c, FLATTEN)
        rec = db.get(c, key)
    assert rec['brk_exit_reason'] == 'bracket close (flatten)'
    assert rec['brk_pnl'] == rec['pnl'] == 36.70


def test_flatten_quoteless_force_close_is_data_gap(db, cfg):
    seed_chain_quote(db)
    key = open_aapl(db, cfg)
    with db.tx() as c:
        db.put(c, 'quote:' + SYM, {'bid': 1.80, 'ask': 1.90, 'ts': NOW + 300})
    with db.tx() as c:
        td.update(db, c, NOW + 300)  # stamps last_bid = 1.80
    with db.tx() as c:
        # No fresh quote at/after the flatten; past the force-close
        # grace the record closes blind at the last mark, as a gap.
        closed = td.update(db, c, FLATTEN + 1000)
        rec = db.get(c, key)
    assert closed == 1
    assert rec['data_gap'] is True
    assert rec['exit'] == 1.79
    assert rec['pnl'] == round((1.79 - 2.11) * 100 - 2 * td.FEE, 2)
    assert rec['brk_data_gap'] is True
    assert rec['brk_pnl'] == rec['pnl']


def test_flatten_before_grace_stays_open(db, cfg):
    seed_chain_quote(db)
    key = open_aapl(db, cfg)
    with db.tx() as c:
        closed = td.update(db, c, FLATTEN + 60)  # quote long stale
        rec = db.get(c, key)
    assert closed == 0
    assert rec['status'] == 'open'


# ------------------------------------------------------- scorecard --

def _seed_closed(db, underlying, pnl, brk_pnl, gap=False, date='2026-12-04'):
    key = 'shadow:trend-day-%s-%s' % (date, underlying)
    rec = {'id': key, 'kind': 'trend_day_shadow', 'underlying': underlying,
           'status': 'closed', 'session_date': date, 'entry': 2.0,
           'pnl': pnl, 'data_gap': gap,
           'brk_pnl': brk_pnl, 'brk_data_gap': gap,
           'trigger_ts': NOW, 'trigger_rule': 'grind', 'direction': 'down',
           'symbol': 'X', 'exit_reason': 'session flatten',
           'brk_exit_reason': 'bracket close (flatten)'}
    with db.tx() as c:
        db.put(c, key, rec)
    return key


def test_scorecard_rulers_and_gaps(db, cfg):
    _seed_closed(db, 'AAA', 50.0, -100.0)
    _seed_closed(db, 'BBB', -20.0, 30.0)
    _seed_closed(db, 'CCC', None, None, gap=True)
    with db.tx() as c:
        card = td.scorecard(db, c, cfg)
    assert card['totals'] == {'triggers': 3, 'open': 0, 'data_gaps': 1}
    assert card['flatten_ruler']['trades'] == 2
    assert card['flatten_ruler']['net'] == 30.0
    assert card['bracket_ruler']['trades'] == 2
    assert card['bracket_ruler']['net'] == -70.0
    assert card['verdict']['scored'] == 2
    assert card['verdict']['scored_needed'] == 38
    assert card['weeks_scored'] == 1
    assert card['early_flag']['tripped'] is False


def test_scan_disabled_by_default(db):
    c = Config(local=True, risk=100)
    assert c.trend_day_watcher is False
    with db.tx() as conn:
        out = td.scan(db, conn, c, NOW)
    assert out == {'ran': False, 'reason': 'disabled'}


def test_scan_writes_status_row(db, cfg):
    saturday = datetime(2026, 12, 5, 18, 0, tzinfo=UTC).timestamp()
    with db.tx() as c:
        out = td.scan(db, c, cfg, saturday)
        st = td.status(db, c, cfg, saturday)
    assert out['ran'] is True
    assert st['enabled'] is True
    assert st['last_eval_at'] == saturday
    assert st['today']['watch_count'] == 0


def test_enabled_from_status_row():
    # The dashboard readout sources `enabled` from this row because
    # its own Config never carries the engine-only flag. Absent,
    # malformed, or stale rows must never attest enabled.
    assert td.enabled_from_status_row({}, NOW) is False
    assert td.enabled_from_status_row(None, NOW) is False
    assert td.enabled_from_status_row({'date': '2026-12-04'}, NOW) is False
    assert td.enabled_from_status_row({'at': NOW}, NOW) is True
    assert td.enabled_from_status_row({'at': NOW, 'enabled': True},
                                      NOW) is True
    assert td.enabled_from_status_row({'at': NOW, 'enabled': False},
                                      NOW) is False
    fresh_edge = NOW - td.STATUS_FRESH_S
    assert td.enabled_from_status_row({'at': fresh_edge}, NOW) is True
    assert td.enabled_from_status_row({'at': fresh_edge - 1}, NOW) is False


def test_scan_status_row_attests_enabled_then_ages_out(db, cfg):
    saturday = datetime(2026, 12, 5, 18, 0, tzinfo=UTC).timestamp()
    with db.tx() as c:
        td.scan(db, c, cfg, saturday)
        row = db.get(c, 'trend_day:status', {})
    assert row.get('enabled') is True
    assert td.enabled_from_status_row(row, saturday) is True
    later = saturday + td.STATUS_FRESH_S + 1
    assert td.enabled_from_status_row(row, later) is False


# --------------------------------------------- detector (FROZEN) --

def bars(start_ts, specs):
    """specs: list of (o, h, l, c, v) per consecutive minute."""
    return [{'ts': start_ts + 60 * i, 'o': o, 'h': h, 'l': l, 'c': cl,
             'v': v} for i, (o, h, l, cl, v) in enumerate(specs)]


def prior_session(v=1000):
    return bars(OPEN - 86400, [(100, 100.5, 99.5, 100, v)] * 390)


def test_range_break_down_with_pace():
    or_bars = [(102, 102.6, 101.0, 101.5, 1000)] * 15
    break_bars = [(101.2, 101.3, 100.2, c, 2000)
                  for c in (100.8, 100.6, 100.5, 100.4, 100.3)]
    today = bars(OPEN, or_bars + break_bars)
    trig = td.evaluate_symbol(today, prior_session())
    assert trig is not None
    assert trig['rule'] == 'range_break'
    assert trig['direction'] == 'down'
    assert trig['trigger_ts'] == OPEN + 20 * 60  # close of the 5th bar
    assert trig['evidence']['pace'] >= 1.2


def test_range_break_blocked_without_pace():
    or_bars = [(102, 102.6, 101.0, 101.5, 1000)] * 15
    break_bars = [(101.2, 101.3, 100.2, c, 1000)
                  for c in (100.8, 100.6, 100.5, 100.4, 100.3)]
    today = bars(OPEN, or_bars + break_bars)  # series ends 10:00 ET
    assert td.evaluate_symbol(today, prior_session()) is None


def test_range_break_needs_five_sustained_closes():
    or_bars = [(102, 102.6, 101.0, 101.5, 1000)] * 15
    # Four closes below, the fifth back inside the range: no trigger.
    closes = (100.8, 100.6, 100.5, 100.4, 101.2, 100.3, 100.2, 100.1,
              100.0, 99.9)
    post = [(101.2, 101.4, 100.0, c, 3000) for c in closes]
    today = bars(OPEN, or_bars + post)
    trig = td.evaluate_symbol(today, prior_session())
    assert trig is not None  # the later clean run of five fires
    assert trig['trigger_ts'] == OPEN + 25 * 60


def test_grind_down_fires_at_1015():
    specs = []
    px = 100.0
    for i in range(46):  # 09:30 .. 10:15
        o = px
        px = round(px - 0.02, 2)
        specs.append((o, o + 0.05, px - 0.05, px, 1000))
    today = bars(OPEN, specs)
    trig = td.evaluate_symbol(today, prior_session())
    assert trig is not None
    assert trig['rule'] == 'grind'
    assert trig['direction'] == 'down'
    # The 10:14 bar completes at 10:15:00 — the first moment the
    # grind limb may evaluate (45 bars in, close 99.10, -0.90%).
    assert trig['trigger_ts'] == OPEN + 45 * 60
    assert trig['evidence']['vwap_frac'] >= 0.85


def test_no_trigger_inside_range_chop():
    specs = []
    for i in range(120):
        c = 100.4 if i % 2 == 0 else 99.6
        specs.append((100.0, 100.8, 99.2, c, 1000))
    today = bars(OPEN, specs)
    assert td.evaluate_symbol(today, prior_session()) is None


def test_watch_set_limbs(db, cfg, monkeypatch):
    monkeypatch.setattr(td, 'universe_symbols',
                        lambda cfg=None: ('GAPPER', 'MOVER', 'QUIET',
                                          'TMNAME'))
    # Dec 2 / Dec 3 / Dec 4 first+last RTH minutes per name.
    seeds = {
        'GAPPER': [(2, 100.0), (3, 100.0), (4, None)],   # gap via open
        'MOVER': [(2, 100.0), (3, 104.0), (4, None)],
        'QUIET': [(2, 100.0), (3, 100.1), (4, None)],
    }
    day_ts = {2: OPEN - 2 * 86400, 3: OPEN - 86400, 4: OPEN}
    with db.tx() as c:
        for sym, rows in seeds.items():
            for dnum, close in rows:
                base = day_ts[dnum]
                if close is not None:
                    db.append(c, 'bar', 'test', sym, base,
                              {'o': close, 'h': close, 'l': close,
                               'c': close, 'v': 1000})
                    db.append(c, 'bar', 'test', sym, base + 389 * 60,
                              {'o': close, 'h': close, 'l': close,
                               'c': close, 'v': 1000})
        # GAPPER opens +1.0% today; QUIET opens flat.
        db.append(c, 'bar', 'test', 'GAPPER', OPEN,
                  {'o': 101.0, 'h': 101.0, 'l': 101.0, 'c': 101.0,
                   'v': 1000})
        db.append(c, 'bar', 'test', 'MOVER', OPEN,
                  {'o': 104.0, 'h': 104.0, 'l': 104.0, 'c': 104.0,
                   'v': 1000})
        db.append(c, 'bar', 'test', 'QUIET', OPEN,
                  {'o': 100.15, 'h': 100.15, 'l': 100.15, 'c': 100.15,
                   'v': 1000})
        db.put(c, 'tradermatrix:best_setups',
               {'fetched_at': NOW, 'boards': {
                   'today': {'bullish': [{'ticker': 'TMNAME'}],
                             'bearish': []}}})
        # Expiry filter (2026-12-07 amendment): every name needs a
        # morning chain_open snapshot listing today's expiry to be
        # a candidate at all. Balanced OI keeps the crowding
        # screen out of this test's limbs.
        for sym in ('GAPPER', 'MOVER', 'QUIET', 'TMNAME'):
            payload = chain_payload(calls=((102.0, 1000.0),),
                                    puts=((99.0, 1000.0),))
            db.append(c, 'chain_open', 'test', sym, NOW - 1500,
                      payload, key='chain_open:2026-12-04:' + sym)
    with db.tx() as c:
        watch = td.build_watch(db, c, cfg, NOW)
    assert 'gap' in watch['GAPPER']
    assert 'prior_mover' in watch['MOVER']
    assert 'tm_best_setups' in watch['TMNAME']
    assert 'QUIET' not in watch


# ------------------------------------------------ crowding screen --

def chain_payload(spot=100.5, calls=((102.0, 200.0), (103.0, 1500.0)),
                  puts=((99.0, 300.0),), expiry='2026-12-04'):
    contracts = []
    for strike, oi in calls:
        contracts.append({'symbol': 'X C', 'expiry': expiry,
                          'strike': strike, 'type': 'call', 'oi': oi})
    for strike, oi in puts:
        contracts.append({'symbol': 'X P', 'expiry': expiry,
                          'strike': strike, 'type': 'put', 'oi': oi})
    return {'date': '2026-12-04', 'symbol': 'X', 'snapshot_kind':
            'chain_open', 'underlying_close': spot,
            'contracts': contracts}


def test_crowding_gap_up_admits():
    ev = td.crowding_admits(chain_payload(), 0.005)
    assert ev is not None
    assert ev['side'] == 'up'
    assert ev['pc_ratio'] == 300.0 / 1700.0
    assert ev['top_call_wall'] == {'strike': 103.0, 'oi': 1500.0}
    assert ev['expiry'] == '2026-12-04'


def test_crowding_gap_up_blocked_by_thin_wall():
    # Same lopsided P/C, but the biggest call wall inside +3% is
    # under the frozen 1,000-contract floor.
    payload = chain_payload(calls=((102.0, 200.0), (103.0, 900.0)))
    assert td.crowding_admits(payload, 0.005) is None


def test_crowding_gap_up_blocked_by_balanced_book():
    # P/C 0.80 > 0.65: a wall alone is not the fragility profile.
    payload = chain_payload(puts=((99.0, 1360.0),))
    assert td.crowding_admits(payload, 0.005) is None


def test_crowding_wall_outside_band_does_not_count():
    # The 5,000-lot wall sits +5% above spot — outside the +3% band;
    # the in-band wall is thin, so no admission.
    payload = chain_payload(calls=((102.0, 100.0), (105.5, 5000.0)))
    assert td.crowding_admits(payload, 0.005) is None


def test_crowding_gap_down_mirror_admits():
    payload = chain_payload(
        spot=99.5,
        calls=((101.0, 300.0),),
        puts=((97.0, 1600.0), (98.0, 200.0)))
    ev = td.crowding_admits(payload, -0.005)
    assert ev is not None
    assert ev['side'] == 'down'
    assert ev['pc_ratio'] == 1800.0 / 300.0
    assert ev['top_put_wall'] == {'strike': 97.0, 'oi': 1600.0}


def test_crowding_gap_down_blocked_by_low_pc():
    payload = chain_payload(
        spot=99.5, calls=((101.0, 2000.0),), puts=((97.0, 1600.0),))
    assert td.crowding_admits(payload, -0.005) is None  # P/C 0.8 < 1.55


def test_crowding_needs_the_gap_gate_and_data():
    assert td.crowding_admits(chain_payload(), 0.0039) is None
    assert td.crowding_admits(chain_payload(), None) is None
    assert td.crowding_admits(None, 0.005) is None
    assert td.crowding_admits({'date': '2026-12-04'}, 0.005) is None
    # Nearest expiry only: a lopsided LATER expiry must not admit.
    payload = chain_payload()
    payload['contracts'] = [
        {'symbol': 'near', 'expiry': '2026-12-04', 'strike': 101.0,
         'type': 'call', 'oi': 10.0},
        {'symbol': 'far', 'expiry': '2026-12-11', 'strike': 103.0,
         'type': 'call', 'oi': 9000.0},
    ]
    assert td.crowding_admits(payload, 0.005) is None


def test_watch_crowding_path(db, cfg, monkeypatch):
    monkeypatch.setattr(td, 'universe_symbols',
                        lambda cfg=None: ('CROWD', 'THIN'))
    day_ts = {3: OPEN - 86400, 4: OPEN}
    with db.tx() as c:
        for sym in ('CROWD', 'THIN'):
            # Prior close 100.0; today opens 100.5 (+0.50% gap —
            # under the 0.75% gap limb, over the 0.40% crowd gate).
            db.append(c, 'bar', 'test', sym, day_ts[3],
                      {'o': 100.0, 'h': 100.0, 'l': 100.0, 'c': 100.0,
                       'v': 1000})
            db.append(c, 'bar', 'test', sym, day_ts[4],
                      {'o': 100.5, 'h': 100.5, 'l': 100.5, 'c': 100.5,
                       'v': 1000})
        db.append(c, 'chain_open', 'test', 'CROWD', NOW - 1500,
                  chain_payload(), key='chain_open:2026-12-04:CROWD')
        thin = chain_payload(calls=((102.0, 200.0), (103.0, 900.0)))
        db.append(c, 'chain_open', 'test', 'THIN', NOW - 1500,
                  thin, key='chain_open:2026-12-04:THIN')
    with db.tx() as c:
        watch = td.build_watch(db, c, cfg, NOW)
    assert watch['CROWD'] == ['crowded']
    assert 'THIN' not in watch


def test_record_carries_admission_paths(db, cfg):
    seed_chain_quote(db)
    key = open_aapl(db, cfg, watch_reasons=['gap', 'crowded'],
                    crowded=True,
                    crowd_evidence={'side': 'up', 'pc_ratio': 0.3})
    with db.tx() as c:
        rec = db.get(c, key)
    assert rec['crowded'] is True
    assert rec['watch_reasons'] == ['gap', 'crowded']
    assert rec['crowd_evidence']['pc_ratio'] == 0.3


def test_scorecard_crowding_split(db, cfg):
    _seed_closed(db, 'AAA', 50.0, -100.0)
    _seed_closed(db, 'BBB', -20.0, 30.0)
    key = _seed_closed(db, 'DDD', 10.0, 5.0)
    with db.tx() as c:
        rec = db.get(c, key)
        rec['crowded'] = True
        rec['watch_reasons'] = ['crowded']
        db.put(c, key, rec)
        card = td.scorecard(db, c, cfg)
    split = card['crowding_split']
    assert split['crowded']['trades'] == 1
    assert split['crowded']['net'] == 10.0
    assert split['not_crowded']['trades'] == 2
    assert split['not_crowded']['net'] == 30.0


# --------------------------------------- trigger cards (amendment) --

def _alert_events(db, c):
    from compass.store import events
    from sqlalchemy import select
    return list(c.execute(select(events).where(
        events.c.kind == 'alert')).mappings())


def test_priced_trigger_queues_one_card(db, cfg):
    seed_chain_quote(db)
    key = open_aapl(db, cfg, watch_reasons=['gap', 'crowded'],
                    crowded=True)
    with db.tx() as c:
        rec = db.get(c, key)
        rows = _alert_events(db, c)
    assert rec['discord']['status'] == 'queued'
    assert isinstance(rec['discord']['event_id'], int)
    assert len(rows) == 1
    row = rows[0]
    assert row['source'] == 'trend_day'
    assert row['symbol'] == SYM
    p = row['payload']
    assert p['publication']['category'] == 'options_0dte'
    assert p['publication']['contract']['symbol'] == SYM
    assert p['entry'] == rec['entry']
    assert p['premium_stop'] == round(rec['entry'] * 0.5, 2)
    assert p['premium_target'] == round(rec['entry'] * 1.5, 2)
    assert p['last_quote']['ask'] == 2.10
    assert p['trend_day']['rule'] == 'range_break'
    assert p['trend_day']['crowded'] is True
    assert p['trend_day']['watch_reasons'] == ['gap', 'crowded']
    # Exactly once: a second open attempt creates no second card.
    assert open_aapl(db, cfg) is None
    with db.tx() as c:
        assert len(_alert_events(db, c)) == 1


def test_born_gap_trigger_posts_no_card(db, cfg):
    with db.tx() as c:
        key = td.open_record(db, c, cfg, NOW, 'AAPL', trigger())
        rec = db.get(c, key)
        rows = _alert_events(db, c)
    assert rec['discord']['status'] == 'not_posted'
    assert rows == []


def test_discord_delivery_reconciled(db, cfg):
    from compass.store import discord_jobs
    seed_chain_quote(db)
    key = open_aapl(db, cfg)
    with db.tx() as c:
        rec = db.get(c, key)
        eid = rec['discord']['event_id']
        c.execute(discord_jobs.insert().values(
            event_id=eid, route='options_0dte', status='sent',
            queued_at=NOW, confirmation={'event_id': eid,
                                         'message_id': '999',
                                         'at': NOW + 30,
                                         'route': 'options_0dte'}))
    with db.tx() as c:
        td.update(db, c, NOW + 60)
        rec = db.get(c, key)
    assert rec['discord']['status'] == 'delivered'
    assert rec['discord']['message_id'] == '999'


def test_discord_suppression_reconciled_as_failed(db, cfg):
    from compass.store import discord_jobs
    seed_chain_quote(db)
    key = open_aapl(db, cfg)
    with db.tx() as c:
        rec = db.get(c, key)
        eid = rec['discord']['event_id']
        c.execute(discord_jobs.insert().values(
            event_id=eid, route='options_0dte', status='suppressed',
            queued_at=NOW, confirmation={'action': 'research',
                                         'reason': 'Stale or future '
                                                   'option quote'}))
    with db.tx() as c:
        td.update(db, c, NOW + 60)
        rec = db.get(c, key)
        card = td.scorecard(db, c, cfg)
    assert rec['discord']['status'] == 'failed'
    assert 'Stale' in rec['discord']['reason']
    assert card['discord_delivery']['failed'] == 1


def test_trigger_card_format():
    from compass import alert_ownership
    row = {'id': 123, 'ts': NOW, 'symbol': SYM, 'source': 'trend_day',
           'payload': {
               'status': 'option_setup_new', 'entry': 2.11,
               'premium_stop': 1.06, 'premium_target': 3.17,
               'flatten_at': FLATTEN, 'strategy': 'trend_day_watcher',
               'last_quote': {'bid': 2.00, 'ask': 2.10, 'ts': NOW,
                              'source': 'opra'},
               'publication': {'category': 'options_0dte',
                               'event': 'ENTRY', 'trade_id': 'td-test',
                               'horizon': 'intraday',
                               'contract': {'symbol': SYM,
                                            'underlying': 'AAPL',
                                            'strike': 345,
                                            'type': 'PUT',
                                            'expiration': '2026-12-04'}},
               'trend_day': {'rule': 'range_break', 'direction': 'down',
                             'spot': 346.0, 'ask': 2.10,
                             'watch_reasons': ['gap', 'crowded'],
                             'crowded': True}}}
    msg = alert_ownership.format_message(row)
    first = msg.splitlines()[0]
    assert first.startswith('TRACKING — TREND-DAY WATCHER')
    assert 'AAPL' in first and 'PUT' in first
    assert 'Trigger: range_break · down' in msg
    assert 'spot $346.00' in msg and 'trigger ask $2.10' in msg
    assert 'Watch: gap, crowded · crowding-admitted' in msg
    assert 'Observed bid / ask: $2.00 / $2.10' in msg
    assert 'Quote source: opra' in msg
    assert 'Spread: $0.10' in msg
    assert 'Modeled entry premium: $2.11' in msg
    assert len(msg) < 2000


# --------------------------------- expiry filter (2026-12-07) --

MON_OPEN = datetime(2026, 12, 7, 14, 30, tzinfo=UTC).timestamp()
FRI_OPEN = datetime(2026, 12, 11, 14, 30, tzinfo=UTC).timestamp()


def _seed_gap_days(db, c, sym, day_ts, prior_close=100.0, open_px=102.0):
    """Two prior sessions flat at prior_close; today opens at
    open_px (a +2% gap vs prior close when open_px=102)."""
    days = sorted(day_ts)
    for dnum in days[:-1]:
        db.append(c, 'bar', 'test', sym, day_ts[dnum],
                  {'o': prior_close, 'h': prior_close, 'l': prior_close,
                   'c': prior_close, 'v': 1000})
    db.append(c, 'bar', 'test', sym, day_ts[days[-1]],
              {'o': open_px, 'h': open_px, 'l': open_px, 'c': open_px,
               'v': 1000})


def _expiry_payload(date, expiries):
    contracts = [{'symbol': 'X C %s' % e, 'expiry': e, 'strike': 100.0,
                  'type': 'call', 'oi': 500.0} for e in expiries]
    return {'date': date, 'symbol': 'X', 'snapshot_kind': 'chain_open',
            'underlying_close': 101.0, 'contracts': contracts}


def test_expiry_filter_excludes_friday_only_name_on_monday(db, cfg,
                                                           monkeypatch):
    monkeypatch.setattr(td, 'universe_symbols',
                        lambda cfg=None: ('FRIDAYONLY', 'DAILY',
                                          'NOSNAP'))
    # Thu Dec 3 / Fri Dec 4 priors; Mon Dec 7 opens +2% for all.
    day_ts = {3: MON_OPEN - 4 * 86400, 4: MON_OPEN - 3 * 86400,
              7: MON_OPEN}
    now = MON_OPEN + 1800
    with db.tx() as c:
        for sym in ('FRIDAYONLY', 'DAILY', 'NOSNAP'):
            _seed_gap_days(db, c, sym, day_ts)
        db.append(c, 'chain_open', 'test', 'FRIDAYONLY', now - 3600,
                  _expiry_payload('2026-12-07', ['2026-12-11']),
                  key='chain_open:2026-12-07:FRIDAYONLY')
        db.append(c, 'chain_open', 'test', 'DAILY', now - 3600,
                  _expiry_payload('2026-12-07',
                                  ['2026-12-07', '2026-12-11']),
                  key='chain_open:2026-12-07:DAILY')
    with db.tx() as c:
        watch, exclusions = td.build_watch_with_exclusions(
            db, c, cfg, now)
    assert 'FRIDAYONLY' not in watch       # no Monday expiry listed
    assert 'NOSNAP' not in watch           # no snapshot on record
    assert 'gap' in watch['DAILY']         # same-day expiry: admitted
    assert exclusions == {'no_chain_snapshot': 1,
                          'no_same_day_expiry': 1}


def test_expiry_filter_admits_name_on_its_expiry_day(db, cfg,
                                                     monkeypatch):
    monkeypatch.setattr(td, 'universe_symbols',
                        lambda cfg=None: ('FRIDAYONLY',))
    # Wed Dec 9 / Thu Dec 10 priors; Fri Dec 11 opens +2%.
    day_ts = {9: FRI_OPEN - 2 * 86400, 10: FRI_OPEN - 86400,
              11: FRI_OPEN}
    now = FRI_OPEN + 1800
    with db.tx() as c:
        _seed_gap_days(db, c, 'FRIDAYONLY', day_ts)
        db.append(c, 'chain_open', 'test', 'FRIDAYONLY', now - 3600,
                  _expiry_payload('2026-12-11', ['2026-12-11']),
                  key='chain_open:2026-12-11:FRIDAYONLY')
    with db.tx() as c:
        watch, exclusions = td.build_watch_with_exclusions(
            db, c, cfg, now)
    assert 'gap' in watch['FRIDAYONLY']
    assert exclusions == {'no_chain_snapshot': 0,
                          'no_same_day_expiry': 0}


# -------------------------------- rendezvous (2026-12-07) --

def _seed_chain_only(db):
    with db.tx() as c:
        db.put(c, 'chain:AAPL', {'contracts': [
            {'symbol': SYM, 'expiry': '2026-12-04', 'strike': 345,
             'type': 'put'}]})


def test_rendezvous_served_prices_the_trigger(db, cfg):
    _seed_chain_only(db)
    with db.tx() as c:
        # No quote yet: the trigger holds pending — no record —
        # and the rendezvous row is written in the funnel's shape.
        assert td.open_record(db, c, cfg, NOW, 'AAPL',
                              trigger()) is None
        assert db.get(c, 'shadow:trend-day-2026-12-04-AAPL') is None
        req = db.get(c, 'chain_refresh_request:AAPL')
        wait = db.get(c, 'trend_day:quote_wait:2026-12-04-AAPL')
    assert req['symbol'] == 'AAPL' and req['priority'] == 100
    assert req['reason'] == 'trend_day_trigger_quote'
    assert req['expires_at'] == NOW + td.RENDEZVOUS_WAIT_S
    assert wait['since'] == NOW and wait['symbol'] == SYM
    # The lane's fetch lands and seeds a fresh quote: the next
    # pass prices the trigger at that quote, stamp and all.
    with db.tx() as c:
        db.put(c, 'quote:' + SYM, {'bid': 2.00, 'ask': 2.10,
                                   'ts': NOW + 40})
        key = td.open_record(db, c, cfg, NOW + 40, 'AAPL', trigger())
        rec = db.get(c, key)
        wait = db.get(c, 'trend_day:quote_wait:2026-12-04-AAPL')
    assert rec['status'] == 'open'
    assert rec['entry'] == 2.11
    assert rec['entered_at'] == NOW + 40
    assert rec['rendezvous']['served'] is True
    assert rec['rendezvous']['waited_s'] == 40
    assert wait is None


def test_rendezvous_timeout_records_the_same_data_gap(db, cfg):
    _seed_chain_only(db)
    with db.tx() as c:
        assert td.open_record(db, c, cfg, NOW, 'AAPL',
                              trigger()) is None
        # Mid-wait passes keep holding (no record, no exception).
        assert td.open_record(db, c, cfg, NOW + 120, 'AAPL',
                              trigger()) is None
        key = td.open_record(db, c, cfg,
                             NOW + td.RENDEZVOUS_WAIT_S + 1,
                             'AAPL', trigger())
        rec = db.get(c, key)
        wait = db.get(c, 'trend_day:quote_wait:2026-12-04-AAPL')
    assert rec['status'] == 'closed'
    assert rec['data_gap'] is True
    assert rec['exit_reason'] == 'entry quote unavailable (data gap)'
    assert rec['pnl'] is None and rec['brk_data_gap'] is True
    assert rec['discord']['status'] == 'not_posted'
    assert rec['rendezvous']['served'] is False
    assert rec['rendezvous']['waited_s'] == td.RENDEZVOUS_WAIT_S + 1
    assert wait is None


def test_rendezvous_stale_quote_also_waits(db, cfg):
    # A quote row exists but is older than the 60s standard: the
    # standard does not loosen — the trigger waits like a missing
    # quote, and a fresh re-quote inside the wait prices it.
    _seed_chain_only(db)
    with db.tx() as c:
        db.put(c, 'quote:' + SYM, {'bid': 2.00, 'ask': 2.10,
                                   'ts': NOW - 3600})
        assert td.open_record(db, c, cfg, NOW, 'AAPL',
                              trigger()) is None
        db.put(c, 'quote:' + SYM, {'bid': 2.00, 'ask': 2.20,
                                   'ts': NOW + 60})
        key = td.open_record(db, c, cfg, NOW + 60, 'AAPL', trigger())
        rec = db.get(c, key)
    assert rec['status'] == 'open'
    assert rec['entry'] == 2.21
    assert rec['rendezvous']['served'] is True
