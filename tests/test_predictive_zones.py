"""Predictive Zones shadow book (2026-12-06).

- Pure Section 7 trigger port (evaluate_bar / golden_zone) on
  synthetic bars: each Pine condition and each failing limb.
- Feed mechanics: 15-min aggregation, PDH/PDL from the prior full
  day, the three exit arms (A target, C one-step 0.5R trail, C2
  ATR-adaptive trail), session flatten, one-position + cooldown
  semantics, forward-only arming.
- Tonight's fixture: Josh's real Sunday-evening MES tape (engine
  bars, 2026-12-06 17:00-20:09 CT) — the 17:45 bar's 7331.00 top,
  the port's two longs (17:15 VWAP bounce, 19:30 PDL sweep one
  minute from his own T3 buy), and his three Tradovate fills
  reconciled against the tape. Skips when the workpaper CSV is not
  on this machine (CI).
"""
import csv
import os
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from compass import predictive_zones as pz
from compass.config import Config
from compass.store import Store

CT = ZoneInfo("America/Chicago")


def ts(y, mo, d, h, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=CT).timestamp()


FRI = ts(2026, 12, 4, 10, 0)          # Friday 10:00 CT
SUN = ts(2026, 12, 6, 17, 0)          # Sunday Globex open 17:00 CT
PDH, PDL = 7322.0, 7278.25            # Friday full-day extremes (study)


def bar(t, o, h, l, c, v=100):
    return {"ts": t, "o": o, "h": h, "l": l, "c": c, "v": v}


def minute_bars(start, specs):
    """One 1-min bar per (o,h,l,c[,v]) spec, consecutive minutes."""
    out = []
    for i, s in enumerate(specs):
        v = s[4] if len(s) > 4 else 100
        out.append(bar(start + 60 * i, s[0], s[1], s[2], s[3], v))
    return out


def flat_bucket(start, px=7300.0, rng=2.0, v=100):
    return minute_bars(start, [(px, px + rng, px - rng, px, v)] * 15)


def friday_seed(feed):
    feed.process_bar(bar(FRI, 7300.0, PDH, PDL, 7300.0, 500))


def sweep_short_bucket(start):
    """A 15-min bucket whose bar sweeps PDH (7331) and closes back
    below it (7320): the Section 7 sweep-short shape."""
    specs = [(7324.0, 7326.0, 7323.0, 7325.0, 100)] * 15
    specs[7] = (7325.0, 7331.0, 7324.0, 7326.0, 100)
    specs[14] = (7324.0, 7326.0, 7319.0, 7320.0, 100)
    return minute_bars(start, specs)


# ------------------------------------------------------- pure triggers --

def test_pdh_sweep_short_and_failing_limbs():
    b = {"o": 7324.0, "h": 7331.0, "l": 7319.0, "c": 7320.0}
    ev = pz.evaluate_bar(b, PDH, PDL, None, None, None, None, [])
    assert "sweep" in ev["short"]["families"]
    assert ev["long"]["families"] == []
    # Close back ABOVE the level: no sweep (the close is the trigger).
    b2 = dict(b, c=7325.5)
    ev = pz.evaluate_bar(b2, PDH, PDL, None, None, None, None, [])
    assert ev["short"]["families"] == []
    # No push beyond the level: no sweep.
    b3 = dict(b, h=7321.0)
    ev = pz.evaluate_bar(b3, PDH, PDL, None, None, None, None, [])
    assert ev["short"]["families"] == []


def test_pdl_sweep_long():
    b = {"o": 7280.0, "h": 7290.0, "l": 7270.0, "c": 7285.0}
    ev = pz.evaluate_bar(b, PDH, PDL, None, None, None, None, [])
    assert "sweep" in ev["long"]["families"]
    b2 = dict(b, c=7275.0)  # closed back below the level: no trigger
    ev = pz.evaluate_bar(b2, PDH, PDL, None, None, None, None, [])
    assert ev["long"]["families"] == []


def test_vwap_wall_reject_and_bounce():
    b = {"o": 100.2, "h": 100.5, "l": 99.0, "c": 99.0}
    ev = pz.evaluate_bar(b, None, None, 95.0, 100.0, 90.0, None, [])
    assert "vwap_wall" in ev["short"]["families"]
    # Green close kills the reject limb.
    ev = pz.evaluate_bar(dict(b, c=100.4, o=99.0), None, None,
                         95.0, 100.0, 90.0, None, [])
    assert "vwap_wall" not in ev["short"]["families"]
    b = {"o": 99.8, "h": 101.0, "l": 89.5, "c": 101.0}
    ev = pz.evaluate_bar(b, None, None, 105.0, 110.0, 90.0, None, [])
    assert "vwap_wall" in ev["long"]["families"]


def test_golden_zone_math_and_reject():
    # Up swing: low older than high. hi 110, lo 100 -> zone is the
    # 0.618-0.65 retracement down from the high: [103.50, 103.82].
    window = [{"o": 100, "h": 101, "l": 100, "c": 100},
              {"o": 105, "h": 110, "l": 104, "c": 109},
              {"o": 109, "h": 109, "l": 105, "c": 106}]
    top, bot, is_up = pz.golden_zone(window)
    assert is_up is True
    assert abs(top - 103.82) < 1e-9 and abs(bot - 103.50) < 1e-9
    # Down swing: high older than low -> retracement up from the low.
    window = [{"o": 110, "h": 110, "l": 109, "c": 109},
              {"o": 104, "h": 105, "l": 100, "c": 101},
              {"o": 101, "h": 104, "l": 101, "c": 103}]
    top, bot, is_up = pz.golden_zone(window)
    assert is_up is False
    assert abs(bot - 106.18) < 1e-9 and abs(top - 106.50) < 1e-9
    # Bear reject: high inside the zone, red close, upper wick > 35%.
    b = {"o": 106.30, "h": 106.48, "l": 106.10, "c": 106.15}
    ev = pz.evaluate_bar(b, None, None, None, None, None,
                         (top, bot, is_up), [])
    assert "golden_zone" in ev["short"]["families"]
    # Stubby wick: no reject.
    b2 = {"o": 106.40, "h": 106.48, "l": 106.10, "c": 106.35}
    ev = pz.evaluate_bar(b2, None, None, None, None, None,
                         (top, bot, is_up), [])
    assert "golden_zone" not in ev["short"]["families"]


def test_zone_touch_is_confluence_not_trigger():
    b = {"o": 100.0, "h": 104.0, "l": 99.0, "c": 101.0}
    zones = [{"top": 105.0, "bottom": 102.0, "bull": False},
             {"top": 98.0, "bottom": 95.0, "bull": True}]
    ev = pz.evaluate_bar(b, None, None, None, None, None, None, zones)
    assert ev["short"]["families"] == []          # zones never trigger
    assert "zone" in ev["short"]["components"]    # bear zone overhead
    assert "zone" not in ev["long"]["components"]  # bull zone untouched


# ------------------------------------------------------------ feed arms --

def _opened(feed, bars, rollover):
    """Feed bars plus the first bar of the NEXT bucket (which is
    what finalizes the trigger bucket), returning the record the
    trigger opened, or None."""
    rec = None
    for b in list(bars) + [rollover]:
        for kind, r in feed.process_bar(b):
            if kind == "opened":
                rec = r
    return rec


def benign(t, px=7320.0):
    return bar(t, px, px + 1.0, px - 2.0, px - 1.0)


def test_sweep_short_arm_c_trail_lock():
    feed = pz.Feed("MES.c.0")
    feed.armed_from = 0
    friday_seed(feed)
    rec = _opened(feed, sweep_short_bucket(SUN), benign(SUN + 900))
    assert rec is not None
    assert rec["direction"] == "short"
    assert "sweep" in rec["families"]
    assert rec["entry"] == 7320.0
    assert rec["stop_initial"] == 7331.5      # 7331 + 2 x tick fallback
    assert rec["arms"]["A"]["status"] == "excluded"   # VWAP above entry
    assert rec["arms"]["C2"]["status"] == "excluded"  # no ATR yet
    # Price falls 20 pts: excursion >= 0.5R arms the one trail step.
    feed.process_bar(bar(SUN + 960, 7320.0, 7321.0, 7300.0, 7305.0))
    arm_c = rec["arms"]["C"]
    assert arm_c["trailed"] is True
    # Next bar rallies into the trailed stop (7314.25): trail exit.
    events = feed.process_bar(bar(SUN + 1020, 7305.0, 7315.0, 7304.0,
                                  7310.0))
    assert arm_c["status"] == "closed"
    assert arm_c["exit_reason"] == "trail_stop"
    assert arm_c["exit"] == 7314.25
    assert arm_c["pnl"] == 51.50   # 5.75 pts x $5 x 2 - $6 fees
    assert rec["status"] == "closed"
    assert any(k == "closed" for k, _ in events)


def test_arm_c_initial_stop_before_trail():
    feed = pz.Feed("MES.c.0")
    feed.armed_from = 0
    friday_seed(feed)
    rec = _opened(feed, sweep_short_bucket(SUN), benign(SUN + 900))
    feed.process_bar(bar(SUN + 960, 7320.0, 7332.0, 7318.0, 7330.0))
    arm_c = rec["arms"]["C"]
    assert arm_c["exit_reason"] == "stop"
    assert arm_c["pnl"] == -121.00  # -11.5 pts x $5 x 2 - $6


def test_pdl_sweep_long_arm_a_target():
    feed = pz.Feed("MES.c.0")
    feed.armed_from = 0
    friday_seed(feed)
    for b in flat_bucket(SUN, px=7300.0):
        feed.process_bar(b)
    specs = [(7300.0, 7302.0, 7298.0, 7300.0, 100)] * 15
    specs[7] = (7295.0, 7296.0, 7270.0, 7290.0, 100)
    specs[14] = (7290.0, 7291.0, 7284.0, 7285.0, 100)
    rec = _opened(feed, minute_bars(SUN + 900, specs),
                  bar(SUN + 1800, 7285.0, 7286.0, 7284.0, 7285.0))
    assert rec is not None and rec["direction"] == "long"
    assert rec["entry"] == 7285.0
    arm_a = rec["arms"]["A"]
    assert arm_a["status"] == "open"
    assert arm_a["target"] > rec["entry"]     # VWAP magnet above
    feed.process_bar(bar(SUN + 1860, 7285.0, 7293.0, 7284.0, 7290.0))
    assert arm_a["exit_reason"] == "target"
    assert arm_a["exit"] == arm_a["target"]
    assert arm_a["pnl"] == round(
        (arm_a["target"] - 7285.0) * 5 * 2 - 6.0, 2)


def test_session_flatten_closes_all_arms():
    feed = pz.Feed("MES.c.0")
    feed.armed_from = 0
    friday_seed(feed)
    rec = _opened(feed, sweep_short_bucket(SUN),
                  bar(SUN + 900, 7320.0, 7322.0, 7318.0, 7319.0))
    assert rec is not None
    flat = pz.futures_session(SUN + 900, "MES.c.0")["flatten_at"]
    feed.process_bar(bar(flat + 60, 7319.0, 7320.0, 7318.0, 7319.5))
    arm_c = rec["arms"]["C"]
    assert arm_c["exit_reason"] == "session_flatten"
    assert arm_c["exit"] == 7319.0        # last close before flatten
    assert arm_c["data_gap"] is True      # hours of tape missing
    assert rec["status"] == "closed"


def test_one_position_suppression_and_warmup_gate():
    feed = pz.Feed("MES.c.0")
    feed.armed_from = 0
    friday_seed(feed)
    rec = _opened(feed, sweep_short_bucket(SUN), benign(SUN + 900))
    assert rec is not None
    # A second sweep bar while the trade-set is open: suppressed.
    specs = [(7320.0, 7326.0, 7318.0, 7322.0, 100)] * 15
    specs[3] = (7322.0, 7330.0, 7320.0, 7324.0, 100)
    specs[14] = (7324.0, 7325.0, 7319.0, 7321.0, 100)
    for b in minute_bars(SUN + 960, specs[1:]):
        feed.process_bar(b)
    feed.process_bar(bar(SUN + 1800, 7321.0, 7322.0, 7320.0, 7321.0))
    assert feed.counts["suppressed_open"] == 1
    assert feed.open_rec is rec
    # Warm-up: a feed armed after the trigger bar never books it.
    feed2 = pz.Feed("MES.c.0")
    feed2.armed_from = SUN + 900
    friday_seed(feed2)
    assert _opened(feed2, sweep_short_bucket(SUN),
                   benign(SUN + 900)) is None


def test_arm_c2_adaptive_trail():
    feed = pz.Feed("MES.c.0")
    feed.armed_from = 0
    friday_seed(feed)
    # 16 chop buckets seed the Wilder ATR (TR 4.0 each).
    for i in range(16):
        for b in flat_bucket(SUN + 900 * i, px=7300.0, rng=2.0):
            feed.process_bar(b)
    assert feed.atrw["value"] is not None
    rec = _opened(feed, sweep_short_bucket(SUN + 900 * 16),
                  benign(SUN + 900 * 17))
    assert rec is not None and rec["direction"] == "short"
    arm = rec["arms"]["C2"]
    assert arm["status"] == "open"
    assert arm["activation"] == pytest.approx(arm["atr_entry"])
    t0 = SUN + 900 * 17 + 60
    # Excursion 10 pts >= 1.0 x ATR: activation, ratchet arms.
    feed.process_bar(bar(t0, 7320.0, 7322.0, 7310.0, 7312.0))
    assert arm["activated"] is True
    # Pullback through the trailed stop (extreme + offset).
    feed.process_bar(bar(t0 + 60, 7312.0, 7314.5, 7311.0, 7313.0))
    assert arm["exit_reason"] == "trail_stop"
    assert arm["exit"] == pytest.approx(7310.0 + arm["offset"])


def test_feed_state_round_trip():
    # MES on purpose: on MNQ the same bucket also opens a V1
    # hypothesis record in its own slot (by design), and this test's
    # subject is the control record's state round-trip.
    feed = pz.Feed("MES.c.0")
    feed.armed_from = 0
    friday_seed(feed)
    rec = _opened(feed, sweep_short_bucket(SUN), benign(SUN + 900))
    state = feed.to_state()
    feed2 = pz.Feed.from_state(state, "MES.c.0")
    assert feed2.open_rec["id"] == rec["id"]
    assert feed2.open_rec["entry"] == rec["entry"]
    assert feed2.last_ts == feed.last_ts


# ------------------------------------------- V1 hypothesis module --

def test_session_window_kinds():
    w = pz.session_window(ts(2026, 12, 4, 18, 30))
    assert w[0] == "asia" and w[1] == ts(2026, 12, 4, 18, 0)
    assert w[2] == ts(2026, 12, 5, 1, 0)
    w = pz.session_window(ts(2026, 12, 5, 0, 30))
    assert w[0] == "asia" and w[1] == ts(2026, 12, 4, 18, 0)
    assert pz.session_window(ts(2026, 12, 4, 3, 0))[0] == "london"
    assert pz.session_window(ts(2026, 12, 4, 9, 0))[0] == "ny_am"
    assert pz.session_window(ts(2026, 12, 4, 13, 0))[0] == "ny_pm"
    assert pz.session_window(ts(2026, 12, 4, 11, 45)) is None
    assert pz.session_window(ts(2026, 12, 4, 16, 0)) is None


def test_evaluate_session_sweep_records_extreme_crossed():
    levels = {"ny_am": {"h": 99.0, "l": 90.0},
              "ny_pm": {"h": 97.0, "l": 92.0}}
    out = pz.evaluate_session_sweep(
        {"h": 100.0, "l": 96.0, "c": 95.0}, levels)
    assert out["short"] == (99.0, "ny_am")
    assert out["long"] is None
    out = pz.evaluate_session_sweep(
        {"h": 95.0, "l": 89.0, "c": 94.0}, levels)
    assert out["long"] == (90.0, "ny_am")
    # No close back inside -> no sweep.
    out = pz.evaluate_session_sweep(
        {"h": 100.0, "l": 96.0, "c": 99.5}, levels)
    assert out["short"] is None


def _all_events(feed, bars):
    events = []
    for b in bars:
        events.extend(feed.process_bar(b))
    return events


def _v1_tape(feed):
    """Friday: PDH/PDL seed bar + an ny_pm window topping at 7322,
    completed by the 15:00 bar. Sunday: flat tape, then the 18:45
    bucket sweeps 7322 (high 7331) and closes back inside."""
    bars = [bar(FRI, 7350.0, 7420.50, 7278.25, 7350.0)]
    t = FRI + 150 * 60                       # Friday 12:30 CT
    while t < FRI + 300 * 60:                # Friday 15:00 CT
        bars.append(bar(t, 7310.0, 7322.0, 7300.0, 7310.0))
        t += 60
    bars.append(bar(FRI + 300 * 60, 7310.0, 7311.0, 7309.0, 7310.0))
    t = SUN                                  # Sunday 17:00 CT
    while t < SUN + 105 * 60:                # Sunday 18:45 CT
        bars.append(bar(t, 7310.0, 7310.0, 7310.0, 7310.0))
        t += 60
    t = SUN + 105 * 60
    while t < SUN + 120 * 60:                # Sunday 19:00 CT
        bars.append(bar(t, 7320.0, 7331.0, 7318.0, 7320.75))
        t += 60
    bars.append(bar(SUN + 120 * 60, 7320.0, 7321.0, 7319.0, 7320.0))
    return _all_events(feed, bars)


def test_v1_mnq_session_sweep_opens_tagged():
    feed = pz.Feed("MNQ.c.0")
    feed.armed_from = SUN - 3600
    events = _v1_tape(feed)
    v1 = [r for k, r in events
          if k == "opened" and r["entry_module"] == "hypothesis_v1"]
    assert len(v1) == 1
    rec = v1[0]
    assert rec["direction"] == "short"
    assert rec["families"] == ["session_sweep"]
    assert rec["swept_level"] == 7322.0
    assert rec["swept_kind"] == "ny_pm"
    assert rec["entry"] == 7320.75
    assert rec["id"].endswith("-v1")
    assert feed.counts["v1_opened"] == 1
    assert feed.v1_open_rec is rec


def test_v1_levels_survive_state_roundtrip():
    feed = pz.Feed("MNQ.c.0")
    feed.armed_from = SUN - 3600
    friday = [bar(FRI, 7350.0, 7420.50, 7278.25, 7350.0)]
    t = FRI + 150 * 60
    while t < FRI + 300 * 60:
        friday.append(bar(t, 7310.0, 7322.0, 7300.0, 7310.0))
        t += 60
    friday.append(bar(FRI + 300 * 60, 7310.0, 7311.0, 7309.0, 7310.0))
    _all_events(feed, friday)
    feed2 = pz.Feed.from_state(feed.to_state(), "MNQ.c.0")
    assert feed2.sess_levels["ny_pm"]["h"] == 7322.0
    assert feed2.sess_levels["ny_am"]["h"] == 7420.50
    sunday = []
    t = SUN
    while t < SUN + 105 * 60:
        sunday.append(bar(t, 7310.0, 7310.0, 7310.0, 7310.0))
        t += 60
    t = SUN + 105 * 60
    while t < SUN + 120 * 60:
        sunday.append(bar(t, 7320.0, 7331.0, 7318.0, 7320.75))
        t += 60
    sunday.append(bar(SUN + 120 * 60, 7320.0, 7321.0, 7319.0, 7320.0))
    events = _all_events(feed2, sunday)
    assert any(k == "opened"
               and r["entry_module"] == "hypothesis_v1"
               for k, r in events)


def test_v1_never_fires_on_mes():
    feed = pz.Feed("MES.c.0")
    feed.armed_from = SUN - 3600
    events = _v1_tape(feed)
    assert not any(r.get("entry_module") == "hypothesis_v1"
                   for _, r in events)
    assert feed.v1_open_rec is None
    assert feed.counts["v1_opened"] == 0


def test_v1_card_is_tagged():
    payload = {"phase": "entry", "entry_module": "hypothesis_v1",
               "swept_kind": "ny_pm", "swept_level": 7322.0,
               "direction": "short", "root": "MNQ",
               "families": ["session_sweep"], "confluence": 1,
               "entry": 7320.75, "stop": 7333.50, "target_a": None,
               "entry_time": SUN + 120 * 60}
    card = pz.format_card(payload)
    assert "HYPOTHESIS V1" in card["content"]
    assert "7322.00" in card["content"]
    assert "TRACKING" in card["content"]


# ------------------------------------------------------------ scan level --

@pytest.fixture
def db(tmp_path):
    s = Store("sqlite:///" + str(tmp_path / "pz.db"))
    s.initialize()
    yield s
    s.engine.dispose()


@pytest.fixture
def cfg():
    c = Config(local=True, risk=100)
    c.predictive_zones = True
    c.ict_push_enabled = False
    return c


def _seed_window(db, bars):
    rows = [[b["ts"], b["o"], b["h"], b["l"], b["c"], b["v"]]
            for b in bars]
    with db.tx() as c:
        db.put(c, "bar_window:MES.c.0", rows)


def test_scan_arms_then_opens(db, cfg):
    # First pass before any bars: the book arms (forward-only stamp).
    with db.tx() as c:
        out = pz.scan(db, c, cfg, now=SUN - 3600)
    assert out["ran"] is True
    # Bars arrive; a later pass books the sweep short.
    bars = [bar(FRI, 7300.0, PDH, PDL, 7300.0, 500)]
    bars += sweep_short_bucket(SUN)
    bars.append(bar(SUN + 900, 7320.0, 7321.0, 7318.0, 7319.0))
    _seed_window(db, bars)
    with db.tx() as c:
        out = pz.scan(db, c, cfg, now=SUN + 960)
    assert out["opened"] == 1
    with db.tx() as c:
        row = db.get(c, pz.STATUS_KEY, {})
        records = db.prefix(c, pz.PREFIX)
    assert row["enabled"] is True
    assert row["first_armed_date"] is not None
    assert len(records) == 1
    rec = next(iter(records.values()))
    assert rec["direction"] == "short"
    assert rec["discord"]["status"] == "not_posted"  # push disabled
    # Status-row readout: fresh row claims enabled, stale does not.
    assert pz.enabled_from_status_row(row, SUN + 960) is True
    assert pz.enabled_from_status_row(row, SUN + 960 + 10_000) is False


def test_scan_disabled_flag(db):
    c0 = Config(local=True, risk=100)
    c0.predictive_zones = False
    with db.tx() as c:
        assert pz.scan(db, c, c0, now=SUN)["ran"] is False


def test_format_card_tracking():
    payload = {"type": "predictive_zones", "phase": "entry",
               "root": "MES", "direction": "short",
               "families": ["sweep", "vwap_wall"], "confluence": 2,
               "entry": 7320.0, "stop": 7331.5, "target_a": None,
               "entry_time": SUN + 900, "at": SUN + 900}
    msg = pz.format_card(payload)
    assert "TRACKING" in msg["content"]
    assert "confluence 2" in msg["content"]


# ------------------------------------------------------- tonight fixture --

FIXTURE = ("/home/hatch/workspace/goals/market-compass-"
           "trading-improvements/hidden_files/"
           "sunday-rejection-variant-2026-12-06/engine_bars_MES.csv")

# Josh's Tradovate fills, 2026-12-06 evening CT (orders export):
# (minute, side price) pairs that must sit inside the tape's bars.
FILLS = [(ts(2026, 12, 6, 19, 1), 7289.75),   # T1 buy
         (ts(2026, 12, 6, 19, 1), 7283.75),   # T1 stop sell (19:01:46)
         (ts(2026, 12, 6, 19, 11), 7272.00),  # T2 sell
         (ts(2026, 12, 6, 19, 13), 7268.00),  # T2 cover (trailed stop)
         (ts(2026, 12, 6, 19, 29), 7281.75),  # T3 buy
         (ts(2026, 12, 6, 19, 35), 7289.25)]  # T3 exit (trailed stop)


@pytest.mark.skipif(not os.path.exists(FIXTURE),
                    reason="tonight's bar workpaper not on this machine")
def test_tonight_fixture():
    rows = []
    with open(FIXTURE) as f:
        for r in csv.DictReader(f):
            rows.append(bar(float(r["ts"]), float(r["open"]),
                            float(r["high"]), float(r["low"]),
                            float(r["close"]), float(r["volume"])))
    rows.sort(key=lambda b: b["ts"])
    by_ts = {b["ts"]: b for b in rows}
    # His fills sit inside the tape's minute bars.
    for t, px in FILLS:
        b = by_ts[t]
        assert b["l"] <= px <= b["h"]
    feed = pz.Feed("MES.c.0")
    feed.armed_from = 0
    # Friday's full-day extremes (the study's PDH 7420.50 / PDL
    # 7278.25): tonight's 7331 top never sweeps the PDH.
    feed.process_bar(bar(FRI, 7350.0, 7420.50, PDL, 7350.0, 500))
    opened = []
    top_1745 = None
    for b in rows:
        for kind, r in feed.process_bar(b):
            if kind == "opened":
                opened.append(r)
        if feed.bars15 and feed.bars15[-1]["ts"] == SUN + 2700:
            top_1745 = feed.bars15[-1]["h"]
    # The 17:45-18:00 bar carries the 7331.00 top.
    assert top_1745 == 7331.00
    # The port's two trades tonight (Part 2 parity): the opening
    # VWAP-bounce long and the 19:30-entry PDL-sweep long — the
    # latter one minute / one point from Josh's own T3 buy.
    assert len(opened) == 2
    first, second = opened
    assert first["direction"] == "long"
    assert first["families"] == ["vwap_wall"]
    assert first["entry"] == 7312.25
    assert first["entry_time"] == SUN + 900
    assert first["arms"]["C"]["exit_reason"] == "trail_stop"
    assert first["arms"]["C"]["pnl"] > 0
    assert second["direction"] == "long"
    assert "sweep" in second["families"]
    assert second["entry"] == 7280.75
    assert second["entry_time"] == ts(2026, 12, 6, 19, 30)
