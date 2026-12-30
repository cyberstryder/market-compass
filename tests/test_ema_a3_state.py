"""EMA Pullback A3 signal ledger on the Simple page + its push path.

The nightly scan (outside the engine) POSTs the ledger to
/api/admin/ema-a3-state (cron-token gated); the row lands at
'ema_a3:state' and the Swings block renders it as a drill beside the
CLOSED C2/Connors books, with per-signal detail and a tracking
section. Display only — the modeled scoreboard is not broker fills.
"""
import time

import pytest
from fastapi.testclient import TestClient

from compass.config import Config
from compass.store import Store
from compass import simple
from compass.app import create_app, _ema_a3_state_error

NOW = time.time()

STATE = {
    "version": 1, "as_of": "2026-12-15", "scan_date": "2026-12-15",
    "regime": {"on": True, "spy_close": 760.10, "spy_sma50": 745.75},
    "latest": {"date": "2026-12-15",
               "signals": [{"symbol": "AAPL", "close": 327.09,
                            "atr14": 4.11, "stop_distance": 12.34,
                            "shares": 4, "risk_dollars": 49.36,
                            "position_est": 1308.36}],
               "skips": [{"symbol": "BKNG", "close": 5100.0,
                          "atr14": 70.2, "stop_distance": 210.55}]},
    "positions": [
        {"symbol": "MSFT", "signal_date": "2026-12-08",
         "signal_close": 510.0, "stop_distance": 15.0, "shares": 3,
         "risk_dollars": 45.0, "position_est": 1530.0, "status": "closed",
         "entry_date": "2026-12-09", "entry": 512.0,
         "exit_date": "2026-12-14", "exit_price": 540.0,
         "exit_reason": "trail stop", "pnl_dollars": 81.23,
         "pnl_r": 1.87, "trail_active": True, "current_stop": None},
        {"symbol": "AAPL", "signal_date": "2026-12-15",
         "signal_close": 327.09, "stop_distance": 12.34, "shares": 4,
         "risk_dollars": 49.36, "position_est": 1308.36,
         "status": "awaiting_entry", "entry_date": None, "entry": None,
         "exit_date": None, "exit_price": None, "exit_reason": None,
         "pnl_dollars": None, "pnl_r": None, "trail_active": False,
         "current_stop": None},
    ],
    "history": [{"date": "2026-12-08", "symbol": "MSFT",
                 "stop_distance": 15.0, "shares": 3},
                {"date": "2026-12-15", "symbol": "AAPL",
                 "stop_distance": 12.34, "shares": 4}],
    "summary": {"posted": 2, "open": 1, "closed": 1, "wins": 1,
                "win_rate": 100.0, "net": 81.23, "pf": None},
}


@pytest.fixture
def db(tmp_path):
    db = Store('sqlite:///' + str(tmp_path / 'ema_a3.db'))
    db.initialize()
    yield db
    db.engine.dispose()


def test_validator_accepts_and_rejects():
    assert _ema_a3_state_error(STATE) is None
    assert _ema_a3_state_error({"version": 2}) is not None
    assert _ema_a3_state_error({"version": 1, "scan_date": "15-12-2026"}) is not None
    bad = dict(STATE, positions=[{"symbol": "X", "status": "bogus"}])
    assert _ema_a3_state_error(bad) is not None
    bad = dict(STATE, summary={"posted": "two"})
    assert _ema_a3_state_error(bad) is not None


def test_swings_block_has_a3_drill_and_tracking(db):
    with db.tx() as c:
        # The closed books render from their own state rows (as in
        # production); seed them so the test proves the A3 drill sits
        # beside them without disturbing them.
        db.put(c, "swings_c2:state",
               {"counts": {"created": 10, "opened": 9, "closed": 8,
                           "open": 1, "data_gap": 0},
                "last_rebalance_date": "2026-12-04"})
        db.put(c, "connors_ssc:state",
               {"counts": {"created": 5, "opened": 5, "closed": 5,
                           "open": 0, "data_gap": 0}, "ask_lines": {}})
        db.put(c, "ema_a3:state", STATE)
        out = simple.summary(db, c, NOW)
    swings = out["types"]["swings"]
    names = [d["name"] for d in swings["drill"]]
    assert simple._EMA_A3_DRILL in names
    # The closed books' drills are undisturbed.
    assert any("CLOSED 2026-12-06" in n for n in names)
    drill = [d for d in swings["drill"]
             if d["name"] == simple._EMA_A3_DRILL][0]
    assert drill["stats"] == {"tracked": 1, "wins": 1,
                              "win_rate": 100.0, "pnl": 81.23}
    assert "regime ON" in drill["watches"]
    assert "BKNG" in drill["watches"]  # the $104-rule skip is shown
    assert "MODELED" in drill["watches"]
    assert swings["stats"]["programs"]["ema_a3"]["regime_on"] is True
    tr = out["tracking"]["ema_a3"]
    assert tr["available"] is True
    assert tr["summary"]["posted"] == 2
    assert tr["positions"][0]["symbol"] == "MSFT"


def test_a3_detail_items(db):
    with db.tx() as c:
        db.put(c, "ema_a3:state", STATE)
        det = simple.detail(db, c, NOW, "swings", simple._EMA_A3_DRILL)
    assert det["title"] == "EMA Pullback A3 — signal by signal"
    assert [i["tag"] for i in det["items"]] == ["AAPL", "MSFT"]  # newest first
    msft = det["items"][1]
    assert msft["result"] == "win"
    rows = dict(msft["rows"])
    assert rows["Exit"].endswith("trail stop")
    assert rows["Modeled P&L"].startswith("$+81.23")
    aapl = det["items"][0]
    assert dict(aapl["rows"])["Status"] == "Awaiting entry"


def test_empty_db_has_no_a3_drill(db):
    with db.tx() as c:
        out = simple.summary(db, c, NOW)
    names = [d["name"] for d in out["types"]["swings"]["drill"]]
    assert simple._EMA_A3_DRILL not in names
    assert out["tracking"]["ema_a3"] == {"available": False}
    assert out["types"]["swings"]["stats"]["programs"]["ema_a3"]["summary"] == {}


def make_client(tmp_path, monkeypatch):
    monkeypatch.setenv('COMPASS_PASSWORD', 'test-password-12345678')
    monkeypatch.setenv('COMPASS_LOCAL', 'true')
    monkeypatch.setenv('COMPASS_CRON_TOKEN', 'test-cron-token-0123456789abcdef')
    cfg = Config()
    cfg.db = 'sqlite:///' + str(tmp_path / 'ema_a3_api.db')
    cfg.password = 'test-password-12345678'
    cfg.local = True
    # Web role only, as in test_bars_api.make_client: /api/admin/
    # ema-a3-state is a dashboard (web) route, and role 'all' starts the
    # collector+engine worker fleet against this throwaway sqlite DB,
    # whose write contention intermittently fails the endpoint's store
    # write under full-suite load (observed 2026-12-29 local run: POST
    # returned 500 'Store failed'). The endpoint logic under test is
    # identical on the web role.
    cfg.role = 'web'
    cfg.cron_token = 'test-cron-token-0123456789abcdef'
    db = Store(cfg.db)
    db.initialize()
    app = create_app(cfg)
    client = TestClient(app, raise_server_exceptions=False)
    client.__enter__()
    return client, db


def test_endpoint_requires_token_and_roundtrips(tmp_path, monkeypatch):
    client, db = make_client(tmp_path, monkeypatch)
    try:
        r = client.post('/api/admin/ema-a3-state', json=STATE)
        assert r.status_code == 401
        r = client.post('/api/admin/ema-a3-state', json=STATE,
                        headers={'Authorization': 'Bearer test-cron-token-0123456789abcdef'})
        assert r.status_code == 200, r.text[:200]
        assert r.json()['stored'] is True
        r = client.get('/api/admin/ema-a3-state',
                       headers={'Authorization': 'Bearer test-cron-token-0123456789abcdef'})
        assert r.status_code == 200
        assert r.json()['state']['summary']['posted'] == 2
        r = client.post('/api/admin/ema-a3-state', json={"version": 9},
                        headers={'Authorization': 'Bearer test-cron-token-0123456789abcdef'})
        assert r.status_code == 400
    finally:
        client.__exit__(None, None, None)
# CI retrigger 2: the cdd1dca run died at actions/checkout in the test job.
