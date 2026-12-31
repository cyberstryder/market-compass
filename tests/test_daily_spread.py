"""Daily Spread paper book (registration frozen 2026-12-13).

Selection (TM GEX vs frozen flip, dead zone, strike rule), the
5-min-close trigger, liquidation-value exits, P&L accounting and
the Spy-plays outbox/drainer. All fills are paper against seeded
quotes — the book's ruler is live bid/ask, never approximated.
"""
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from compass.store import Store, daily_spread_push_outbox
from compass.config import Config
from compass import daily_spread as ds

CT = ZoneInfo("America/Chicago")
SUN = (2026, 12, 13)
MON = (2026, 12, 14)
TUE = (2026, 12, 15)
FRI = (2026, 12, 11)


def T(date, hh, mm, ss=0):
    return datetime(date[0], date[1], date[2], hh, mm, ss,
                    tzinfo=CT).timestamp()


SEL = T(MON, 9, 35)          # selection time, Monday
EXPIRY = "2026-12-14"


def occ(strike, side, expiry=EXPIRY):
    ymd = expiry.replace("-", "")[2:]
    return "SPY%s%s%s" % (ymd, "C" if side == "call" else "P",
                          format(int(strike * 1000), "08d"))


@pytest.fixture
def db(tmp_path):
    s = Store("sqlite:///" + str(tmp_path / "ds.db"))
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


def scan(db, cfg, now):
    with db.tx() as c:
        return ds.scan(db, c, cfg, now)


def get(db, key, default=None):
    with db.tx() as c:
        return db.get(c, key, default)


def seed_gex(db, now, spot=705.3, flip=710.98, total=-4.8e9, spy=True):
    with db.tx() as c:
        if spy:
            db.put(c, "tmgex:SPY", {
                "spot": spot, "flip_src": flip, "total_gex": total,
                "bias": "short_gamma" if total < 0 else "long_gamma",
                "received": now, "source_ts": now})
        db.put(c, "tmgex:SPX", {"spot": spot * 10 + 7,
                                "flip_src": flip * 10,
                                "received": now, "source_ts": now})


def seed_apex(db, now, levels=None):
    levels = levels if levels is not None else [
        {"kind": "apex", "price": 700, "score": 100},
        {"kind": "apex", "price": 712, "score": 95},
        {"kind": "gamma_flip", "price": 710.98}]
    with db.tx() as c:
        db.put(c, "apex:SPY", {"levels": levels, "received": now,
                               "source_ts": now})


def seed_chain(db, lo=690, hi=720):
    contracts = []
    for strike in range(lo, hi + 1):
        for side in ("put", "call"):
            contracts.append({"symbol": occ(strike, side),
                              "expiry": EXPIRY, "strike": float(strike),
                              "type": side})
    with db.tx() as c:
        db.put(c, "chain:SPY", {"contracts": contracts})


def seed_quote(db, symbol, bid, ask, ts):
    with db.tx() as c:
        db.put(c, "quote:" + symbol, {"bid": bid, "ask": ask, "ts": ts})


def seed_spread_quotes(db, ts, long_ba=(2.0, 2.2), short_ba=(1.3, 1.5),
                       side="put", long_strike=705, short_strike=702):
    seed_quote(db, occ(long_strike, side), long_ba[0], long_ba[1], ts)
    seed_quote(db, occ(short_strike, side), short_ba[0], short_ba[1], ts)


def seed_bars(db, closes, start=SEL):
    """1-minute bars from `start`, one per minute, flat OHLC at close."""
    rows = []
    for i, cl in enumerate(closes):
        rows.append([start + i * 60, cl, cl + 0.2, cl - 0.2, cl, 1000])
    with db.tx() as c:
        db.put(c, "bar_window:SPY", rows)


def outbox_rows(db):
    with db.tx() as c:
        return [dict(r) for r in c.execute(
            select(daily_spread_push_outbox)
            .order_by(daily_spread_push_outbox.c.created)).mappings()]


def day_rec(db, date=EXPIRY):
    return get(db, "daily_spread:day:" + date)


def make_plan(db, cfg):
    """Selection pass with the standard bearish seed."""
    seed_gex(db, SEL)
    seed_apex(db, SEL)
    seed_chain(db)
    seed_spread_quotes(db, SEL)
    return scan(db, cfg, SEL)


def make_open(db, cfg):
    """Plan + trigger bar + booking. Entry debit 0.70 (mid)."""
    make_plan(db, cfg)
    seed_bars(db, [704.6, 704.2, 704.0, 703.8, 703.5])
    now = T(MON, 9, 40, 30)
    seed_spread_quotes(db, now, long_ba=(2.4, 2.6), short_ba=(1.7, 1.9))
    scan(db, cfg, now)
    return now


# ------------------------------------------------------------- flag --

def test_flag_default_off(db):
    c = Config(local=True, risk=100)
    assert c.daily_spread is False
    assert c.daily_spread_webhook == ""
    with db.tx() as conn:
        assert ds.scan(db, conn, c, SEL) == {"ran": False,
                                             "reason": "disabled"}


# -------------------------------------------------------- selection --

def test_selection_bearish(db, cfg):
    summary = make_plan(db, cfg)
    assert "morning_post" in summary["actions"]
    rec = day_rec(db)
    assert rec["status"] == "pending_trigger"
    assert rec["side"] == "put"
    assert rec["long_strike"] == 705 and rec["short_strike"] == 702
    assert rec["trigger"] == 705
    assert rec["flip"] == 710.98          # frozen at selection
    assert rec["magnet"] == {"price": 700, "score": 100}
    assert rec["debit_est"] == pytest.approx(0.70)
    assert rec["xsp"]["long"] == 706     # SPX/10 space, same rule
    rows = outbox_rows(db)
    assert len(rows) == 1 and rows[0]["status"] == "pending"
    plan = rows[0]["payload"]["plan"]
    assert plan["side"] == "put" and plan["long"] == 705
    msg = ds.format_message(rows[0]["payload"])["content"]
    assert "Long Strike: 705" in msg
    assert "Short Strike: 702" in msg
    assert "PENDING TRIGGER" in msg
    assert "TP Spread Value ($): 2.25" in msg
    assert "Stop (x Debit): 0.5" in msg
    assert "$700 score-100 magnet target" in msg
    assert "Yesterday" not in msg         # first day ever: no line


def test_selection_post_box_format(db, cfg):
    """The selection post is the TradingView script's input panel,
    line for line (Josh, 2026-12-15): every box label, in panel
    order, carrying the day's exact values — pinned in full."""
    make_plan(db, cfg)
    msg = ds.format_message(outbox_rows(db)[0]["payload"])["content"]
    assert msg == "\n".join([
        "🔴 SPY BEAR PUT SPREAD — PENDING TRIGGER",
        "",
        "Type these into the Daily Spread Plan script "
        "(SPY 5-min chart):",
        "Direction: Bear Put Spread",
        "Gamma Flip ($): 710.98",
        "Magnet Target ($): 700",
        "Trigger Level ($): 705",
        "Long Strike: 705",
        "Short Strike: 702",
        "Contracts: 2",
        "Est. Debit ($): 0.70",
        "Plan Live From (CT, HHMM): 935",
        "TP Spread Value ($): 2.25",
        "Stop (x Debit): 0.5",
        "",
        "Trigger: 5-min close below $705 holding. Invalidation: "
        "reclaim/hold above $710.98 (the flip).",
        "XSP twin: buy 706P / sell 703P.",
        "Why: full negative gamma below flip, "
        "$700 score-100 magnet target.",
        "Paper trade — research only.",
        "",
        "Pine v2 inputs (top to bottom):",
        "Direction: Bear Put Spread",
        "Gamma Flip ($): 710.98",
        "Magnet Target ($): 700.00",
        "Trigger Level ($): 705.00",
        "Plan Live From (CT, HHMM): 935",
    ])


def test_plan_live_from_uses_actual_selection_time():
    """A late selection stamps its own CT time as HHMM — the script
    must not judge closes from before the plan existed."""
    payload = {
        "type": "morning", "date": EXPIRY, "at": T(MON, 9, 47),
        "last_day": None, "total": 0.0,
        "plan": {"side": "put", "long": 705, "short": 702,
                 "debit": 0.70, "trigger": 705, "flip": 710.98,
                 "spot": 705.3, "total_gex": -4.8e9,
                 "magnet": {"price": 700, "score": 100},
                 "xsp": {"long": 706, "short": 703}},
        "no_trade_reason": None, "spot": 705.3, "flip": 710.98}
    msg = ds.format_message(payload)["content"]
    assert "Plan Live From (CT, HHMM): 947" in msg.split("\n")


def test_selection_bullish(db, cfg):
    seed_gex(db, SEL, spot=715.4, flip=710.98, total=3.1e9)
    seed_apex(db, SEL, levels=[
        {"kind": "apex", "price": 720, "score": 88},
        {"kind": "apex", "price": 700, "score": 100}])
    seed_chain(db)
    seed_spread_quotes(db, SEL, side="call", long_strike=716,
                       short_strike=719)
    scan(db, cfg, SEL)
    rec = day_rec(db)
    assert rec["side"] == "call"
    assert rec["long_strike"] == 716 and rec["short_strike"] == 719
    assert rec["trigger"] == 716
    assert rec["magnet"] == {"price": 720, "score": 88}
    msg = ds.format_message(outbox_rows(db)[0]["payload"])["content"]
    lines = msg.split("\n")
    assert lines[0] == "🟢 SPY BULL CALL SPREAD — PENDING TRIGGER"
    for box in ("Direction: Bull Call Spread",
                "Gamma Flip ($): 710.98",
                "Magnet Target ($): 720",
                "Trigger Level ($): 716",
                "Long Strike: 716",
                "Short Strike: 719",
                "Contracts: 2",
                "Est. Debit ($): 0.70",
                "Plan Live From (CT, HHMM): 935",
                "TP Spread Value ($): 2.25",
                "Stop (x Debit): 0.5"):
        assert box in lines
    assert ("Trigger: 5-min close above $716 holding. Invalidation: "
            "lose/hold below $710.98 (the flip).") in lines
    assert "XSP twin: buy 717C / sell 720C." in lines
    assert ("Why: positive gamma above flip, "
            "$720 score-88 magnet target.") in lines


def test_dead_zone_no_trade(db, cfg):
    seed_gex(db, SEL, spot=710.5, flip=710.98)
    seed_apex(db, SEL)
    seed_chain(db)
    scan(db, cfg, SEL)
    rec = day_rec(db)
    assert rec["status"] == "no_trade" and rec["reason"] == "dead_zone"
    rows = outbox_rows(db)
    assert rows[0]["payload"]["plan"] is None
    msg = ds.format_message(rows[0]["payload"])["content"]
    assert "No trade today" in msg and "dead zone" in msg


# --------------------------------------------------- Pine v2 block --

def _pine_v2_block(msg):
    """The appended Pine v2 block: header + the four values, in the
    v2 script's Inputs-box order (Josh, 2026-12-31)."""
    lines = msg.split("\n")
    i = lines.index("Pine v2 inputs (top to bottom):")
    return lines[i:i + 6]


def test_pine_v2_block_put_day(db, cfg):
    make_plan(db, cfg)
    msg = ds.format_message(outbox_rows(db)[0]["payload"])["content"]
    assert _pine_v2_block(msg) == [
        "Pine v2 inputs (top to bottom):",
        "Direction: Bear Put Spread",
        "Gamma Flip ($): 710.98",
        "Magnet Target ($): 700.00",
        "Trigger Level ($): 705.00",
        "Plan Live From (CT, HHMM): 935",
    ]


def test_pine_v2_block_call_day(db, cfg):
    seed_gex(db, SEL, spot=715.4, flip=710.98, total=3.1e9)
    seed_apex(db, SEL, levels=[
        {"kind": "apex", "price": 720, "score": 88},
        {"kind": "apex", "price": 700, "score": 100}])
    seed_chain(db)
    seed_spread_quotes(db, SEL, side="call", long_strike=716,
                       short_strike=719)
    scan(db, cfg, SEL)
    msg = ds.format_message(outbox_rows(db)[0]["payload"])["content"]
    assert _pine_v2_block(msg) == [
        "Pine v2 inputs (top to bottom):",
        "Direction: Bull Call Spread",
        "Gamma Flip ($): 710.98",
        "Magnet Target ($): 720.00",
        "Trigger Level ($): 716.00",
        "Plan Live From (CT, HHMM): 935",
    ]


def test_pine_v2_block_no_trade_day(db, cfg):
    """Dead-zone day: Direction No Trade, the recorded flip still
    prints, and magnet/trigger print 0 — a no-trade day records
    neither (selection stops at decide())."""
    seed_gex(db, SEL, spot=710.5, flip=710.98)
    seed_apex(db, SEL)
    seed_chain(db)
    scan(db, cfg, SEL)
    msg = ds.format_message(outbox_rows(db)[0]["payload"])["content"]
    assert _pine_v2_block(msg) == [
        "Pine v2 inputs (top to bottom):",
        "Direction: No Trade",
        "Gamma Flip ($): 710.98",
        "Magnet Target ($): 0.00",
        "Trigger Level ($): 0.00",
        "Plan Live From (CT, HHMM): 935",
    ]


def test_stale_gex_waits_then_selects(db, cfg):
    seed_gex(db, SEL - 2000)              # received 2000s before SEL
    seed_apex(db, SEL)
    seed_chain(db)
    summary = scan(db, cfg, SEL)
    assert "selection_waiting_data" in summary["actions"]
    assert day_rec(db) is None
    seed_gex(db, SEL + 300)
    seed_spread_quotes(db, SEL + 300)
    scan(db, cfg, SEL + 300)
    assert day_rec(db)["status"] == "pending_trigger"


def test_selection_window_missed(db, cfg):
    seed_gex(db, T(MON, 11, 30))
    summary = scan(db, cfg, T(MON, 11, 30))
    rec = day_rec(db)
    assert rec["status"] == "no_trade"
    assert rec["reason"] == "selection_window_missed"


def test_no_record_created_the_night_before(db, cfg):
    """Regression (2026-12-14 first-morning diagnosis): at Sunday
    23:00 CT the New York date is already Monday while CT minutes
    sit past the selection cutoff. The day is anchored to Chicago,
    so the night scan must create NO Monday record and queue
    nothing."""
    summary = scan(db, cfg, T(SUN, 23, 0))
    assert summary["date"] == "2026-12-13"      # Chicago date, not NY
    assert day_rec(db) is None                  # no 2026-12-14 record
    assert get(db, "daily_spread:day:2026-12-13") is None
    assert outbox_rows(db) == []


def test_selection_runs_on_its_own_morning_after_quiet_night(db, cfg):
    """The night-before scan must not pre-lock the day: Monday's
    09:35 CT selection still creates the record (Chicago date =
    expiry) and queues exactly one morning post."""
    scan(db, cfg, T(SUN, 23, 0))
    summary = make_plan(db, cfg)
    assert "morning_post" in summary["actions"]
    rec = day_rec(db)
    assert rec["status"] == "pending_trigger"
    assert rec["date"] == EXPIRY and rec["expiry"] == EXPIRY
    assert len(outbox_rows(db)) == 1


# ---------------------------------------------------------- trigger --

def test_trigger_books_at_mid(db, cfg):
    make_open(db, cfg)
    rec = day_rec(db)
    assert rec["status"] == "open"
    assert rec["entry"]["debit"] == pytest.approx(0.70)
    assert rec["entry"]["debit_ask_crossed"] == pytest.approx(0.90)
    assert rec["trigger_close"] == 703.5
    kinds = [r["payload"]["type"] for r in outbox_rows(db)]
    assert kinds == ["morning", "fill"]
    msg = ds.format_message(outbox_rows(db)[1]["payload"])["content"]
    assert "Booked debit: $0.70 (2 ct = $140)" in msg
    assert "Ask-crossed debit (sensitivity): $0.90" in msg


def test_fill_post_format(db, cfg):
    """The fill post in the selection post's plain style (Josh,
    2026-12-15): the booked debit leads, with the explicit
    instruction to move it into the script's Est. Debit box and
    the stop that sets (0.50 x the ENTRY debit, not the selection
    estimate) — pinned in full."""
    make_open(db, cfg)
    msg = ds.format_message(outbox_rows(db)[1]["payload"])["content"]
    assert msg == "\n".join([
        "FILLED 09:40 CT — DAILY SPREAD (PAPER) — SPY bear put "
        "spread 705P/702P",
        "Booked debit: $0.70 (2 ct = $140)",
        "Update the script's Est. Debit ($) box to 0.70 — stop is "
        "now $0.35 (0.50 x booked debit)",
        "Trigger: 5-min close $703.50 through $705 at 09:40 CT",
        "Ask-crossed debit (sensitivity): $0.90",
    ])


def test_fill_post_format_bullish():
    """Bullish fill: direction wording and C suffixes follow the
    day's side; the box-update line carries the booked debit."""
    payload = {"type": "fill", "date": EXPIRY, "at": T(MON, 9, 45),
               "side": "call", "long": 716, "short": 719,
               "debit": 0.90, "debit_ask_crossed": 1.10,
               "trigger": 716, "trigger_close": 716.42,
               "trigger_ts": T(MON, 9, 45)}
    msg = ds.format_message(payload)["content"]
    assert msg == "\n".join([
        "FILLED 09:45 CT — DAILY SPREAD (PAPER) — SPY bull call "
        "spread 716C/719C",
        "Booked debit: $0.90 (2 ct = $180)",
        "Update the script's Est. Debit ($) box to 0.90 — stop is "
        "now $0.45 (0.50 x booked debit)",
        "Trigger: 5-min close $716.42 through $716 at 09:45 CT",
        "Ask-crossed debit (sensitivity): $1.10",
    ])


def test_no_trigger_expires(db, cfg):
    make_plan(db, cfg)
    seed_bars(db, [706.0] * 30)
    scan(db, cfg, T(MON, 14, 0))
    rec = day_rec(db)
    assert rec["status"] == "expired_no_trigger"
    assert (get(db, "daily_spread:ledger") or {"trades": 0})["trades"] == 0


def test_trigger_unpriced_becomes_data_gap(db, cfg):
    make_plan(db, cfg)
    seed_bars(db, [704.6, 704.2, 704.0, 703.8, 703.5])
    # Selection-time quotes go stale; nothing fresh ever lands.
    scan(db, cfg, T(MON, 9, 40, 30))
    rec = day_rec(db)
    assert rec["status"] == "pending_trigger"
    assert rec["trigger_close"] == 703.5
    with db.tx() as c:
        assert db.get(c, "chain_refresh_request:SPY")
    scan(db, cfg, T(MON, 14, 0))
    assert day_rec(db)["status"] == "data_gap"
    assert (get(db, "daily_spread:ledger") or {"trades": 0})["trades"] == 0


# ------------------------------------------------------------- exits --

def test_exit_tp(db, cfg):
    make_open(db, cfg)
    now = T(MON, 10, 30)
    seed_spread_quotes(db, now, long_ba=(4.5, 4.7), short_ba=(1.9, 2.1))
    scan(db, cfg, now)
    rec = day_rec(db)
    assert rec["status"] == "closed"
    assert rec["exit"]["reason"] == "tp"
    assert rec["exit"]["value"] == pytest.approx(2.40)
    assert rec["exit"]["pnl"] == pytest.approx(340.0)
    led = get(db, "daily_spread:ledger")
    assert led["trades"] == 1 and led["wins"] == 1
    assert led["net"] == pytest.approx(340.0)
    assert led["history"][0]["reason"] == "tp"
    kinds = [r["payload"]["type"] for r in outbox_rows(db)]
    assert kinds == ["morning", "fill", "exit"]


def test_exit_stop(db, cfg):
    make_open(db, cfg)
    now = T(MON, 10, 30)
    seed_spread_quotes(db, now, long_ba=(1.9, 2.1), short_ba=(1.4, 1.6))
    scan(db, cfg, now)
    rec = day_rec(db)
    assert rec["exit"]["reason"] == "stop"
    assert rec["exit"]["value"] == pytest.approx(0.30)
    assert rec["exit"]["pnl"] == pytest.approx(-80.0)
    led = get(db, "daily_spread:ledger")
    assert led["losses"] == 1 and led["net"] == pytest.approx(-80.0)


def test_exit_invalidation(db, cfg):
    make_open(db, cfg)
    # 09:40-09:45 bucket closes at 712, back above the frozen flip.
    seed_bars(db, [704.6, 704.2, 704.0, 703.8, 703.5,
                   706.0, 708.0, 710.0, 711.5, 712.0])
    now = T(MON, 9, 45, 30)
    seed_spread_quotes(db, now, long_ba=(2.0, 2.2), short_ba=(1.4, 1.6))
    scan(db, cfg, now)
    rec = day_rec(db)
    assert rec["status"] == "closed"
    assert rec["exit"]["reason"] == "invalidation"
    assert rec["exit"]["value"] == pytest.approx(0.40)
    assert rec["exit"]["pnl"] == pytest.approx(-60.0)


def test_hard_exit(db, cfg):
    make_open(db, cfg)
    now = T(MON, 14, 55)
    seed_spread_quotes(db, now, long_ba=(2.6, 2.8), short_ba=(1.4, 1.6))
    scan(db, cfg, now)
    rec = day_rec(db)
    assert rec["exit"]["reason"] == "hard_exit"
    assert rec["exit"]["value"] == pytest.approx(1.00)
    assert rec["exit"]["pnl"] == pytest.approx(60.0)


def test_orphan_position_force_closed(db, cfg):
    fri = "2026-12-11"
    with db.tx() as c:
        db.put(c, "daily_spread:day:" + fri, {
            "date": fri, "version": ds.VERSION, "status": "open",
            "side": "put", "expiry": fri, "long_strike": 700,
            "short_strike": 697, "flip": 705.0,
            "entry": {"debit": 0.80, "debit_ask_crossed": 0.95,
                      "at": T(FRI, 10, 0)},
            "last_liq": 1.20, "last_liq_ts": T(FRI, 14, 0)})
    make_plan(db, cfg)
    rec = get(db, "daily_spread:day:" + fri)
    assert rec["status"] == "closed"
    assert rec["exit"]["reason"] == "hard_exit_missed"
    assert rec["exit"]["pnl"] == pytest.approx(80.0)
    assert get(db, "daily_spread:ledger")["trades"] == 1


# --------------------------------------------------------- accounting --

def test_morning_post_reports_yesterday(db, cfg):
    make_open(db, cfg)
    now = T(MON, 10, 30)
    seed_spread_quotes(db, now, long_ba=(4.5, 4.7), short_ba=(1.9, 2.1))
    scan(db, cfg, now)                    # Monday TP close, +$340
    tue_sel = T(TUE, 9, 35)
    seed_gex(db, tue_sel)
    seed_apex(db, tue_sel)
    with db.tx() as c:                    # Tuesday chain expiry
        contracts = []
        for strike in range(690, 721):
            for side in ("put", "call"):
                contracts.append({
                    "symbol": occ(strike, side, "2026-12-15"),
                    "expiry": "2026-12-15", "strike": float(strike),
                    "type": side})
        db.put(c, "chain:SPY", {"contracts": contracts})
    seed_quote(db, occ(705, "put", "2026-12-15"), 2.0, 2.2, tue_sel)
    seed_quote(db, occ(702, "put", "2026-12-15"), 1.3, 1.5, tue_sel)
    scan(db, cfg, tue_sel)
    tue_rows = [r for r in outbox_rows(db)
                if r["payload"].get("date") == "2026-12-15"]
    assert len(tue_rows) == 1
    msg = ds.format_message(tue_rows[0]["payload"])["content"]
    lines = msg.split("\n")
    # Box format: the header leads; yesterday's recap sits below
    # the script boxes, above the research-only closer.
    assert lines[0] == "🔴 SPY BEAR PUT SPREAD — PENDING TRIGGER"
    recap = "Yesterday's paper: TP, +$340 (2 ct). " \
            "Paper total: +$340."
    assert recap in lines
    assert lines.index(recap) > lines.index("Stop (x Debit): 0.5")
    assert "Paper trade — research only." in lines
    assert lines[-1] == "Plan Live From (CT, HHMM): 935"


def test_ledger_pf_and_halves(db, cfg):
    led = ds.empty_ledger()
    led.update({"trades": 2, "wins": 1, "losses": 1, "net": 260.0,
                "gross_profit": 340.0, "gross_loss": -80.0,
                "first_trade_date": EXPIRY,
                "history": [{"date": EXPIRY, "pnl": 340.0,
                             "reason": "tp"},
                            {"date": EXPIRY, "pnl": -80.0,
                             "reason": "stop"}]})
    assert ds._pf(led) == pytest.approx(4.25)
    verdict = ds._verdict(led, EXPIRY)
    assert verdict["halves"] == [340.0, -80.0]
    assert verdict["early_flag"] is False
    led["net"] = -1600.0
    assert ds._verdict(led, EXPIRY)["early_flag"] is True


# ------------------------------------------------------------ drainer --

class FakeResp:
    def __init__(self, status_code, body=None):
        self.status_code = status_code
        self._body = body or {}

    def json(self):
        return self._body


class FakeClient:
    def __init__(self, *resps):
        self.resps = list(resps)
        self.calls = []

    def post(self, url, params=None, json=None):
        self.calls.append((url, params, json))
        return self.resps.pop(0) if self.resps else FakeResp(200)


def test_deliver_one_success(db, cfg):
    make_plan(db, cfg)
    client = FakeClient(FakeResp(200))
    url = cfg.daily_spread_webhook
    assert ds.deliver_one(db, client, url, now=SEL + 60) is True
    rows = outbox_rows(db)
    assert rows[0]["status"] == "delivered"
    assert client.calls[0][2]["content"].startswith(
        "🔴 SPY BEAR PUT SPREAD — PENDING TRIGGER")


def test_deliver_one_429_backoff(db, cfg):
    make_plan(db, cfg)
    client = FakeClient(FakeResp(429, {"retry_after": 45}))
    url = cfg.daily_spread_webhook
    assert ds.deliver_one(db, client, url, now=SEL + 60) is True
    rows = outbox_rows(db)
    assert rows[0]["status"] == "pending"
    assert rows[0]["delivery"]["next_attempt"] == SEL + 105
    # Not yet due: a second attempt at the same clock does nothing.
    assert ds.deliver_one(db, client, url, now=SEL + 60) is False


def test_deliver_rejects_bad_url(db, cfg):
    make_plan(db, cfg)
    client = FakeClient(FakeResp(200))
    assert ds.deliver_one(db, client, "https://example.com/x",
                          now=SEL) is False
    assert outbox_rows(db)[0]["status"] == "pending"


# --------------------------------------------------------- pure rules --

def test_decide_and_strikes():
    assert ds.decide(705.0, 711.0) == ("put", None)
    assert ds.decide(712.0, 700.0) == ("call", None)
    assert ds.decide(711.0, 711.0) == (None, "dead_zone")
    assert ds.decide(711.5, 711.0) == (None, "dead_zone")
    strikes = [700.0, 701.0, 702.0, 705.0, 706.0]
    assert ds.pick_long_strike(strikes, 705.3, "put") == 705.0
    assert ds.pick_long_strike(strikes, 705.3, "call") == 706.0
    assert ds.pick_long_strike([], 705.3, "put") == 705.0
    assert ds.pick_long_strike([], 705.3, "call") == 706.0


def test_five_min_bars_alignment():
    open_ts = T(MON, 8, 30)               # 09:30 ET session open
    bars = []
    for i in range(12):
        bars.append({"ts": open_ts + i * 60, "o": 100 + i,
                     "h": 101 + i, "l": 99 + i, "c": 100.5 + i})
    out = ds.five_min_bars(bars, open_ts, open_ts + 3900,
                           open_ts + 660)
    assert len(out) == 2                  # third bucket incomplete
    assert out[0]["start"] == open_ts
    assert out[0]["c"] == 104.5 and out[0]["h"] == 105
    assert out[1]["start"] == open_ts + 300
