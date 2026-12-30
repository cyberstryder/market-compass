"""Daily Spread SHADOW SECOND-LOOK measurement (registration
frozen 2026-12-30).

The 10:30 CT second look against the day's FROZEN flip, the plan
from the book's own strike rule, trigger/exit monitoring on the
book's own mechanics — and the hard contract: the parent book's
records, ledger, status and posts are byte-identical with the
shadow unit running. Logging only; the shadow never books.
"""
import copy
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from compass.store import Store
from compass.config import Config
from compass import daily_spread as ds
from compass import daily_spread_second_look as sl

CT = ZoneInfo("America/Chicago")
MON = (2026, 12, 14)
EXPIRY = "2026-12-14"
OPEN = None  # set after T is defined


def T(date, hh, mm, ss=0):
    return datetime(date[0], date[1], date[2], hh, mm, ss,
                    tzinfo=CT).timestamp()


OPEN = T(MON, 8, 30)
SEL = T(MON, 9, 35)


def occ(strike, side, expiry=EXPIRY):
    ymd = expiry.replace("-", "")[2:]
    return "SPY%s%s%s" % (ymd, "C" if side == "call" else "P",
                          format(int(strike * 1000), "08d"))


@pytest.fixture
def db(tmp_path):
    s = Store("sqlite:///" + str(tmp_path / "sl.db"))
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


def scan_sl(db, cfg, now):
    with db.tx() as c:
        return sl.scan(db, c, cfg, now)


def get(db, key, default=None):
    with db.tx() as c:
        return db.get(c, key, default)


def seed_gex(db, now, spot=710.5, flip=710.98, total=4.8e9):
    with db.tx() as c:
        db.put(c, "tmgex:SPY", {
            "spot": spot, "flip_src": flip, "total_gex": total,
            "bias": "long_gamma", "received": now, "source_ts": now})
        db.put(c, "tmgex:SPX", {"spot": spot * 10 + 7,
                                "flip_src": flip * 10,
                                "received": now, "source_ts": now})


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
                       long_strike=705, short_strike=702):
    seed_quote(db, occ(long_strike, "put"), long_ba[0], long_ba[1], ts)
    seed_quote(db, occ(short_strike, "put"), short_ba[0], short_ba[1],
               ts)


def seed_bars(db, segments):
    """1-minute SPY bars from the 08:30 CT open. segments: list of
    (start_min, end_min, close) offsets from the open, flat OHLC."""
    per = {}
    for a, b, cl in segments:
        for m in range(a, b):
            per[m] = cl
    rows = [[OPEN + m * 60, cl, cl + 0.2, cl - 0.2, cl, 1000]
            for m, cl in sorted(per.items())]
    with db.tx() as c:
        db.put(c, "bar_window:SPY", rows)


def shadow_rec(db, date=EXPIRY):
    return get(db, "daily_spread:second_look:" + date)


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


def dead_zone_morning(db, cfg):
    """Parent selection inside the dead zone (spot 710.5 vs flip
    710.98): the canonical morning this measurement exists for."""
    seed_gex(db, SEL)
    seed_chain(db)
    scan_ds(db, cfg, SEL)
    assert get(db, "daily_spread:day:" + EXPIRY)["reason"] == "dead_zone"


# ------------------------------------------------------------- flag --

def test_flag_default_off(db):
    c = Config(local=True, risk=100)
    assert c.daily_spread is False
    with db.tx() as conn:
        assert sl.scan(db, conn, c, SEL) == {"ran": False,
                                             "reason": "disabled"}
    assert shadow_rec(db) is None


# ---------------------------------------------------------- decision --

def test_second_look_decides_against_frozen_flip(db, cfg):
    dead_zone_morning(db, cfg)
    before = parent_snapshot(db)
    # The vendor snapshot MOVES after the morning: if the shadow
    # read anything but the day record's frozen flip, it would
    # decide against 601, not 710.98.
    seed_gex(db, T(MON, 10, 0), spot=600.0, flip=601.0)
    # Flat at the morning level until 10:25, then the 10:25-10:30
    # bucket closes at 705.0 — below the frozen flip -> put.
    seed_bars(db, [(0, 115, 710.5), (115, 120, 705.0)])
    scan_sl(db, cfg, T(MON, 10, 30, 30))
    rec = shadow_rec(db)
    assert rec["status"] == "pending_trigger"
    assert rec["flip"] == 710.98              # frozen, not 601
    assert rec["spot_1030"] == 705.0
    assert rec["side"] == "put"
    assert rec["long_strike"] == 705 and rec["short_strike"] == 702
    assert rec["trigger"] == 705
    assert rec["morning"]["class"] == "no_trade"
    assert rec["morning"]["reason"] == "dead_zone"
    # The parent book is untouched, byte for byte.
    assert parent_snapshot(db) == before


def test_second_look_still_dead_zone(db, cfg):
    dead_zone_morning(db, cfg)
    seed_bars(db, [(0, 120, 710.5)])          # never leaves the band
    scan_sl(db, cfg, T(MON, 10, 30, 30))
    rec = shadow_rec(db)
    assert rec["status"] == "no_side"
    assert rec["reason"] == "dead_zone"
    assert rec["side"] is None and rec["spot_1030"] == 710.5


def test_second_look_no_frozen_flip(db, cfg):
    # Selection window missed: the day record carries no flip.
    seed_gex(db, T(MON, 11, 30))
    scan_ds(db, cfg, T(MON, 11, 30))
    assert get(db, "daily_spread:day:" + EXPIRY)["reason"] == \
        "selection_window_missed"
    scan_sl(db, cfg, T(MON, 11, 30, 30))
    rec = shadow_rec(db)
    assert rec["status"] == "no_flip"
    assert rec["reason"] == "no_frozen_flip"
    assert rec["side"] is None


def test_decision_taken_once(db, cfg):
    dead_zone_morning(db, cfg)
    seed_bars(db, [(0, 115, 710.5), (115, 120, 705.0)])
    scan_sl(db, cfg, T(MON, 10, 30, 30))
    first = copy.deepcopy(shadow_rec(db))
    scan_sl(db, cfg, T(MON, 10, 45))
    again = shadow_rec(db)
    assert again["spot_1030"] == first["spot_1030"]
    assert again["side"] == first["side"]
    assert again["look_at"] == first["look_at"]


def test_no_decision_before_day_record(db, cfg):
    # 10:30 with no parent selection yet (engine gap): no line —
    # the frozen flip is the measurement's input and does not exist.
    seed_bars(db, [(0, 120, 700.0)])
    scan_sl(db, cfg, T(MON, 10, 30, 30))
    assert shadow_rec(db) is None


# ---------------------------------------------------------- lifecycle --

def test_shadow_trade_tp_parent_ledger_untouched(db, cfg):
    dead_zone_morning(db, cfg)
    before = parent_snapshot(db)
    seed_bars(db, [(0, 115, 710.5), (115, 120, 705.0),
                   (120, 200, 704.0)])
    scan_sl(db, cfg, T(MON, 10, 30, 30))
    # Trigger bucket [10:30,10:35) closes 704.0 < 705; quotes fresh.
    now = T(MON, 10, 35, 30)
    seed_spread_quotes(db, now)
    scan_sl(db, cfg, now)
    rec = shadow_rec(db)
    assert rec["status"] == "open"
    assert rec["entry"]["debit"] == pytest.approx(0.70)
    assert rec["entry"]["pricing"] == "quotes"
    assert rec["trigger_close"] == 704.0
    # TP: liquidation value 4.5 - 2.1 = 2.40 >= 2.25.
    now = T(MON, 11, 0)
    seed_spread_quotes(db, now, long_ba=(4.5, 4.7), short_ba=(1.9, 2.1))
    scan_sl(db, cfg, now)
    rec = shadow_rec(db)
    assert rec["status"] == "closed"
    assert rec["exit"]["reason"] == "tp"
    assert rec["exit"]["value"] == pytest.approx(2.40)
    assert rec["exit"]["pnl"] == pytest.approx(340.0)
    # Parent: still the dead-zone no-trade, ledger never written.
    after = parent_snapshot(db)
    assert after == before
    assert (after["ledger"] or {"trades": 0})["trades"] == 0


def test_shadow_trigger_never_prints_expires(db, cfg):
    dead_zone_morning(db, cfg)
    seed_bars(db, [(0, 115, 710.5), (115, 120, 705.0),
                   (120, 400, 706.0)])        # bounces away, no cross
    scan_sl(db, cfg, T(MON, 10, 30, 30))
    scan_sl(db, cfg, T(MON, 14, 0))
    rec = shadow_rec(db)
    assert rec["status"] == "expired_no_trigger"
    assert "entry" not in rec


def test_morning_class_follows_parent(db, cfg):
    # A traded morning: parent selects, fills, TPs — the shadow
    # line records the morning class as it finalizes.
    seed_gex(db, SEL, spot=705.3, flip=710.98, total=-4.8e9)
    seed_chain(db)
    seed_spread_quotes(db, SEL)
    seed_bars(db, [(0, 65, 705.3), (65, 70, 703.5),
                   (70, 115, 704.0), (115, 120, 706.0),
                   (120, 200, 706.0)])
    scan_ds(db, cfg, SEL)
    now = T(MON, 9, 40, 30)
    seed_spread_quotes(db, now, long_ba=(2.4, 2.6), short_ba=(1.7, 1.9))
    scan_ds(db, cfg, now)                     # parent fills @ 0.70
    now = T(MON, 10, 0)
    seed_spread_quotes(db, now, long_ba=(4.5, 4.7), short_ba=(1.9, 2.1))
    scan_ds(db, cfg, now)                     # parent TP +$340
    scan_sl(db, cfg, T(MON, 10, 30, 30))
    rec = shadow_rec(db)
    assert rec["morning"]["class"] == "traded"
    assert rec["morning"]["status"] == "closed"
    assert rec["side"] == "put"               # 706.0 still below flip
    assert rec["long_strike"] == 706 and rec["short_strike"] == 703
    led = get(db, "daily_spread:ledger")
    assert led["trades"] == 1 and led["net"] == pytest.approx(340.0)


# ------------------------------------------------------------- export --

def test_export_second_looks_paging(db):
    rows = []
    for i, date in enumerate(["2026-12-28", "2026-12-29",
                              "2026-12-30"]):
        rec = {"date": date, "version": sl.VERSION,
               "status": "no_side", "side": None,
               "reason": "dead_zone", "flip": 734.05,
               "spot_1030": 731.9 + i}
        rows.append(rec)
        with db.tx() as c:
            db.put(c, sl.PREFIX + date, rec)
    with db.tx() as c:
        page1 = sl.export_second_looks(db, c, limit=2)
        page2 = sl.export_second_looks(
            db, c, after_date=page1[-1]["date"], limit=2)
        window = sl.export_second_looks(
            db, c, since="2026-12-29", until="2026-12-29")
    assert [r["date"] for r in page1] == ["2026-12-28", "2026-12-29"]
    assert [r["date"] for r in page2] == ["2026-12-30"]
    assert [r["date"] for r in window] == ["2026-12-29"]
    assert page1[0]["spot_1030"] == 731.9    # raw, as stored


def test_export_endpoint_serves_second_looks(tmp_path, monkeypatch):
    """The daily-spread export carries the shadow lines in
    'second_looks' beside the day rows — the read path today's
    record was pulled through — with rows/ledger untouched."""
    from fastapi.testclient import TestClient
    from compass.app import create_app

    cron = "test-cron-token-" + "x" * 40
    monkeypatch.setenv("COMPASS_PASSWORD", "test-password-12345678")
    monkeypatch.setenv("COMPASS_LOCAL", "true")
    monkeypatch.setenv("COMPASS_CRON_TOKEN", cron)
    cfg = Config()
    cfg.cron_token = cron
    cfg.db = "sqlite:///" + str(tmp_path / "sl_export.db")
    cfg.password = "test-password-12345678"
    cfg.local = True
    cfg.role = "web"
    db2 = Store(cfg.db)
    db2.initialize()
    day = {"date": EXPIRY, "version": ds.VERSION,
           "selected_at": SEL, "status": "no_trade",
           "reason": "dead_zone", "side": None, "expiry": EXPIRY,
           "spot": 710.5, "flip": 710.98}
    line = {"date": EXPIRY, "version": sl.VERSION,
            "status": "pending_trigger", "side": "put",
            "reason": None, "flip": 710.98, "spot_1030": 705.0,
            "long_strike": 705.0, "short_strike": 702.0,
            "trigger": 705.0,
            "morning": {"status": "no_trade", "class": "no_trade",
                        "reason": "dead_zone", "side": None}}
    with db2.tx() as c:
        db2.put(c, ds.DAY_PREFIX + EXPIRY, day)
        db2.put(c, sl.PREFIX + EXPIRY, line)
    app = create_app(cfg)
    client = TestClient(app, raise_server_exceptions=False)
    with client:
        r = client.get("/api/admin/daily-spread-export",
                       headers={"Authorization": "Bearer " + cron})
        assert r.status_code == 200
        body = r.json()
    assert [row["date"] for row in body["rows"]] == [EXPIRY]
    assert body["rows"][0]["reason"] == "dead_zone"
    assert body["second_look_count"] == 1
    assert body["second_looks"][0]["side"] == "put"
    assert body["second_looks"][0]["flip"] == 710.98
    db2.engine.dispose()
