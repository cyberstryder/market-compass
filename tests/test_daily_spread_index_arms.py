"""Daily Spread QQQ / IWM SHADOW ARMS (registrations frozen
2026-12-30).

The parent's signal and mechanics on each instrument's own
tmgex flip; the width frozen as a percentage rule (closest listed
grid width to 0.41% of spot, ties to the smaller); TP at 75% of
the arm's own width — and the hard contract: the parent book's
records, ledger, status, last-day line and posts are byte-
identical with the arms running. Shadow only; the arms never book
into the parent. (2026-12-31: each arm also queues a morning
plan post into the parent's own outbox — the parent's channel
and delivery gate; the parent's rows are untouched, pinned
below.)
"""
import asyncio
import copy
import inspect
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from compass.store import Store
from compass.config import Config
from compass import daily_spread as ds
from compass import daily_spread_index_arms as arms

CT = ZoneInfo("America/Chicago")
MON = (2026, 12, 14)
EXPIRY = "2026-12-14"


def T(date, hh, mm, ss=0):
    return datetime(date[0], date[1], date[2], hh, mm, ss,
                    tzinfo=CT).timestamp()


OPEN = T(MON, 8, 30)
SEL = T(MON, 9, 35)


def occ(sym, strike, side, expiry=EXPIRY):
    ymd = expiry.replace("-", "")[2:]
    return "%s%s%s%s" % (sym, ymd, "C" if side == "call" else "P",
                         format(int(strike * 1000), "08d"))


@pytest.fixture
def db(tmp_path):
    s = Store("sqlite:///" + str(tmp_path / "arms.db"))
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


def scan_arm(db, cfg, now, sym):
    with db.tx() as c:
        return arms.scan_arm(db, c, cfg, now, sym)


def get(db, key, default=None):
    with db.tx() as c:
        return db.get(c, key, default)


def seed_gex(db, sym, now, spot, flip, total=3.0e9):
    with db.tx() as c:
        db.put(c, "tmgex:" + sym, {
            "spot": spot, "flip_src": flip, "total_gex": total,
            "bias": "long_gamma" if total >= 0 else "short_gamma",
            "received": now, "source_ts": now})


def seed_chain(db, sym, lo, hi):
    contracts = []
    for strike in range(lo, hi + 1):
        for side in ("put", "call"):
            contracts.append({"symbol": occ(sym, strike, side),
                              "expiry": EXPIRY,
                              "strike": float(strike), "type": side})
    with db.tx() as c:
        db.put(c, "chain:" + sym, {"contracts": contracts})


def seed_quote(db, symbol, bid, ask, ts):
    with db.tx() as c:
        db.put(c, "quote:" + symbol, {"bid": bid, "ask": ask,
                                      "ts": ts})


def seed_bars(db, sym, segments):
    """1-minute bars from the 08:30 CT open. segments: list of
    (start_min, end_min, close) offsets from the open, flat OHLC."""
    per = {}
    for a, b, cl in segments:
        for m in range(a, b):
            per[m] = cl
    rows = [[OPEN + m * 60, cl, cl + 0.2, cl - 0.2, cl, 1000]
            for m, cl in sorted(per.items())]
    with db.tx() as c:
        db.put(c, "bar_window:" + sym, rows)


def arm_rec(db, sym, date=EXPIRY):
    return get(db, "daily_spread:%s_arm:day:%s"
               % (sym.lower(), date))


def arm_ledger(db, sym):
    return get(db, "daily_spread:%s_arm:ledger" % sym.lower())


def outbox_rows(db):
    from sqlalchemy import select
    from compass.store import daily_spread_push_outbox as outbox
    with db.tx() as c:
        return [dict(r) for r in c.execute(
            select(outbox).order_by(outbox.c.created)).mappings()]


def parent_snapshot(db):
    # The parent's OWN outbox rows only: since 2026-12-31 an arm's
    # morning post is the arm's own row in the shared outbox (the
    # parent's channel) and is asserted in the post tests below —
    # the pin here is that the arms never add, drop or alter a
    # PARENT row.
    rows = [r for r in outbox_rows(db)
            if (r["payload"] or {}).get("type") != "arm_morning"]
    return {"day": copy.deepcopy(get(db, "daily_spread:day:" + EXPIRY)),
            "ledger": copy.deepcopy(get(db, "daily_spread:ledger")),
            "status": copy.deepcopy(get(db, "daily_spread:status")),
            "last_day": copy.deepcopy(get(db, "daily_spread:last_day")),
            "scanned": get(db, "daily_spread:scanned_at"),
            "outbox": rows}


def qqq_morning(db, cfg):
    """QQQ put morning: spot 666.5 below flip 673.63 (the live
    2026-12-30 shape). Width target 0.41% x 666.5 = 2.73 -> 3-wide,
    long 666 / short 663, TP $2.25."""
    seed_gex(db, "QQQ", SEL, spot=666.5, flip=673.63, total=-9.2e8)
    seed_chain(db, "QQQ", 640, 690)
    seed_bars(db, "QQQ", [(0, 70, 666.5), (70, 75, 665.0),
                          (75, 200, 664.0)])
    scan_arm(db, cfg, SEL, "QQQ")


def qqq_fill(db, cfg):
    now = T(MON, 9, 45, 30)
    seed_quote(db, occ("QQQ", 666, "put"), 2.0, 2.2, now)
    seed_quote(db, occ("QQQ", 663, "put"), 1.3, 1.5, now)
    scan_arm(db, cfg, now, "QQQ")


# ------------------------------------------------------------- flag --

def test_flag_default_off(db):
    c = Config(local=True, risk=100)
    assert c.daily_spread is False
    with db.tx() as conn:
        for sym in arms.SYMBOLS:
            assert arms.scan_arm(db, conn, c, SEL, sym) == \
                {"ran": False, "reason": "disabled"}
    assert arm_rec(db, "QQQ") is None and arm_rec(db, "IWM") is None


# -------------------------------------------------------- width rule --

def test_width_rule_percentage():
    grid = [float(s) for s in range(640, 691)]
    # SPY-like: 0.41% of 735 = 3.01 -> the parent's own 3.
    grid_spy = [float(s) for s in range(700, 761)]
    w, short = arms.width_for(grid_spy, 735.0, "put", 735.0)
    assert (w, short) == (3.0, 732.0)
    # QQQ at 666.5: target 2.73 -> 3-wide.
    w, short = arms.width_for(grid, 666.5, "put", 666.0)
    assert (w, short) == (3.0, 663.0)
    # IWM at 261.7: target 1.07 -> 1-wide.
    grid_iwm = [float(s) for s in range(240, 281)]
    w, short = arms.width_for(grid_iwm, 261.7, "put", 261.0)
    assert (w, short) == (1.0, 260.0)
    # Call side mirrors.
    w, short = arms.width_for(grid_iwm, 261.7, "call", 262.0)
    assert (w, short) == (1.0, 263.0)


def test_width_rule_tie_goes_smaller():
    grid = [float(s) for s in range(600, 621)]
    spot = 2.5 / arms.WIDTH_PCT          # target exactly 2.50
    w, short = arms.width_for(grid, spot, "put", 610.0)
    assert (w, short) == (2.0, 608.0)


def test_width_rule_fractional_grid():
    grid = [99.0 + 0.5 * i for i in range(5)]
    w, short = arms.width_for(grid, 100.0, "call", 100.0)
    assert (w, short) == (0.5, 100.5)    # target 0.41 -> 0.5 grid


def test_width_rule_no_second_strike():
    assert arms.width_for([100.0], 100.0, "put", 100.0) == \
        (None, None)


# ---------------------------------------------------------- selection --

def test_qqq_selection_builds_plan(db, cfg):
    qqq_morning(db, cfg)
    rec = arm_rec(db, "QQQ")
    assert rec["status"] == "pending_trigger"
    assert rec["side"] == "put"
    assert rec["flip"] == 673.63 and rec["spot"] == 666.5
    assert rec["long_strike"] == 666 and rec["short_strike"] == 663
    assert rec["width"] == 3.0 and rec["tp_value"] == 2.25
    assert rec["trigger"] == 666
    assert rec["long_symbol"] == occ("QQQ", 666, "put")
    assert rec["short_symbol"] == occ("QQQ", 663, "put")
    # The arm requested its own chain refresh rendezvous.
    assert get(db, "chain_refresh_request:QQQ")["reason"] == \
        "daily_spread_arm_quote"


def test_iwm_selection_one_wide(db, cfg):
    seed_gex(db, "IWM", SEL, spot=261.7, flip=269.41, total=-3.7e8)
    seed_chain(db, "IWM", 240, 280)
    seed_bars(db, "IWM", [(0, 120, 261.7)])
    scan_arm(db, cfg, SEL, "IWM")
    rec = arm_rec(db, "IWM")
    assert rec["side"] == "put"
    assert rec["long_strike"] == 261 and rec["short_strike"] == 260
    assert rec["width"] == 1.0 and rec["tp_value"] == 0.75


def test_arm_dead_zone_uses_own_flip(db, cfg):
    # IWM spot inside IWM's own dead zone while SPY trades: the arm
    # stands down on its own levels, independently.
    seed_gex(db, "IWM", SEL, spot=269.1, flip=269.41, total=-3.7e8)
    seed_chain(db, "IWM", 240, 280)
    scan_arm(db, cfg, SEL, "IWM")
    rec = arm_rec(db, "IWM")
    assert rec["status"] == "no_trade" and rec["reason"] == "dead_zone"
    assert arm_ledger(db, "IWM") is None


def test_selection_waits_on_stale_gex(db, cfg):
    seed_gex(db, "QQQ", SEL - 2000, spot=666.5, flip=673.63)
    seed_chain(db, "QQQ", 640, 690)
    out = scan_arm(db, cfg, SEL, "QQQ")
    assert "selection_waiting_data" in out["actions"]
    assert arm_rec(db, "QQQ") is None
    seed_gex(db, "QQQ", SEL, spot=666.5, flip=673.63)
    scan_arm(db, cfg, SEL + 60, "QQQ")
    assert arm_rec(db, "QQQ")["status"] == "pending_trigger"


# ---------------------------------------------------------- lifecycle --

def test_qqq_tp_lifecycle_and_parent_pin(db, cfg):
    # Parent first: a SPY dead-zone morning, snapshotted.
    with db.tx() as c:
        db.put(c, "tmgex:SPY", {
            "spot": 710.5, "flip_src": 710.98, "total_gex": 4.8e9,
            "bias": "long_gamma", "received": SEL, "source_ts": SEL})
    seed_chain(db, "SPY", 690, 720)
    # SPY chain symbols use the parent's own OCC build.
    scan_ds(db, cfg, SEL)
    assert get(db, "daily_spread:day:" + EXPIRY)["reason"] == \
        "dead_zone"
    before = parent_snapshot(db)
    # The full QQQ arm lifecycle beside it.
    qqq_morning(db, cfg)
    qqq_fill(db, cfg)
    rec = arm_rec(db, "QQQ")
    assert rec["status"] == "open"
    assert rec["entry"]["debit"] == pytest.approx(0.70)
    assert rec["entry"]["debit_ask_crossed"] == pytest.approx(0.90)
    now = T(MON, 11, 0)
    seed_quote(db, occ("QQQ", 666, "put"), 4.5, 4.7, now)
    seed_quote(db, occ("QQQ", 663, "put"), 1.9, 2.1, now)
    scan_arm(db, cfg, now, "QQQ")
    rec = arm_rec(db, "QQQ")
    assert rec["status"] == "closed"
    assert rec["exit"]["reason"] == "tp"
    assert rec["exit"]["value"] == pytest.approx(2.40)
    assert rec["exit"]["pnl"] == pytest.approx(340.0)
    led = arm_ledger(db, "QQQ")
    assert led["trades"] == 1 and led["wins"] == 1
    assert led["net"] == pytest.approx(340.0)
    assert led["history"][0]["width"] == 3.0
    assert led["history"][0]["pnl_pct_width"] == pytest.approx(56.67)
    # The parent book is untouched, byte for byte.
    assert parent_snapshot(db) == before


def test_iwm_stop_lifecycle(db, cfg):
    seed_gex(db, "IWM", SEL, spot=261.7, flip=269.41, total=-3.7e8)
    seed_chain(db, "IWM", 240, 280)
    seed_bars(db, "IWM", [(0, 70, 261.7), (70, 75, 260.5),
                          (75, 200, 260.0)])
    scan_arm(db, cfg, SEL, "IWM")
    now = T(MON, 9, 45, 30)
    seed_quote(db, occ("IWM", 261, "put"), 0.90, 1.00, now)
    seed_quote(db, occ("IWM", 260, "put"), 0.55, 0.65, now)
    scan_arm(db, cfg, now, "IWM")
    rec = arm_rec(db, "IWM")
    assert rec["status"] == "open"
    assert rec["entry"]["debit"] == pytest.approx(0.35)
    # Liquidation 0.70 - 0.66 = 0.04 <= 0.50 x 0.35 -> stop.
    now = T(MON, 10, 15)
    seed_quote(db, occ("IWM", 261, "put"), 0.70, 0.80, now)
    seed_quote(db, occ("IWM", 260, "put"), 0.58, 0.66, now)
    scan_arm(db, cfg, now, "IWM")
    rec = arm_rec(db, "IWM")
    assert rec["status"] == "closed"
    assert rec["exit"]["reason"] == "stop"
    assert rec["exit"]["pnl"] == pytest.approx(-62.0)
    led = arm_ledger(db, "IWM")
    assert led["trades"] == 1 and led["losses"] == 1
    assert led["history"][0]["pnl_pct_width"] == pytest.approx(-31.0)


def test_qqq_invalidation_through_frozen_flip(db, cfg):
    qqq_morning(db, cfg)
    qqq_fill(db, cfg)
    # A later 5-min bucket closes back above the frozen flip.
    seed_bars(db, "QQQ", [(0, 70, 666.5), (70, 75, 665.0),
                          (75, 80, 674.0), (80, 200, 674.0)])
    now = T(MON, 9, 50, 30)
    seed_quote(db, occ("QQQ", 666, "put"), 1.0, 1.2, now)
    seed_quote(db, occ("QQQ", 663, "put"), 0.8, 1.0, now)
    scan_arm(db, cfg, now, "QQQ")
    rec = arm_rec(db, "QQQ")
    assert rec["status"] == "closed"
    assert rec["exit"]["reason"] == "invalidation"
    assert rec["exit"]["pnl"] == pytest.approx(-140.0)


def test_trigger_never_prints_expires(db, cfg):
    seed_gex(db, "QQQ", SEL, spot=666.5, flip=673.63, total=-9.2e8)
    seed_chain(db, "QQQ", 640, 690)
    seed_bars(db, "QQQ", [(0, 400, 666.5)])   # never closes through
    scan_arm(db, cfg, SEL, "QQQ")
    scan_arm(db, cfg, T(MON, 14, 0), "QQQ")
    rec = arm_rec(db, "QQQ")
    assert rec["status"] == "expired_no_trigger"
    assert "entry" not in rec
    assert arm_ledger(db, "QQQ") is None


def test_arms_are_independent(db, cfg):
    # QQQ selects while IWM is in its dead zone: separate records,
    # separate ledgers, neither sees the other's levels.
    qqq_morning(db, cfg)
    seed_gex(db, "IWM", SEL, spot=269.1, flip=269.41, total=-3.7e8)
    seed_chain(db, "IWM", 240, 280)
    scan_arm(db, cfg, SEL, "IWM")
    assert arm_rec(db, "QQQ")["status"] == "pending_trigger"
    assert arm_rec(db, "IWM")["status"] == "no_trade"
    assert get(db, "daily_spread:qqq_arm:status")["arm"] == "QQQ"
    assert get(db, "daily_spread:iwm_arm:status")["arm"] == "IWM"


# ------------------------------------------------------------- export --

def test_export_arm_paging(db):
    for i, date in enumerate(["2026-12-28", "2026-12-29",
                              "2026-12-30"]):
        rec = {"date": date, "version": arms.VERSIONS["QQQ"],
               "arm": "QQQ", "status": "no_trade",
               "reason": "dead_zone", "side": None,
               "spot": 666.5 + i, "flip": 673.63}
        with db.tx() as c:
            db.put(c, "daily_spread:qqq_arm:day:" + date, rec)
    with db.tx() as c:
        page1 = arms.export_arm(db, c, "QQQ", limit=2)
        page2 = arms.export_arm(db, c, "QQQ",
                                after_date=page1[-1]["date"], limit=2)
        window = arms.export_arm(db, c, "QQQ", since="2026-12-29",
                                 until="2026-12-29")
        other = arms.export_arm(db, c, "IWM")
    assert [r["date"] for r in page1] == ["2026-12-28", "2026-12-29"]
    assert [r["date"] for r in page2] == ["2026-12-30"]
    assert [r["date"] for r in window] == ["2026-12-29"]
    assert other == []                       # arms never share rows


def test_head_to_head_pairs_same_dates(db):
    with db.tx() as c:
        db.put(c, ds.LEDGER_KEY, {
            "trades": 1, "wins": 1, "losses": 0, "net": 340.0,
            "gross_profit": 340.0, "gross_loss": 0.0,
            "net_ask_crossed": 300.0,
            "history": [{"date": EXPIRY, "pnl": 340.0,
                         "reason": "tp"}],
            "first_trade_date": EXPIRY})
        db.put(c, "daily_spread:iwm_arm:ledger", {
            "trades": 2, "wins": 0, "losses": 2, "net": -102.0,
            "gross_profit": 0.0, "gross_loss": -102.0,
            "net_ask_crossed": -110.0,
            "history": [
                {"date": EXPIRY, "pnl": -62.0, "reason": "stop",
                 "width": 1.0, "pnl_pct_width": -31.0},
                {"date": "2026-12-15", "pnl": -40.0, "reason": "stop",
                 "width": 1.0, "pnl_pct_width": -20.0}],
            "first_trade_date": EXPIRY})
    with db.tx() as c:
        h = arms.head_to_head(db, c, "IWM")
    assert h["matched_days"] == 1
    assert h["arm_only_days"] == 1 and h["parent_only_days"] == 0
    day = h["days"][0]
    assert day["date"] == EXPIRY
    assert day["arm_pnl"] == -62.0 and day["parent_pnl"] == 340.0
    assert day["arm_pct_width"] == -31.0
    assert day["parent_pct_width"] == pytest.approx(56.67)
    assert h["arm_net_matched"] == -62.0
    assert h["parent_net_matched"] == 340.0


def test_export_endpoint_serves_index_arms(tmp_path, monkeypatch):
    """The daily-spread export carries both arms in 'index_arms'
    beside the day rows — parent rows/ledger unchanged."""
    from fastapi.testclient import TestClient
    from compass.app import create_app

    cron = "test-cron-token-" + "x" * 40
    monkeypatch.setenv("COMPASS_PASSWORD", "test-password-12345678")
    monkeypatch.setenv("COMPASS_LOCAL", "true")
    monkeypatch.setenv("COMPASS_CRON_TOKEN", cron)
    cfg = Config()
    cfg.cron_token = cron
    cfg.db = "sqlite:///" + str(tmp_path / "arms_export.db")
    cfg.password = "test-password-12345678"
    cfg.local = True
    cfg.role = "web"
    db2 = Store(cfg.db)
    db2.initialize()
    day = {"date": EXPIRY, "version": ds.VERSION,
           "selected_at": SEL, "status": "no_trade",
           "reason": "dead_zone", "side": None, "expiry": EXPIRY,
           "spot": 710.5, "flip": 710.98}
    qqq = {"date": EXPIRY, "version": arms.VERSIONS["QQQ"],
           "arm": "QQQ", "status": "no_trade", "reason": "dead_zone",
           "side": None, "spot": 670.0, "flip": 670.5}
    with db2.tx() as c:
        db2.put(c, ds.DAY_PREFIX + EXPIRY, day)
        db2.put(c, "daily_spread:qqq_arm:day:" + EXPIRY, qqq)
    app = create_app(cfg)
    client = TestClient(app, raise_server_exceptions=False)
    with client:
        r = client.get("/api/admin/daily-spread-export",
                       headers={"Authorization": "Bearer " + cron})
        assert r.status_code == 200
        body = r.json()
    assert [row["date"] for row in body["rows"]] == [EXPIRY]
    assert body["rows"][0]["reason"] == "dead_zone"
    assert set(body["index_arms"]) == {"QQQ", "IWM"}
    assert body["index_arms"]["QQQ"]["count"] == 1
    assert body["index_arms"]["QQQ"]["rows"][0]["flip"] == 670.5
    assert body["index_arms"]["IWM"]["count"] == 0
    assert body["index_arms"]["QQQ"]["head_to_head"]["matched_days"] \
        == 0
    db2.engine.dispose()


# ------------------------------------------------------ morning posts --

def seed_apex_arm(db, sym, now, levels):
    with db.tx() as c:
        db.put(c, "apex:" + sym, {"levels": levels, "received": now,
                                  "source_ts": now})


def arm_post(db, sym):
    rows = [r for r in outbox_rows(db)
            if (r["payload"] or {}).get("type") == "arm_morning"
            and r["payload"].get("arm") == sym]
    assert len(rows) == 1
    return rows[0]


def test_qqq_morning_post_pinned(db, cfg):
    """The QQQ plan post, line for line: the parent's boxes on the
    arm's own levels, under the arm's own name (today's live shape
    — put, magnet 660 score 95)."""
    seed_gex(db, "QQQ", SEL, spot=666.5, flip=673.63, total=-9.2e8)
    seed_chain(db, "QQQ", 640, 690)
    seed_apex_arm(db, "QQQ", SEL,
                  [{"kind": "apex", "price": 660, "score": 95}])
    seed_bars(db, "QQQ", [(0, 120, 666.5)])
    scan_arm(db, cfg, SEL, "QQQ")
    row = arm_post(db, "QQQ")
    assert row["status"] == "pending"
    msg = ds.format_message(row["payload"])["content"]
    assert msg == "\n".join([
        "🔴 QQQ BEAR PUT SPREAD — PENDING TRIGGER (SHADOW ARM)",
        "",
        "Type these into the Daily Spread Plan script "
        "(QQQ 5-min chart):",
        "Direction: Bear Put Spread",
        "Gamma Flip ($): 673.63",
        "Magnet Target ($): 660",
        "Trigger Level ($): 666",
        "Long Strike: 666",
        "Short Strike: 663",
        "Spread Width ($): 3",
        "Contracts: 2",
        "Est. Debit ($): —",
        "Plan Live From (CT, HHMM): 935",
        "TP Spread Value ($): 2.25",
        "Stop (x Debit): 0.5",
        "",
        "Trigger: 5-min close below $666 holding. Invalidation: "
        "reclaim/hold above $673.63 (the flip).",
        "Why: full negative gamma below flip, "
        "$660 score-95 magnet target.",
        "Shadow arm — paper trade, research only.",
        "",
        "Pine v2 inputs (top to bottom):",
        "Direction: Bear Put Spread",
        "Gamma Flip ($): 673.63",
        "Magnet Target ($): 660.00",
        "Trigger Level ($): 666.00",
        "Plan Live From (CT, HHMM): 935",
    ])


def test_iwm_morning_post_pinned(db, cfg):
    """The IWM plan post: 1-wide, TP $0.75, no magnet on the trade
    side — the honest 0 in the magnet boxes."""
    seed_gex(db, "IWM", SEL, spot=261.7, flip=269.41, total=-3.7e8)
    seed_chain(db, "IWM", 240, 280)
    seed_bars(db, "IWM", [(0, 120, 261.7)])
    scan_arm(db, cfg, SEL, "IWM")
    msg = ds.format_message(arm_post(db, "IWM")["payload"])["content"]
    assert msg == "\n".join([
        "🔴 IWM BEAR PUT SPREAD — PENDING TRIGGER (SHADOW ARM)",
        "",
        "Type these into the Daily Spread Plan script "
        "(IWM 5-min chart):",
        "Direction: Bear Put Spread",
        "Gamma Flip ($): 269.41",
        "Magnet Target ($): 0",
        "Trigger Level ($): 261",
        "Long Strike: 261",
        "Short Strike: 260",
        "Spread Width ($): 1",
        "Contracts: 2",
        "Est. Debit ($): —",
        "Plan Live From (CT, HHMM): 935",
        "TP Spread Value ($): 0.75",
        "Stop (x Debit): 0.5",
        "",
        "Trigger: 5-min close below $261 holding. Invalidation: "
        "reclaim/hold above $269.41 (the flip).",
        "Why: full negative gamma below flip, "
        "no score magnet on the trade side.",
        "Shadow arm — paper trade, research only.",
        "",
        "Pine v2 inputs (top to bottom):",
        "Direction: Bear Put Spread",
        "Gamma Flip ($): 269.41",
        "Magnet Target ($): 0.00",
        "Trigger Level ($): 261.00",
        "Plan Live From (CT, HHMM): 935",
    ])


def test_arm_call_post_wording(db, cfg):
    """The call side mirrors: green header, Bull Call wording, the
    above/below sentences flipped."""
    seed_gex(db, "QQQ", SEL, spot=680.0, flip=673.63, total=9.2e8)
    seed_chain(db, "QQQ", 640, 690)
    seed_bars(db, "QQQ", [(0, 120, 680.0)])
    scan_arm(db, cfg, SEL, "QQQ")
    rec = arm_rec(db, "QQQ")
    assert rec["side"] == "call"
    lines = ds.format_message(
        arm_post(db, "QQQ")["payload"])["content"].split("\n")
    assert lines[0] == ("🟢 QQQ BULL CALL SPREAD — PENDING TRIGGER "
                        "(SHADOW ARM)")
    assert "Direction: Bull Call Spread" in lines
    assert ("Trigger: 5-min close above $%g holding. Invalidation: "
            "lose/hold below $673.63 (the flip)."
            % rec["trigger"]) in lines
    assert ("Why: positive gamma above flip, "
            "no score magnet on the trade side.") in lines


def test_arm_no_trade_post_pinned(db, cfg):
    """A dead-zone arm morning still posts — the parent's no-plan
    style under the arm's name, the v2 block reading No Trade."""
    seed_gex(db, "IWM", SEL, spot=269.1, flip=269.41, total=-3.7e8)
    seed_chain(db, "IWM", 240, 280)
    scan_arm(db, cfg, SEL, "IWM")
    msg = ds.format_message(arm_post(db, "IWM")["payload"])["content"]
    assert msg == "\n".join([
        "09:35 CT — DAILY SPREAD (PAPER) — IWM SHADOW ARM — "
        "No trade today: spot $269.10 inside the flip dead zone "
        "(flip $269.41 ±0.15%). Paper trade — research only.",
        "",
        "Pine v2 inputs (top to bottom):",
        "Direction: No Trade",
        "Gamma Flip ($): 269.41",
        "Magnet Target ($): 0.00",
        "Trigger Level ($): 0.00",
        "Plan Live From (CT, HHMM): 935",
    ])
    # The other arm's no-trade post carries its own name.
    seed_gex(db, "QQQ", SEL, spot=673.0, flip=673.63, total=-9.2e8)
    seed_chain(db, "QQQ", 640, 690)
    scan_arm(db, cfg, SEL, "QQQ")
    msg = ds.format_message(arm_post(db, "QQQ")["payload"])["content"]
    assert "QQQ SHADOW ARM — No trade today" in msg
    assert "IWM" not in msg


def test_arm_posts_use_the_parents_channel(db, cfg):
    """Both arm posts queue into the SAME outbox the parent's
    drainer delivers — one row per arm, pending — and the
    parent's own morning row and its rendering are byte-identical
    with the arms running beside it."""
    with db.tx() as c:
        db.put(c, "tmgex:SPY", {
            "spot": 710.5, "flip_src": 710.98, "total_gex": 4.8e9,
            "bias": "long_gamma", "received": SEL, "source_ts": SEL})
    seed_chain(db, "SPY", 690, 720)
    scan_ds(db, cfg, SEL)
    before = [r for r in outbox_rows(db)
              if r["payload"]["type"] == "morning"]
    assert len(before) == 1
    rendered_before = ds.format_message(
        before[0]["payload"])["content"]
    qqq_morning(db, cfg)
    seed_gex(db, "IWM", SEL, spot=261.7, flip=269.41, total=-3.7e8)
    seed_chain(db, "IWM", 240, 280)
    scan_arm(db, cfg, SEL, "IWM")
    rows = outbox_rows(db)
    arm_rows = [r for r in rows
                if r["payload"]["type"] == "arm_morning"]
    assert sorted(r["payload"]["arm"] for r in arm_rows) == \
        ["IWM", "QQQ"]
    assert all(r["status"] == "pending" for r in rows)
    after = [r for r in rows if r["payload"]["type"] == "morning"]
    assert after == before
    assert ds.format_message(after[0]["payload"])["content"] == \
        rendered_before


def _run_drainer(db, cfg, seconds):
    async def _go():
        task = asyncio.ensure_future(ds.run_push(db, cfg))
        await asyncio.sleep(seconds)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    asyncio.run(_go())


# The drainer gate itself (DAILY_SPREAD_PUSH_ENABLED, default off)
# lands with the discord-cleanup merge; on that tree this test
# runs in full. Pre-merge, the guarantee this change owns is the
# shared outbox above — the arms add no second channel the gate
# could miss.
_GATE_LANDED = "daily_spread_push_enabled" in inspect.getsource(
    ds.run_push)


@pytest.mark.skipif(
    not _GATE_LANDED,
    reason="DAILY_SPREAD_PUSH_ENABLED gate lands with the "
           "discord-cleanup merge (deploy 2026-12-31 15:50 CT)")
def test_arm_post_held_by_the_push_gate(db, cfg, monkeypatch):
    """Flag off: the arm's queued post is NOT delivered (it stays
    pending in the shared outbox). Flag on: the same row delivers
    through the parent's drainer."""
    qqq_morning(db, cfg)
    posts = []

    class _Resp:
        status_code = 200

        def json(self):
            return {}

    class _Client:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url, **kw):
            posts.append(kw)
            return _Resp()

    monkeypatch.setattr(ds.httpx, "Client", _Client)
    cfg.daily_spread_push_enabled = False
    _run_drainer(db, cfg, 0.5)
    assert posts == []
    assert arm_post(db, "QQQ")["status"] == "pending"
    cfg.daily_spread_push_enabled = True
    _run_drainer(db, cfg, 1.0)
    assert len(posts) == 1
    assert "QQQ BEAR PUT SPREAD" in posts[0]["json"]["content"]
    assert arm_post(db, "QQQ")["status"] == "delivered"
