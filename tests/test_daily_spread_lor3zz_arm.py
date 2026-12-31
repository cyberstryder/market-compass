"""Daily Spread LoR3zz-SPEC SHADOW ARM (registration frozen
2026-12-30).

His spec as pasted 2026-12-30, coded: freeze at the first
tmgex:SPY snapshot at/after 08:45 CT; expected move from the ATM
straddle mid (the tmgex row carries no expected-move field);
width = the listed grid width closest to 50% of the expected
move; above the flip the vertical points toward the dominant
magnet (max-gamma pin), below it the magnet and gamma votes must
agree or the day is a recorded disagreement; gates 2+4 = a
completed 5-minute magnet-momentum close through the magnet or a
rejection/bounce bar off the flip/dominant wall; gate 3 waived
by construction (declared); gate 5 = entries only 08:45-13:30
CT; the parent's exit set on the arm's own width. And the hard
contract: the parent book's records, ledger, status, last-day
line and posts are byte-identical with the arm running.
"""
import copy
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from compass.store import Store
from compass.config import Config
from compass import daily_spread as ds
from compass import daily_spread_lor3zz_arm as lz

CT = ZoneInfo("America/Chicago")
MON = (2026, 12, 14)
EXPIRY = "2026-12-14"


def T(date, hh, mm, ss=0):
    return datetime(date[0], date[1], date[2], hh, mm, ss,
                    tzinfo=CT).timestamp()


OPEN = T(MON, 8, 30)
FREEZE = T(MON, 8, 45)
SEL = T(MON, 9, 35)


def occ(strike, side, expiry=EXPIRY):
    ymd = expiry.replace("-", "")[2:]
    return "SPY%s%s%s" % (ymd, "C" if side == "call" else "P",
                          format(int(strike * 1000), "08d"))


@pytest.fixture
def db(tmp_path):
    s = Store("sqlite:///" + str(tmp_path / "lor3zz.db"))
    s.initialize()
    yield s
    s.engine.dispose()


@pytest.fixture
def cfg():
    c = Config(local=True, risk=100)
    c.daily_spread = True
    c.daily_spread_webhook = \
        "https://discord.com/api/webhooks/123456/abcdef"
    return c


def scan_ds(db, cfg, now):
    with db.tx() as c:
        return ds.scan(db, c, cfg, now)


def scan_arm(db, cfg, now):
    with db.tx() as c:
        return lz.scan(db, c, cfg, now)


def get(db, key, default=None):
    with db.tx() as c:
        return db.get(c, key, default)


def seed_gex(db, now, spot, flip, magnet=None, walls=None,
             total=3.0e9):
    with db.tx() as c:
        db.put(c, "tmgex:SPY", {
            "spot": spot, "flip_src": flip, "total_gex": total,
            "bias": "long_gamma" if total >= 0 else "short_gamma",
            "max_gamma_strike": magnet, "walls": walls or [],
            "vendor_regime": "Positive Gamma",
            "received": now, "source_ts": now})


def seed_chain(db, lo=700, hi=770):
    contracts = []
    for strike in range(lo, hi + 1):
        for side in ("put", "call"):
            contracts.append({"symbol": occ(strike, side),
                              "expiry": EXPIRY,
                              "strike": float(strike), "type": side})
    with db.tx() as c:
        db.put(c, "chain:SPY", {"contracts": contracts})


def seed_quote(db, symbol, bid, ask, ts):
    with db.tx() as c:
        db.put(c, "quote:" + symbol, {"bid": bid, "ask": ask,
                                      "ts": ts})


def seed_straddle(db, strike, now, call_mid=3.0, put_mid=2.8):
    seed_quote(db, occ(strike, "call"), call_mid - 0.1,
               call_mid + 0.1, now)
    seed_quote(db, occ(strike, "put"), put_mid - 0.1,
               put_mid + 0.1, now)


def seed_bars(db, segments):
    """Flat 1-minute bars from the 08:30 CT open. segments: list of
    (start_min, end_min, close) offsets from the open."""
    per = {}
    for a, b, cl in segments:
        for m in range(a, b):
            per[m] = cl
    rows = [[OPEN + m * 60, cl, cl + 0.2, cl - 0.2, cl, 1000]
            for m, cl in sorted(per.items())]
    with db.tx() as c:
        db.put(c, "bar_window:SPY", rows)


def seed_bars_ohlc(db, minutes):
    """Explicit 1-minute bars: {minute_offset: (o, h, l, c)}."""
    rows = [[OPEN + m * 60, o, h, l, cl, 1000]
            for m, (o, h, l, cl) in sorted(minutes.items())]
    with db.tx() as c:
        db.put(c, "bar_window:SPY", rows)


def arm_rec(db, date=EXPIRY):
    return get(db, "daily_spread:lor3zz_arm:day:" + date)


def arm_ledger(db):
    return get(db, "daily_spread:lor3zz_arm:ledger")


def parent_snapshot(db):
    from sqlalchemy import select
    from compass.store import daily_spread_push_outbox as outbox
    with db.tx() as c:
        rows = [dict(r) for r in c.execute(
            select(outbox)).mappings()]
    return {"day": copy.deepcopy(get(db, "daily_spread:day:" + EXPIRY)),
            "ledger": copy.deepcopy(get(db, "daily_spread:ledger")),
            "status": copy.deepcopy(get(db, "daily_spread:status")),
            "last_day": copy.deepcopy(get(db, "daily_spread:last_day")),
            "scanned": get(db, "daily_spread:scanned_at"),
            "outbox": rows}


def above_pin_morning(db, cfg):
    """Above-flip pin morning (the live 2026-12-30 shape): spot
    735 above flip 730, magnet 740, EM 5.8 -> width target 2.9 ->
    3-wide call 735/738, TP $2.25, trigger = close through 740."""
    seed_gex(db, FREEZE, spot=735.0, flip=730.0, magnet=740.0,
             walls=[{"px": 738.0, "net_gex": 5.0e8, "type": "call_wall"},
                    {"px": 728.0, "net_gex": -3.0e8, "type": "put_wall"}],
             total=4.8e9)
    seed_chain(db)
    seed_straddle(db, 735, FREEZE)
    seed_bars(db, [(0, 35, 735.0), (35, 40, 741.0),
                   (40, 400, 741.0)])
    scan_arm(db, cfg, FREEZE)


# ------------------------------------------------------------- flag --

def test_flag_default_off(db):
    c = Config(local=True, risk=100)
    assert c.daily_spread is False
    with db.tx() as conn:
        assert lz.scan(db, conn, c, FREEZE) == \
            {"ran": False, "reason": "disabled"}
    assert arm_rec(db) is None


# ------------------------------------------------------- plan limb --

def test_plan_side_above_flip_points_at_magnet():
    assert lz.plan_side(735.0, 730.0, 740.0, "long_gamma") == \
        ("call", "above_pin", None)
    assert lz.plan_side(735.0, 730.0, 728.0, "long_gamma") == \
        ("put", "above_pin", None)
    # Spot already AT the pin: nothing to point at.
    assert lz.plan_side(735.0, 730.0, 735.0, "long_gamma") == \
        (None, "above_pin", "at_pin")


def test_plan_side_at_flip_and_missing_inputs():
    assert lz.plan_side(730.0, 730.0, 740.0, "long_gamma")[2] == \
        "at_flip"
    assert lz.plan_side(735.0, 730.0, None, "long_gamma")[2] == \
        "no_magnet"
    assert lz.plan_side(None, 730.0, 740.0, "long_gamma")[2] == \
        "bad_levels"


def test_plan_side_below_flip_needs_agreement():
    # Short gamma below the flip votes AWAY (down); magnet below
    # agrees -> puts. Magnet above disagrees -> no trade.
    assert lz.plan_side(725.0, 730.0, 718.0, "short_gamma") == \
        ("put", "below_trend", None)
    assert lz.plan_side(725.0, 730.0, 740.0, "short_gamma") == \
        (None, "below_trend", "disagreement")
    # Long gamma below the flip votes back TOWARD it (up); magnet
    # above agrees -> calls. Magnet below disagrees.
    assert lz.plan_side(725.0, 730.0, 740.0, "long_gamma") == \
        ("call", "below_trend", None)
    assert lz.plan_side(725.0, 730.0, 718.0, "long_gamma") == \
        (None, "below_trend", "disagreement")
    # No gamma read: no flow proxy, no trade.
    assert lz.plan_side(725.0, 730.0, 718.0, None) == \
        (None, "below_trend", "no_flow_proxy")


def test_dominant_wall_picks_largest_gex_then_nearest():
    walls = [{"px": 738.0, "net_gex": 5.0e8},
             {"px": 728.0, "net_gex": -3.0e8},
             {"px": 745.0, "net_gex": -5.0e8}]
    # |net_gex| tie between 738 and 745: nearest spot wins.
    assert lz.dominant_wall(walls, 735.0)["price"] == 738.0
    assert lz.dominant_wall([], 735.0) is None
    assert lz.dominant_wall(None, 735.0) is None


# --------------------------------------------------------- width rule --

def test_width_rule_half_expected_move():
    grid = [float(s) for s in range(700, 771)]
    # EM 5.8 -> target 2.9 -> 3-wide.
    assert lz.width_for_em(grid, "call", 735.0, 5.8) == (3.0, 738.0)
    assert lz.width_for_em(grid, "put", 735.0, 5.8) == (3.0, 732.0)
    # EM 3.4 -> target 1.7 -> 2-wide.
    assert lz.width_for_em(grid, "call", 735.0, 3.4) == (2.0, 737.0)


def test_width_rule_tie_goes_smaller():
    grid = [float(s) for s in range(700, 771)]
    # EM 5.0 -> target exactly 2.5: 2 and 3 tie, smaller wins.
    assert lz.width_for_em(grid, "call", 735.0, 5.0) == (2.0, 737.0)


def test_width_rule_no_second_strike():
    assert lz.width_for_em([735.0], "call", 735.0, 5.0) == \
        (None, None)
    assert lz.width_for_em([float(s) for s in range(700, 771)],
                           "call", 735.0, None) == (None, None)


def test_structure_lines_from_live_numbers():
    s = lz.structure_lines("call", 735.0, 738.0, 3.0, 1.2)
    assert s == {"breakeven": 736.2, "max_gain": 1.8,
                 "max_risk": 1.2, "rr": 1.5}
    s = lz.structure_lines("put", 725.0, 722.0, 3.0, 1.3)
    assert s["breakeven"] == 723.7
    assert lz.structure_lines("call", 735.0, 738.0, 3.0,
                              None)["rr"] is None


# ------------------------------------------------------------ gates --

def _bar(end_min, o, h, l, c):
    end = OPEN + end_min * 60
    return {"start": end - 300, "end": end, "o": o, "h": h, "l": l,
            "c": c}


def test_gate2_magnet_momentum():
    bars = [_bar(20, 735, 736, 734, 735.5),
            _bar(25, 736, 742, 735, 741.0)]
    bar, branch = lz.find_trigger(bars, "call", 740.0, 730.0, 738.0,
                                  OPEN, OPEN + 5 * 3600)
    assert branch == "magnet_momentum" and bar["c"] == 741.0
    bars = [_bar(20, 725, 726, 724, 724.0),
            _bar(25, 724, 725, 716, 717.0)]
    bar, branch = lz.find_trigger(bars, "put", 718.0, 730.0, 722.0,
                                  OPEN, OPEN + 5 * 3600)
    assert branch == "magnet_momentum" and bar["c"] == 717.0


def test_gate2_rejection_bounce():
    # Call: a bar dips to the flip and closes back above it, never
    # reaching the magnet -> bounce branch.
    bars = [_bar(20, 734, 735, 729.5, 733.0)]
    bar, branch = lz.find_trigger(bars, "call", 740.0, 730.0, 738.0,
                                  OPEN, OPEN + 5 * 3600)
    assert branch == "rejection_bounce"
    # Put: a bar spikes to the dominant wall and closes back below
    # it, never reaching the magnet -> rejection branch.
    bars = [_bar(20, 724, 722.5, 720, 721.0)]
    bar, branch = lz.find_trigger(bars, "put", 718.0, 730.0, 722.0,
                                  OPEN, OPEN + 5 * 3600)
    assert branch == "rejection_bounce"


def test_gate2_proximity_alone_never_counts():
    # Approaches the magnet and hovers just above the wall but
    # closes through / touches neither (both bars' ranges stay
    # clear of 738 and 730, no close through 740): no setup.
    bars = [_bar(20, 739, 739.5, 738.5, 739.0),
            _bar(25, 739, 739.8, 738.6, 739.2)]
    assert lz.find_trigger(bars, "call", 740.0, 730.0, 738.0,
                           OPEN, OPEN + 5 * 3600) == (None, None)


def test_gate5_window_bounds_the_trigger_bar():
    late = _bar(305, 736, 742, 735, 741.0)   # ends 13:35 CT
    assert lz.find_trigger([late], "call", 740.0, 730.0, 738.0,
                           OPEN, lz._window_end(EXPIRY)) == \
        (None, None)
    in_time = _bar(300, 736, 742, 735, 741.0)  # ends 13:30 CT
    bar, branch = lz.find_trigger([in_time], "call", 740.0, 730.0,
                                  738.0, OPEN, lz._window_end(EXPIRY))
    assert branch == "magnet_momentum"
    # Bars ending at/before the freeze are not triggers.
    early = _bar(15, 736, 742, 735, 741.0)     # ends 08:45 CT
    assert lz.find_trigger([early], "call", 740.0, 730.0, 738.0,
                           FREEZE, lz._window_end(EXPIRY)) == \
        (None, None)


# ------------------------------------------------------------ freeze --

def test_freeze_builds_plan_and_declares_gates(db, cfg):
    above_pin_morning(db, cfg)
    rec = arm_rec(db)
    assert rec["status"] == "pending_trigger"
    assert rec["side"] == "call" and rec["regime"] == "above_pin"
    assert rec["flip"] == 730.0 and rec["magnet"] == 740.0
    assert rec["wall"]["price"] == 738.0
    assert rec["expected_move"] == pytest.approx(5.8)
    assert rec["atm_strike"] == 735.0
    assert rec["long_strike"] == 735 and rec["short_strike"] == 738
    assert rec["width"] == 3.0 and rec["tp_value"] == 2.25
    assert rec["trigger"] == 740.0
    gates = rec["gates"]
    assert gates["gate1_regime_aligned"] is True
    assert gates["gate3_chart_confirmed"] == "waived_by_construction"
    assert gates["gate2_setup"] == "pending"
    assert gates["gate5_window"] == "pending"


def test_freeze_disagreement_day_is_recorded(db, cfg):
    # Below the flip, short gamma votes down, magnet sits ABOVE
    # spot: the spec's disagreement case -> no trade, recorded.
    seed_gex(db, FREEZE, spot=725.0, flip=730.0, magnet=740.0,
             total=-9.0e8)
    seed_chain(db)
    seed_straddle(db, 725, FREEZE, call_mid=2.6, put_mid=2.6)
    scan_arm(db, cfg, FREEZE)
    rec = arm_rec(db)
    assert rec["status"] == "no_trade"
    assert rec["reason"] == "disagreement"
    assert rec["regime"] == "below_trend"
    assert rec["gates"]["gate1_regime_aligned"] is False
    assert arm_ledger(db) is None


def test_freeze_waits_for_straddle_then_lands(db, cfg):
    seed_gex(db, FREEZE, spot=735.0, flip=730.0, magnet=740.0,
             total=4.8e9)
    seed_chain(db)
    out = scan_arm(db, cfg, FREEZE)
    assert "freeze_waiting_data" in out["actions"]
    assert arm_rec(db) is None
    seed_straddle(db, 735, FREEZE + 300)
    seed_gex(db, FREEZE + 300, spot=735.0, flip=730.0, magnet=740.0,
             total=4.8e9)
    scan_arm(db, cfg, FREEZE + 300)
    assert arm_rec(db)["status"] == "pending_trigger"


def test_freeze_window_missed(db, cfg):
    out = scan_arm(db, cfg, T(MON, 9, 35))
    rec = arm_rec(db)
    assert rec["status"] == "no_trade"
    assert rec["reason"] == "freeze_window_missed"
    assert "freeze_window_missed" in out["actions"]


def test_freeze_stale_gex_waits(db, cfg):
    seed_gex(db, FREEZE - 2000, spot=735.0, flip=730.0, magnet=740.0)
    seed_chain(db)
    seed_straddle(db, 735, FREEZE)
    out = scan_arm(db, cfg, FREEZE)
    assert "freeze_waiting_data" in out["actions"]
    assert arm_rec(db) is None


# ---------------------------------------------------------- lifecycle --

def test_momentum_fill_tp_lifecycle_and_parent_pin(db, cfg):
    above_pin_morning(db, cfg)
    # The parent's own morning beside it, snapshotted.
    seed_gex(db, SEL, spot=735.0, flip=730.0, magnet=740.0,
             total=4.8e9)
    scan_ds(db, cfg, SEL)
    assert get(db, "daily_spread:day:" + EXPIRY)["side"] == "call"
    before = parent_snapshot(db)
    # The arm's trigger bucket (09:05-09:10) closed 741 > magnet.
    now = T(MON, 9, 10, 30)
    seed_quote(db, occ(735, "call"), 3.4, 3.6, now)
    seed_quote(db, occ(738, "call"), 1.6, 1.8, now)
    scan_arm(db, cfg, now)
    rec = arm_rec(db)
    assert rec["status"] == "open"
    assert rec["trigger_branch"] == "magnet_momentum"
    assert rec["gates"]["gate2_setup"] == "magnet_momentum"
    assert rec["gates"]["gate4_trigger"] is True
    assert rec["gates"]["gate5_window"] is True
    assert rec["entry"]["debit"] == pytest.approx(1.8)
    assert rec["entry"]["debit_ask_crossed"] == pytest.approx(2.0)
    assert rec["structure"]["breakeven"] == pytest.approx(736.8)
    assert rec["structure"]["rr"] == pytest.approx(0.667)
    # TP: liquidation 5.4 - 2.6 = 2.8 >= 2.25.
    now = T(MON, 11, 0)
    seed_quote(db, occ(735, "call"), 5.4, 5.6, now)
    seed_quote(db, occ(738, "call"), 2.4, 2.6, now)
    scan_arm(db, cfg, now)
    rec = arm_rec(db)
    assert rec["status"] == "closed"
    assert rec["exit"]["reason"] == "tp"
    assert rec["exit"]["pnl"] == pytest.approx(200.0)
    led = arm_ledger(db)
    assert led["trades"] == 1 and led["wins"] == 1
    assert led["history"][0]["width"] == 3.0
    assert led["history"][0]["pnl_pct_width"] == pytest.approx(33.33)
    # The parent book is untouched, byte for byte.
    assert parent_snapshot(db) == before


def test_bounce_fill_then_frozen_flip_invalidation(db, cfg):
    # Below-flip agreement morning: spot 725 < flip 730, magnet
    # 718 below, short gamma -> puts. EM 5.2 -> width 3 (725/722).
    seed_gex(db, FREEZE, spot=725.0, flip=730.0, magnet=718.0,
             walls=[{"px": 722.0, "net_gex": -6.0e8,
                     "type": "put_wall"}], total=-9.0e8)
    seed_chain(db)
    seed_straddle(db, 725, FREEZE, call_mid=2.6, put_mid=2.6)
    minutes = {}
    for m in range(0, 20):
        minutes[m] = (725.0, 725.2, 724.8, 725.0)
    for m in range(20, 25):     # rejection bar: spikes to the flip
        minutes[m] = (727.0, 731.0, 724.0, 727.0)
    for m in range(25, 30):     # invalidation bar: closes > flip
        minutes[m] = (732.0, 732.2, 731.8, 732.0)
    for m in range(30, 200):
        minutes[m] = (732.0, 732.2, 731.8, 732.0)
    seed_bars_ohlc(db, minutes)
    scan_arm(db, cfg, FREEZE)
    rec = arm_rec(db)
    assert rec["side"] == "put" and rec["width"] == 3.0
    assert rec["long_strike"] == 725 and rec["short_strike"] == 722
    now = T(MON, 8, 55, 30)
    seed_quote(db, occ(725, "put"), 3.0, 3.2, now)
    seed_quote(db, occ(722, "put"), 1.7, 1.9, now)
    scan_arm(db, cfg, now)
    rec = arm_rec(db)
    assert rec["status"] == "open"
    assert rec["trigger_branch"] == "rejection_bounce"
    assert rec["entry"]["debit"] == pytest.approx(1.3)
    now = T(MON, 9, 0, 30)
    seed_quote(db, occ(725, "put"), 2.0, 2.2, now)
    seed_quote(db, occ(722, "put"), 1.4, 1.6, now)
    scan_arm(db, cfg, now)
    rec = arm_rec(db)
    assert rec["status"] == "closed"
    assert rec["exit"]["reason"] == "invalidation"
    assert rec["exit"]["pnl"] == pytest.approx(-180.0)


def test_trigger_after_window_never_books(db, cfg):
    seed_gex(db, FREEZE, spot=735.0, flip=730.0, magnet=740.0,
             total=4.8e9)
    seed_chain(db)
    seed_straddle(db, 735, FREEZE)
    # Flat until the 13:30-13:35 bucket, which closes through the
    # magnet — five minutes too late for gate 5.
    seed_bars(db, [(0, 300, 735.0), (300, 305, 741.0),
                   (305, 400, 741.0)])
    scan_arm(db, cfg, FREEZE)
    out = scan_arm(db, cfg, T(MON, 13, 29))
    assert arm_rec(db)["status"] == "pending_trigger"
    scan_arm(db, cfg, T(MON, 13, 35, 30))
    rec = arm_rec(db)
    assert rec["status"] == "expired_no_trigger"
    assert "entry" not in rec
    assert arm_ledger(db) is None


def test_trigger_unpriced_by_window_end_is_data_gap(db, cfg):
    above_pin_morning(db, cfg)
    # Trigger printed at 09:10 but the spread never prices.
    scan_arm(db, cfg, T(MON, 9, 10, 30))
    rec = arm_rec(db)
    assert rec.get("trigger_bar_end") is not None
    scan_arm(db, cfg, T(MON, 13, 30))
    rec = arm_rec(db)
    assert rec["status"] == "data_gap"
    assert "entry" not in rec


# ------------------------------------------------------------- export --

def test_export_arm_paging(db):
    for i, date in enumerate(["2026-12-28", "2026-12-29",
                              "2026-12-30"]):
        rec = {"date": date, "version": lz.VERSION, "arm": "LOR3ZZ",
               "status": "no_trade", "reason": "disagreement",
               "side": None, "spot": 725.0 + i, "flip": 730.0}
        with db.tx() as c:
            db.put(c, "daily_spread:lor3zz_arm:day:" + date, rec)
    with db.tx() as c:
        page1 = lz.export_arm(db, c, limit=2)
        page2 = lz.export_arm(db, c, after_date=page1[-1]["date"],
                              limit=2)
        window = lz.export_arm(db, c, since="2026-12-29",
                               until="2026-12-29")
    assert [r["date"] for r in page1] == ["2026-12-28", "2026-12-29"]
    assert [r["date"] for r in page2] == ["2026-12-30"]
    assert [r["date"] for r in window] == ["2026-12-29"]


def test_head_to_head_pairs_same_dates(db):
    with db.tx() as c:
        db.put(c, ds.LEDGER_KEY, {
            "trades": 1, "wins": 1, "losses": 0, "net": 200.0,
            "gross_profit": 200.0, "gross_loss": 0.0,
            "net_ask_crossed": 180.0,
            "history": [{"date": EXPIRY, "pnl": 200.0,
                         "reason": "tp"}],
            "first_trade_date": EXPIRY})
        db.put(c, "daily_spread:lor3zz_arm:ledger", {
            "trades": 2, "wins": 0, "losses": 2, "net": -240.0,
            "gross_profit": 0.0, "gross_loss": -240.0,
            "net_ask_crossed": -250.0,
            "history": [
                {"date": EXPIRY, "pnl": -180.0, "reason": "stop",
                 "width": 3.0, "pnl_pct_width": -30.0},
                {"date": "2026-12-15", "pnl": -60.0, "reason": "stop",
                 "width": 2.0, "pnl_pct_width": -15.0}],
            "first_trade_date": EXPIRY})
    with db.tx() as c:
        h = lz.head_to_head(db, c)
    assert h["matched_days"] == 1
    assert h["arm_only_days"] == 1 and h["parent_only_days"] == 0
    day = h["days"][0]
    assert day["arm_pnl"] == -180.0 and day["parent_pnl"] == 200.0
    assert day["arm_pct_width"] == -30.0
    assert day["parent_pct_width"] == pytest.approx(33.33)
    assert h["arm_net_matched"] == -180.0


def test_export_endpoint_serves_lor3zz_arm(tmp_path, monkeypatch):
    """The daily-spread export carries the arm in 'lor3zz_arm'
    beside the day rows — parent rows/ledger unchanged."""
    from fastapi.testclient import TestClient
    from compass.app import create_app

    cron = "test-cron-token-" + "x" * 40
    monkeypatch.setenv("COMPASS_PASSWORD", "test-password-12345678")
    monkeypatch.setenv("COMPASS_LOCAL", "true")
    monkeypatch.setenv("COMPASS_CRON_TOKEN", cron)
    cfg = Config()
    cfg.cron_token = cron
    cfg.db = "sqlite:///" + str(tmp_path / "lor3zz_export.db")
    cfg.password = "test-password-12345678"
    cfg.local = True
    cfg.role = "web"
    db2 = Store(cfg.db)
    db2.initialize()
    day = {"date": EXPIRY, "version": ds.VERSION,
           "selected_at": SEL, "status": "no_trade",
           "reason": "dead_zone", "side": None, "expiry": EXPIRY,
           "spot": 710.5, "flip": 710.98}
    lzrow = {"date": EXPIRY, "version": lz.VERSION, "arm": "LOR3ZZ",
             "status": "no_trade", "reason": "disagreement",
             "side": None, "spot": 725.0, "flip": 730.0}
    with db2.tx() as c:
        db2.put(c, ds.DAY_PREFIX + EXPIRY, day)
        db2.put(c, "daily_spread:lor3zz_arm:day:" + EXPIRY, lzrow)
    app = create_app(cfg)
    client = TestClient(app, raise_server_exceptions=False)
    with client:
        r = client.get("/api/admin/daily-spread-export",
                       headers={"Authorization": "Bearer " + cron})
        assert r.status_code == 200
        body = r.json()
    assert [row["date"] for row in body["rows"]] == [EXPIRY]
    assert body["lor3zz_arm"]["count"] == 1
    assert body["lor3zz_arm"]["rows"][0]["reason"] == "disagreement"
    assert body["lor3zz_arm"]["head_to_head"]["matched_days"] == 0
    db2.engine.dispose()
