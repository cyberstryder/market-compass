"""Futures Sweep OVERNIGHT forward shadow (2026-12-16, Josh):
registration files/futures-sweep-overnight-forward-shadow-
registration-2026-12-16.md.

The parent book's sweep & reclaim machine transplanted to a
02:00-02:15 CT London-anchor range on MES/MNQ/MYM. Pins: (1) the
anchor range is built from the 02:00-02:15 CT bars only; (2) entry
gating to 02:15 <= start < 04:00 CT — no entry on an anchor bar, no
entry on/after the cutoff bar; (3) the parent's semantics ride
along unchanged (target before stop, cutoff flatten at the 04:00
bar's close, gauntlet fills and the p90 stress repricing,
as-written one-trade-per-session vs unlimited re-entry); (4) no
morning-window bars leak into the overnight machine; (5) CT-clock
5-minute aggregation; (6) the scan gate (flag off = no-op), the
bootstrap on a sqlite store, and total isolation from the parent
book's ledger/state.
"""
from types import SimpleNamespace

import pytest
from sqlalchemy import inspect, select

import compass.app  # noqa: F401  (registers every table in store meta)
from compass.config import Config
from compass.futures_sweep import new_state as parent_new_state, on_bar
from compass.futures_sweep_overnight import (
    CONFIG_NAMES, ON_CUTOFF, ON_FEED_HI, ON_OR_HI, ON_OR_LO, ON_TW_LO,
    ROOTS, STATE_KEY, episodes, scan)
from compass.futures_sweep import episodes as parent_episodes
from compass.futures_sweep import STATE_KEY as PARENT_STATE_KEY
from compass.futures_sweep import aggregate_buckets, bucket_start_ts
from compass.market import CT
from compass.store import Store

DATE = '2026-12-17'


def _on_state(root='MES', one_per_day=True):
    return parent_new_state(root, one_per_day, ON_CUTOFF,
                            or_lo=ON_OR_LO, or_hi=ON_OR_HI,
                            tw_lo=ON_TW_LO)


def _feed(st, minute, o, h, l, c, date=DATE):
    return on_bar(st, date, minute, o, h, l, c)


def _anchor(st):
    """Three quiet anchor bars: range 99-101."""
    for m in (120, 125, 130):
        evs = _feed(st, m, 100.0, 101.0, 99.0, 100.0)
        assert evs == []
    assert st['or_high'] == 101.0 and st['or_low'] == 99.0


def _bull_sweep_bar(st, minute):
    """A bar that sweeps the anchor low and closes back above it."""
    return _feed(st, minute, 99.0, 100.5, 98.0, 100.0)


# ---------------------------------------------------------------------------
# Anchor construction

def test_anchor_range_from_0200_bars_only():
    st = _on_state()
    _feed(st, 115, 50.0, 60.0, 40.0, 50.0)          # before the anchor
    assert st['or_high'] is None and st['or_low'] is None
    _feed(st, 120, 100.0, 101.0, 99.0, 100.0)
    _feed(st, 125, 100.0, 102.0, 98.5, 100.0)
    _feed(st, 130, 100.0, 100.5, 99.5, 100.0)
    assert st['or_high'] == 102.0 and st['or_low'] == 98.5
    # The first trade-window bar does not extend the anchor.
    _feed(st, 135, 100.0, 105.0, 100.0, 100.0)
    assert st['or_high'] == 102.0 and st['or_low'] == 98.5


def test_parent_state_defaults_unchanged():
    st = parent_new_state('MES')
    assert st['or_lo'] == 570 and st['or_hi'] == 585
    assert st['tw_lo'] == 585 and st['cutoff'] == 690


# ---------------------------------------------------------------------------
# Entry gating

def test_no_entry_on_an_anchor_bar():
    st = _on_state()
    _feed(st, 120, 100.0, 101.0, 99.0, 100.0)
    _feed(st, 125, 100.0, 101.0, 99.0, 100.0)
    # The sweep shape at 02:10 is still an anchor bar: it extends
    # the range instead of signalling.
    evs = _feed(st, 130, 99.0, 100.5, 98.0, 100.0)
    assert evs == []
    assert st['or_low'] == 98.0 and st['pos'] is None


def test_entry_at_first_trade_window_bar():
    st = _on_state()
    _anchor(st)
    evs = _bull_sweep_bar(st, 135)
    assert len(evs) == 1 and evs[0]['type'] == 'entry'
    ev = evs[0]
    assert ev['side'] == 1 and ev['minute'] == 135
    assert ev['entry_close'] == 100.0
    assert ev['entry_fill'] == 100.25          # close + 1 tick adverse
    assert ev['stop'] == 97.5                  # bar low - 2 ticks
    assert ev['target'] == 103.75              # 1.5R


def test_no_entry_on_or_after_cutoff():
    st = _on_state()
    _anchor(st)
    for m in range(140, 240, 5):               # quiet bars, no sweep
        assert _feed(st, m, 100.0, 100.5, 99.5, 100.0) == []
    evs = _bull_sweep_bar(st, 240)             # the cutoff bar itself
    assert evs == [] and st['pos'] is None
    evs = _bull_sweep_bar(st, 245)             # past the cutoff
    assert evs == [] and st['pos'] is None


# ---------------------------------------------------------------------------
# Parent semantics on the transplant

def test_cutoff_flatten_at_0400_close():
    st = _on_state()
    _anchor(st)
    _bull_sweep_bar(st, 135)
    assert _feed(st, 140, 100.0, 101.0, 99.0, 100.0) == []
    evs = _feed(st, 240, 100.0, 101.0, 99.0, 100.5)
    assert len(evs) == 1 and evs[0]['type'] == 'close'
    ev = evs[0]
    assert ev['reason'] == 'flatten' and ev['exit_fill'] == 100.5
    assert ev['net'] == pytest.approx(0.01)    # (100.5-100.25)*5 - 1.24


def test_target_before_stop_and_stress_accounting():
    st = _on_state()
    _anchor(st)
    _bull_sweep_bar(st, 135)
    # A bar spanning BOTH bracket levels closes at the target
    # (the HUD order: target checked before stop).
    evs = _feed(st, 140, 100.0, 104.0, 97.0, 100.0)
    assert len(evs) == 1 and evs[0]['reason'] == 'target'
    assert evs[0]['exit_fill'] == 103.75
    assert evs[0]['net'] == pytest.approx(16.26)

    st = _on_state()
    _anchor(st)
    _bull_sweep_bar(st, 135)
    evs = _feed(st, 140, 100.0, 100.5, 97.0, 99.0)
    assert len(evs) == 1 and evs[0]['reason'] == 'stop'
    ev = evs[0]
    assert ev['exit_fill'] == 97.0             # stop level - 2 ticks
    assert ev['net'] == pytest.approx(-17.49)
    # p90 stress: a further 2 ticks against the stop exit.
    assert ev['stress_net'] == pytest.approx(-19.99)


def test_unlimited_reentry_vs_as_written_limit():
    def run(one_per_day):
        st = _on_state(one_per_day=one_per_day)
        _anchor(st)
        entries = 0
        entries += sum(1 for e in _bull_sweep_bar(st, 135)
                       if e['type'] == 'entry')
        # Target exit on the next bar.
        _feed(st, 140, 100.0, 104.0, 99.0, 100.0)
        # A second sweep & reclaim in the same session.
        entries += sum(1 for e in _feed(st, 145, 98.5, 100.0, 97.5, 99.5)
                       if e['type'] == 'entry')
        return entries

    assert run(one_per_day=True) == 1
    assert run(one_per_day=False) == 2


def test_no_morning_window_leak():
    st = _on_state()
    # A full parent-window morning pattern (anchor + sweep + bars
    # through the parent cutoff) produces nothing here: every
    # minute is past this machine's cutoff and no anchor forms.
    for m, o, h, l, c in (
            (570, 100.0, 101.0, 99.0, 100.0),
            (575, 100.0, 101.0, 99.0, 100.0),
            (580, 100.0, 101.0, 99.0, 100.0),
            (585, 99.0, 100.5, 98.0, 100.0),
            (600, 100.0, 104.0, 99.0, 100.0),
            (690, 100.0, 101.0, 99.0, 100.0)):
        assert _feed(st, m, o, h, l, c) == []
    assert st['or_high'] is None and st['pos'] is None


# ---------------------------------------------------------------------------
# CT aggregation

def test_ct_aggregation_window():
    def ts(minute):
        return bucket_start_ts(DATE, minute, CT)

    bars = []
    for i in range(5):                          # 02:00-02:04 CT
        bars.append({'ts': ts(120) + 60 * i, 'o': 100.0 + i,
                     'h': 101.0 + i, 'l': 99.0 + i, 'c': 100.5 + i,
                     'v': 1})
    bars.append({'ts': ts(115), 'o': 1.0, 'h': 1.0, 'l': 1.0,
                 'c': 1.0, 'v': 1})             # before the window
    bars.append({'ts': ts(270), 'o': 2.0, 'h': 2.0, 'l': 2.0,
                 'c': 2.0, 'v': 1})             # the feed-hi bucket
    bars.append({'ts': ts(275), 'o': 3.0, 'h': 3.0, 'l': 3.0,
                 'c': 3.0, 'v': 1})             # past the feed window
    bars.sort(key=lambda b: b['ts'])
    out = aggregate_buckets(bars, ON_FEED_HI, tz=CT, lo=ON_OR_LO)
    assert [b['minute'] for b in out] == [120, 270]
    b0 = out[0]
    assert b0['date'] == DATE and b0['o'] == 100.0 and b0['h'] == 105.0
    assert b0['l'] == 99.0 and b0['c'] == 104.5
    assert b0['start_ts'] == ts(120)


# ---------------------------------------------------------------------------
# Scan gate, bootstrap, isolation

@pytest.fixture()
def db(tmp_path):
    store = Store('sqlite:///' + str(tmp_path / 'overnight.db'))
    store.initialize()
    yield store
    store.engine.dispose()


def test_scan_disabled_by_default(db):
    cfg = Config()
    assert cfg.futures_sweep_overnight_enabled is False
    with db.tx() as c:
        out = scan(db, c, cfg, 1_700_000_000.0)
    assert out == {'ran': False, 'reason': 'disabled'}


def test_scan_bootstrap_and_isolation(db):
    assert 'futures_sweep_overnight_episodes' in \
        inspect(db.engine).get_table_names()
    cfg = SimpleNamespace(futures_sweep_overnight_enabled=True)
    now = bucket_start_ts(DATE, 60, CT)         # 01:00 CT, pre-window
    with db.tx() as c:
        out = scan(db, c, cfg, now)
    assert out['ran'] is True and out['fed'] == 0
    assert out['first_session'] is None
    assert out['entries'] == 0 and out['entries_unlimited'] == 0
    with db.tx() as c:
        st = db.get(c, STATE_KEY, {})
        assert st.get('bootstrap_at') == now
        assert st['counts'] == {'created': 0, 'open': 0, 'closed': 0}
        assert st['configs'] == CONFIG_NAMES
        assert st['headline_config'] == 'overnight_unlimited'
        # Isolation: the parent book saw nothing of this pass.
        assert db.get(c, PARENT_STATE_KEY) is None
        assert c.execute(select(parent_episodes)).scalars().all() == []
        assert c.execute(select(episodes)).scalars().all() == []
    assert ROOTS == ['MES', 'MNQ', 'MYM']


def test_live_lifecycle(db):
    """Seeded CT session through the real scan: bootstrap pass,
    then the feed pass books both configurations' episodes in the
    overnight ledger — and nothing in the parent's."""
    cfg = SimpleNamespace(futures_sweep_overnight_enabled=True)
    t0 = bucket_start_ts(DATE, 60, CT)          # 01:00 CT, pre-window
    with db.tx() as c:
        s0 = scan(db, c, cfg, t0)
    assert s0['ran'] and s0['fed'] == 0 and s0['first_session'] is None

    bars = [(120, 100.0, 101.0, 99.0, 100.0),
            (125, 100.0, 101.0, 99.0, 100.0),
            (130, 100.0, 101.0, 99.0, 100.0),
            (135, 99.0, 100.5, 98.0, 100.0),     # bull sweep & reclaim
            (140, 100.0, 104.0, 99.0, 100.0),    # target
            (145, 98.5, 100.0, 97.5, 99.5),      # second sweep (unlim.)
            (150, 100.0, 104.0, 99.0, 100.0)]    # its target
    rows = [[bucket_start_ts(DATE, m, CT), o, h, l, c, 1000.0]
            for m, o, h, l, c in bars]
    with db.tx() as c:
        db.put(c, 'bar_window:MES.c.0', rows)

    t1 = bucket_start_ts(DATE, 300, CT)         # 05:00 CT
    with db.tx() as c:
        s1 = scan(db, c, cfg, t1)
    assert s1['fed'] == 2 * len(bars)
    assert s1['entries'] == 1 and s1['entries_unlimited'] == 2
    assert s1['closes'] == 1 and s1['closes_unlimited'] == 2
    assert s1['first_session'] == DATE

    with db.tx() as c:
        eps = c.execute(select(episodes.c.payload)).scalars().all()
        st = db.get(c, STATE_KEY, {})
        assert c.execute(select(parent_episodes)).scalars().all() == []
    assert len(eps) == 3
    assert all(p['status'] == 'closed' for p in eps)
    assert all(p['signal']['window'] == 'overnight_london_anchor'
               for p in eps)
    by_cfg = {}
    for p in eps:
        by_cfg.setdefault(p['config'], []).append(p)
    assert sorted(by_cfg) == ['overnight_as_written',
                              'overnight_unlimited']
    assert by_cfg['overnight_as_written'][0]['result']['net'] == \
        pytest.approx(16.26)
    unl = st['per_root']['MES']['overnight_unlimited']
    assert unl['n'] == 2 and unl['net'] == pytest.approx(32.52)
    assert st['counts']['closed'] == 3
    assert st['first_session'] == DATE
    assert st['early_flag'] == {'overnight_as_written': False,
                                'overnight_unlimited': False}
