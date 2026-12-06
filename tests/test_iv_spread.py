"""Call–Put IV-Spread forward accrual shadow book (2026-12-06).

Frozen registration: files/iv-spread-forward-registration-2026-12-06.md.
Tests pin: the OI-weighted matched-pair signal math, quintile
selection, deterministic placebo draws, the SPY-relative scoring
ruler, the arming rule (no December 2026 cohort — the first
eligible sort is strictly after the arming date), the earnings
exclusion, and born-data-gap handling.
"""
from datetime import datetime, timezone

import pytest

from compass.store import Store
from compass.config import Config
from compass import iv_spread as ivs
from compass.market import NY
from compass.swings_c2 import master_sessions

UTC = timezone.utc
DEC_NOW = datetime(2026, 12, 7, 15, 0, tzinfo=UTC).timestamp()
JAN_NOW = datetime(2027, 1, 4, 16, 0, tzinfo=UTC).timestamp()
FEB_NOW = datetime(2027, 2, 10, 16, 0, tzinfo=UTC).timestamp()
SORT = "2027-01-04"
NAMES = [f"N{i}" for i in range(10)]
SPREADS = {"N0": .20, "N1": .16, "N2": .12, "N3": .08, "N4": .04,
           "N5": 0.0, "N6": -.04, "N7": -.08, "N8": -.12, "N9": -.16}


@pytest.fixture
def db(tmp_path):
    s = Store('sqlite:///' + str(tmp_path / 'iv.db'))
    s.initialize()
    yield s
    s.engine.dispose()


@pytest.fixture
def cfg():
    c = Config(local=True, risk=100)
    c.iv_spread_shadow = True
    return c


def _ts(date_str, add=3600):
    base = datetime.fromisoformat(date_str).replace(tzinfo=NY).timestamp()
    return base + add


def seed_daily(db, sym, date_str, close):
    with db.tx() as c:
        db.append(c, 'daily', 'test', sym, _ts(date_str),
                  {'o': close, 'h': close + 1, 'l': close - 1,
                   'c': close, 'v': 1000})


def seed_chain(db, sym, date_str, spread, pairs=6, oi=100):
    contracts = []
    for i in range(pairs):
        strike = 90 + i
        contracts.append({'symbol': f'{sym}C{strike}', 'expiry': '2027-02-19',
                          'strike': strike, 'type': 'call', 'oi': oi,
                          'iv': 0.30 + spread / 2})
        contracts.append({'symbol': f'{sym}P{strike}', 'expiry': '2027-02-19',
                          'strike': strike, 'type': 'put', 'oi': oi,
                          'iv': 0.30 - spread / 2})
    with db.tx() as c:
        db.append(c, 'chain_open', 'test', sym, _ts(date_str, 14 * 3600),
                  {'date': date_str, 'symbol': sym,
                   'underlying_close': 100.0, 'contracts': contracts},
                  key=f'chain_open:{date_str}:{sym}')


def seed_universe(db, skip_bars=(), skip_chain=()):
    for sym in NAMES:
        if sym not in skip_chain:
            seed_chain(db, sym, SORT, SPREADS[sym])
        if sym not in skip_bars:
            seed_daily(db, sym, SORT, 100.0)
    seed_daily(db, 'SPY', SORT, 100.0)


@pytest.fixture
def universe(monkeypatch):
    monkeypatch.setattr(ivs, 'universe_symbols', lambda: list(NAMES))


def exit_session(entry=SORT, now=FEB_NOW):
    sessions = master_sessions(now)
    return sessions[sessions.index(entry) + ivs.HOLD_SESSIONS]


# --------------------------------------------------------- signal math --

def payload_with(pairs):
    contracts = []
    for strike, civ, piv, coi, poi in pairs:
        contracts.append({'expiry': '2027-02-19', 'strike': strike,
                          'type': 'call', 'iv': civ, 'oi': coi})
        contracts.append({'expiry': '2027-02-19', 'strike': strike,
                          'type': 'put', 'iv': piv, 'oi': poi})
    return {'date': SORT, 'contracts': contracts}


def test_signal_oi_weighted():
    pairs = [(90, .40, .30, 100, 100), (91, .20, .26, 300, 100),
             (92, .40, .30, 100, 100), (93, .40, .30, 100, 100),
             (94, .40, .30, 100, 100)]
    got = ivs.iv_spread_signal(payload_with(pairs))
    # num = 200*.10 + 400*(-.06) + 3*200*.10 = 56; den = 1200
    assert got['pairs'] == 5
    assert abs(got['signal'] - 56 / 1200) < 1e-9


def test_signal_min_pairs_and_zero_weight():
    pairs = [(90 + i, .40, .30, 100, 100) for i in range(4)]
    assert ivs.iv_spread_signal(payload_with(pairs)) is None
    pairs = [(90 + i, .40, .30, 0, 0) for i in range(6)]
    assert ivs.iv_spread_signal(payload_with(pairs)) is None
    assert ivs.iv_spread_signal(None) is None
    assert ivs.iv_spread_signal({'contracts': []}) is None


def test_quintiles():
    ranked = [(f"S{i}", 1.0 - i) for i in range(10)]
    longs, shorts = ivs.quintiles(ranked)
    assert longs == ["S0", "S1"]
    assert shorts == ["S8", "S9"]
    assert ivs.quintiles(ranked[:4]) == ([], [])


def test_placebo_deterministic():
    pool = [f"S{i}" for i in range(20)]
    a = ivs.placebo_draw(pool, 3, "2027-01", 0)
    b = ivs.placebo_draw(pool, 3, "2027-01", 0)
    assert a == b
    assert len(a[0]) == 3 and len(a[1]) == 3
    assert not set(a[0]) & set(a[1])


def test_signed_rel_pnl():
    rel, pnl = ivs.signed_rel_pnl("long", 100, 110, 100, 102)
    assert abs(rel - 0.08) < 1e-9 and abs(pnl - 800) < 1e-6
    rel, pnl = ivs.signed_rel_pnl("short", 100, 90, 100, 102)
    assert abs(rel - 0.12) < 1e-9 and abs(pnl - 1200) < 1e-6
    assert ivs.signed_rel_pnl("long", 100, None, 100, 102) is None


# ------------------------------------------------------------ scan flow --

def test_enabled_from_status_row():
    now = 1_800_000_000.0
    assert ivs.enabled_from_status_row({'at': now - 60}, now) is True
    assert ivs.enabled_from_status_row({'at': now - 60,
                                        'enabled': True}, now) is True
    assert ivs.enabled_from_status_row({'at': now - 60,
                                        'enabled': False}, now) is False
    assert ivs.enabled_from_status_row({'at': now - 3600}, now) is False
    assert ivs.enabled_from_status_row({}, now) is False
    assert ivs.enabled_from_status_row(None, now) is False


def test_scan_disabled_is_noop(db):
    c = Config(local=True, risk=100)
    c.iv_spread_shadow = False
    with db.tx() as tx:
        out = ivs.scan(db, tx, c, DEC_NOW)
    assert out == {"ran": False, "reason": "disabled"}


def test_arming_skips_december_forms_january(db, cfg, universe):
    seed_universe(db)
    with db.tx() as c:
        ivs.scan(db, c, cfg, DEC_NOW)
        st = db.get(c, ivs.STATUS_KEY)
        assert st['first_armed_date'] == '2026-12-07'
        assert db.get(c, ivs.COHORT_PREFIX + '2026-12') is None
        ivs.scan(db, c, cfg, JAN_NOW)
        marker = db.get(c, ivs.COHORT_PREFIX + '2027-01')
        assert marker['status'] == 'formed'
        assert marker['sort_date'] == SORT
        assert marker['longs'] == ['N0', 'N1']
        assert marker['shorts'] == ['N8', 'N9']
        rec = db.get(c, ivs.PREFIX + '2027-01-N0')
        assert rec['status'] == 'open' and rec['side'] == 'long'
        assert rec['entry_close'] == 100.0
        baskets = db.prefix(c, ivs.PLACEBO_PREFIX)
        assert len(baskets) == ivs.PLACEBO_DRAWS
        assert all(b['status'] == 'open' for b in baskets.values())


def test_scoring_spy_relative(db, cfg, universe):
    seed_universe(db)
    with db.tx() as c:
        ivs.scan(db, c, cfg, DEC_NOW)
        ivs.scan(db, c, cfg, JAN_NOW)
    ex = exit_session()
    seed_daily(db, 'SPY', ex, 102.0)
    seed_daily(db, 'N0', ex, 110.0)
    seed_daily(db, 'N1', ex, 95.0)
    seed_daily(db, 'N9', ex, 90.0)
    seed_daily(db, 'N8', ex, 105.0)
    with db.tx() as c:
        ivs.scan(db, c, cfg, FEB_NOW)
        card = ivs.scorecard(db, c)
    assert card['totals']['positions'] == 4
    assert card['book']['trades'] == 4
    # +800 (N0 long) - 700 (N1 long) + 1200 (N9 short) - 300 (N8 short)
    assert card['book']['net'] == 1000.0
    assert card['book']['pf'] == 2.0
    assert card['legs']['long']['net'] == 100.0
    assert card['legs']['short']['net'] == 900.0
    assert card['cohorts']['scored'] == 1
    assert card['verdict']['ready'] is False


def test_earnings_exclusion(db, cfg, universe):
    seed_universe(db)
    with db.tx() as c:
        db.put(c, 'intel:earnings:2027-01-04', {
            'date': '2027-01-04',
            'all_earnings': [{'symbol': 'N0', 'date': SORT,
                              'time': 'BMO'}]})
        ivs.scan(db, c, cfg, DEC_NOW)
        ivs.scan(db, c, cfg, JAN_NOW)
        marker = db.get(c, ivs.COHORT_PREFIX + '2027-01')
    assert marker['ineligible']['N0'] == 'earnings_window'
    assert 'N0' not in marker['longs']
    # 9 ranked names -> k = 1 per side.
    assert marker['longs'] == ['N1']
    assert marker['shorts'] == ['N9']
    assert marker['earnings_coverage'] is True


def test_born_data_gap_no_entry_bar(db, cfg, universe):
    seed_universe(db, skip_bars=('N0',))
    with db.tx() as c:
        ivs.scan(db, c, cfg, DEC_NOW)
        ivs.scan(db, c, cfg, JAN_NOW)
        rec = db.get(c, ivs.PREFIX + '2027-01-N0')
        card = ivs.scorecard(db, c)
    assert rec['status'] == 'closed' and rec['data_gap'] is True
    assert rec['reason'] == 'no_entry_bar'
    assert card['totals']['data_gaps'] == 1
    assert card['book']['trades'] == 0


def test_no_snapshot_ineligible(db, cfg, universe):
    seed_universe(db, skip_chain=('N3',))
    # N3's only chain payload is dated the wrong day: none for SORT.
    seed_chain(db, 'N3', '2027-01-05', SPREADS['N3'])
    with db.tx() as c:
        ivs.scan(db, c, cfg, DEC_NOW)
        ivs.scan(db, c, cfg, JAN_NOW)
        marker = db.get(c, ivs.COHORT_PREFIX + '2027-01')
    assert marker['status'] == 'formed'
    assert marker['ineligible']['N3'] == 'no_snapshot'
    assert marker['eligible'] == 9
