"""Session Breakout shadow book (2026-12-07).

- Pure time/signal math: evening-session dating, RTH windows, the
  close-beyond-levels signal check.
- Feed mechanics: Family A evening-range break (range validity
  gate, next-bar-open fill, 1xATR stop), Family B prior-RTH break,
  the CONTROL vs Arm C exits on identical entries (the trail step
  and its next-bar effectiveness), one-trade-per-direction with
  occupancy suppression that does NOT consume the direction,
  session flatten + data-gap flatten, forward-only arming.
- Scan level: arming stamp, record persistence, status readout.
"""
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from compass import session_breakout as sb
from compass.config import Config
from compass.store import Store

ET = ZoneInfo("America/New_York")


def ts(y, mo, d, h, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=ET).timestamp()


MON = ts(2026, 12, 7, 12, 0)         # Monday noon ET
MON_EVE = ts(2026, 12, 7, 18, 0)      # Monday evening open ET
TUE_FLAT = ts(2026, 12, 8, 8, 30)     # Tuesday flatten ET


def bar(t, o, h, l, c, v=100):
    return {"ts": t, "o": o, "h": h, "l": l, "c": c, "v": v}


def minute_bars(start, specs):
    out = []
    for i, s in enumerate(specs):
        v = s[4] if len(s) > 4 else 100
        out.append(bar(start + 60 * i, s[0], s[1], s[2], s[3], v))
    return out


def flat_bucket(start, px=100.0, rng=1.0):
    """A 15-min bucket of identical 1-min bars (TR = 2*rng)."""
    return minute_bars(start, [(px, px + rng, px - rng, px)] * 15)


SUN_EVE = ts(2026, 12, 6, 18, 0)      # Sunday evening open ET


def seed_atr(feed, start=SUN_EVE, buckets=16):
    """16 flat Sunday-evening buckets: ATR(14) seeds at 2.0
    (TR = 2.0). Sunday tape keeps Monday's RTH window empty, so
    Family B stays dark in the Family A tests."""
    for i in range(buckets):
        for b in flat_bucket(start + 900 * i):
            feed.process_bar(b)


def range_bars(start=MON_EVE):
    """120 1-min bars 18:00-20:00 ET: range high 101, low 99."""
    return minute_bars(start, [(100.0, 101.0, 99.0, 100.0)] * 120)


def _all(feed, bars):
    events = []
    for b in bars:
        events.extend(feed.process_bar(b))
    return events


def _opened(events, fam=None):
    return [r for k, r in events if k == "opened"
            and (fam is None or r["family"] == fam)]


def long_signal_and_entry(feed):
    """Range + a 20:00 bucket closing at 102 (> 101) + the 20:15
    bucket's first bar (open 102.5). Returns (events, entry_bar)."""
    events = _all(feed, range_bars())
    sig = minute_bars(ts(2026, 12, 7, 20, 0),
                      [(100.5, 101.0, 100.0, 100.5)] * 14
                      + [(100.5, 102.5, 100.0, 102.0)])
    events += _all(feed, sig)
    entry_bar = bar(ts(2026, 12, 7, 20, 15), 102.5, 102.6, 102.4, 102.5)
    events += _all(feed, [entry_bar])
    return events, entry_bar


# ------------------------------------------------------------ pure math --

def test_evening_date_and_windows():
    assert sb.evening_date(ts(2026, 12, 7, 19, 0)).isoformat() \
        == "2026-12-07"
    assert sb.evening_date(ts(2026, 12, 8, 2, 0)).isoformat() \
        == "2026-12-07"
    assert sb.evening_date(ts(2026, 12, 8, 8, 29)).isoformat() \
        == "2026-12-07"
    assert sb.evening_date(ts(2026, 12, 8, 8, 30)) is None
    assert sb.evening_date(ts(2026, 12, 7, 12, 0)) is None
    start, range_end, flat = sb.session_bounds(
        datetime(2026, 12, 7, tzinfo=ET).date())
    assert start == MON_EVE and flat == TUE_FLAT
    assert range_end == ts(2026, 12, 7, 20, 0)
    assert sb.in_rth_window(ts(2026, 12, 7, 9, 30)) is True
    assert sb.in_rth_window(ts(2026, 12, 7, 9, 29)) is False
    assert sb.in_rth_window(ts(2026, 12, 7, 16, 0)) is False


def test_evaluate_signals():
    b = {"o": 100.0, "h": 103.0, "l": 99.0, "c": 102.0}
    sig = sb.evaluate_signals(b, (101.0, 99.5), (105.0, 95.0))
    assert sig == {"A": "long", "B": None}
    b2 = dict(b, c=94.0)
    sig = sb.evaluate_signals(b2, (101.0, 99.5), (105.0, 95.0))
    assert sig == {"A": "short", "B": "short"}
    b3 = dict(b, c=100.0)
    sig = sb.evaluate_signals(b3, (101.0, 99.5), None)
    assert sig == {"A": None, "B": None}
    # A close exactly AT the level is not a break.
    b4 = dict(b, c=101.0)
    assert sb.evaluate_signals(b4, (101.0, 99.5), None)["A"] is None


# --------------------------------------------------------- family A ----

def test_family_a_long_control_and_arm_c_exits():
    feed = sb.Feed("MES.c.0")
    feed.armed_from = MON - 3600
    seed_atr(feed)
    events, _ = long_signal_and_entry(feed)
    opened = _opened(events, "A")
    assert len(opened) == 1
    assert _opened(events, "B") == []  # no RTH tape -> B stays dark
    rec = opened[0]
    assert rec["direction"] == "long"
    assert rec["entry"] == 102.5
    assert rec["entry_time"] == ts(2026, 12, 7, 20, 15)
    assert rec["level_hi"] == 101.0 and rec["level_lo"] == 99.0
    stop = rec["stop_initial"]
    assert stop == pytest.approx(rec["entry"] - rec["atr"])
    risk = rec["risk"]
    # Bar 1: excursion 2.0 >= 0.5R arms the trail (effective next bar).
    ev = _all(feed, [bar(ts(2026, 12, 7, 20, 16),
                         102.5, 104.5, 102.4, 104.0)])
    assert feed.open_rec["A"] is not None
    arm_c = feed.open_rec["A"]["configs"]["C"]
    assert arm_c["trailed"] is True
    assert arm_c["pending_stop"] == pytest.approx(
        rec["entry"] + 0.5 * risk)
    # Bar 2: trail stop effective; a dip through it exits Arm C only.
    trail_stop = rec["entry"] + 0.5 * risk
    ev = _all(feed, [bar(ts(2026, 12, 7, 20, 17),
                         104.0, 104.2, trail_stop - 0.1, 103.6)])
    rec = feed.open_rec["A"]
    assert rec is not None  # CONTROL still open
    assert rec["configs"]["C"]["status"] == "closed"
    assert rec["configs"]["C"]["exit_reason"] == "trail_stop"
    assert rec["configs"]["C"]["exit"] == pytest.approx(trail_stop)
    assert rec["configs"]["C"]["pnl"] == pytest.approx(
        round((trail_stop - 102.5) * 5 * 2 - 2 * 1.5 * 2, 2))
    assert any(k == "updated" for k, _ in ev)
    # Bar 3: down through the initial stop exits CONTROL; record closes.
    ev = _all(feed, [bar(ts(2026, 12, 7, 20, 18),
                         103.6, 103.7, stop - 0.1, 100.6)])
    assert feed.open_rec["A"] is None
    closed = [r for k, r in ev if k == "closed"]
    assert len(closed) == 1
    ctl = closed[0]["configs"]["CONTROL"]
    assert ctl["exit_reason"] == "stop"
    assert ctl["exit"] == pytest.approx(stop)
    assert ctl["pnl"] == pytest.approx(
        round((stop - 102.5) * 5 * 2 - 2 * 1.5 * 2, 2))
    assert feed.counts["opened_a"] == 1


def test_family_a_one_per_direction_then_other_direction():
    feed = sb.Feed("MES.c.0")
    feed.armed_from = MON - 3600
    seed_atr(feed)
    events, _ = long_signal_and_entry(feed)
    rec = _opened(events, "A")[0]
    stop = rec["stop_initial"]
    # Stop the long out quickly (both configs, no trail excursion).
    _all(feed, [bar(ts(2026, 12, 7, 20, 16),
                    102.5, 102.6, stop - 0.1, 100.6)])
    assert feed.open_rec["A"] is None
    # Rest of the 20:15 bucket + 20:30 bucket closing above the
    # range high again: long is consumed for the night, no re-entry.
    rest = minute_bars(ts(2026, 12, 7, 20, 17),
                       [(100.6, 101.0, 100.0, 100.8)] * 13)
    rest += minute_bars(ts(2026, 12, 7, 20, 30),
                        [(100.8, 102.5, 100.5, 102.0)] * 15)
    rest.append(bar(ts(2026, 12, 7, 20, 45), 102.0, 102.1, 101.9, 102.0))
    ev = _all(feed, rest)
    assert _opened(ev, "A") == []
    # A close below the range low takes the short (other direction).
    # (The 20:45 bucket's first bar was fed above; feed its
    # remaining 14 bars, the last closing at 98.0.)
    short_sig = minute_bars(ts(2026, 12, 7, 20, 46),
                            [(102.0, 102.1, 101.9, 102.0)] * 13
                            + [(100.0, 100.5, 97.5, 98.0)])
    ev = _all(feed, short_sig)
    entry_bar = bar(ts(2026, 12, 7, 21, 0), 98.0, 98.1, 97.9, 98.0)
    ev += _all(feed, [entry_bar])
    opened = _opened(ev, "A")
    assert len(opened) == 1
    assert opened[0]["direction"] == "short"
    assert opened[0]["entry"] == 98.0


def test_occupancy_suppression_does_not_consume_direction():
    # Gate-level test: with a 1xATR stop inside the range, an
    # opposite-direction signal bar's own tape virtually always
    # stops the open trade first, so the occupancy gate is exercised
    # directly — a pending fill arriving while the family slot is
    # occupied is suppressed and the direction stays unconsumed.
    feed = sb.Feed("MES.c.0")
    feed.armed_from = MON - 3600
    seed_atr(feed)
    _all(feed, range_bars())
    assert feed.night is not None
    dummy = {"id": "dummy", "kind": "session_breakout_shadow",
             "family": "A", "direction": "long", "entry": 100.0,
             "entry_time": MON_EVE, "stop_initial": 90.0, "risk": 10.0,
             "flatten_at": TUE_FLAT, "status": "open",
             "multiplier": 5, "fee": 1.5,
             "configs": {
                 "CONTROL": sb._blank_cfg(stop=90.0),
                 "C": sb._blank_cfg(stop=90.0, trailed=False,
                                    excursion=0.0, pending_stop=None)}}
    feed.open_rec["A"] = dummy
    feed.pending["A"] = {"direction": "short",
                         "target": ts(2026, 12, 7, 20, 0),
                         "signal_bar_ts": ts(2026, 12, 7, 19, 45),
                         "atr": 2.0, "levels": (101.0, 99.0)}
    ev = _all(feed, [bar(ts(2026, 12, 7, 20, 0),
                         98.0, 98.1, 97.9, 98.0)])
    assert _opened(ev, "A") == []
    assert feed.counts["suppressed_a"] == 1
    assert "short" not in feed.night["a_taken"]
    assert feed.open_rec["A"] is dummy
    assert feed.pending["A"] is None


def test_range_validity_gate():
    feed = sb.Feed("MES.c.0")
    feed.armed_from = MON - 3600
    # ATR seeded on a prior night's tape (continuous series).
    sun = ts(2026, 12, 6, 18, 0)
    for i in range(16):
        _all(feed, flat_bucket(sun + 900 * i))
    # Monday tape starts at 19:30: only 30 of the 120 range bars.
    _all(feed, minute_bars(ts(2026, 12, 7, 19, 30),
                           [(100.0, 101.0, 99.0, 100.0)] * 30))
    assert feed.night["range_bars"] == 30
    sig = minute_bars(ts(2026, 12, 7, 20, 0),
                      [(100.5, 101.0, 100.0, 100.5)] * 14
                      + [(100.5, 102.5, 100.0, 102.0)])
    _all(feed, sig)
    ev = _all(feed, [bar(ts(2026, 12, 7, 20, 15),
                         102.5, 102.6, 102.4, 102.5)])
    assert _opened(ev, "A") == []
    assert feed.counts["signals_a"] == 0


def test_forward_only_arming():
    feed = sb.Feed("MES.c.0")
    feed.armed_from = ts(2026, 12, 7, 20, 30)  # armed mid-evening
    seed_atr(feed)
    events, _ = long_signal_and_entry(feed)
    # The 20:15 entry precedes the arming stamp: warm-up, no trade.
    assert _opened(events, "A") == []
    assert feed.counts["signals_a"] == 0


# --------------------------------------------------------- family B ----

def test_family_b_prior_rth_break():
    feed = sb.Feed("MNQ.c.0")
    feed.armed_from = MON - 3600
    # ATR seeded on Sunday-evening tape (continuous series), so the
    # Monday RTH bars below arrive in timestamp order.
    sun = ts(2026, 12, 6, 18, 0)
    for i in range(16):
        _all(feed, flat_bucket(sun + 900 * i))
    # Monday RTH tape: high 105, low 95.
    rth = [bar(ts(2026, 12, 7, 9, 30), 100.0, 105.0, 95.0, 100.0),
           bar(ts(2026, 12, 7, 12, 0), 100.0, 101.0, 99.0, 100.0),
           bar(ts(2026, 12, 7, 15, 59), 100.0, 101.0, 99.0, 100.0)]
    _all(feed, rth)
    # Evening bucket 18:00-18:15 closes at 106, above the RTH high.
    eve = minute_bars(MON_EVE, [(100.0, 101.0, 99.0, 100.5)] * 14
                      + [(100.5, 106.5, 100.0, 106.0)])
    _all(feed, eve)
    ev = _all(feed, [bar(ts(2026, 12, 7, 18, 15),
                         106.0, 106.1, 105.9, 106.0)])
    opened = _opened(ev, "B")
    assert len(opened) == 1
    rec = opened[0]
    assert rec["direction"] == "long"
    assert rec["entry"] == 106.0
    assert rec["level_hi"] == 105.0 and rec["level_lo"] == 95.0
    assert rec["prior_rth_date"] == "2026-12-07"
    assert rec["family_name"] == "prior_day_range_break"


# ------------------------------------------------------------ flatten ----

def test_session_flatten_both_configs():
    feed = sb.Feed("MES.c.0")
    feed.armed_from = MON - 3600
    seed_atr(feed)
    events, _ = long_signal_and_entry(feed)
    assert len(_opened(events, "A")) == 1
    # Quiet tape from 20:16 Monday through the Tuesday 08:30 bar.
    t = ts(2026, 12, 7, 20, 16)
    closed = []
    while t <= TUE_FLAT:
        closed += [r for k, r in feed.process_bar(
            bar(t, 102.5, 102.6, 102.4, 102.5)) if k == "closed"]
        t += 60
    assert len(closed) == 1
    rec = closed[0]
    for name in ("CONTROL", "C"):
        cfg = rec["configs"][name]
        assert cfg["exit_reason"] == "session_flatten"
        assert cfg["data_gap"] is False
        assert cfg["exit"] == 102.5
        assert cfg["pnl"] == -6.0  # scratch minus round-trip fees


def test_flatten_data_gap():
    feed = sb.Feed("MES.c.0")
    feed.armed_from = MON - 3600
    seed_atr(feed)
    events, _ = long_signal_and_entry(feed)
    assert len(_opened(events, "A")) == 1
    _all(feed, [bar(ts(2026, 12, 7, 20, 16), 102.5, 102.6, 102.4, 102.5)])
    # Tape jumps to Tuesday 10:00: the flatten exit is the last
    # close before the gap (the PZ live-walk rule), flagged
    # data_gap and so excluded from scored stats.
    ev = _all(feed, [bar(ts(2026, 12, 8, 10, 0),
                         103.0, 103.1, 102.9, 103.0)])
    closed = [r for k, r in ev if k == "closed"]
    assert len(closed) == 1
    for name in ("CONTROL", "C"):
        cfg = closed[0]["configs"][name]
        assert cfg["exit_reason"] == "session_flatten"
        assert cfg["data_gap"] is True
        assert cfg["exit"] == 102.5


# ------------------------------------------------------ state and scan --

def test_feed_state_round_trip():
    feed = sb.Feed("MES.c.0")
    feed.armed_from = MON - 3600
    seed_atr(feed)
    long_signal_and_entry(feed)
    feed2 = sb.Feed.from_state(feed.to_state(), "MES.c.0")
    assert feed2.open_rec["A"] is not None
    assert feed2.open_rec["A"]["entry"] == 102.5
    assert feed2.night["a_taken"] == ["long"]
    assert feed2.atrw["value"] == pytest.approx(feed.atrw["value"])
    assert feed2.counts["opened_a"] == 1


@pytest.fixture
def db(tmp_path):
    s = Store("sqlite:///" + str(tmp_path / "sb.db"))
    s.initialize()
    yield s
    s.engine.dispose()


@pytest.fixture
def cfg():
    c = Config(local=True, risk=100)
    c.session_breakout = True
    return c


def _seed_window(db, bars):
    rows = [[b["ts"], b["o"], b["h"], b["l"], b["c"], b["v"]]
            for b in bars]
    with db.tx() as c:
        db.put(c, "bar_window:MES.c.0", rows)


def _tape():
    bars = []
    for i in range(16):
        bars += flat_bucket(SUN_EVE + 900 * i)
    bars += range_bars()
    bars += minute_bars(ts(2026, 12, 7, 20, 0),
                        [(100.5, 101.0, 100.0, 100.5)] * 14
                        + [(100.5, 102.5, 100.0, 102.0)])
    bars.append(bar(ts(2026, 12, 7, 20, 15), 102.5, 102.6, 102.4, 102.5))
    return bars


def test_scan_arms_then_opens(db, cfg):
    with db.tx() as c:
        out = sb.scan(db, c, cfg, now=MON)
    assert out["ran"] is True
    with db.tx() as c:
        row = db.get(c, "session_breakout:status", {})
    assert row["first_armed_date"] == "2026-12-07"
    _seed_window(db, _tape())
    with db.tx() as c:
        out = sb.scan(db, c, cfg, now=ts(2026, 12, 7, 20, 20))
    assert out["opened"] == 1
    with db.tx() as c:
        records = db.prefix(c, "shadow:session-breakout-")
        st = sb.status(db, c, cfg, ts(2026, 12, 7, 20, 20))
    assert len(records) == 1
    rec = list(records.values())[0]
    assert rec["family"] == "A" and rec["status"] == "open"
    assert st["enabled"] is True
    assert st["first_armed_date"] == "2026-12-07"
    assert st["verdict"]["per_family"]["A"]["scored"] == 0
    assert st["early_flag"]["A"]["tripped"] is False


def test_scan_disabled_flag(db):
    c0 = Config(local=True, risk=100)
    c0.session_breakout = False
    with db.tx() as c:
        out = sb.scan(db, c, c0, now=MON)
    assert out == {"ran": False, "reason": "disabled"}


def test_simple_block(db, cfg):
    from compass import simple
    with db.tx() as c:
        sb.scan(db, c, cfg, now=MON)
    with db.tx() as c:
        block = simple._tracking_session_breakout(db, c, MON)
    assert block["available"] is True
    assert block["enabled"] is True
    assert block["first_armed_date"] == "2026-12-07"
    assert block["headline_config"] == "CONTROL"
